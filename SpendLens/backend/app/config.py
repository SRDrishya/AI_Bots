from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import timedelta, timezone
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
load_dotenv(dotenv_path=BASE_DIR / ".env", override=False)

# India has no daylight saving, so a fixed +05:30 offset is exact.
IST = timezone(timedelta(hours=5, minutes=30), "IST")
DEFAULT_OPENAI_MODEL = "gpt-4.1-mini"


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


@dataclass(frozen=True)
class Settings:
    data_dir: Path
    google_client_id: str
    google_client_secret: str
    redirect_base: str
    frontend_url: str
    openai_api_key: str
    openai_model: str
    poll_minutes: int
    month_end_hour: int
    host: str
    port: int


def load_settings() -> Settings:
    port = _int_env("PORT", 8001)
    dist = BASE_DIR.parent / "frontend" / "dist"
    # Built UI is served by FastAPI itself; otherwise send users back to the Vite dev server.
    default_frontend = "/" if dist.is_dir() else "http://localhost:5173"
    return Settings(
        data_dir=Path(os.getenv("DATA_DIR", "").strip() or BASE_DIR / "data"),
        google_client_id=os.getenv("GOOGLE_OAUTH_CLIENT_ID", "").strip(),
        google_client_secret=os.getenv("GOOGLE_OAUTH_CLIENT_SECRET", "").strip(),
        redirect_base=(os.getenv("OAUTH_REDIRECT_BASE", "").strip() or f"http://127.0.0.1:{port}").rstrip("/"),
        frontend_url=os.getenv("FRONTEND_URL", "").strip() or default_frontend,
        openai_api_key=os.getenv("OPENAI_API_KEY", "").strip(),
        openai_model=os.getenv("OPENAI_MODEL", "").strip() or DEFAULT_OPENAI_MODEL,
        poll_minutes=max(5, _int_env("POLL_MINUTES", 60)),
        month_end_hour=min(23, max(0, _int_env("MONTH_END_HOUR", 21))),
        host=os.getenv("HOST", "").strip() or "127.0.0.1",
        port=port,
    )
