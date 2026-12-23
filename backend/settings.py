"""Settings from the environment, or from .env on a laptop."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT = Path(__file__).resolve().parent.parent
KNOWLEDGE_BASE = PROJECT / "knowledge_base"

load_dotenv(PROJECT / ".env")


def database_url() -> str:
    return os.getenv("DATABASE_URL") or f"sqlite:///{(PROJECT / 'support.db').as_posix()}"


def gemini_api_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip()
