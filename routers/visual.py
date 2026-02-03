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
import os
import uuid
import database
import models
import auth
from routers.auth import require_auth
from utils.common import get_unique_filename, running_tasks
from playwright.async_api import async_playwright
import utils.dom_diff as dom_diff
from PIL import Image

# Helper to run the async audit in a separate thread with Proactor loop
def run_visual_audit_sync(base_url: str, compare_url: str, session_id: str):
    if sys.platform.startswith("win"):
        from asyncio import WindowsProactorEventLoopPolicy, ProactorEventLoop
        # Force the policy for this thread
        asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
        loop = ProactorEventLoop()
    else:
        loop = asyncio.new_event_loop()
        
    asyncio.set_event_loop(loop)
    try:
        loop.run_until_complete(compare_images_logic(base_url, compare_url, session_id))
    finally:
        loop.close()

router = APIRouter()


# Offload image processing to executor if needed, but doing async here for IO
def process_image_diff(base_path, compare_path, session_folder, session_id, base_url, compare_url):
    db = database.SessionLocal()
    try:
        img1 = Image.open(base_path).convert("RGB")
        img2 = Image.open(compare_path).convert("RGB")
        
        width = min(img1.width, img2.width)
        height = min(img1.height, img2.height)
        img1 = img1.resize((width, height))
        img2 = img2.resize((width, height))
        
        diff_img = Image.new("RGB", (width, height))
        diff_pixels = diff_img.load()
        pixels1 = img1.load()
        pixels2 = img2.load()
        
        diff_count = 0
        total = width * height
        
        for y in range(height):
            for x in range(width):
                r1, g1, b1 = pixels1[x, y]
                r2, g2, b2 = pixels2[x, y]
                diff = abs(r1 - r2) + abs(g1 - g2) + abs(b1 - b2)
                if diff > 15:
                    diff_pixels[x, y] = (255, 0, 0)
                    diff_count += 1
                else:
                    diff_pixels[x, y] = (int(r1*0.3), int(g1*0.3), int(b1*0.3))
        
        diff_path = f"{session_folder}/diff.png"
        diff_img.save(diff_path)
        
        score = int((diff_count / total) * 100)
        
        result = models.VisualAuditResult(
            session_id=session_id, base_url=base_url, compare_url=compare_url,
            diff_score=score, base_image_path=base_path, compare_image_path=compare_path,
            diff_image_path=diff_path
        )
        db.add(result)
        
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
            session.status = "completed"
            session.completed = 1
            session.completed_at = datetime.utcnow()
            db.commit()
            
    except Exception as e:
        print(f"Diff Process Error: {e}")
    finally:
        db.close()

async def compare_images_logic(base_url: str, compare_url: str, session_id: str):
    db = database.SessionLocal()
    session_folder = f"diffs/{session_id}"
    os.makedirs(session_folder, exist_ok=True)
    
    script = """
    () => {
        const elements = [];
        const walker = document.createTreeWalker(document.body, NodeFilter.SHOW_ELEMENT);
        while(walker.nextNode()) {
            const node = walker.currentNode;
            const style = window.getComputedStyle(node);
            const rect = node.getBoundingClientRect();
            if(rect.width === 0 || rect.height === 0 || style.display === 'none') continue;
            
            elements.push({
                tag: node.tagName, id: node.id, classes: [...node.classList],
                text: node.innerText?.substring(0, 50) || "",
                rect: {x: rect.x, y: rect.y, width: rect.width, height: rect.height}
            });
        }
        return elements;
    }
    """
    
    try:
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            page = await browser.new_page(viewport={"width": 1280, "height": 800})
            
            # Base
            await page.goto(base_url, wait_until="networkidle", timeout=60000)
            base_path = f"{session_folder}/base.png"
            await page.screenshot(path=base_path, full_page=True)
            base_dom = await page.evaluate(script)
            
            # Compare
            await page.goto(compare_url, wait_until="networkidle", timeout=60000)
            compare_path = f"{session_folder}/compare.png"
            await page.screenshot(path=compare_path, full_page=True)
            compare_dom = await page.evaluate(script)
            
            await browser.close()
            
            # DOM Diff
            try:
                diffs = dom_diff.compare_dom_elements(base_dom, compare_dom)
                with open(f"{session_folder}/diff_report.json", "w") as f:
                    json.dump(diffs, f)
            except: pass
            
            # Pixel Diff (Sync in executor)
            loop = asyncio.get_running_loop()
            await loop.run_in_executor(None, process_image_diff, base_path, compare_path, session_folder, session_id, base_url, compare_url)
            
    except Exception as e:
        print(f"Visual Audit Fatal: {e}")
        session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
        if session:
             session.status = "error"
             db.commit()
    finally:
        db.close()
        if session_id in running_tasks: del running_tasks[session_id]

@router.post("/api/visual-test")
async def trigger_visual_test(
    background_tasks: BackgroundTasks,
    base_url: str = Form(...),
    compare_url: str = Form(...),
    user: models.User = Depends(require_auth),
    db: Session = Depends(auth.get_db)
):
    session_id = f"vis_{uuid.uuid4().hex[:8]}"
    running_tasks[session_id] = "visual"
    
    new_session = models.AuditSession(
        session_id=session_id, user_id=user.id, session_type="visual",
        name=f"Visual: {get_unique_filename(base_url)}",
        urls=json.dumps([base_url, compare_url]),
        browsers=json.dumps(["Chrome"]),
        resolutions=json.dumps(["1280x800"]),
        total_expected=1, status="running"
    )
    db.add(new_session)
    db.commit()
    
    # Change: run in a sync wrapper that creates its own Proactor loop
    background_tasks.add_task(run_visual_audit_sync, base_url, compare_url, session_id)
    
    return JSONResponse({
        "status": "started", "session_id": session_id, "message": "Visual audit started"
    })

@router.get("/progress/visual/{session_id}")
async def visual_progress(session_id: str, db: Session = Depends(auth.get_db)):
    session = db.query(models.AuditSession).filter_by(session_id=session_id).first()
    if not session:
        return {"completed": 0, "total": 0, "status": "not_found"}
    return {
        "completed": session.completed,
        "total": session.total_expected,
        "status": session.status
    }

@router.get("/api/results/visual/{session_id}")
async def get_visual_results(session_id: str, db: Session = Depends(auth.get_db), user: models.User = Depends(require_auth)):
    results = db.query(models.VisualAuditResult).filter_by(session_id=session_id).all()
    response_data = {
        "results": [{"score": r.diff_score, "diff_img": r.diff_image_path} for r in results],
        "dom_diffs": []
    }
    
    diff_report_path = f"diffs/{session_id}/diff_report.json"
    if os.path.exists(diff_report_path):
        try:
            with open(diff_report_path, "r") as f:
                response_data["dom_diffs"] = json.load(f)
        except: pass
        
    return response_data
