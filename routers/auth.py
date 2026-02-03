from fastapi import APIRouter, Request, Depends, HTTPException, status, Response, BackgroundTasks
from fastapi.responses import HTMLResponse, JSONResponse, RedirectResponse
from utils.templating import templates
from sqlalchemy.orm import Session
from datetime import datetime, timedelta
import uuid
import database
import models
import auth
from config import settings
from google.oauth2 import id_token
from google.auth.transport import requests as google_requests
from pydantic import BaseModel
from typing import Optional

router = APIRouter()


# Pydantic models
class LoginRequest(BaseModel):
    username: str
    password: str
    email: Optional[str] = None

class RegisterRequest(BaseModel):
    email: str
    username: str
    password: str

class GoogleLoginRequest(BaseModel):
    token: str

class PasswordUpdateRequest(BaseModel):
    current_password: str
    new_password: str

class ProfileUpdateRequest(BaseModel):
    username: str
    email: str

class ForgotPasswordRequest(BaseModel):
    email: str

class ResetPasswordRequest(BaseModel):
    token: str
    password: str

# Dependencies
async def get_current_user_from_cookie(request: Request, db: Session = Depends(auth.get_db)):
    token = request.cookies.get("access_token")
    if not token:
        return None
    try:
        user_id = auth.verify_token(token)
        if not user_id:
            return None
        user = db.query(models.User).filter(models.User.id == user_id).first()
        return user
    except Exception as e:
        print(f"Authentication error: {e}")
        return None

async def require_auth(request: Request, db: Session = Depends(auth.get_db)):
    user = await get_current_user_from_cookie(request, db)
    if not user:
        raise HTTPException(
            status_code=status.HTTP_307_TEMPORARY_REDIRECT,
            headers={"Location": "/login"}
        )
    return user

# Routes
@router.get("/login", response_class=HTMLResponse)
async def login_page(request: Request, db: Session = Depends(auth.get_db)):
    user = await get_current_user_from_cookie(request, db)
    if user:
        return RedirectResponse(url="/platform/dashboard", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    return templates.TemplateResponse("login.html", {
        "request": request, 
        "google_client_id": settings.google_client_id
    })

@router.get("/register", response_class=HTMLResponse)
async def register_page(request: Request, db: Session = Depends(auth.get_db)):
    user = await get_current_user_from_cookie(request, db)
    if user:
        return RedirectResponse(url="/platform/dashboard", status_code=status.HTTP_307_TEMPORARY_REDIRECT)
    return templates.TemplateResponse("register.html", {
        "request": request,
        "google_client_id": settings.google_client_id
    })

@router.get("/logout")
async def logout_get():
    response = RedirectResponse(url="/login", status_code=status.HTTP_302_FOUND)
    response.delete_cookie(key="access_token", path="/")
    return response

@router.get("/logout_legacy")
async def logout_legacy():
    return RedirectResponse(url="/logout")

@router.post("/api/auth/logout")
async def logout_post():
    response = RedirectResponse(url="/login", status_code=status.HTTP_303_SEE_OTHER)
    response.delete_cookie(key="access_token", path="/")
    return response

@router.post("/api/auth/register")
async def register(request: RegisterRequest, db: Session = Depends(auth.get_db)):
    try:
        if db.query(models.User).filter(models.User.username == request.username).first():
            raise HTTPException(status_code=400, detail="Username already taken")

        user = auth.register_user(request.email, request.password, request.username, db)
        login_data = auth.login_user(request.username, request.password, db)

        return {
            "access_token": login_data["access_token"],
            "token_type": "bearer",
            "user": {"id": user.id, "username": user.username}
        }
    except HTTPException as he:
        raise he
    except Exception as e:
        print(f"Registration error: {e}")
        db.rollback()
        raise HTTPException(status_code=500, detail=f"Registration failed: {str(e)}")

@router.post("/api/auth/login")
async def login(request: LoginRequest, db: Session = Depends(auth.get_db)):
    try:
        login_data = auth.login_user(request.username, request.password, db)
        user = login_data["user"]
        
        response = JSONResponse({
            "access_token": login_data["access_token"], 
            "token_type": "bearer", 
            "user": {"id": user.id, "username": user.username}
        })
        
        response.set_cookie(
            key="access_token",
            value=login_data["access_token"],
            httponly=True,
            max_age=settings.access_token_expire_minutes * 60,
            samesite="lax",
            secure=False
        )
        return response
    except Exception as e:
        print(f"Login error: {e}")
        if isinstance(e, HTTPException):
            raise e
        raise HTTPException(status_code=400, detail="Incorrect username or password")

@router.post("/api/auth/google")
async def google_login(request: GoogleLoginRequest, db: Session = Depends(auth.get_db)):
    try:
        id_info = id_token.verify_oauth2_token(
            request.token, 
            google_requests.Request(), 
            settings.google_client_id,
            clock_skew_in_seconds=10
        )
        
        email = id_info.get("email")
        if not email:
            raise HTTPException(status_code=400, detail="Google token missing email")
            
        user = db.query(models.User).filter(models.User.email == email).first()
        
        if not user:
            username = email.split("@")[0]
            base_username = username
            counter = 1
            while db.query(models.User).filter(models.User.username == username).first():
                username = f"{base_username}{counter}"
                counter += 1
            
            random_password = str(uuid.uuid4())
            user = auth.register_user(email, random_password, username, db)
        
        access_token_expires = timedelta(minutes=settings.access_token_expire_minutes)
        access_token = auth.create_access_token(
            data={"sub": user.id, "email": user.email},
            expires_delta=access_token_expires
        )
        
        response = JSONResponse({
            "access_token": access_token, 
            "token_type": "bearer",
            "user": {"id": user.id, "username": user.username}
        })
        response.set_cookie(
            key="access_token",
            value=access_token,
            httponly=True,
            max_age=settings.access_token_expire_minutes * 60,
            samesite="lax",
            secure=False
        )
        return response

    except ValueError as e:
        print(f"Google Token Validation Error: {e}")
        raise HTTPException(status_code=401, detail=f"Invalid Google token: {str(e)}")
    except Exception as e:
        import traceback
        print(f"Google Login Fatal Error: {e}")
        traceback.print_exc()
        raise HTTPException(status_code=500, detail=f"Authentication failed: {str(e)}")

@router.post("/api/auth/update-password")
async def update_password(request: PasswordUpdateRequest, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    if not auth.verify_password(request.current_password, user.hashed_password):
        raise HTTPException(status_code=400, detail="Invalid current password")
    
    user.hashed_password = auth.get_password_hash(request.new_password)
    db.commit()
    return {"message": "Password updated successfully"}

@router.post("/api/auth/update-profile")
async def update_profile(request: ProfileUpdateRequest, user: models.User = Depends(require_auth), db: Session = Depends(auth.get_db)):
    existing_user = db.query(models.User).filter(models.User.username == request.username).first()
    if existing_user and existing_user.id != user.id:
        raise HTTPException(status_code=400, detail="Username already taken")
    
    existing_email = db.query(models.User).filter(models.User.email == request.email).first()
    if existing_email and existing_email.id != user.id:
        raise HTTPException(status_code=400, detail="Email already registered")

    user.username = request.username
    user.email = request.email
    db.commit()
    return {"message": "Profile updated successfully", "username": user.username, "email": user.email}

@router.get("/forgot-password", response_class=HTMLResponse)
async def forgot_password_page(request: Request):
    return templates.TemplateResponse("forgot-password.html", {"request": request})

@router.post("/api/auth/forgot-password")
async def forgot_password(request: ForgotPasswordRequest, db: Session = Depends(auth.get_db)):
    user = db.query(models.User).filter(models.User.email == request.email).first()
    if not user:
        return JSONResponse({
            "message": "If the email exists, a reset link has been sent.",
            "reset_link": None
        })
    
    import secrets
    token = secrets.token_urlsafe(32)
    expires_at = datetime.utcnow() + timedelta(minutes=30)
    
    reset_token = models.PasswordResetToken(
        user_id=user.id,
        token=token,
        expires_at=expires_at
    )
    db.add(reset_token)
    db.commit()
    
    # In production, send email. For now, return link.
    reset_link = f"/reset-password/{token}" 
    return JSONResponse({
        "message": "Password reset link generated successfully!",
        "reset_link": reset_link
    })

@router.get("/reset-password/{token}", response_class=HTMLResponse)
async def reset_password_page_token(token: str, request: Request, db: Session = Depends(auth.get_db)):
    reset_token = db.query(models.PasswordResetToken).filter(
        models.PasswordResetToken.token == token,
        models.PasswordResetToken.used == False,
        models.PasswordResetToken.expires_at > datetime.utcnow()
    ).first()
    
    if not reset_token:
        return templates.TemplateResponse("reset-password.html", {
            "request": request,
            "token": token,
            "error": "Invalid or expired reset token"
        })
    
    return templates.TemplateResponse("reset-password.html", {
        "request": request,
        "token": token
    })

@router.post("/api/auth/reset-password")
async def reset_password_submit(request: ResetPasswordRequest, db: Session = Depends(auth.get_db)):
    reset_token = db.query(models.PasswordResetToken).filter(
        models.PasswordResetToken.token == request.token,
        models.PasswordResetToken.used == False,
        models.PasswordResetToken.expires_at > datetime.utcnow()
    ).first()
    
    if not reset_token:
        raise HTTPException(status_code=400, detail="Invalid or expired reset token")
    
    if len(request.password) < 6:
        raise HTTPException(status_code=400, detail="Password must be at least 6 characters")
    
    user = db.query(models.User).filter(models.User.id == reset_token.user_id).first()
    if not user:
        raise HTTPException(status_code=404, detail="User not found")
        
    user.hashed_password = auth.get_password_hash(request.password)
    reset_token.used = True
    db.commit()
    
    return JSONResponse({
        "message": "Password reset successfully. Please login with your new password."
    })
