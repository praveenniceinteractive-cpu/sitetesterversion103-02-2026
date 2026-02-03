from fastapi import APIRouter, Request, Depends, HTTPException, status, File, UploadFile, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
from utils.templating import templates
from sqlalchemy.orm import Session
import json
import asyncio
from datetime import datetime
import httpx
import xml.etree.ElementTree as ET
import re
import random
import time
from urllib.parse import urlparse
import database
import models
import auth
from routers.auth import require_auth
from utils.common import running_tasks, get_unique_filename
from utils.security import is_safe_url
from typing import List, Optional

router = APIRouter()


async def audit_sitemap_logic(sitemap_url: str, session_id: str):
    db = database.SessionLocal()
    try:
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if not session: return
        
        if not is_safe_url(sitemap_url):
            session.status = "error"
            db.commit()
            return

        async with httpx.AsyncClient(timeout=30.0, follow_redirects=True, verify=True) as client:
            start_time = time.time()
            try:
                resp = await client.get(sitemap_url)
                load_time_ms = int((time.time() - start_time) * 1000)
                
                if resp.status_code != 200: raise Exception(f"HTTP {resp.status_code}")
                
                # Discovery
                robots_status = "direct"
                # Logic copied from original: if HTML, try to find in robots.txt
                if "text/html" in resp.headers.get("content-type", "").lower():
                    parsed = urlparse(sitemap_url)
                    base = f"{parsed.scheme}://{parsed.netloc}"
                    try:
                        rob_resp = await client.get(f"{base}/robots.txt", timeout=5)
                        sm_match = re.search(r'Sitemap:\s*([^\s]+)', rob_resp.text, re.I)
                        if sm_match:
                            sitemap_url = sm_match.group(1).strip()
                            resp = await client.get(sitemap_url)
                            robots_status = "discovered"
                        else:
                            for p in ["/sitemap.xml", "/sitemap_index.xml"]:
                                tr = await client.get(f"{base}{p}")
                                if tr.status_code == 200:
                                    sitemap_url = f"{base}{p}"
                                    resp = tr
                                    robots_status = "guessed"
                                    break
                    except: robots_status = "error"
                
                # Parse XML
                try:
                    xml_str = re.sub(r' xmlns="[^"]+"', '', resp.text, count=1)
                    root = ET.fromstring(xml_str.encode('utf-8'))
                except Exception as e:
                    raise Exception(f"Invalid XML: {str(e)[:50]}")

                tag = root.tag.split('}')[-1]
                is_index = (tag == 'sitemapindex')
                
                urls = []
                for loc in root.findall('.//loc'):
                    if loc.text: urls.append(loc.text.strip())

                # Reachability Check (Sample)
                reachability_results = {}
                if urls:
                    sample = random.sample(urls, min(20, len(urls)))
                    
                    async def check(u):
                         db.expire_all(); db.refresh(session)
                         if session.status == "stopped": return u, 0
                         try:
                             async with httpx.AsyncClient(timeout=10, follow_redirects=True) as c:
                                 try: r = await c.head(u); return u, r.status_code if r.status_code != 405 else (await c.get(u)).status_code
                                 except: r = await c.get(u); return u, r.status_code
                         except: return u, 0
                    
                    results = await asyncio.gather(*[check(u) for u in sample])
                    reachability_results = dict(results)

                # Score
                score = 50
                if robots_status in ["discovered", "direct"]: score += 20
                if len(urls) > 0: score += 10
                if reachability_results:
                    rate = sum(1 for s in reachability_results.values() if s == 200 or s == "sitemap") / len(reachability_results)
                    score += int(rate * 20)
                score = min(100, score)
                
                res = models.SitemapResult(
                    session_id=session_id, url=sitemap_url, is_index=is_index,
                    url_count=len(urls), child_sitemaps=json.dumps(urls if is_index else []),
                    robots_status=robots_status, load_time_ms=load_time_ms,
                    reachability_sample=json.dumps(reachability_results), score=score
                )
                db.add(res)
                
                db.expire_all()
                if session:
                    db.refresh(session)
                    if session.status != "stopped":
                        session.status = "completed"
                        session.completed_at = datetime.utcnow()
                        db.commit()

            except Exception as e:
                print(f"Sitemap Error: {e}")
                session.status = "error"
                db.commit()
    except Exception as e:
        print(f"Sitemap Fatal: {e}")
    finally:
        if session_id in running_tasks: del running_tasks[session_id]
        db.close()

@router.post("/upload/sitemaps")
async def upload_sitemaps(
    request: Request,
    background_tasks: BackgroundTasks,
    sitemap_url: str = Form(...),
    session_name: str = Form("My Sitemap Audit"),
    db: Session = Depends(auth.get_db),
    user: models.User = Depends(require_auth)
):
    print(f"DEBUG: XML Sitemap requested for: {sitemap_url}", flush=True)
    if not is_safe_url(sitemap_url):
         print(f"DEBUG: URL rejected by safety check: {sitemap_url}", flush=True)
         return JSONResponse({"error": "Invalid URL"}, status_code=400)
         
    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "sitemap"
    
    new_session = models.AuditSession(
        session_id=session_id, user_id=user.id, session_type="sitemap", name=session_name,
        urls=json.dumps([sitemap_url]), browsers=json.dumps([]), resolutions=json.dumps([]),
        total_expected=1, status="running"
    )
    db.add(new_session)
    db.commit()
    
    background_tasks.add_task(audit_sitemap_logic, sitemap_url, session_id)
    
    return JSONResponse({
        "session": session_id,
        "total_expected": 1,
        "type": "sitemap"
    })

@router.get("/scan/xml-sitemaps")
async def sitemaps_page(request: Request, user = Depends(require_auth)):
    return templates.TemplateResponse("sitemaps.html", {"request": request, "user": user})

@router.get("/progress/sitemap/{session_id}")
async def sitemap_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session: return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }
    
@router.get("/api/results/sitemap/{session_id}")
async def get_sitemap_results(session_id: str, request: Request, db: Session = Depends(auth.get_db), user: models.User = Depends(require_auth)):
    r = db.query(models.SitemapResult).filter_by(session_id=session_id).first()
    if not r: return {}
    
    return {
        "url": r.url, "is_index": r.is_index, "url_count": r.url_count,
        "child_sitemaps": json.loads(r.child_sitemaps) if r.child_sitemaps else [],
        "robots_status": r.robots_status, "load_time_ms": r.load_time_ms,
        "reachability_sample": json.loads(r.reachability_sample) if r.reachability_sample else {},
        "score": r.score
    }

@router.get("/results/sitemap/{session_id}", response_class=HTMLResponse)
async def get_sitemap_results_html(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    # Sitemaps usually have one result per session
    result = db.query(models.SitemapResult).filter_by(session_id=session_id).first()
    
    return templates.TemplateResponse("sitemap_report.html", {
        "request": request, "user": user, "session": session, "result": result, "session_id": session_id
    })
