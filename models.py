                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                                # models.py
from sqlalchemy import Column, Integer, String, DateTime, Boolean, ForeignKey, Text
from sqlalchemy.sql import func
from database import Base
import datetime
import uuid

class User(Base):
    __tablename__ = "users"
    
    # Supabase uses UUIDs for auth.users. 
    # We will use the same ID here to link profile data.
    id = Column(String, primary_key=True, index=True) 
    email = Column(String, unique=True, index=True, nullable=False)
    username = Column(String, unique=True, index=True, nullable=False)
    hashed_password = Column(String, nullable=False) # Local auth requires password hash
    is_active = Column(Boolean, default=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, index=True)
    
    def __repr__(self):
        return f"<User(id='{self.id}', username='{self.username}', email='{self.email}')>"

class AuditSession(Base):
    __tablename__ = "audit_sessions"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, unique=True, index=True, nullable=False)
    # Updated ForeignKey to match User.id type (String/UUID)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    session_type = Column(String, nullable=False)  # 'static', 'dynamic', or 'h1'
    name = Column(String, nullable=False)  # User-friendly name
    urls = Column(Text, nullable=False)  # JSON string of URLs
    browsers = Column(Text, nullable=False)  # JSON string of browsers
    resolutions = Column(Text, nullable=False)  # JSON string of resolutions
    status = Column(String, default="running")  # running, completed, stopped, error
    total_expected = Column(Integer, default=0)
    completed = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, index=True)
    completed_at = Column(DateTime, nullable=True)
    
    def __repr__(self):
        return f"<AuditSession(session_id='{self.session_id}', type='{self.session_type}', status='{self.status}')>"

class H1AuditResult(Base):
    __tablename__ = "h1_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    h1_count = Column(Integer, default=0)
    h1_texts = Column(Text, nullable=False)  # JSON string of H1 texts
    issues = Column(Text, nullable=False)  # JSON string of issues
    created_at = Column(DateTime, default=datetime.datetime.utcnow, index=True)
    
    def __repr__(self):
        return f"<H1AuditResult(session_id='{self.session_id}', url='{self.url}', h1_count={self.h1_count})>"
    # Add this to the end of models.py, before the last line

class PhoneAuditResult(Base):
    __tablename__ = "phone_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    phone_numbers = Column(Text, nullable=False)  # JSON string of phone numbers found
    phone_count = Column(Integer, default=0)
    formats_detected = Column(Text, nullable=False)  # JSON string of formats detected
    issues = Column(Text, nullable=False)  # JSON string of issues
    created_at = Column(DateTime, default=datetime.datetime.utcnow, index=True)
    
    def __repr__(self):
        return f"<PhoneAuditResult(session_id='{self.session_id}', url='{self.url}', phone_count={self.phone_count})>"

class PasswordResetToken(Base):
    __tablename__ = "password_reset_tokens"
    
    id = Column(Integer, primary_key=True, index=True)
    # Updated ForeignKey to match User.id type (String/UUID)
    user_id = Column(String, ForeignKey("users.id"), nullable=False)
    token = Column(String, unique=True, nullable=False)
    expires_at = Column(DateTime, nullable=False)
    used = Column(Boolean, default=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class VisualAuditResult(Base):
    __tablename__ = "visual_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    base_url = Column(String, nullable=False)
    compare_url = Column(String, nullable=False)
    diff_score = Column(Integer, default=0) # 0-100 percentage difference
    base_image_path = Column(String, nullable=False)
    compare_image_path = Column(String, nullable=False)
    diff_image_path = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class PerformanceAuditResult(Base):
    __tablename__ = "performance_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    device_preset = Column(String, default="Desktop")
    ttfb = Column(Integer, default=0) # ms
    fcp = Column(Integer, default=0) # ms
    dom_load = Column(Integer, default=0) # ms
    page_load = Column(Integer, default=0) # ms
    resource_count = Column(Integer, default=0)
    score = Column(Integer, default=0) # Calculated score 0-100
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class AccessibilityAuditResult(Base):
    __tablename__ = "accessibility_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    score = Column(Integer, default=0) # 0-100
    violations_count = Column(Integer, default=0)
    critical_count = Column(Integer, default=0)
    serious_count = Column(Integer, default=0)
    moderate_count = Column(Integer, default=0)
    minor_count = Column(Integer, default=0)
    report_json = Column(Text, nullable=False) # Full JSON report from Axe
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class UnifiedAuditResult(Base):
    __tablename__ = "unified_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    
    # Scores (0-100)
    performance_score = Column(Integer, default=0)
    accessibility_score = Column(Integer, default=0)
    seo_score = Column(Integer, default=0) # Based on H1/Meta
    content_score = Column(Integer, default=0) # Based on Phone/Links
    
    # Meta
    overall_score = Column(Integer, default=0)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class StaticAuditResult(Base):
    __tablename__ = "static_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    browser = Column(String, nullable=False)
    resolution = Column(String, nullable=False)
    screenshot_path = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, index=True)
    
    def __repr__(self):
        return f"<StaticAuditResult(session_id='{self.session_id}', url='{self.url}', browser='{self.browser}')>"
class DynamicAuditResult(Base):
    __tablename__ = "dynamic_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    browser = Column(String, nullable=False)
    resolution = Column(String, nullable=False)
    video_path = Column(String, nullable=False)
    filename = Column(String, nullable=False)
    created_at = Column(DateTime, default=datetime.datetime.utcnow, index=True)
    
    def __repr__(self):
        return f"<DynamicAuditResult(session_id='{self.session_id}', url='{self.url}', browser='{self.browser}')>"

class MetaTagsResult(Base):
    __tablename__ = "meta_tags_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    
    # Standard Tags
    title = Column(String, nullable=True)
    description = Column(String, nullable=True)
    keywords = Column(String, nullable=True)
    canonical = Column(String, nullable=True)
    
    # Rich Data (JSON)
    og_tags = Column(Text, nullable=True) # Full OG dictionary
    twitter_tags = Column(Text, nullable=True) # Full Twitter dictionary
    schema_tags = Column(Text, nullable=True) # List of found Schema types
    
    # Analysis (JSON)
    missing_tags = Column(Text, nullable=True) # List of missing critical tags
    warnings = Column(Text, nullable=True) # List of warnings (e.g. length issues)
    keyword_consistency = Column(Text, nullable=True) # JSON of keyword match stats
    
    # Score
    score = Column(Integer, default=0)
    
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class SitemapResult(Base):
    __tablename__ = "sitemap_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    
    # Structure
    is_index = Column(Boolean, default=False)
    child_sitemaps = Column(Text, nullable=True) # JSON list of child sitemap URLs
    
    # Stats
    url_count = Column(Integer, default=0)
    avg_priority = Column(Integer, default=0) # Scaled x100 (e.g. 0.8 -> 80)
    
    # Validation & Health
    errors = Column(Text, nullable=True) # JSON list of validation errors
    warnings = Column(Text, nullable=True) # JSON list of warnings
    
    # Organic Checks
    reachability_sample = Column(Text, nullable=True) # JSON of {url: status_code} sample
    robots_status = Column(String, nullable=True) # "found", "missing", "error"
    load_time_ms = Column(Integer, default=0)
    
    # Score
    score = Column(Integer, default=0)
    
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

class LoremAuditResult(Base):
    __tablename__ = "lorem_audit_results"
    
    id = Column(Integer, primary_key=True, index=True)
    session_id = Column(String, ForeignKey("audit_sessions.session_id"), nullable=False)
    url = Column(String, nullable=False)
    status_code = Column(Integer)
    has_lorem = Column(Boolean, default=False)
    snippet = Column(Text, nullable=True)
    created_at = Column(DateTime, default=datetime.datetime.utcnow)

