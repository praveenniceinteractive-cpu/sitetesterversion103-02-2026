import sys
import asyncio

if sys.platform.startswith("win"):
    try:
        from asyncio import WindowsProactorEventLoopPolicy
        if not isinstance(asyncio.get_event_loop_policy(), WindowsProactorEventLoopPolicy):
            asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
    except: pass

from fastapi import APIRouter, Request, Depends, HTTPException, status, File, UploadFile, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse, StreamingResponse
from utils.templating import templates
from sqlalchemy.orm import Session
import json
import os
from datetime import datetime
import shutil
import database
import models
import auth
from routers.auth import require_auth
from utils.common import get_unique_filename, running_tasks
from playwright.async_api import async_playwright
from typing import List, Optional

router = APIRouter()


async def record_video_task(urls, browsers, resolutions, session_id, user_id, db: Session):
    session_folder = f"videos/{session_id}"
    os.makedirs(session_folder, exist_ok=True)
    
    with open(f"{session_folder}/config.json", "w") as f:
        json.dump({
            "urls": urls,
            "browsers": browsers, 
            "resolutions": [f"{w}x{h}" for w, h in resolutions],
            "type": "dynamic"
        }, f)
        
    try:
        async with async_playwright() as p:
            # Only Chrome/Edge support video recording properly in this context usually
            browser = await p.chromium.launch(headless=True)
            
            for browser_name in browsers:
                # Video needs new context per recording usually
                for url in urls:
                    unique = get_unique_filename(url)
                    for w, h in resolutions:
                        try:
                            video_dir = f"{session_folder}/{browser_name}/{unique}"
                            os.makedirs(video_dir, exist_ok=True)
                            
                            context = await browser.new_context(
                                record_video_dir=video_dir,
                                record_video_size={"width": w, "height": h},
                                viewport={"width": w, "height": h}
                            )
                            page = await context.new_page()
                            
                            try:
                                await page.goto(url, wait_until="networkidle", timeout=60000)
                                await page.wait_for_timeout(2000)
                                
                                # Simulate Scroll
                                await page.evaluate("""async () => {
                                    await new Promise((resolve) => {
                                        let totalHeight = 0;
                                        const distance = 100;
                                        const timer = setInterval(() => {
                                            const scrollHeight = document.body.scrollHeight;
                                            window.scrollBy(0, distance);
                                            totalHeight += distance;
                                            if(totalHeight >= scrollHeight){
                                                clearInterval(timer);
                                                resolve();
                                            }
                                        }, 100);
                                    });
                                }""")
                                await page.wait_for_timeout(1000)
                            except: pass
                            
                            await context.close() # Save video
                            
                            # Move video file
                            files = os.listdir(video_dir)
                            for f in files:
                                if f.endswith(".webm"):
                                    # Rename and convert to mp4 if needed (assuming webm for now or simple rename)
                                    src = os.path.join(video_dir, f)
                                    # Playwright saves as .webm usually by default on some systems, or .mp4
                                    # We'll just rename to .mp4 for compatibility if it is one
                                    dst_dir = f"{session_folder}/{browser_name}"
                                    os.makedirs(dst_dir, exist_ok=True)
                                    dst = f"{dst_dir}/{unique}__{w}x{h}.mp4"
                                    shutil.move(src, dst)
                            
                            shutil.rmtree(video_dir) # Cleanup temp dir
                            
                            # Save Result
                            res = models.DynamicAuditResult(
                                session_id=session_id, url=url, browser=browser_name, resolution=f"{w}x{h}",
                                video_path=f"/videos/{session_id}/{browser_name}/{unique}__{w}x{h}.mp4"
                            )
                            db.add(res)
                            db.commit()
                            
                            # Update Progress
                            session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
                            session.completed += 1
                            db.commit()
                            
                        except Exception as e:
                            print(f"Video Fail {url}: {e}")

            await browser.close()

        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
            session.status = "completed"
            session.completed_at = datetime.utcnow()
            db.commit()

    except Exception as e:
        print(f"Dynamic Audit Error: {e}")
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
            session.status = "error"
            db.commit()

    if session_id in running_tasks:
        del running_tasks[session_id]

def dynamic_audit_task_wrapper(urls, browsers, resolutions, session_id, user_id, session_name):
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
        session = models.AuditSession(
            session_id=session_id, user_id=user_id, session_type="dynamic", name=session_name,
            urls=json.dumps(urls), browsers=json.dumps(browsers), resolutions=json.dumps(resolutions),
            total_expected=len(urls) * len(browsers) * len(resolutions)
        )
        db.add(session)
        db.commit()
        
        loop.run_until_complete(record_video_task(urls, browsers, selected_res, session_id, user_id, db))
    finally:
        db.close()
        loop.close()

@router.post("/upload/dynamic")
async def upload_dynamic(
    request: Request,
    file: Optional[UploadFile] = File(None),
    manual_urls: Optional[str] = Form(None),
    browsers: str = Form(...),
    resolutions: str = Form(...),
    session_name: str = Form("My Video Audit"),
    background_tasks: BackgroundTasks = None,
    user: models.User = Depends(require_auth)
):
    urls = []
    if file:
        content = await file.read()
        urls.extend([line.strip() for line in content.decode("utf-8", errors="ignore").splitlines() if line.strip().startswith(("http", "https"))])
    if manual_urls:
         urls.extend([line.strip() for line in manual_urls.splitlines() if line.strip().startswith(("http", "https"))])
    urls = list(dict.fromkeys(urls))

    if not urls: return JSONResponse({"error": "No valid URLs found"}, status_code=400)

    selected_browsers = json.loads(browsers)
    # Filter to only chromium based for video stability
    selected_browsers = [b for b in selected_browsers if b.lower() in ["chrome", "edge", "chromium"]]
    if not selected_browsers: selected_browsers = ["Chrome"]
    
    selected_resolutions = json.loads(resolutions)
    
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "dynamic"
    
    background_tasks.add_task(dynamic_audit_task_wrapper, urls, selected_browsers, selected_resolutions, session_id, user.id, session_name)
    
    return JSONResponse({
        "session": session_id,
        "total_expected": len(urls) * len(selected_browsers) * len(selected_resolutions),
        "type": "dynamic"
    })

@router.get("/progress/dynamic/{session_id}")
async def dynamic_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }


@router.get("/results/dynamic/{session_id}", response_class=HTMLResponse)
async def dynamic_results_view(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    try:
        session.urls = json.loads(session.urls)
        session.browsers = json.loads(session.browsers)
        session.resolutions = json.loads(session.resolutions)
    except: pass
    
    results = db.query(models.DynamicAuditResult).filter_by(session_id=session_id).all()
    
    return templates.TemplateResponse("dynamic_report.html", {
        "request": request, "user": user, "session": session, "results": results
    })

@router.get("/videos/{session_id}/{browser}/{video_file}")
async def stream_video(session_id: str, browser: str, video_file: str, request: Request):
    video_path = f"videos/{session_id}/{browser}/{video_file}"
    
    if not os.path.exists(video_path):
        raise HTTPException(status_code=404, detail="Video not found")
    
    file_size = os.path.getsize(video_path)
    range_header = request.headers.get("Range")
    
    if range_header:
        start_str, end_str = range_header.replace("bytes=", "").split("-")
        start = int(start_str)
        end = int(end_str) if end_str else file_size - 1
        
        if start >= file_size:
            raise HTTPException(status_code=416, detail="Range not satisfiable")
        
        end = min(end, file_size - 1)
        length = end - start + 1
        
        with open(video_path, "rb") as video:
            video.seek(start)
            data = video.read(length)
        
        return StreamingResponse(
            iter([data]),
            status_code=206,
            media_type="video/mp4",
            headers={
                "Content-Range": f"bytes {start}-{end}/{file_size}",
                "Accept-Ranges": "bytes",
                "Content-Length": str(length),
                "Content-Disposition": f"inline; filename={video_file}"
            }
        )
    else:
        file_like = open(video_path, mode="rb")
        return StreamingResponse(
            file_like,
            media_type="video/mp4",
            headers={
                "Accept-Ranges": "bytes",
                "Content-Length": str(file_size),
                "Content-Disposition": f"inline; filename={video_file}"
            }
        )
