"""Application configuration.

Every secret and deployment-specific value is read from environment variables
(a local ``.env`` file is loaded automatically if present). Nothing sensitive
is committed to the repository: copy ``.env.example`` to ``.env`` and fill it in.
"""
import logging
import os
import secrets
from pathlib import Path

try:  # python-dotenv is a convenience for local development
    from dotenv import load_dotenv

    load_dotenv()
except ImportError:  # pragma: no cover
    pass

_log = logging.getLogger(__name__)


def _bool(name, default=False):
    return os.environ.get(name, str(default)).strip().lower() in {"1", "true", "yes", "on"}


def _int(name, default):
    try:
        return int(os.environ.get(name, default))
    except (TypeError, ValueError):
        return default


BASE_DIR = Path(__file__).resolve().parent

# Runtime data (SQLite DB, farmer/admin JSON ledgers, uploads). Git-ignored.
DATA_DIR = Path(os.environ.get("AGROSHIELD_DATA_DIR", BASE_DIR / "data")).resolve()

# -- Flask core ----------------------------------------------------------------
SECRET_KEY = os.environ.get("SECRET_KEY", "")
if not SECRET_KEY:
    # Never fall back to a hard-coded key. A random per-process key is safe but
    # invalidates sessions on restart, so warn the operator.
    SECRET_KEY = secrets.token_hex(32)
    _log.warning("SECRET_KEY is not set; using a random per-process key. "
                 "Set SECRET_KEY in .env so sessions survive restarts.")

DEBUG = _bool("FLASK_DEBUG", False)
SESSION_COOKIE_HTTPONLY = True
SESSION_COOKIE_SAMESITE = "Lax"
SESSION_COOKIE_SECURE = _bool("SESSION_COOKIE_SECURE", False)  # enable behind HTTPS
# Behind a reverse proxy / tunnel, trust X-Forwarded-* headers (client IP, scheme, host).
TRUST_PROXY = _bool("TRUST_PROXY", False)
# Extra hostnames (host[:port]) allowed as the Origin of browser POSTs, e.g. a tunnel domain.
TRUSTED_ORIGINS = [h.strip() for h in os.environ.get("TRUSTED_ORIGINS", "").split(",") if h.strip()]

SQLALCHEMY_DATABASE_URI = os.environ.get(
    "DATABASE_URL", "sqlite:///" + str(DATA_DIR / "database.db")
)
SQLALCHEMY_TRACK_MODIFICATIONS = False

MAX_CONTENT_LENGTH = 16 * 1024 * 1024  # 16 MB request cap

# Private upload locations (NOT under /static, so they are never served publicly).
UPLOAD_FOLDER = str(DATA_DIR / "uploads")            # complaint audio
FARMER_PHOTO_DIR = str(DATA_DIR / "farmer_photos")   # face-verification references
PAYMENT_PROOF_DIR = str(DATA_DIR / "payment_proofs")

# JSON ledgers kept for the central-hub / bulk-import workflow.
ADMIN_DETAILS_FILE = str(DATA_DIR / "admin_details.json")
FARMER_DETAILS_FILE = str(DATA_DIR / "farmer_details.json")
CENTRAL_STOCK_FILE = str(DATA_DIR / "central_stock.json")
CENTRAL_STOCK_SEED = str(BASE_DIR / "seed" / "central_stock.example.json")

# -- Login / OTP ---------------------------------------------------------------
OTP_TTL_SECONDS = _int("OTP_TTL_SECONDS", 300)
OTP_MAX_ATTEMPTS = _int("OTP_MAX_ATTEMPTS", 5)
OTP_RESEND_COOLDOWN_SECONDS = _int("OTP_RESEND_COOLDOWN_SECONDS", 30)
# Administrator login also requires a server-verified face match (needs the face extras).
ADMIN_FACE_REQUIRED = _bool("ADMIN_FACE_REQUIRED", True)
# Print OTPs to the server console when Telegram is not configured. Local dev only.
DEV_OTP_CONSOLE = _bool("DEV_OTP_CONSOLE", False)

# -- Central stock hub (coordinator second factor for stock edits) -------------
CENTRAL_HUB_PIN = os.environ.get("CENTRAL_HUB_PIN", "")
CENTRAL_HUB_PASSWORD = os.environ.get("CENTRAL_HUB_PASSWORD", "")

# -- Voice / telephony booking API ---------------------------------------------
VOICE_API_KEY = os.environ.get("VOICE_API_KEY", "")  # optional shared secret (X-API-Key)

# -- Google Gemini chatbot -----------------------------------------------------
GEMINI_API_KEY = os.environ.get("GEMINI_API_KEY", "")
GEMINI_MODEL = os.environ.get("GEMINI_MODEL", "gemini-2.0-flash")

# -- Email notifications (SMTP) ------------------------------------------------
MAIL_SERVER = os.environ.get("MAIL_SERVER", "smtp.gmail.com")
MAIL_PORT = _int("MAIL_PORT", 587)
MAIL_USE_TLS = True
MAIL_USERNAME = os.environ.get("MAIL_USERNAME", "")
MAIL_PASSWORD = os.environ.get("MAIL_PASSWORD", "")

# -- Telegram (OTP delivery to the administrator) ------------------------------
TELEGRAM_BOT_TOKEN = os.environ.get("TELEGRAM_BOT_TOKEN", "")
ADMIN_CHAT_ID = os.environ.get("ADMIN_CHAT_ID", "")

# -- WhatsApp Cloud API --------------------------------------------------------
WHATSAPP_VERIFY_TOKEN = os.environ.get("WHATSAPP_VERIFY_TOKEN", "")
WHATSAPP_ACCESS_TOKEN = os.environ.get("WHATSAPP_ACCESS_TOKEN", "")
WHATSAPP_PHONE_NUMBER_ID = os.environ.get("WHATSAPP_PHONE_NUMBER_ID", "")
# Meta app secret: used to verify the X-Hub-Signature-256 header on webhook POSTs.
WHATSAPP_APP_SECRET = os.environ.get("WHATSAPP_APP_SECRET", "")

# -- CORS (only the telephony API is meant to be called cross-origin) ----------
CORS_ALLOWED_ORIGINS = [o.strip() for o in os.environ.get("CORS_ALLOWED_ORIGINS", "").split(",") if o.strip()]
