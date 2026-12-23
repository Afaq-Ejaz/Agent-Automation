from fastapi.testclient import TestClient

from main import app

client = TestClient(app)


def test_health():
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_unsupported_question_is_declined_without_sources():
    response = client.post("/chat", json={"question": "What is your refund policy?"})
    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "no_answer"
    assert body["sources"] == []


def test_missing_question_is_rejected():
    assert client.post("/chat", json={}).status_code == 422


def test_empty_question_is_rejected():
    assert client.post("/chat", json={"question": ""}).status_code == 422


def test_oversized_question_is_rejected():
    assert client.post("/chat", json={"question": "a" * 1001}).status_code == 422


def test_question_of_only_spaces_is_rejected():
    assert client.post("/chat", json={"question": "   "}).status_code == 422
