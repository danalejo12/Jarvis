import os
import secrets
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
DATA_DIR = Path(os.getenv("VELASOFT_DATA_DIR", str(BASE_DIR.parent / "data"))).resolve()
DATA_DIR.mkdir(parents=True, exist_ok=True)
try:
    from dotenv import load_dotenv
    load_dotenv(BASE_DIR.parent / ".env")
except ImportError:
    pass

DEBUG = os.getenv("DJANGO_DEBUG", "true").lower() == "true"
SECRET_KEY = os.getenv("DJANGO_SECRET_KEY", "")
if not SECRET_KEY:
    if not DEBUG:
        raise RuntimeError("DJANGO_SECRET_KEY is required when DJANGO_DEBUG=false")
    secret_file = DATA_DIR / ".local-secret"
    try:
        with secret_file.open("x", encoding="utf-8") as handle:
            handle.write(secrets.token_urlsafe(64))
    except FileExistsError:
        pass
    SECRET_KEY = secret_file.read_text(encoding="utf-8").strip()

ALLOWED_HOSTS = [v.strip() for v in os.getenv("DJANGO_ALLOWED_HOSTS", "localhost,127.0.0.1,testserver").split(",") if v.strip()]
CSRF_TRUSTED_ORIGINS = [v.strip() for v in os.getenv("DJANGO_CSRF_TRUSTED_ORIGINS", "http://localhost:5175,http://127.0.0.1:5175").split(",") if v.strip()]
INSTALLED_APPS = ["django.contrib.auth", "django.contrib.contenttypes", "django.contrib.sessions", "rest_framework", "api"]
MIDDLEWARE = ["django.middleware.security.SecurityMiddleware", "django.contrib.sessions.middleware.SessionMiddleware", "django.middleware.common.CommonMiddleware", "django.middleware.csrf.CsrfViewMiddleware", "django.contrib.auth.middleware.AuthenticationMiddleware", "django.middleware.clickjacking.XFrameOptionsMiddleware"]
ROOT_URLCONF = "config.urls"
WSGI_APPLICATION = "config.wsgi.application"

DATABASES = {"default": {"ENGINE": os.getenv("DB_ENGINE", os.getenv("DATABASE_ENGINE", "django.db.backends.postgresql")), "NAME": os.getenv("DB_NAME", os.getenv("POSTGRES_DB", "velasoft")), "USER": os.getenv("DB_USER", os.getenv("POSTGRES_USER", "velasoft")), "PASSWORD": os.getenv("DB_PASSWORD", os.getenv("POSTGRES_PASSWORD", "")), "HOST": os.getenv("DB_HOST", os.getenv("POSTGRES_HOST", "db")), "PORT": os.getenv("DB_PORT", os.getenv("POSTGRES_PORT", "5432"))}}
DEFAULT_AUTO_FIELD = "django.db.models.BigAutoField"
USE_TZ = True
TIME_ZONE = "UTC"
LANGUAGE_CODE = "es"
REST_FRAMEWORK = {"DEFAULT_AUTHENTICATION_CLASSES": ["rest_framework.authentication.SessionAuthentication"], "DEFAULT_PERMISSION_CLASSES": ["rest_framework.permissions.IsAuthenticated"], "DEFAULT_RENDERER_CLASSES": ["rest_framework.renderers.JSONRenderer"], "EXCEPTION_HANDLER": "api.errors.exception_handler", "DEFAULT_THROTTLE_CLASSES": ["rest_framework.throttling.ScopedRateThrottle"], "DEFAULT_THROTTLE_RATES": {"login": "10/min", "enqueue": "20/min"}}
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = os.getenv("DJANGO_SECURE_COOKIES", str(not DEBUG)).lower() == "true"
CSRF_COOKIE_SECURE = SESSION_COOKIE_SECURE
CSRF_FAILURE_VIEW = "api.views.csrf_failure"
SECURE_CONTENT_TYPE_NOSNIFF = True
SECURE_REFERRER_POLICY = "same-origin"
X_FRAME_OPTIONS = "DENY"
DATA_UPLOAD_MAX_MEMORY_SIZE = 1024 * 1024
LLM_API_KEY = os.getenv("LLM_API_KEY", "")
LLM_ENGINE = os.getenv("LLM_ENGINE", "codex").strip().lower()
LLM_ALLOW_API = os.getenv("LLM_ALLOW_API", "false").lower() == "true"
CLI_ENABLED = os.getenv("CLI_ENABLED", "true").lower() == "true"
CLI_TIMEOUT_SECONDS = max(5, min(int(os.getenv("CLI_TIMEOUT_SECONDS", "120")), 300))
CLI_RESERVE_TOKENS = max(1, int(os.getenv("CLI_RESERVE_TOKENS", "8192")))
CODEX_CLI_PATH = os.getenv("CODEX_CLI_PATH", "")
CLAUDE_CLI_PATH = os.getenv("CLAUDE_CLI_PATH", "")
OPENCODE_CLI_PATH = os.getenv("OPENCODE_CLI_PATH", "")
OPENCODE_MODEL = os.getenv("OPENCODE_MODEL", "").strip()
LLM_BASE_URL = os.getenv("LLM_BASE_URL", "https://api.openai.com/v1").rstrip("/")
LLM_MODEL = os.getenv("LLM_MODEL", "")
LLM_MAX_OUTPUT_TOKENS = max(1, min(int(os.getenv("LLM_MAX_OUTPUT_TOKENS", "512")), 8192))
LLM_TIMEOUT_SECONDS = max(1, min(int(os.getenv("LLM_TIMEOUT_SECONDS", "45")), 120))
LLM_LEASE_SECONDS = max(4 * max(LLM_TIMEOUT_SECONDS, CLI_TIMEOUT_SECONDS) + 30, int(os.getenv("LLM_LEASE_SECONDS", "300")))
LLM_CONVERSATION_BUDGET = max(128, int(os.getenv("LLM_CONVERSATION_BUDGET", "262144")))




