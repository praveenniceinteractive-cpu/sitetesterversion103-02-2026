from fastapi import APIRouter, Request, Depends, BackgroundTasks, Form, HTTPException
from fastapi.responses import HTMLResponse, JSONResponse
from sqlalchemy.orm import Session
from datetime import datetime
import json
import logging
import asyncio

from database import SessionLocal
import models
from auth import get_db
from routers.auth import require_auth
from utils import templating
from utils.lorem_checker import SiteCrawler, LoremDetector
from utils.common import running_tasks

router = APIRouter()
logger = logging.getLogger("lorem_router")

async def lorem_audit_task(session_id: str, start_url: str, user_id: str):
    db = SessionLocal()
    try:
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if not session:
            return

        # Initialize Crawler & Detector
        # Max pages -1 (Unlimited) as requested
        crawler = SiteCrawler(start_url, max_pages=-1)
        detector = LoremDetector()
        
        async def on_page_found(url, status, content, error_msg):
            has_lorem = False
            snippet = None
            
            if content and not error_msg:
                has_lorem, snippet = detector.check(content)
            
            # Save Result
            result = models.LoremAuditResult(
                session_id=session_id,
                url=url,
                status_code=status,
                has_lorem=has_lorem,
                snippet=snippet
            )
            db.add(result)
            
            # Update progress
            session.completed += 1
            db.commit()

        await crawler.run(on_page_found)
        
        # Finish
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        session.status = "completed"
        session.completed_at = datetime.utcnow()
        session.total_expected = session.completed # Set final count
        db.commit()
        
    except Exception as e:
        logger.error(f"Lorem audit failed: {e}")
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
            session.status = "error"
            db.commit()
    finally:
        db.close()
        if session_id in running_tasks:
            del running_tasks[session_id]

@router.get("/lorem-check", response_class=HTMLResponse)
async def lorem_check_page(request: Request, user: models.User = Depends(require_auth)):
    return templating.templates.TemplateResponse("lorem_validator.html", {"request": request, "user": user})

@router.post("/api/lorem/start")
async def start_lorem_audit(
    request: Request,
    background_tasks: BackgroundTasks,
    url: str = Form(...),
    session_name: str = Form("My Lorem Audit"),
    user: models.User = Depends(require_auth),
    db: Session = Depends(get_db)
):
    # Validate URL
    if not url.startswith("http"):
        return JSONResponse({"error": "Invalid URL. Must start with http or https"}, status_code=400)
    
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "lorem"
    
    # Create Session
    new_session = models.AuditSession(
        session_id=session_id,
        user_id=user.id,
        session_type="lorem",
        name=session_name,
        urls=json.dumps([url]),
        browsers="[]",
        resolutions="[]",
        total_expected=0, 
        status="running"
    )
    db.add(new_session)
    db.commit()
    
    background_tasks.add_task(lorem_audit_task, session_id, url, user.id)
    
    return JSONResponse({
        "session": session_id,
        "status": "started",
        "type": "lorem"
    })

@router.get("/progress/lorem/{session_id}")
async def lorem_progress(session_id: str, db: Session = Depends(get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"status": "not_found", "completed": 0, "total": 0}
        
    return {
        "status": session.status,
        "completed": session.completed,
        "total": session.completed # Dynamic for generic crawling
    }

@router.get("/results/lorem/{session_id}", response_class=HTMLResponse)
async def get_lorem_results(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    results = db.query(models.LoremAuditResult).filter_by(session_id=session_id).all()
    
    # Calculate stats
    total = len(results)
    lorem_found = len([r for r in results if r.has_lorem])
    clean = total - lorem_found
    
    return templating.templates.TemplateResponse("lorem_report.html", {
        "request": request,
        "user": user,
        "session": session,
        "results": results,
        "stats": {
            "total": total,
            "found": lorem_found,
            "clean": clean
        }
    })
