from datetime import date
from types import SimpleNamespace

import pandas as pd
import pytest

from services import comparison_metrics, research_followup, research_history_store
from services.hybrid_retrieval import rerank_memory
from services.workflow_trace import active_trace, timed_node


@pytest.mark.parametrize("missing", [False, True])
def test_historical_returns_use_closed_aligned_window(monkeypatch, missing):
    start, end = date(2026, 11, 26), date(2026, 12, 4)
    closes = [100, 110, 99, 100, 100, 100, 105, 120, 900]
    bars = pd.DataFrame({"Close": closes}, index=pd.date_range(start, periods=9))
    if missing:
        bars = bars.drop(bars.index[2])

    def history(**kwargs):
        assert kwargs == {
            "start": "2026-11-26", "end": "2026-12-04",
            "interval": "1d", "auto_adjust": False,
        }
        return bars

    monkeypatch.setattr(comparison_metrics.yf, "Ticker", lambda _: SimpleNamespace(history=history))
    result = comparison_metrics.calculate_metrics("BTC-USD", start, end)

    assert result["end_date"] == "2026-12-03"
    if missing:
        assert "return_pct" not in result
    else:
        assert result["return_pct"] == 20.0
        assert result["max_drawdown_pct"] == -10.0
        assert result["daily_volatility_pct"] == pytest.approx(7.87, abs=0.01)


def test_hybrid_reranks_exact_match_inside_same_owner_scope():
    scope = {"$and": [{"user_id": "alice"}, {"asset": "BTC-USD"}]}
    best = "BTC-USD ETF outflows reached a two-month high."
    semantic = "General Bitcoin market commentary."

    def search(query, **kwargs):
        assert kwargs["filter"] == scope
        return [SimpleNamespace(page_content=semantic), SimpleNamespace(page_content=best)]

    def keyword_search(**kwargs):
        assert kwargs["where"] == scope
        assert {"$contains": "ETF outflows"} in kwargs["where_document"]["$or"]
        return {"documents": ["BTC-USD technical overview", best]}

    store = SimpleNamespace(max_marginal_relevance_search=search, get=keyword_search)
    assert rerank_memory(store, "BTC-USD ETF outflows", scope)[0] == best


def test_saved_followup_uses_owned_report_and_refreshes_only_when_needed(monkeypatch, tmp_path):
    monkeypatch.setattr(research_history_store, "DB_PATH", tmp_path / "history.db")
    report_id = research_history_store.save_research(
        "alice", "Analyze Bitcoin", {"report": "- ETF flows [Article](<https://example.test/btc>)"},
    )
    assert research_history_store.get_saved_research("bob", report_id) is None
    report = research_history_store.get_saved_research("alice", report_id)

    refresh_calls = []
    monkeypatch.setattr(research_followup, "yfinance_mode", lambda state: (
        refresh_calls.append(state["messages"][-1].content) or {"market_price_data": "New BTC quote"}
    ))
    monkeypatch.setattr(research_followup, "tavily_node", lambda state: {"news_articles": []})
    monkeypatch.setattr(
        research_followup, "summary_llm",
        SimpleNamespace(invoke=lambda prompt: SimpleNamespace(text=prompt)),
    )

    answer = research_followup.answer_followup(report, "Why was the drawdown larger?")
    assert answer["sources"] == ["https://example.test/btc"]
    assert "ETF flows" in answer["answer"]
    assert "earlier peak to a later low" in answer["answer"]
    assert "If the evidence does not establish a cause, say so." in answer["answer"]
    assert "Markdown bold, or bullets" in answer["answer"]
    assert refresh_calls == []

    answer = research_followup.answer_followup(report, "What is the latest price?")
    assert refresh_calls == ["Analyze Bitcoin"]
    assert answer["refreshed_at"]
    assert "New BTC quote" in answer["answer"]


def test_workflow_trace_marks_incomplete_and_failed_steps():
    trace = {}
    token = active_trace.set(trace)
    try:
        timed_node("yfinance", lambda _: {"market_price_data": "No price data found"})({})
        timed_node("tavily", lambda _: {"news_articles": []})({})

        def fail(_):
            raise RuntimeError("Provider failed")

        with pytest.raises(RuntimeError):
            timed_node("summary", fail)({})
    finally:
        active_trace.reset(token)

    assert [entry["status"] for entry in trace.values()] == ["incomplete", "no_results", "error"]
    assert all(entry["duration_ms"] >= 0 for entry in trace.values())
