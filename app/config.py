"""Settings, read from the .env file."""

import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

APP_DIR = Path(__file__).resolve().parent
load_dotenv(APP_DIR.parent / ".env")

STORAGE = Path(os.getenv("STORAGE_DIR") or APP_DIR.parent / "storage")
STORAGE.mkdir(parents=True, exist_ok=True)
DB_PATH = STORAGE / "resumetick.db"
DATABASE_URL = os.getenv("DATABASE_URL", "").strip()

AI_API_KEY = os.getenv("AI_API_KEY", "").strip()
AI_BASE_URL = os.getenv("AI_BASE_URL", "").strip().rstrip("/")
AI_MODEL = os.getenv("AI_MODEL", "").strip()

COOKIE_SECURE = os.getenv("COOKIE_SECURE") == "1"
API_DOCS = not COOKIE_SECURE  # /docs is for your own computer, not the public site
MAX_UPLOAD_MB = 5


def secret_key() -> str:
    """Signs the login cookie. Made once and kept, so restarts don't log people out."""
    if os.getenv("SECRET_KEY"):
        return os.environ["SECRET_KEY"]
    path = STORAGE / "secret_key"
    if not path.exists():
        path.write_text(secrets.token_hex(32))
        path.chmod(0o600)
    return path.read_text()
