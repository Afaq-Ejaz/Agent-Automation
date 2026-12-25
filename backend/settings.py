"""Settings from the environment, or from .env on a laptop."""

import os
from pathlib import Path

from dotenv import load_dotenv

PROJECT = Path(__file__).resolve().parent.parent
KNOWLEDGE_BASE = PROJECT / "knowledge_base"

load_dotenv(PROJECT / ".env")


def database_url() -> str:
    return os.getenv("DATABASE_URL") or f"sqlite:///{(PROJECT / 'support.db').as_posix()}"


def daily_question_limit() -> int:
    """Questions a day from all visitors together. Each one uses up to 4 writing requests."""
    return int(os.getenv("DAILY_QUESTION_LIMIT") or 100)


def gemini_api_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip()
