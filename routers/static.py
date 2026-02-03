import sys
import asyncio

if sys.platform.startswith("win"):
    try:
        from asyncio import WindowsProactorEventLoopPolicy
        if not isinstance(asyncio.get_event_loop_policy(), WindowsProactorEventLoopPolicy):
            asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
    except: pass

from fastapi import APIRouter, Request, Depends, HTTPException, status, File, UploadFile, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from utils.templating import templates
from sqlalchemy.orm import Session
import json
import os
from datetime import datetime
from PIL import Image, ImageDraw, ImageFont
import database
import models
import auth
from routers.auth import require_auth
from utils.common import get_unique_filename, running_tasks
from playwright.async_api import async_playwright
from typing import List, Tuple, Optional
import concurrent.futures

router = APIRouter()


# Executor for sync tasks
executor = concurrent.futures.ThreadPoolExecutor(max_workers=4)

# Helper: Add Browser Frame
def add_browser_frame(img_path: str, url: str):
    try:
        img = Image.open(img_path)
        width, height = img.size
        frame_height = 80
        new_height = height + frame_height
        new_img = Image.new('RGB', (width, new_height), color='white')
        
        draw = ImageDraw.Draw(new_img)
        draw.rectangle([(0, 0), (width, 40)], fill='#f1f3f4')
        
        start_x = 20
        colors = ['#ff5f56', '#ffbd2e', '#27ca3f']
        for i, color in enumerate(colors):
            x = start_x + i * 20
            draw.ellipse([(x, 14), (x+12, 26)], fill=color)
        
        draw.rectangle([(60, 45), (width - 20, 75)], fill='#e8eaed', outline='#dadce0', width=1)
        
        try:
            font = ImageFont.truetype("arial.ttf", 12)
        except:
            font = ImageFont.load_default()
            
        draw.text((70, 53), url[:80] + "..." if len(url) > 80 else url, fill='#5f6368', font=font)
        
        new_img.paste(img, (0, frame_height))
        new_img.save(img_path)
    except Exception as e:
        print(f"Error adding browser frame: {e}")

# Background Task
async def capture_screenshots(urls: List[str], browsers: List[str], resolutions: List[Tuple[int, int]], session_id: str, user_id: int, db: Session):
    session_folder = f"screenshots/{session_id}"
    os.makedirs(session_folder, exist_ok=True)
    
    with open(f"{session_folder}/config.json", "w") as f:
        json.dump({
            "urls": urls,
            "browsers": browsers,
            "resolutions": [f"{w}x{h}" for w, h in resolutions],
            "type": "static"
        }, f)

    try:
        async with async_playwright() as p:
            browser_map = {
                "Chrome": p.chromium, "Edge": p.chromium, "Firefox": p.firefox, "Safari": p.webkit,
                "chrome": p.chromium, "chromium": p.chromium, "edge": p.chromium, "firefox": p.firefox, "safari": p.webkit
            }
            
            sem = asyncio.Semaphore(5)

            async def process_url(page, url, w, h, browser_name):
                unique = get_unique_filename(url)
                
                db.expire_all()
                session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
                if session and session.status == "stopped": return

                try:
                    await page.set_viewport_size({"width": w, "height": h})
                    try:
                        await page.goto(url, wait_until="domcontentloaded", timeout=45000)
                        await page.wait_for_load_state("networkidle", timeout=5000)
                    except: pass

                    await page.evaluate("""async () => {
                        await new Promise((resolve) => {
                            let totalHeight = 0;
                            const distance = 1000;
                            const timer = setInterval(() => {
                                const scrollHeight = document.body.scrollHeight;
                                window.scrollBy(0, distance);
                                totalHeight += distance;
                                if(totalHeight >= scrollHeight - window.innerHeight){
                                    clearInterval(timer);
                                    resolve();
                                }
                            }, 50);
                        });
                    }""")
                    
                    await page.wait_for_timeout(1000)
                    await page.evaluate("() => window.scrollTo(0, 0)")
                    await page.wait_for_timeout(500)

                    path = f"{session_folder}/{browser_name}/{unique}__{w}x{h}.png"
                    await page.screenshot(path=path, full_page=True)
                    
                    # Optimization
                    upload_path = path
                    upload_filename = os.path.basename(path)
                    
                    try:
                        webp_path = path.replace(".png", ".webp")
                        with Image.open(path) as img:
                            img.save(webp_path, "WEBP", quality=80, optimize=True)
                        if os.path.exists(webp_path):
                            os.remove(path)
                            upload_path = webp_path
                            upload_filename = os.path.basename(webp_path)
                    except: pass

                    # Frame
                    loop = asyncio.get_running_loop()
                    await loop.run_in_executor(executor, add_browser_frame, upload_path, url)

                    try:
                        screenshot_path = f"/screenshots/{session_id}/{browser_name}/{upload_filename}"
                        result_record = models.StaticAuditResult(
                            session_id=session_id, url=url, browser=browser_name, resolution=f"{w}x{h}",
                            screenshot_path=screenshot_path, filename=upload_filename
                        )
                        db.add(result_record)
                        db.commit() # Commit result first to ensure ID
                        
                        # Refresh session to update count safely
                        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
                        session.completed += 1
                        db.commit()
                    except Exception as e:
                        print(f"DB Error: {e}")
                        db.rollback()

                except Exception as e:
                    print(f"Static Fail {url}: {e}")

            async def run_browser(browser_name: str):
                os.makedirs(f"{session_folder}/{browser_name}", exist_ok=True)
                browser = await browser_map[browser_name].launch(headless=True)
                context = await browser.new_context()
                
                tasks = []
                async def worker(url, w, h):
                    async with sem:
                        try:
                            page = await context.new_page()
                            await process_url(page, url, w, h, browser_name)
                            await page.close()
                        except: pass

                for url in urls:
                    for w, h in resolutions:
                         tasks.append(worker(url, w, h))
                
                await asyncio.gather(*tasks)
                await context.close()
                await browser.close()

            await asyncio.gather(*[run_browser(b) for b in browsers])

        db.expire_all()
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session and session.status != "stopped":
            session.status = "completed"
            session.completed_at = datetime.utcnow()
            db.commit()
            
    except Exception as e:
        print(f"Static Audit Fatal: {e}")
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
            session.status = "error"
            db.commit()
    
    if session_id in running_tasks:
        del running_tasks[session_id]

def static_audit_task_wrapper(urls, browsers, resolutions, session_id, user_id, session_name):
    if sys.platform.startswith("win"):
        from asyncio import WindowsProactorEventLoopPolicy, ProactorEventLoop
        # Force the policy for this thread
        asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
        loop = ProactorEventLoop()
    else:
        loop = asyncio.new_event_loop()
        
    asyncio.set_event_loop(loop)
    
    selected_res = [(int(r.split('x')[0]), int(r.split('x')[1])) for r in resolutions]
    db = database.SessionLocal()
    try:
        existing_session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if not existing_session:
            session = models.AuditSession(
                session_id=session_id, user_id=user_id, session_type="static", name=session_name,
                urls=json.dumps(urls), browsers=json.dumps(browsers), resolutions=json.dumps(resolutions),
                total_expected=len(urls) * len(browsers) * len(resolutions), status="running"
            )
            db.add(session)
            db.commit()
        
        loop.run_until_complete(capture_screenshots(urls, browsers, selected_res, session_id, user_id, db))
    finally:
        db.close()
        loop.close()

# Routes
@router.get("/platform/static", response_class=HTMLResponse)
async def static_audit_platform(request: Request, user: models.User = Depends(require_auth)):
    return templates.TemplateResponse("static.html", {"request": request, "user": user, "show_nav": True})

@router.get("/responsive/static")
async def static_audit_page(request: Request, user: models.User = Depends(require_auth)):
    return templates.TemplateResponse("static.html", {"request": request, "user": user})

@router.post("/upload/static")
async def upload_static(
    request: Request,
    file: Optional[UploadFile] = File(None),
    manual_urls: Optional[str] = Form(None),
    browsers: str = Form(...),
    resolutions: str = Form(...),
    session_name: str = Form("My Responsive Audit"),
    background_tasks: BackgroundTasks = None,
    user: models.User = Depends(require_auth)
):
    print(f"DEBUG: Static Audit requested for {len(manual_urls.splitlines()) if manual_urls else 0} URLs", flush=True)
    urls = []
    if file:
        content = await file.read()
        urls.extend([line.strip() for line in content.decode("utf-8", errors="ignore").splitlines() if line.strip().startswith(("http", "https"))])
    if manual_urls:
         urls.extend([line.strip() for line in manual_urls.splitlines() if line.strip().startswith(("http", "https"))])
    urls = list(dict.fromkeys(urls))

    if not urls: return JSONResponse({"error": "No valid URLs found"}, status_code=400)

    selected_browsers = json.loads(browsers)
    selected_resolutions = json.loads(resolutions)
    
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "static"
    
    background_tasks.add_task(static_audit_task_wrapper, urls, selected_browsers, selected_resolutions, session_id, user.id, session_name)
    
    return JSONResponse({
        "session": session_id,
        "total_expected": len(urls) * len(selected_browsers) * len(selected_resolutions),
        "type": "static"
    })

@router.get("/results/static/{session_id}", response_class=HTMLResponse)
async def static_results_view(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404, detail="Session not found")
    
    try:
        session.urls = json.loads(session.urls)
        session.browsers = json.loads(session.browsers)
        session.resolutions = json.loads(session.resolutions)
    except: pass
    
    results = db.query(models.StaticAuditResult).filter_by(session_id=session_id).all()
    results_list = [{"url": r.url, "browser": r.browser, "resolution": r.resolution, "filename": r.filename, "screenshot_path": r.screenshot_path} for r in results]
    
    import time
    return templates.TemplateResponse("static_report.html", {
        "request": request, "user": user, "session": session, "results": results,
        "session_id": session_id,
        "results_data": json.dumps(results_list),
        "results_json": json.dumps([r.url for r in results]),
        "cache_buster": int(time.time())
    })

@router.get("/results/static/{session_id}/snapshots", response_class=HTMLResponse)
async def static_snapshots_view(session_id: str, url: str, browser: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    results = db.query(models.StaticAuditResult).filter_by(session_id=session_id, url=url, browser=browser).all()
    all_results = db.query(models.StaticAuditResult).filter_by(session_id=session_id).all()
    urls = list(dict.fromkeys([r.url for r in all_results]))
    
    current_index = urls.index(url) if url in urls else 0
    prev_url = urls[current_index - 1] if current_index > 0 else None
    next_url = urls[current_index + 1] if current_index < len(urls) - 1 else None
    
    return templates.TemplateResponse("static_snapshots.html", {
        "request": request, "user": user, "session": session, "results": results,
        "target_url": url, "current_browser": browser,
        "prev_url": prev_url, "next_url": next_url, "session_id": session_id
    })

@router.get("/progress/static/{session_id}")
async def static_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }
