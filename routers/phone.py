import sys
from fastapi import APIRouter, Request, Depends, HTTPException, status, File, UploadFile, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
from utils.templating import templates
from sqlalchemy.orm import Session
import json
import asyncio
from datetime import datetime
from playwright.async_api import async_playwright
import phonenumbers
from phonenumbers import PhoneNumberMatcher
import re
import database
import models
import auth
from routers.auth import require_auth
from utils.common import running_tasks
from typing import List, Optional

router = APIRouter()


async def audit_phone_numbers_task(urls: List[str], target_numbers: List[str], options: List[str], 
                               session_id: str, user_id: int, db: Session):
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context()
            
            for url in urls:
                try:
                    db.expire_all()
                    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
                    if session and session.status == "stopped": break
                    
                    page = await context.new_page()
                    await page.goto(url, wait_until="networkidle", timeout=45000)
                    
                    content = await page.content()
                    text_content = await page.inner_text('body')
                    
                    discovered_numbers = []
                    found_clean_set = set()
                    
                    # 1. DISCOVER TEL: TAGS
                    tel_links = await page.eval_on_selector_all('a[href^="tel:"]', "elements => elements.map(el => ({ href: el.href, text: el.innerText }))")
                    
                    for link in tel_links:
                        raw_href = link['href'].replace('tel:', '').split('?')[0].strip()
                        try:
                            parsed = phonenumbers.parse(raw_href, None)
                            if phonenumbers.is_valid_number(parsed):
                                clean_num = phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.E164)
                                if clean_num not in found_clean_set:
                                    found_clean_set.add(clean_num)
                                    discovered_numbers.append({
                                        'number': phonenumbers.format_number(parsed, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
                                        'type': 'Link (tel:)',
                                        'valid': True
                                    })
                        except: pass

                    # 2. DISCOVER TEXT PATTERNS
                    for match in PhoneNumberMatcher(text_content, "US"):
                        clean_num = phonenumbers.format_number(match.number, phonenumbers.PhoneNumberFormat.E164)
                        if clean_num not in found_clean_set:
                            found_clean_set.add(clean_num)
                            discovered_numbers.append({
                                'number': phonenumbers.format_number(match.number, phonenumbers.PhoneNumberFormat.INTERNATIONAL),
                                'type': 'Plain Text',
                                'valid': True
                            })

                    # 4. ADDITIONAL CHECKS
                    issues = []
                    if 'check_links' in options:
                        text_only = [n for n in discovered_numbers if n['type'] == 'Plain Text']
                        if text_only: issues.append(f"Found {len(text_only)} non-clickable numbers.")
                    
                    # Create result record
                    db.add(models.PhoneAuditResult(
                        session_id=session_id, url=url, phone_count=len(discovered_numbers),
                        phone_numbers=json.dumps(discovered_numbers),
                        formats_detected=json.dumps(list(set([n['type'] for n in discovered_numbers]))),
                        issues=json.dumps(issues)
                    ))
                    
                    # Update session progress
                    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
                    if session: session.completed += 1
                    db.commit()
                    
                    await page.close()
                    
                except Exception as e:
                    print(f"Error auditing {url}: {e}")
                    db.add(models.PhoneAuditResult(session_id=session_id, url=url, phone_count=0, issues=json.dumps([f"Error: {e}"])))
                    db.commit()
            
            await browser.close()
            
            session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
            if session:
                session.status = "completed"
                session.completed_at = datetime.utcnow()
                db.commit()
            
    except Exception as e:
        print(f"CTA Audit Fatal Error: {e}")
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
            session.status = "error"
            db.commit()

@router.get("/phone-audit", response_class=HTMLResponse)
async def phone_audit_page(request: Request, user: models.User = Depends(require_auth)):
    return templates.TemplateResponse("phone_validator.html", {"request": request, "user": user})

def phone_audit_task(urls, target_numbers, options, session_id, user_id, session_name):
    if sys.platform.startswith("win"):
        from asyncio import WindowsProactorEventLoopPolicy, ProactorEventLoop
        # Force the policy for this thread
        asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
        loop = ProactorEventLoop()
    else:
        loop = asyncio.new_event_loop()
        
    asyncio.set_event_loop(loop)
    
    db = database.SessionLocal()
    try:
        loop.run_until_complete(audit_phone_numbers_task(urls, target_numbers, options, session_id, user_id, db))
    finally:
        db.close()
        loop.close()

@router.post("/upload/phone")
async def upload_phone(
    request: Request,
    file: Optional[UploadFile] = File(None),
    manual_urls: Optional[str] = Form(None),
    target_numbers: Optional[str] = Form(None),
    options: str = Form("[]"),
    session_name: str = Form("My Phone Audit"),
    background_tasks: BackgroundTasks = None,
    user: models.User = Depends(require_auth),
    db: Session = Depends(auth.get_db)
):
    print(f"DEBUG: Phone Audit requested for {len(urls) if 'urls' in locals() else 'unknown'} URLs", flush=True)
    urls = []
    if file:
        content = await file.read()
        urls.extend([line.strip() for line in content.decode("utf-8", errors="ignore").splitlines() if line.strip().startswith(("http", "https"))])
    if manual_urls:
         urls.extend([line.strip() for line in manual_urls.splitlines() if line.strip().startswith(("http", "https"))])
    urls = list(dict.fromkeys(urls))

    if not urls: return JSONResponse({"error": "No valid URLs found"}, status_code=400)

    target_numbers_list = []
    if target_numbers:
        target_numbers_list = [n.strip() for n in target_numbers.splitlines() if n.strip()]

    selected_options = json.loads(options)
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "phone"
    
    new_session = models.AuditSession(
        session_id=session_id, user_id=user.id, session_type="phone", name=session_name,
        urls=json.dumps(urls), browsers=json.dumps([]), resolutions=json.dumps([]),
        total_expected=len(urls), status="running"
    )
    db.add(new_session)
    db.commit()

    background_tasks.add_task(phone_audit_task, urls, target_numbers_list, selected_options, session_id, user.id, session_name)

    return JSONResponse({
        "session": session_id,
        "total_expected": len(urls),
        "type": "phone"
    })

@router.get("/progress/phone/{session_id}")
async def phone_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }

@router.get("/results/phone/{session_id}", response_class=HTMLResponse)
async def get_phone_results(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    results = db.query(models.PhoneAuditResult).filter_by(session_id=session_id).all()
    
    return templates.TemplateResponse("phone_report.html", {
        "request": request, "user": user, "session": session, "results": results, "session_id": session_id
    })
