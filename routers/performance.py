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
import database
import models
import auth
from routers.auth import require_auth
from utils.common import running_tasks
from typing import List, Optional

# Helper to run the async audit in a separate thread with Proactor loop
def run_performance_audit_sync(urls: List[str], session_id: str, strategy: str):
    if sys.platform.startswith("win"):
        from asyncio import WindowsProactorEventLoopPolicy, ProactorEventLoop
        # Force the policy for this thread
        asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
        loop = ProactorEventLoop()
    else:
        loop = asyncio.new_event_loop()
        
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(audit_performance_task(urls, session_id, strategy))
    finally:
        loop.close()

router = APIRouter()


async def audit_performance_task(urls: List[str], session_id: str, strategy: str = "desktop"):
    print(f"DEBUG: Starting async performance audit for {session_id}")
    db = database.SessionLocal()
    try:
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if not session: return

        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            sem = asyncio.Semaphore(3)
            completed_count = 0

            async def run_single_audit(url: str):
                nonlocal completed_count
                async with sem:
                    db.expire_all()
                    db.refresh(session)
                    if session.status == "stopped": return

                    try:
                        context = await browser.new_context(
                            **(p.devices['iPhone 12'] if strategy == "mobile" else {})
                        )
                        page = await context.new_page()
                        
                        await page.goto(url, wait_until="load", timeout=60000)
                        
                        metrics = await page.evaluate("""() => {
                            const timing = performance.timing;
                            const paint = performance.getEntriesByType('paint');
                            const fcp = paint.find(p => p.name === 'first-contentful-paint');
                            
                            return {
                                ttfb: timing.responseStart - timing.navigationStart,
                                dom_load: timing.domContentLoadedEventEnd - timing.navigationStart,
                                page_load: timing.loadEventEnd - timing.navigationStart,
                                fcp: fcp ? fcp.startTime : 0,
                                resources: performance.getEntriesByType('resource').length
                            };
                        }""")
                        
                        score = 100
                        if metrics['page_load'] > 2500: score -= 20
                        if metrics['page_load'] > 5000: score -= 20
                        if metrics['ttfb'] > 600: score -= 15
                        if metrics['fcp'] > 2000: score -= 15
                        if metrics['resources'] > 100: score -= 10
                        score = max(0, score)

                        result = models.PerformanceAuditResult(
                            session_id=session_id,
                            url=url,
                            device_preset="Mobile" if strategy == "mobile" else "Desktop",
                            ttfb=int(metrics['ttfb']),
                            fcp=int(metrics['fcp']),
                            dom_load=int(metrics['dom_load']),
                            page_load=int(metrics['page_load']),
                            resource_count=metrics['resources'],
                            score=score
                        )
                        db.add(result)
                        
                        completed_count += 1
                        session.completed = completed_count
                        db.commit()
                        
                        await page.close()
                        await context.close()
                    except Exception as e:
                        print(f"Perf Audit Error for {url}: {e}")
                        db.add(models.PerformanceAuditResult(session_id=session_id, url=url, score=0))
                        completed_count += 1
                        session.completed = completed_count
                        db.commit()

            await asyncio.gather(*[run_single_audit(url) for url in urls])
            
            db.expire_all()
            if session:
                db.refresh(session)
                if session.status != "stopped":
                    session.status = "completed"
                    session.completed_at = datetime.utcnow()
                    db.commit()

            await browser.close()
            
    except Exception as e:
        print(f"Performance Audit Fatal: {e}")
        db.refresh(session)
        session.status = "error"
        db.commit()
    finally:
        if session_id in running_tasks: del running_tasks[session_id]
        db.close()

@router.post("/upload/performance")
async def upload_performance(
    request: Request,
    background_tasks: BackgroundTasks,
    file: Optional[UploadFile] = File(None),
    manual_urls: Optional[str] = Form(None),
    strategy: str = Form("desktop"),
    session_name: str = Form("My Performance Audit"),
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
    running_tasks[session_id] = "performance"
    
    new_session = models.AuditSession(
        session_id=session_id,
        user_id=user.id,
        session_type="performance",
        name=session_name,
        urls=json.dumps(urls),
        browsers=json.dumps([strategy]),
        resolutions=json.dumps(["Default"]),
        total_expected=len(urls),
        status="running"
    )
    db.add(new_session)
    db.commit()
    
    # Change: run in a sync wrapper that creates its own Proactor loop
    background_tasks.add_task(run_performance_audit_sync, urls, session_id, strategy)

    return JSONResponse({
        "session": session_id,
        "total_expected": len(urls),
        "type": "performance"
    })

@router.get("/platform/performance")
async def performance_page(request: Request, user = Depends(require_auth), db: Session = Depends(auth.get_db)):
    recent_results = db.query(models.PerformanceAuditResult).join(
        models.AuditSession, models.PerformanceAuditResult.session_id == models.AuditSession.session_id
    ).filter(
        models.AuditSession.user_id == user.id
    ).order_by(models.PerformanceAuditResult.id.desc()).limit(10).all()
    
    return templates.TemplateResponse("performance_audit.html", {
        "request": request, 
        "user": user,
        "recent_results": recent_results
    })

@router.get("/progress/performance/{session_id}")
async def performance_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }

@router.get("/results/performance/{session_id}", response_class=HTMLResponse)
async def get_performance_results(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    results = db.query(models.PerformanceAuditResult).filter_by(session_id=session_id).all()
    
    return templates.TemplateResponse("performance_report.html", {
        "request": request, "user": user, "session": session, "results": results, "session_id": session_id
    })
