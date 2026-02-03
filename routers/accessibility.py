import sys
import asyncio

if sys.platform.startswith("win"):
    try:
        from asyncio import WindowsProactorEventLoopPolicy
        if not isinstance(asyncio.get_event_loop_policy(), WindowsProactorEventLoopPolicy):
            asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
    except: pass

from fastapi import APIRouter, Request, Depends, HTTPException, status, File, UploadFile, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
from utils.templating import templates
from sqlalchemy.orm import Session
import json
from datetime import datetime
from playwright.async_api import async_playwright
import httpx
import database
import models
import auth
from routers.auth import require_auth
from utils.common import running_tasks
from typing import List, Optional

# Helper to run the async audit in a separate thread with Proactor loop
def run_accessibility_audit_sync(urls: List[str], session_id: str):
    if sys.platform.startswith("win"):
        from asyncio import WindowsProactorEventLoopPolicy, ProactorEventLoop
        # Force the policy for this thread
        asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
        loop = ProactorEventLoop()
    else:
        loop = asyncio.new_event_loop()
        
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(audit_accessibility_task(urls, session_id))
    finally:
        loop.close()

router = APIRouter()


async def audit_accessibility_task(urls: List[str], session_id: str):
    print(f"DEBUG: Starting async a11y audit for {session_id}")
    db = database.SessionLocal()
    try:
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if not session: return
        
        # Fetch axe-core
        axe_source = ""
        try:
            async with httpx.AsyncClient() as client:
                resp = await client.get("https://cdnjs.cloudflare.com/ajax/libs/axe-core/4.7.0/axe.min.js", timeout=10)
                axe_source = resp.text
        except:
             session.status = "error"
             db.commit()
             return

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            sem = asyncio.Semaphore(3)
            completed_count = 0

            async def run_single(url: str):
                nonlocal completed_count
                async with sem:
                    db.expire_all()
                    db.refresh(session)
                    if session.status == "stopped": return
                    
                    try:
                        page = await browser.new_page()
                        await page.goto(url, wait_until="domcontentloaded", timeout=60000)
                        
                        await page.evaluate(axe_source)
                        results = await page.evaluate("axe.run()")
                        
                        violations = results.get('violations', [])
                        critical = sum(1 for v in violations if v.get('impact') == 'critical')
                        serious = sum(1 for v in violations if v.get('impact') == 'serious')
                        moderate = sum(1 for v in violations if v.get('impact') == 'moderate')
                        minor = sum(1 for v in violations if v.get('impact') == 'minor')
                        
                        score = max(0, 100 - (critical * 10 + serious * 5 + moderate * 2))
                        
                        db.add(models.AccessibilityAuditResult(
                            session_id=session_id, url=url, score=score,
                            violations_count=len(violations),
                            critical_count=critical, serious_count=serious,
                            moderate_count=moderate, minor_count=minor,
                            report_json=json.dumps(violations)
                        ))
                        
                        completed_count += 1
                        session.completed = completed_count
                        db.commit()
                        await page.close()
                    except Exception as e:
                        db.add(models.AccessibilityAuditResult(session_id=session_id, url=url, score=0))
                        completed_count += 1
                        session.completed = completed_count
                        db.commit()

            await asyncio.gather(*[run_single(u) for u in urls])
            
            db.expire_all()
            if session:
                db.refresh(session)
                if session.status != "stopped":
                    session.status = "completed"
                    session.completed_at = datetime.utcnow()
                    db.commit()

            await browser.close()
            
    except Exception as e:
        print(f"A11y Fatal: {e}")
        db.refresh(session)
        session.status = "error"
        db.commit()
    finally:
        if session_id in running_tasks: del running_tasks[session_id]
        db.close()

@router.post("/upload/accessibility")
async def upload_accessibility(
    request: Request,
    background_tasks: BackgroundTasks,
    file: Optional[UploadFile] = File(None),
    manual_urls: Optional[str] = Form(None),
    session_name: str = Form("My Accessibility Audit"),
    db: Session = Depends(auth.get_db),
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

    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "accessibility"
    
    new_session = models.AuditSession(
        session_id=session_id,
        user_id=user.id,
        session_type="accessibility",
        name=session_name,
        urls=json.dumps(urls),
        browsers=json.dumps(["Chrome"]),
        resolutions=json.dumps(["Default"]),
        total_expected=len(urls),
        status="running"
    )
    db.add(new_session)
    db.commit()
    
    # Change: run in a sync wrapper that creates its own Proactor loop
    background_tasks.add_task(run_accessibility_audit_sync, urls, session_id)

    return JSONResponse({
        "session": session_id,
        "total_expected": len(urls),
        "type": "accessibility"
    })

@router.get("/platform/accessibility")
async def accessibility_page(request: Request, user = Depends(require_auth)):
    return templates.TemplateResponse("accessibility_audit.html", {"request": request, "user": user})

@router.get("/progress/accessibility/{session_id}")
async def accessibility_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }

@router.get("/results/accessibility/detail/{result_id}")
async def view_accessibility_detail(result_id: int, request: Request, user = Depends(require_auth), db: Session = Depends(auth.get_db)):
    result = db.query(models.AccessibilityAuditResult).filter_by(id=result_id).first()
    if not result: raise HTTPException(status_code=404)
        
    session = db.query(models.AuditSession).filter_by(session_id=result.session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=403)
        
    report_data = json.loads(result.report_json) if result.report_json else []
        
    return templates.TemplateResponse("accessibility_detail.html", {
        "request": request, "user": user, "session": session, "result": result, "violations": report_data
    })

@router.get("/results/accessibility/{session_id}", response_class=HTMLResponse)
async def get_accessibility_results(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    results = db.query(models.AccessibilityAuditResult).filter_by(session_id=session_id).all()
    
    return templates.TemplateResponse("accessibility_report.html", {
        "request": request, "user": user, "session": session, "results": results, "session_id": session_id
    })
