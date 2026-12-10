"""HTTP-level tests with FastAPI's TestClient (offline analyser, no network)."""
from fastapi.testclient import TestClient

from app import app, limiter

client = TestClient(app)
REQUEST = "Hello, we need an app for our gym. Members should be able to book classes. Launch before New Year and keep it affordable."


def test_health():
    r = client.get("/api/health")
    assert r.status_code == 200 and r.json()["status"] == "ok"


def test_taxonomy_and_samples():
    assert len(client.get("/api/taxonomy").json()) == 10
    assert len(client.get("/api/samples").json()) >= 3


def test_analyze_contract():
    r = client.post("/api/analyze", json={"text": REQUEST})
    assert r.status_code == 200
    data = r.json()
    for key in ["text", "findings", "vague_terms", "questions", "brief", "readiness", "provider", "notice"]:
        assert key in data
    assert len(data["findings"]) == 10
    for f in data["findings"]:
        if f["start"] is not None:
            assert data["text"][f["start"]:f["end"]] == f["quote"]


def test_analyze_rejects_empty_and_long():
    assert client.post("/api/analyze", json={"text": ""}).status_code == 400
    assert client.post("/api/analyze", json={"text": "a" * 5000}).status_code == 400
    assert client.post("/api/analyze", json={}).status_code == 422


def test_answer_flow():
    a = client.post("/api/analyze", json={"text": REQUEST}).json()
    b = client.post("/api/answer", json={"request_text": a["text"], "findings": a["findings"],
                                         "category": "budget", "answer": "Rs 60,000"}).json()
    budget = next(f for f in b["findings"] if f["category"] == "budget")
    assert budget["status"] == "confirmed" and budget["source"] == "client_answer"


def test_reply_flow():
    a = client.post("/api/analyze", json={"text": REQUEST}).json()
    r = client.post("/api/reply", json={"request_text": a["text"], "findings": a["findings"],
                                        "reply": "Android only. Budget is Rs 60,000."})
    assert r.status_code == 200
    assert r.json()["readiness"]["confirmed"] > a["readiness"]["confirmed"]


def test_unknown_category_rejected():
    a = client.post("/api/analyze", json={"text": REQUEST}).json()
    r = client.post("/api/answer", json={"request_text": a["text"], "findings": a["findings"],
                                         "category": "salary", "answer": "x"})
    assert r.status_code == 400


def test_rate_limit():
    old = limiter.per_minute
    limiter.reset()
    limiter.per_minute = 2
    try:
        codes = [client.post("/api/analyze", json={"text": REQUEST}).status_code for _ in range(3)]
        assert codes == [200, 200, 429]
    finally:
        limiter.per_minute = old
        limiter.reset()


def test_basic_frontend_served():
    r = client.get("/")
    assert r.status_code == 200 and "BriefReady" in r.text
