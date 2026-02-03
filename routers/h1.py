from fastapi import APIRouter, Request, Depends, HTTPException, status, File, UploadFile, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
from utils.templating import templates
from sqlalchemy.orm import Session
import json
import asyncio
from datetime import datetime
import httpx
from bs4 import BeautifulSoup
import database
import models
import auth
from routers.auth import require_auth
from utils.common import running_tasks
from typing import List, Optional

import sys

# Helper to run the async audit in a separate thread with Proactor loop
def run_h1_audit_sync(urls: List[str], session_id: str, user_id: int, session_name: str):
    if sys.platform.startswith("win"):
        from asyncio import WindowsProactorEventLoopPolicy, ProactorEventLoop
        # Force the policy for this thread
        asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
        loop = ProactorEventLoop()
    else:
        loop = asyncio.new_event_loop()
        
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(h1_audit_task_logic(urls, session_id, user_id, session_name))
    finally:
        loop.close()

router = APIRouter()


@router.get("/h1-audit", response_class=HTMLResponse)
async def h1_audit_page(request: Request, user: models.User = Depends(require_auth)):
    return templates.TemplateResponse("h1_tags.html", {"request": request, "user": user})

async def h1_audit_task_logic(urls: List[str], session_id: str, user_id: int, session_name: str):
    db = database.SessionLocal()
    try:
        # Create Session
        new_session = models.AuditSession(
            session_id=session_id, user_id=user_id, session_type="h1", name=session_name,
            urls=json.dumps(urls), browsers=json.dumps([]), resolutions=json.dumps([]),
            total_expected=len(urls), status="running"
        )
        db.add(new_session)
        db.commit()

        completed = 0
        async with httpx.AsyncClient(verify=False, follow_redirects=True, timeout=30.0) as client:
            for url in urls:
                # Check cancellation
                db.expire_all()
                session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
                if session and session.status == "stopped": return

                try:
                    response = await client.get(url)
                    soup = BeautifulSoup(response.text, 'html.parser')
                    h1s = soup.find_all('h1')
                    h1_texts = [h.get_text(strip=True) for h in h1s]
                    
                    issues = []
                    if not h1s: issues.append("Missing H1")
                    elif len(h1s) > 1: issues.append("Multiple H1s")
                    
                    result = models.H1AuditResult(
                        session_id=session_id, url=url, h1_count=len(h1s),
                        h1_texts=json.dumps(h1_texts), issues=json.dumps(issues)
                    )
                    db.add(result)
                except Exception as e:
                    result = models.H1AuditResult(
                        session_id=session_id, url=url, h1_count=0,
                        h1_texts=json.dumps([]), issues=json.dumps([f"Error: {str(e)}"])
                    )
                    db.add(result)
                
                completed += 1
                session.completed = completed
                db.commit()
                await asyncio.sleep(0.5)

        session.status = "completed"
        session.completed_at = datetime.utcnow()
        db.commit()

    except Exception as e:
        print(f"H1 Error: {e}")
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
            session.status = "error"
            db.commit()
    finally:
        if session_id in running_tasks: del running_tasks[session_id]
        db.close()

@router.post("/upload/h1")
async def upload_h1(
    request: Request,
    background_tasks: BackgroundTasks,
    file: Optional[UploadFile] = File(None),
    manual_urls: Optional[str] = Form(None),
    session_name: str = Form("My H1 Audit"),
    db: Session = Depends(auth.get_db),
    user: models.User = Depends(require_auth)
):
    print(f"DEBUG: H1 Audit requested for {len(manual_urls.splitlines()) if manual_urls else 0} URLs", flush=True)
    urls = []
    if file:
        content = await file.read()
        urls.extend([line.strip() for line in content.decode("utf-8", errors="ignore").splitlines() if line.strip().startswith(("http", "https"))])
    if manual_urls:
         urls.extend([line.strip() for line in manual_urls.splitlines() if line.strip().startswith(("http", "https"))])
    urls = list(dict.fromkeys(urls))

    if not urls: return JSONResponse({"error": "No valid URLs found"}, status_code=400)

    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "h1"
    
    background_tasks.add_task(run_h1_audit_sync, urls, session_id, user.id, session_name)
    
    return JSONResponse({
        "session": session_id,
        "total_expected": len(urls),
        "type": "h1"
    })

@router.get("/progress/h1/{session_id}")
async def h1_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }

@router.get("/results/h1/{session_id}", response_class=HTMLResponse)
async def get_h1_results(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    results = db.query(models.H1AuditResult).filter_by(session_id=session_id).all()
    
    return templates.TemplateResponse("h1_report.html", {
        "request": request, "user": user, "session": session, "results": results, "session_id": session_id
    })
