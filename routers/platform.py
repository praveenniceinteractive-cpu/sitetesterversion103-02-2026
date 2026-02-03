from fastapi import APIRouter, Request, Depends, HTTPException, status
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from utils.templating import templates
from sqlalchemy.orm import Session
from sqlalchemy import func, desc
import json
import os
import shutil
import httpx
import urllib.parse
import database
import models
import auth
from routers.auth import require_auth
from datetime import datetime, timedelta
from typing import Optional

router = APIRouter()


# Helper for session cleanup
def perform_session_cleanup(session_id: str, db: Session):
    try:
        db.query(models.StaticAuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.DynamicAuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.UnifiedAuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.VisualAuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.PerformanceAuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.AccessibilityAuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.H1AuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.PhoneAuditResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.MetaTagsResult).filter_by(session_id=session_id).delete(synchronize_session=False)
        db.query(models.SitemapResult).filter_by(session_id=session_id).delete(synchronize_session=False)
    except Exception as e:
        print(f"Cleanup Error DB {session_id}: {e}")

    folders = [
        f"screenshots/{session_id}",
        f"videos/{session_id}",
        f"diffs/{session_id}",
        f"h1-audits/{session_id}",
        f"phone-audits/{session_id}"
    ]
    for folder in folders:
        if os.path.exists(folder):
            try:
                shutil.rmtree(folder)
            except Exception as e:
                print(f"Error deleting folder {folder}: {e}")

@router.get("/dashboard", response_class=HTMLResponse)
async def dashboard(request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    # 1. Stats
    running_audits = db.query(models.AuditSession).filter(models.AuditSession.status == "running", models.AuditSession.user_id == user.id).count()
    audits_completed = db.query(models.AuditSession).filter(models.AuditSession.status == "completed", models.AuditSession.user_id == user.id).count()
    
    urls_tested_result = db.query(func.sum(models.AuditSession.total_expected)).filter(models.AuditSession.status == "completed", models.AuditSession.user_id == user.id).scalar()
    urls_tested = int(urls_tested_result) if urls_tested_result else 0
    
    critical_findings_result = db.query(func.sum(models.AccessibilityAuditResult.critical_count))\
        .join(models.AuditSession, models.AuditSession.session_id == models.AccessibilityAuditResult.session_id)\
        .filter(models.AuditSession.user_id == user.id).scalar()
    critical_findings = int(critical_findings_result) if critical_findings_result else 0

    # 2. Recent Activity
    recent_activity = db.query(models.AuditSession).filter(models.AuditSession.user_id == user.id).order_by(desc(models.AuditSession.created_at)).limit(5).all()

    # 3. Graph Data (Last 7 Days)
    seven_days_ago = datetime.utcnow() - timedelta(days=7)
    
    # Accessibility
    acc_results = db.query(models.AccessibilityAuditResult)\
        .join(models.AuditSession, models.AuditSession.session_id == models.AccessibilityAuditResult.session_id)\
        .filter(models.AuditSession.user_id == user.id, models.AccessibilityAuditResult.created_at >= seven_days_ago).all()
    acc_exceeds = sum(r.critical_count + r.serious_count for r in acc_results)
    acc_within = sum(r.moderate_count + r.minor_count for r in acc_results)
    acc_total = acc_exceeds + acc_within
    
    # Performance
    perf_results = db.query(models.PerformanceAuditResult)\
        .join(models.AuditSession, models.AuditSession.session_id == models.PerformanceAuditResult.session_id)\
        .filter(models.AuditSession.user_id == user.id, models.PerformanceAuditResult.created_at >= seven_days_ago).all()
    perf_exceeds = sum(1 for r in perf_results if r.score < 50)
    perf_within = sum(1 for r in perf_results if 50 <= r.score < 90)
    perf_total = perf_exceeds + perf_within
    
    # Phone
    phone_results = db.query(models.PhoneAuditResult)\
        .join(models.AuditSession, models.AuditSession.session_id == models.PhoneAuditResult.session_id)\
        .filter(models.AuditSession.user_id == user.id, models.PhoneAuditResult.created_at >= seven_days_ago).all()
    phone_total_issues = 0
    for r in phone_results:
        try:
            issues = json.loads(r.issues)
            phone_total_issues += len(issues)
        except: pass
    phone_exceeds = 0 
    phone_within = phone_total_issues
    phone_total = phone_total_issues

    # H1
    h1_results = db.query(models.H1AuditResult)\
        .join(models.AuditSession, models.AuditSession.session_id == models.H1AuditResult.session_id)\
        .filter(models.AuditSession.user_id == user.id, models.H1AuditResult.created_at >= seven_days_ago).all()
    h1_total_issues = 0
    for r in h1_results:
        try:
            issues = json.loads(r.issues)
            h1_total_issues += len(issues)
        except: pass
    h1_exceeds = 0
    h1_within = h1_total_issues
    h1_total = h1_total_issues
    
    max_val = max(acc_total, perf_total, phone_total, h1_total, 10)
    
    def get_pct(val, maximum):
        return (val / maximum) * 85
        
    graph_data = {
        "acc": {"within": get_pct(acc_within, max_val), "exceeds": get_pct(acc_exceeds, max_val), "total": acc_total},
        "perf": {"within": get_pct(perf_within, max_val), "exceeds": get_pct(perf_exceeds, max_val), "total": perf_total},
        "phone": {"within": get_pct(phone_within, max_val), "exceeds": get_pct(phone_exceeds, max_val), "total": phone_total},
        "h1": {"within": get_pct(h1_within, max_val), "exceeds": get_pct(h1_exceeds, max_val), "total": h1_total},
        "max_scale": max_val
    }

    return templates.TemplateResponse("dashboard.html", {
        "request": request,
        "user": user,
        "running_audits": running_audits,
        "audits_completed": audits_completed,
        "urls_tested": urls_tested,
        "critical_findings": critical_findings,
        "recent_activity": recent_activity,
        "graph": graph_data
    })

@router.get("/platform/dashboard")
async def dashboard_redirect(request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    # Redirect to generic dashboard or just serve it (Route duplications in main.py handled here)
    return await dashboard(request, user, db)

@router.get("/platform/profile", response_class=HTMLResponse)
async def profile_view(request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    total_sessions = db.query(models.AuditSession).filter(models.AuditSession.user_id == user.id).count()
    completed_audits = db.query(models.AuditSession).filter(models.AuditSession.user_id == user.id, models.AuditSession.status == "completed").count()
    
    return templates.TemplateResponse("profile.html", {
        "request": request, 
        "user": user,
        "stats": {
            "total_sessions": total_sessions,
            "completed_audits": completed_audits,
            "success_rate": int((completed_audits / total_sessions * 100)) if total_sessions > 0 else 0
        }
    })

@router.get("/profile")
async def profile_redirect():
    return RedirectResponse(url="/platform/profile")

@router.get("/platform/history", response_class=HTMLResponse)
async def history_view(request: Request, type: Optional[str] = None, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    query = db.query(models.AuditSession).filter(models.AuditSession.user_id == user.id)
    if type:
        query = query.filter(models.AuditSession.session_type == type)
        
    sessions = query.order_by(models.AuditSession.created_at.desc()).all()
    
    template_name = "audit_history.html"
    type_map = {
        "static": "static_history.html",
        "performance": "performance_history.html",
        "h1": "h1_history.html",
        "phone": "phone_history.html",
        "meta-tags": "meta_history.html",
        "sitemap": "sitemap_history.html",
        "accessibility": "accessibility_history.html"
    }
    if type in type_map:
        template_name = type_map[type]

    return templates.TemplateResponse(template_name, {
        "request": request, 
        "user": user,
        "sessions": sessions,
        "active_type": type or "all"
    })

@router.delete("/api/sessions/{session_id}")
async def delete_session(session_id: str, request: Request, db: Session = Depends(auth.get_db)):
    user = await auth.get_current_user_from_cookie(request, db) # Re-use utility if import available, or just depend on require_auth?
    # require_auth raises 307 redirect, better to use get_current_user for API and raise 401
    
    token = request.cookies.get("access_token")
    user_id = auth.verify_token(token) if token else None
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
        
    session = db.query(models.AuditSession).filter(
        models.AuditSession.session_id == session_id,
        models.AuditSession.user_id == user_id
    ).first()
    
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
        
    try:
        perform_session_cleanup(session_id, db)
        db.delete(session)
        db.commit()
        return JSONResponse({"message": "Session deleted"})
    except Exception as e:
        db.rollback()
        print(f"Delete Error: {e}")
        raise HTTPException(status_code=500, detail=f"Failed to delete session: {str(e)}")

@router.delete("/api/sessions")
async def clear_all_sessions(request: Request, db: Session = Depends(auth.get_db)):
    token = request.cookies.get("access_token")
    user_id = auth.verify_token(token) if token else None
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    sessions = db.query(models.AuditSession).filter(models.AuditSession.user_id == user_id).all()
    count = len(sessions)
    deleted = 0
    
    for session in sessions:
        try:
            perform_session_cleanup(session.session_id, db)
            db.delete(session)
            db.commit()
            deleted += 1
        except Exception as e:
            db.rollback()
            print(f"Failed to clear session {session.session_id}: {e}")
            
    return JSONResponse({"message": f"History cleared. Deleted {deleted}/{count} sessions."})

@router.post("/api/sessions/{session_id}/stop")
async def stop_session(session_id: str, request: Request, db: Session = Depends(auth.get_db)):
    token = request.cookies.get("access_token")
    user_id = auth.verify_token(token) if token else None
    if not user_id:
        raise HTTPException(status_code=401, detail="Not authenticated")
    
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user_id).first()
    if not session:
        raise HTTPException(status_code=404, detail="Session not found")
    
    session.status = "stopped"
    db.commit()
    return {"message": "Session stopped successfully"}

@router.get("/platform/device-lab")
async def device_lab_page(request: Request, user: models.User = Depends(require_auth)):
    return templates.TemplateResponse("device_lab.html", {"request": request, "user": user})
