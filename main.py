# main.py — REFACTORED MODULAR ARCHITECTURE
import os
import sys
import asyncio

# Fix for Windows asyncio loop - MUST BE FIRST
if sys.platform.startswith("win"):
    from asyncio import WindowsProactorEventLoopPolicy
    # Always set the policy BEFORE anything else
    asyncio.set_event_loop_policy(WindowsProactorEventLoopPolicy())
    print(f"DEBUG: Loop Policy set to Proactor in main.py: {type(asyncio.get_event_loop_policy())}")
    
    # Try to detect if we're already in a loop and it's the wrong one
    try:
        loop = asyncio.get_event_loop()
        if not isinstance(loop, asyncio.ProactorEventLoop):
            print(f"CRITICAL: Event loop is {type(loop)}, NOT Proactor!")
    except:
        pass

from fastapi import FastAPI, Request, status
from fastapi.staticfiles import StaticFiles
from utils.templating import templates
from fastapi.responses import RedirectResponse, FileResponse, JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from datetime import datetime
import models
import database
from routers import (
    auth, platform, static, dynamic, h1, phone, 
    performance, meta_tags, accessibility, sitemaps, 
    visual, export, lorem
)

from contextlib import asynccontextmanager

# Create database tables
models.Base.metadata.create_all(bind=database.engine)

@asynccontextmanager
async def lifespan(app: FastAPI):
    print("DEBUG: Server Started - Middleware Active", flush=True)
    # Debug loop type
    loop = asyncio.get_running_loop()
    print(f"DEBUG: Active Loop Type: {type(loop)}", flush=True)
    if sys.platform.startswith("win"):
        from asyncio import ProactorEventLoop
        if not isinstance(loop, ProactorEventLoop):
            print("WARNING: Loop is NOT ProactorEventLoop. Playwright/Subprocesses will fail!", flush=True)
    yield

app = FastAPI(title="SEO & UX Audit Platform", lifespan=lifespan)

# Middleware

@app.middleware("http")
async def redirect_html_extension(request: Request, call_next):
    path = request.url.path
    if path != "/" and path.endswith(".html"):
        new_path = path[:-5]
        if new_path == "/index":
            new_path = "/"
        return RedirectResponse(
            url=request.url.replace(path=new_path), 
            status_code=status.HTTP_301_MOVED_PERMANENTLY
        )
    response = await call_next(request)
    return response

@app.middleware("http")
async def debug_logging_middleware(request: Request, call_next):
    print(f"DEBUG: >>> {request.method} {request.url.path}", flush=True)
    try:
        response = await call_next(request)
        print(f"DEBUG: <<< {response.status_code}", flush=True)
        return response
    except Exception as e:
        import traceback
        print(f"DEBUG: !!! Middleware Error: {e}", flush=True)
        traceback.print_exc()
        raise

@app.get("/")
async def root_debug():
    print("DEBUG: Root page requested!", flush=True)
    return RedirectResponse(url="/platform/dashboard")

@app.get("/api/heartbeat")
async def heartbeat():
    print("DEBUG: HEARTBEAT HIT! SERVER IS ALIVE!", flush=True)
    return {"status": "alive", "time": str(datetime.now()), "process": os.getpid()}

@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    from fastapi import Response
    return Response(status_code=204)

# Mount Static Files
os.makedirs("static", exist_ok=True)
os.makedirs("screenshots", exist_ok=True)
os.makedirs("videos", exist_ok=True)
os.makedirs("diffs", exist_ok=True)
os.makedirs("h1-audits", exist_ok=True)
os.makedirs("phone-audits", exist_ok=True)

app.mount("/static", StaticFiles(directory="static"), name="static")
app.mount("/screenshots", StaticFiles(directory="screenshots"), name="screenshots")
app.mount("/videos", StaticFiles(directory="videos"), name="videos")
app.mount("/diffs", StaticFiles(directory="diffs"), name="diffs")
app.mount("/h1-audits", StaticFiles(directory="h1-audits"), name="h1-audits")
app.mount("/phone-audits", StaticFiles(directory="phone-audits"), name="phone-audits")

# Include Routers
app.include_router(auth.router)
app.include_router(platform.router)
app.include_router(static.router)
app.include_router(dynamic.router)
app.include_router(h1.router)
app.include_router(phone.router)
app.include_router(performance.router)
app.include_router(meta_tags.router)
app.include_router(accessibility.router)
app.include_router(sitemaps.router)
app.include_router(visual.router)
app.include_router(export.router)
app.include_router(lorem.router)

# Templates are imported from utils.templating

# Root Routes
@app.get("/favicon.ico", include_in_schema=False)
async def favicon():
    if os.path.exists("static/favicon.ico"):
        return FileResponse("static/favicon.ico")
    return FileResponse("static/img/favicon.ico") # Fallback

@app.get("/")
async def home(request: Request):
    db = database.SessionLocal()
    try:
        from routers.auth import get_current_user_from_cookie
        user = await get_current_user_from_cookie(request, db)
        if user:
            return RedirectResponse(url="/platform/dashboard", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    except:
        pass
    finally:
        db.close()
        
    return templates.TemplateResponse("landing.html", {
        "request": request,
        "user": None
    })

@app.get("/api/proxy")
async def proxy_url(url: str):
    import httpx
    import urllib.parse
    from fastapi.responses import HTMLResponse
    from fastapi import HTTPException
    
    if not url:
        raise HTTPException(status_code=400, detail="URL is required")
    
    if not url.startswith("http"):
        url = "https://" + url

    async with httpx.AsyncClient(verify=False, follow_redirects=True, timeout=15.0) as client:
        try:
            headers = {
                "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/121.0.0.0 Safari/537.36"
            }
            response = await client.get(url, headers=headers)
            content_type = response.headers.get("Content-Type", "text/html")
            
            if "text/html" in content_type:
                content = response.text
                parsed_url = urllib.parse.urlparse(url)
                base_url = f"{parsed_url.scheme}://{parsed_url.netloc}"
                content = content.replace('src="/', f'src="{base_url}/')
                content = content.replace('href="/', f'href="{base_url}/')
                
                injected_js = """
                <script>
                window.onbeforeunload = function() {}
                Object.defineProperty(window, 'onbeforeunload', {
                    get: function() { return function() {}; },
                    set: function() {}
                });
                </script>
                """
                if "</body>" in content:
                    content = content.replace("</body>", f"{injected_js}</body>")
                else:
                    content += injected_js

                resp = HTMLResponse(content=content, status_code=response.status_code)
            else:
                resp = HTMLResponse(content=response.content, status_code=response.status_code, media_type=content_type)

            resp.headers["X-Frame-Options"] = "ALLOWALL"
            if "Content-Security-Policy" in resp.headers:
                del resp.headers["Content-Security-Policy"]
            
            return resp
        except Exception as e:
            return HTMLResponse(content=f"Error proxying URL: {str(e)}", status_code=500)

if __name__ == "__main__":
    import uvicorn
    uvicorn.run("main:app", host="127.0.0.1", port=8002, reload=True)
