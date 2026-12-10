from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
FRONTEND_DIST = BASE_DIR / "frontend" / "dist"   # built React UI (npm run build)
load_dotenv(dotenv_path=BASE_DIR / ".env", override=False)

# Same model setup as InterviewPrep / JobSearchAgent: Gemini first, Claude as fallback.
DEFAULT_GEMINI_MODEL = "gemini-3.8-flash"
DEFAULT_GEMINI_FALLBACKS = "gemini-3.5-flash-lite"
DEFAULT_ANTHROPIC_MODEL = "claude-opus-5-5"
AI_PROVIDERS = ("gemini", "anthropic")

DEFAULT_SCAN_SECONDS = 15   # how often the recipes folder is checked for new or changed files


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    recipes_dir: Path      # recipe files: shared/ for everyone, users/<uid>/ for each person's own
    data_dir: Path         # converted recipes, file lists and search indexes (same shared/ users/ layout)
    knowledge_dir: Path    # general kitchen Q&A (Markdown) that Ask answers from
    media_dir: Path        # recipe pictures: shared/ and users/<uid>/
    tip_seconds: int       # how often recipes without AI-written tips are looked for
    scan_seconds: int
    gemini_api_key: str
    gemini_model: str
    gemini_fallback_models: list[str]
    anthropic_api_key: str
    anthropic_model: str
    ai_provider: str       # main provider; the other one (if its key is set) is the fallback
    firebase_project_id: str   # sign-in (Google, mobile OTP); empty = nobody can sign in
    admins: frozenset[str]     # emails / phone numbers (lowercase) allowed to review new questions


def _int_env(name: str, default: int) -> int:
    try:
        return int(os.getenv(name, "").strip() or default)
    except ValueError:
        return default


def _ai_provider() -> str:
    value = os.getenv("AI_PROVIDER", "").strip().lower()
    value = "anthropic" if value == "claude" else value
    return value if value in AI_PROVIDERS else "gemini"


def get_settings() -> Settings:
    return Settings(
        host=os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=_int_env("PORT", 8020),
        recipes_dir=Path(os.getenv("RECIPES_DIR", "").strip() or BASE_DIR / "recipes"),
        data_dir=Path(os.getenv("DATA_DIR", "").strip() or BASE_DIR / "data"),
        knowledge_dir=Path(os.getenv("KNOWLEDGE_DIR", "").strip() or BASE_DIR / "knowledge"),
        media_dir=Path(os.getenv("MEDIA_DIR", "").strip() or BASE_DIR / "media"),
        tip_seconds=max(10, _int_env("TIP_SECONDS", 60)),
        scan_seconds=max(3, _int_env("SCAN_SECONDS", DEFAULT_SCAN_SECONDS)),
        gemini_api_key=os.getenv("GEMINI_API_KEY", "").strip(),
        gemini_model=os.getenv("GEMINI_MODEL", "").strip() or DEFAULT_GEMINI_MODEL,
        gemini_fallback_models=[
            m.strip() for m in os.getenv("GEMINI_FALLBACK_MODELS", DEFAULT_GEMINI_FALLBACKS).split(",") if m.strip()
        ],
        anthropic_api_key=os.getenv("ANTHROPIC_API_KEY", "").strip(),
        anthropic_model=os.getenv("ANTHROPIC_MODEL", "").strip() or DEFAULT_ANTHROPIC_MODEL,
        ai_provider=_ai_provider(),
        firebase_project_id=os.getenv("FIREBASE_PROJECT_ID", "").strip(),
        admins=frozenset(a.strip().lower().replace(" ", "") for a in os.getenv("ADMINS", "").split(",") if a.strip()),
    )
