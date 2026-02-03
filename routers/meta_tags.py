from fastapi import APIRouter, Request, Depends, HTTPException, status, File, UploadFile, Form, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse
from utils.templating import templates
from sqlalchemy.orm import Session
import json
import asyncio
from datetime import datetime
import httpx
from bs4 import BeautifulSoup
import re
import database
import models
import auth
from routers.auth import require_auth
from utils.common import running_tasks
from typing import List, Optional
from collections import Counter

router = APIRouter()


async def audit_meta_tags_logic(urls: List[str], session_id: str):
    db = database.SessionLocal()
    try:
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if not session: return

        async with httpx.AsyncClient(follow_redirects=True, verify=True, timeout=30.0) as client:
            completed_count = 0
            for url in urls:
                db.expire_all()
                db.refresh(session)
                if session.status == "stopped": break
                
                try:
                    resp = await client.get(url)
                    soup = BeautifulSoup(resp.text, "html.parser")
                    
                    title = soup.title.string.strip() if soup.title and soup.title.string else ""
                    
                    desc_tag = soup.find("meta", attrs={"name": "description"}) or soup.find("meta", attrs={"property": "description"})
                    description = desc_tag.get("content", "").strip() if desc_tag else ""
                    
                    keywords = ""
                    kw_tag = soup.find("meta", attrs={"name": "keywords"})
                    if kw_tag: keywords = kw_tag.get("content", "").strip()
                    
                    canon_tag = soup.find("link", rel="canonical")
                    canonical = canon_tag.get("href", "").strip() if canon_tag else ""
                    
                    og_tags = {tag.get("property"): tag.get("content", "") for tag in soup.find_all("meta", property=re.compile(r'^og:'))}
                    twitter_tags = {tag.get("name"): tag.get("content", "") for tag in soup.find_all("meta", attrs={"name": re.compile(r'^twitter:')})}
                    
                    schema_tags = []
                    for script in soup.find_all("script", type="application/ld+json"):
                        try: schema_tags.append(json.loads(script.string))
                        except: pass
                    
                    # Tokenize
                    def tokenize(text):
                        if not text: return []
                        return [w.lower() for w in re.findall(r'[a-zA-Z]{3,}', text)]
                    
                    for s in soup(["script", "style"]): s.decompose()
                    body_text = soup.get_text(separator=' ')
                    body_counts = Counter(tokenize(body_text))
                    
                    target_keywords = list(set(tokenize(title + " " + keywords + " " + description)))
                    keyword_consistency = {kw: body_counts.get(kw, 0) for kw in target_keywords}
                    
                    # Validation
                    warnings = []
                    missing_tags = []
                    score = 100
                    
                    if not title: missing_tags.append("Title"); score -= 20
                    elif len(title) < 30 or len(title) > 60: warnings.append("Title length suboptimal"); score -= 5
                    
                    if not description: missing_tags.append("Description"); score -= 20
                    elif len(description) < 70 or len(description) > 155: warnings.append("Description length suboptimal"); score -= 5
                    
                    if not canonical: warnings.append("Missing Canonical"); score -= 10
                    if not og_tags: warnings.append("Missing OG Tags"); score -= 10
                    
                    score = max(0, score)
                    
                    db.add(models.MetaTagsResult(
                        session_id=session_id, url=url, title=title, description=description,
                        keywords=keywords, canonical=canonical, og_tags=json.dumps(og_tags),
                        twitter_tags=json.dumps(twitter_tags), schema_tags=json.dumps(schema_tags),
                        missing_tags=json.dumps(missing_tags), warnings=json.dumps(warnings),
                        keyword_consistency=json.dumps(keyword_consistency), score=score
                    ))
                    db.commit()
                    
                except Exception as e:
                    print(f"Meta fail {url}: {e}")
                
                completed_count += 1
                session.completed = completed_count
                db.commit()

        db.expire_all()
        if session:
            db.refresh(session)
            if session.status != "stopped":
                session.status = "completed"
                session.completed_at = datetime.utcnow()
                db.commit()
                
    except Exception as e:
        print(f"Meta Tags Fatal: {e}")
        session.status = "error"
        db.commit()
    finally:
        if session_id in running_tasks: del running_tasks[session_id]
        db.close()

@router.post("/upload/meta-tags")
async def upload_meta(
    request: Request,
    background_tasks: BackgroundTasks,
    file: Optional[UploadFile] = File(None),
    manual_urls: Optional[str] = Form(None),
    session_name: str = Form("My Meta Tags Audit"),
    db: Session = Depends(auth.get_db),
    user: models.User = Depends(require_auth)
):
    print(f"DEBUG: Meta Tags Audit requested for {len(manual_urls.splitlines()) if manual_urls else 0} URLs", flush=True)
    urls = []
    if file:
        content = await file.read()
        urls.extend([line.strip() for line in content.decode("utf-8", errors="ignore").splitlines() if line.strip().startswith(("http", "https"))])
    if manual_urls:
         urls.extend([line.strip() for line in manual_urls.splitlines() if line.strip().startswith(("http", "https"))])
    urls = list(dict.fromkeys(urls))

    if not urls: return JSONResponse({"error": "No valid URLs found"}, status_code=400)

    session_id = datetime.now().strftime("%Y%m%d_%H%M%S")
    running_tasks[session_id] = "meta-tags"
    
    new_session = models.AuditSession(
        session_id=session_id, user_id=user.id, session_type="meta-tags", name=session_name,
        urls=json.dumps(urls), browsers=json.dumps([]), resolutions=json.dumps([]),
        total_expected=len(urls), status="running"
    )
    db.add(new_session)
    db.commit()
    
    background_tasks.add_task(audit_meta_tags_logic, urls, session_id)

    return JSONResponse({
        "session": session_id,
        "total_expected": len(urls),
        "type": "meta-tags"
    })

@router.get("/scan/meta-tags")
async def meta_page(request: Request, user = Depends(require_auth)):
    return templates.TemplateResponse("metatags.html", {"request": request, "user": user})

@router.get("/progress/meta-tags/{session_id}")
async def meta_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }

@router.get("/api/results/meta-tags/{session_id}")
async def get_meta_results(session_id: str, request: Request, db: Session = Depends(auth.get_db), user: models.User = Depends(require_auth)):
    results = db.query(models.MetaTagsResult).filter_by(session_id=session_id).all()
    return {"results": [{
        "url": r.url, "title": r.title, "description": r.description,
        "keywords": r.keywords, "canonical": r.canonical,
        "og_tags": json.loads(r.og_tags) if r.og_tags else {},
        "twitter_tags": json.loads(r.twitter_tags) if r.twitter_tags else {},
        "schema_tags": json.loads(r.schema_tags) if r.schema_tags else [],
        "missing_tags": json.loads(r.missing_tags) if r.missing_tags else [],
        "warnings": json.loads(r.warnings) if r.warnings else [],
        "keyword_consistency": json.loads(r.keyword_consistency) if r.keyword_consistency else {},
        "score": r.score
    } for r in results]}

@router.get("/results/meta-tags/{session_id}", response_class=HTMLResponse)
async def get_meta_results_html(session_id: str, request: Request, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id, user_id=user.id).first()
    if not session: raise HTTPException(status_code=404)
    
    results = db.query(models.MetaTagsResult).filter_by(session_id=session_id).all()
    
    return templates.TemplateResponse("meta_report.html", {
        "request": request, "user": user, "session": session, "results": results, "session_id": session_id
    })
