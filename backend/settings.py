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


def access_code() -> str:
    return os.getenv("ACCESS_CODE", "").strip()


def admin_password() -> str:
    return os.getenv("ADMIN_PASSWORD", "").strip()


def sheet() -> tuple[str, str] | None:
    """The link and secret of the script in the owner's Google Sheet. Nothing set: no sheet."""
    url, secret = os.getenv("SHEET_URL", "").strip(), os.getenv("SHEET_SECRET", "").strip()
    if not url and not secret:
        return None
    # Customers' contact details go to this address, so a mistake here must not send them away.
    if not (url.startswith("https://script.google.com/") and url.endswith("/exec")):
        raise RuntimeError("SHEET_URL must be the web app link from Google, ending in /exec")
    if len(secret) < 16:
        raise RuntimeError("SHEET_SECRET must have at least 16 characters, as in the script")
    return url, secret


def check_online() -> None:
    """Refuse to start online if that would open the demo to everyone or lose its data."""
    if not os.getenv("RENDER"):
        return
    problems = [
        name
        for name in ("DATABASE_URL", "GEMINI_API_KEY", "ACCESS_CODE")
        if not os.getenv(name, "").strip()
    ]
    if len(admin_password()) < 12:
        problems.append("ADMIN_PASSWORD (at least 12 characters)")
    if problems:
        raise RuntimeError(f"Set these in Render first: {', '.join(problems)}")


def gemini_api_key() -> str:
    return os.getenv("GEMINI_API_KEY", "").strip()
