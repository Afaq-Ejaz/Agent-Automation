import pytest
from fastapi.testclient import TestClient
from uvicorn.middleware.proxy_headers import ProxyHeadersMiddleware

import ingest
import main
import settings
from ai import AIError
from database import open_database
from fakes import FakeEmbedder
from limits import VisitorLimit

FEES = ("fees.md", b"# Fees\n\n## Lessons\n\nA lesson costs $45.")


@pytest.fixture
def support(tmp_path, monkeypatch):
    sessions = open_database(f"sqlite:///{(tmp_path / 'test.db').as_posix()}")
    support = main.Support(sessions, FakeEmbedder(), None, VisitorLimit([(100, 60)]), 100)
    monkeypatch.setattr(main, "support", lambda: support)
    monkeypatch.setattr(main, "logins", VisitorLimit([(5, 60)]))
    monkeypatch.setenv("ACCESS_CODE", "invited")
    monkeypatch.setenv("ADMIN_PASSWORD", "correct horse battery")
    return support


def enter(code):
    client = TestClient(main.app)
    return client, client.post("/enter", data={"code": code}, follow_redirects=False)


def upload(client, name, data):
    return client.post("/admin/documents", files={"file": (name, data)})


def test_visitor_needs_the_access_code(support):
    stranger = TestClient(main.app)
    page = stranger.get("/")
    assert page.status_code == 401 and "Access code" in page.text
    assert "18+" in page.text and "private information" in page.text
    for path in ("/docs", "/openapi.json", "/admin", "/admin/documents"):
        assert stranger.get(path).status_code == 401
    for path in ("/chat", "/contact"):
        assert stranger.post(path, json={}).status_code == 401
    assert stranger.get("/health").status_code == 200


def test_made_up_host_does_not_open_the_door(support):
    # request.url is built from this header, so the path must not be read from there.
    response = TestClient(main.app).get("/admin/documents", headers={"host": "x/health?"})
    assert response.status_code == 401


def test_access_code_opens_the_chat_but_not_the_documents(support):
    client, response = enter("invited")
    assert (response.status_code, response.headers["location"]) == (303, "/")
    cookie = response.headers["set-cookie"].lower()
    assert "httponly" in cookie and "samesite=lax" in cookie and "invited" not in cookie
    assert "Type your question" in client.get("/").text
    assert client.get("/admin/documents").status_code == 401
    assert upload(client, *FEES).status_code == 401


def test_new_code_locks_out_old_visitors(support, monkeypatch):
    client, _ = enter("invited")
    monkeypatch.setenv("ACCESS_CODE", "changed")
    assert client.get("/").status_code == 401


def test_wrong_codes_are_refused_and_limited(support):
    client, response = enter("wrong")
    assert response.status_code == 401 and "not right" in response.text
    assert client.get("/", headers={"cookie": "pass=é".encode()}).status_code == 401
    assert [enter("wrong")[1].status_code for _ in range(5)] == [401] * 4 + [429]


def test_faked_address_does_not_get_around_the_limit(support):
    # As on Render: uvicorn believes X-Forwarded-For, which the visitor can write.
    online = TestClient(ProxyHeadersMiddleware(main.app, trusted_hosts="*"))

    def guess(number, address):
        headers = {"x-forwarded-for": f"203.0.113.{number}", "cf-connecting-ip": address}
        return online.post("/enter", data={"code": "wrong"}, headers=headers).status_code

    assert [guess(n, "198.51.100.1") for n in range(6)] == [401] * 5 + [429]
    assert guess(7, "198.51.100.2") == 401  # another visitor is not blocked


def test_without_a_password_nobody_is_the_owner(support, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "")
    client, response = enter("")
    assert response.status_code in (401, 422)
    assert client.get("/admin/documents").status_code == 401


def test_owner_adds_replaces_and_deletes_documents(support):
    client, response = enter("correct horse battery")
    assert response.headers["location"] == "/admin"
    assert client.get("/").status_code == client.get("/admin").status_code == 200

    assert upload(client, *FEES).json() == {"name": "fees.md", "changed": True}
    assert upload(client, *FEES).json()["changed"] is False
    assert upload(client, "fees.md", b"# New fees\n\nIt costs $50.").json()["changed"] is True
    [document] = client.get("/admin/documents").json()
    assert (document["name"], document["title"], document["passages"]) == ("fees.md", "New fees", 1)
    assert document["updated_at"].endswith(("Z", "+00:00"))

    assert client.delete("/admin/documents/fees.md").status_code == 200
    assert client.delete("/admin/documents/fees.md").status_code == 404
    assert client.get("/admin/documents").json() == []


def test_file_that_cannot_be_used_is_explained(support, monkeypatch):
    client, _ = enter("correct horse battery")
    response = upload(client, "photo.png", b"x")
    assert response.status_code == 422 and "photo.png" in response.json()["detail"]
    monkeypatch.setattr(main, "MAX_FILE_BYTES", 3)
    assert upload(client, *FEES).status_code == 413


def test_ai_failure_keeps_the_old_document(support):
    client, _ = enter("correct horse battery")
    upload(client, *FEES)

    def fail(passages):
        raise AIError("free limit reached")

    support.embedder.embed_documents = fail
    response = upload(client, "fees.md", b"# New\n\nText.")
    assert response.status_code == 503 and "old version" in response.json()["detail"]
    assert client.get("/admin/documents").json()[0]["title"] == "Fees"


def test_document_fits_the_online_database(support):
    # PostgreSQL refuses what SQLite accepts: long titles and zero characters.
    client, _ = enter("correct horse battery")
    assert upload(client, "a.md", b"# " + b"x" * 300 + b"\n\nTe\x00xt.").status_code == 200
    assert len(client.get("/admin/documents").json()[0]["title"]) == 255
    assert upload(client, "a" * 300 + ".md", b"# A\n\nText.").status_code == 422


def test_site_does_not_start_online_without_its_settings(monkeypatch):
    settings.check_online()  # fine on a laptop
    monkeypatch.setenv("RENDER", "true")
    monkeypatch.setenv("ACCESS_CODE", "invited")
    monkeypatch.setenv("ADMIN_PASSWORD", "short")
    monkeypatch.setenv("GEMINI_API_KEY", "x")
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(RuntimeError, match="DATABASE_URL.*ADMIN_PASSWORD") as error:
        settings.check_online()
    assert "ACCESS_CODE" not in str(error.value) and "short" not in str(error.value)


def test_folder_never_overwrites_the_online_documents(monkeypatch, capsys):
    monkeypatch.setenv("DATABASE_URL", "postgresql://example.invalid/db")
    assert ingest.main() == 1
    assert "/admin" in capsys.readouterr().out
