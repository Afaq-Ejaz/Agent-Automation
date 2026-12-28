import pytest

from database import open_database
from fakes import FakeEmbedder


@pytest.fixture
def sessions():
    return open_database("sqlite://")


@pytest.fixture
def embedder():
    return FakeEmbedder()


@pytest.fixture(autouse=True)
def no_real_passwords(monkeypatch):
    """Tests must not depend on the codes in the owner's .env file."""
    for name in ("ACCESS_CODE", "ADMIN_PASSWORD", "RENDER", "SHEET_URL", "SHEET_SECRET"):
        monkeypatch.delenv(name, raising=False)
