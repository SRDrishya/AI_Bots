from __future__ import annotations

import os
from dataclasses import dataclass
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent.parent
STATIC_DIR = BASE_DIR / "static"
load_dotenv(dotenv_path=BASE_DIR / ".env", override=False)


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    data_dir: Path   # saved recipes and (later) the vector index live here


def get_settings() -> Settings:
    port_text = os.getenv("PORT", "8020").strip() or "8020"
    return Settings(
        host=os.getenv("HOST", "127.0.0.1").strip() or "127.0.0.1",
        port=int(port_text),
        data_dir=Path(os.getenv("DATA_DIR", str(BASE_DIR / "data"))),
    )
