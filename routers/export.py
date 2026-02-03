from fastapi import APIRouter, Request, Depends, HTTPException, status
from fastapi.responses import StreamingResponse
from sqlalchemy.orm import Session
import csv
import io
import json
import database
import models
import auth
from routers.auth import require_auth

router = APIRouter()

@router.get("/api/export/{audit_type}/{session_id}")
async def export_audit_results(audit_type: str, session_id: str, request: Request, db: Session = Depends(auth.get_db)):
    user = await auth.get_current_user_from_cookie(request, db)
    if not user: raise HTTPException(status_code=401)
    
    output = io.StringIO()
    writer = csv.writer(output)
    filename = f"{audit_type}_export_{session_id}.csv"
    
    if audit_type == "sitemap":
        writer.writerow(["URL", "Is Index", "URL Count", "Robots Status", "Load Time (ms)", "Score"])
        results = db.query(models.SitemapResult).filter_by(session_id=session_id).all()
        for r in results:
            writer.writerow([r.url, r.is_index, r.url_count, r.robots_status, r.load_time_ms, r.score])
            
    elif audit_type == "h1":
        writer.writerow(["URL", "H1 Count", "H1 Texts", "Issues"])
        results = db.query(models.H1AuditResult).filter_by(session_id=session_id).all()
        for r in results:
            h1s = ", ".join(json.loads(r.h1_texts)) if r.h1_texts else ""
            issues = ", ".join(json.loads(r.issues)) if r.issues else ""
            writer.writerow([r.url, r.h1_count, h1s, issues])
            
    elif audit_type == "meta-tags":
        writer.writerow(["URL", "Title", "Description", "Keywords", "Canonical", "Score"])
        results = db.query(models.MetaTagsResult).filter_by(session_id=session_id).all()
        for r in results:
            writer.writerow([r.url, r.title, r.description, r.keywords, r.canonical, r.score])
            
    elif audit_type == "phone":
        writer.writerow(["URL", "Phone Count", "Phone Numbers", "Formats Detected", "Issues"])
        results = db.query(models.PhoneAuditResult).filter_by(session_id=session_id).all()
        for r in results:
            nums = ", ".join([item.get("number", "") for item in (json.loads(r.phone_numbers) if r.phone_numbers else [])])
            formats = ", ".join(json.loads(r.formats_detected)) if r.formats_detected else ""
            issues = ", ".join(json.loads(r.issues)) if r.issues else ""
            writer.writerow([r.url, r.phone_count, nums, formats, issues])
            
    elif audit_type == "performance":
        writer.writerow(["URL", "Device", "TTFB (ms)", "FCP (ms)", "DOM Load (ms)", "Page Load (ms)", "Resource Count", "Score"])
        results = db.query(models.PerformanceAuditResult).filter_by(session_id=session_id).all()
        for r in results:
            writer.writerow([r.url, r.device_preset, r.ttfb, r.fcp, r.dom_load, r.page_load, r.resource_count, r.score])
            
    elif audit_type == "accessibility":
        writer.writerow(["URL", "Score", "Critical", "Serious", "Moderate", "Minor", "Total Violations"])
        results = db.query(models.AccessibilityAuditResult).filter_by(session_id=session_id).all()
        for r in results:
            writer.writerow([r.url, r.score, r.critical_count, r.serious_count, r.moderate_count, r.minor_count, r.violations_count])
            
    else:
        raise HTTPException(status_code=400, detail="Invalid audit type for export")

    output.seek(0)
    return StreamingResponse(
        iter([output.getvalue()]),
        media_type="text/csv",
        headers={"Content-Disposition": f"attachment; filename={filename}"}
    )
