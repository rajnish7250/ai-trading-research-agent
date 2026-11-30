from types import SimpleNamespace

import pytest
from langgraph.graph import END, START, StateGraph
from typing_extensions import TypedDict

from agents import research_llm
from state.schemas import MarketRisk


class ProviderError(Exception):
    def __init__(self, status):
        self.status_code = status


@pytest.fixture
def providers(monkeypatch):
    events = []
    responses = {}
    original_factory = research_llm.get_llm
    for keys in research_llm.PROVIDER_KEYS.values():
        monkeypatch.setenv(keys[0], "test-key")

    def factory(provider, **options):
        events.append(("connect", provider, options))
        if provider == "mock":
            return original_factory(provider)

        def invoke(messages):
            response = responses[provider]
            if isinstance(response, Exception):
                raise response
            return response

        def bind(schema, **options):
            events.append(("schema", provider, options))
            return SimpleNamespace(invoke=invoke)

        return SimpleNamespace(invoke=invoke, with_structured_output=bind)

    monkeypatch.setattr(research_llm, "get_llm", factory)
    return responses, events


def test_gemini_fails_over_to_groq_with_groq_schema(providers):
    responses, events = providers
    responses.update(gemini=ProviderError(503), groq="backup-result")
    llm = research_llm.ResearchLLM("gemini").with_structured_output(MarketRisk)

    assert llm.invoke("Analyze the risk") == "backup-result"
    assert ("schema", "groq", {"method": "json_schema"}) in events
    assert ("schema", "gemini", {}) in events
    assert [provider for action, provider, _ in events if action == "connect"] == ["gemini", "groq"]


def test_all_providers_unavailable_records_mock_in_graph_worker(providers, caplog):
    responses, events = providers
    wrapped_error = RuntimeError("Sensitive provider response body")
    backend_error = RuntimeError("Sensitive upstream response body")
    backend_error.code = 504
    wrapped_error.__cause__ = backend_error
    responses.update(groq=ProviderError(429), gemini=wrapped_error, cerebras=ProviderError(402))

    class State(TypedDict, total=False):
        risk: MarketRisk
        memory: str

    llm = research_llm.ResearchLLM("groq").with_structured_output(MarketRisk)
    builder = StateGraph(State)
    builder.add_node("risk", lambda state: {"risk": llm.invoke("Analyze risk")})
    builder.add_node("memory", lambda state: {"memory": "skip" if research_llm.mock_calls.get() else "write"})
    builder.add_edge(START, "risk")
    builder.add_edge("risk", "memory")
    builder.add_edge("memory", END)

    calls = set()
    token = research_llm.mock_calls.set(calls)
    try:
        result = builder.compile().invoke({})
        assert result["risk"].risk_level == "Medium"
        assert result["memory"] == "skip"
        assert calls == {"MarketRisk"}
    finally:
        research_llm.mock_calls.reset(token)
    assert research_llm.mock_calls.get() is None
    assert "provider=groq | step=MarketRisk | status_code=429" in caplog.text
    assert "provider=gemini | step=MarketRisk | status_code=504" in caplog.text
    assert "provider=cerebras | step=MarketRisk | status_code=402" in caplog.text
    assert "Sensitive provider response body" not in caplog.text
    assert "Sensitive upstream response body" not in caplog.text
    assert [provider for action, provider, _ in events if action == "connect"] == [
        "groq", "gemini", "cerebras", "mock",
    ]


def test_unexpected_error_is_raised_without_fallback(providers):
    responses, events = providers
    responses["groq"] = ValueError("Unexpected output")

    with pytest.raises(ValueError, match="Unexpected output"):
        research_llm.ResearchLLM("groq").invoke("Analyze risk")

    assert [provider for action, provider, _ in events if action == "connect"] == ["groq"]


def test_unconfigured_backups_are_skipped(providers, monkeypatch, caplog):
    responses, events = providers
    responses["groq"] = TimeoutError("Sensitive connection details")
    for provider in ("gemini", "cerebras"):
        for key in research_llm.PROVIDER_KEYS[provider]:
            monkeypatch.delenv(key, raising=False)

    response = research_llm.ResearchLLM("groq").invoke("Compress report")

    assert response.content
    assert "provider=groq | step=memory | status_code=None | error=TimeoutError" in caplog.text
    assert "Sensitive connection details" not in caplog.text
    assert [provider for action, provider, _ in events if action == "connect"] == ["groq", "mock"]
