import pytest

from database import open_database
from fakes import FakeEmbedder


@pytest.fixture
def sessions():
    return open_database("sqlite://")


@pytest.fixture
def embedder():
    return FakeEmbedder()
