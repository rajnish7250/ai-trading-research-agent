import json
from threading import Event

from fastapi import HTTPException
from langchain_core.messages import AIMessageChunk

from agents import research_llm
from services.research_stream import research_events, summary_preview
from state.schemas import ResearchReport


def test_stream_emits_summary_before_completed_report(monkeypatch):
    release = Event()
    saved = []
    monkeypatch.setenv("GROQ_API_KEY", "test-key")

    class Provider:
        def stream(self, prompt):
            assert "executive_summary field first" in prompt
            yield AIMessageChunk(content='{"executive_summary":"Bitcoin')
            assert release.wait(timeout=5)
            yield AIMessageChunk(content=(
                ' was volatile.","market_outlook":"Mixed.",'
                '"key_developments":[],"sentiment_summary":"Neutral.",'
                '"risk_summary":"Moderate.","watch_items":[]}'
            ))

    monkeypatch.setattr(research_llm, "get_llm", lambda *args, **kwargs: Provider())
    llm = research_llm.ResearchLLM("groq", ResearchReport)

    def run():
        report = llm.stream_summary("Analyze BTC", summary_preview.get())
        saved.append(report)
        return {"report": report}

    events = research_events(run)
    try:
        assert json.loads(next(events)) == {"type": "summary", "text": "Bitcoin"}
        assert saved == []
    finally:
        release.set()

    updates = list(map(json.loads, events))
    assert updates[0] == {"type": "summary", "text": "Bitcoin was volatile."}
    assert updates[-1] == {"type": "result", "result": {"report": saved[0].model_dump()}}


def test_stream_clears_failed_draft_before_backup(monkeypatch):
    monkeypatch.setenv("GROQ_API_KEY", "test-key")
    monkeypatch.setenv("GOOGLE_API_KEY", "test-key")

    class Provider:
        def __init__(self, name):
            self.name = name

        def stream(self, prompt):
            if self.name == "groq":
                yield AIMessageChunk(content='{"executive_summary":"Broken draft')
                raise TimeoutError()

            yield AIMessageChunk(content=ResearchReport(
                executive_summary="Backup summary.",
                market_outlook="Mixed.",
                key_developments=[],
                sentiment_summary="Neutral.",
                risk_summary="Moderate.",
                watch_items=[],
            ).model_dump_json())

    monkeypatch.setattr(research_llm, "get_llm", lambda provider, **kwargs: Provider(provider))
    shown = []
    report = research_llm.ResearchLLM("groq", ResearchReport).stream_summary(
        "Analyze BTC", shown.append
    )

    assert shown == ["Broken draft", "", "Backup summary."]
    assert report.executive_summary == "Backup summary."


def test_stream_reports_late_session_error_without_private_detail():
    def expired_session():
        raise HTTPException(status_code=401, detail="private session details")

    assert list(map(json.loads, research_events(expired_session))) == [
        {"type": "error", "status": 401}
    ]


def test_stream_emits_completed_step_before_final_result():
    from services.workflow_trace import timed_node

    def run():
        timed_node("yfinance", lambda state: {"market_price_data": "BTC quote"})({})
        timed_node("tavily", lambda state: {"news_articles": []})({})
        return {"report": "Done"}

    assert list(map(json.loads, research_events(run))) == [
        {"type": "progress", "step": "yfinance", "status": "ok"},
        {"type": "progress", "step": "tavily", "status": "no_results"},
        {"type": "result", "result": {"report": "Done"}},
    ]
