
from fastapi.testclient import TestClient
from main import app
from auth.jwt_handler import create_access_token

client = TestClient(app)


def mock_research(monkeypatch):
    """Replace the real research workflow with a predictable result."""
    monkeypatch.setattr(
        "main.perform_research",
        lambda query, user_id: {
            "market_price_data": "Mock price",
            "news_summary": "Mock news",
            "sentiment": "Bullish",
            "risk_analysis": "Moderate risk",
            "final_response": "Mock research report",
        },
    )


def authenticate_as(monkeypatch, email):
    """Create a valid test token for an existing test user."""
    monkeypatch.setattr(
        "auth.dependencies.get_user",
        lambda requested_email: {"email": requested_email},
    )

    token = create_access_token({"sub": email})
    return {"Authorization": f"Bearer {token}"}


def test_research_requires_authentication():
    response = client.post(
        "/research",
        json={"query": "Analyze BTC-USD"},
    )

    assert response.status_code == 401


def test_research_rejects_invalid_token():
    response = client.post(
        "/research",
        json={"query": "Analyze BTC-USD"},
        headers={"Authorization": "Bearer invalid.token.value"},
    )

    assert response.status_code == 401


def test_research_accepts_valid_token(monkeypatch, tmp_path):
    from services import research_history_store

    monkeypatch.setattr(
        research_history_store,
        "DB_PATH",
        tmp_path / "research.db",
    )
    mock_research(monkeypatch)
    headers = authenticate_as(monkeypatch, "test@example.com")

    response = client.post(
        "/research",
        json={"query": "Analyze BTC-USD"},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.json()["report"] == "Mock research report"

    history_response = client.get(
        "/research/history",
        headers=headers,
    )

    assert history_response.status_code == 200
    history = history_response.json()
    assert len(history) == 1
    assert history[0]["query"] == "Analyze BTC-USD"
    assert history[0]["result"]["report"] == "Mock research report"


def test_research_history_requires_authentication():
    response = client.get("/research/history")

    assert response.status_code == 401


def test_research_history_is_isolated_by_user(monkeypatch, tmp_path):
    from services import research_history_store

    monkeypatch.setattr(
        research_history_store,
        "DB_PATH",
        tmp_path / "isolated_research.db",
    )

    research_history_store.save_research(
        user_id="alice@example.com",
        query="Alice private query",
        result={"report": "Alice private report"},
    )
    research_history_store.save_research(
        user_id="bob@example.com",
        query="Bob private query",
        result={"report": "Bob private report"},
    )

    alice_headers = authenticate_as(
        monkeypatch, "alice@example.com"
    )
    alice_response = client.get(
        "/research/history",
        headers=alice_headers,
    )

    assert alice_response.status_code == 200
    alice_history = alice_response.json()
    assert len(alice_history) == 1
    assert alice_history[0]["query"] == "Alice private query"
    assert alice_history[0]["result"]["report"] == "Alice private report"

    bob_headers = authenticate_as(
        monkeypatch, "bob@example.com"
    )
    bob_response = client.get(
        "/research/history",
        headers=bob_headers,
    )

    assert bob_response.status_code == 200
    bob_history = bob_response.json()
    assert len(bob_history) == 1
    assert bob_history[0]["query"] == "Bob private query"
    assert bob_history[0]["result"]["report"] == "Bob private report"

def test_request_id_propagates_to_research_service_and_is_isolated(
    monkeypatch,
):
    from utils.logging_config import request_id_context

    captured_request_ids = []

    def mock_perform_research(query, user_id):
        captured_request_ids.append(request_id_context.get())

        return {
            "market_price_data": "Mock price",
            "news_summary": "Mock news",
            "sentiment": "Bullish",
            "risk_analysis": "Moderate risk",
            "final_response": "Mock research report",
        }

    monkeypatch.setattr(
        "main.perform_research",
        mock_perform_research,
    )

    monkeypatch.setattr(
        "main.save_research",
        lambda **kwargs: None,
    )

    headers = authenticate_as(
        monkeypatch,
        "request_id_test@example.com",
    )

    first_response = client.post(
        "/research",
        json={"query": "Analyze BTC-USD"},
        headers=headers,
    )

    second_response = client.post(
        "/research",
        json={"query": "Analyze ETH-USD"},
        headers=headers,
    )

    assert first_response.status_code == 200
    assert second_response.status_code == 200
    
    first_request_id = first_response.headers["x-request-id"]
    second_request_id = second_response.headers["x-request-id"]

    

    assert first_request_id
    assert second_request_id

    assert first_request_id != second_request_id

    assert captured_request_ids == [
        first_request_id,
        second_request_id,
    ]
def test_research_failure_is_logged_and_returns_safe_error(
    monkeypatch,
    caplog,
):
    import logging

    def mock_failed_research(query, user_id):
        raise RuntimeError("Simulated provider failure")

    monkeypatch.setattr(
        "main.perform_research",
        mock_failed_research,
    )

    headers = authenticate_as(
        monkeypatch,
        "failure_test@example.com",
    )

    with caplog.at_level(logging.ERROR, logger="main"):
        response = client.post(
            "/research",
            json={"query": "Analyze BTC-USD"},
            headers=headers,
        )

    assert response.status_code == 500
    assert response.json() == {
        "detail": "Internal Server Error"
    }

    assert "Research request failed" in caplog.text
    assert "RuntimeError" in caplog.text

def test_research_rejects_session_revoked_while_waiting_for_lock(monkeypatch):
    user = {"email": "reset@example.com", "id": 1, "session_version": 0}
    accounts = iter([user, {**user, "session_version": 1}])
    monkeypatch.setattr("auth.dependencies.get_user", lambda email: next(accounts))
    token = create_access_token({"sub": user["email"], "uid": 1, "sv": 0})

    def unexpected_research(**kwargs):
        raise AssertionError("Research ran with a revoked session.")

    monkeypatch.setattr("main.perform_research", unexpected_research)
    response = client.post(
        "/research",
        json={"query": "Analyze BTC-USD"},
        headers={"Authorization": f"Bearer {token}"},
    )

    assert response.status_code == 401


def test_followup_endpoint_is_limited_to_report_owner(monkeypatch, tmp_path):
    from services import research_history_store

    monkeypatch.setattr(research_history_store, "DB_PATH", tmp_path / "followups.db")
    report_id = research_history_store.save_research(
        "followup-owner@example.com", "Analyze Bitcoin", {"report": "Saved evidence"},
    )
    path = f"/research/history/{report_id}/follow-up"
    body = {"question": "Why is this risk high?"}
    assert client.post(path, json=body).status_code == 401

    other = authenticate_as(monkeypatch, "followup-other@example.com")
    assert client.post(path, headers=other, json=body).status_code == 404

    def answer(saved, question, refresh=False):
        assert saved["result"]["report"] == "Saved evidence"
        assert question == body["question"]
        assert refresh is False
        return {"answer": "Answer from saved evidence", "sources": []}

    monkeypatch.setattr("main.answer_followup", answer)
    owner = authenticate_as(monkeypatch, "followup-owner@example.com")
    response = client.post(path, headers=owner, json=body)
    assert response.status_code == 200
    assert response.json()["answer"] == "Answer from saved evidence"
