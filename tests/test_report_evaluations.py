"""Repeatable checks for the report generated from fixed provider responses."""

from types import SimpleNamespace

import pandas as pd
import pytest

from nodes import news_node, summary_node, tavily_node, yfinance_node
from services import research_history_store
from state.schemas import MarketNews, MarketRisk, MarketSentiment, ResearchReport
from tools import market_tools


@pytest.fixture
def build_report(monkeypatch):
    def run(query, symbol, close, currency, timestamp, articles, proposed_claims, fx_available=True):
        bars = pd.DataFrame({"Close": [close]}, index=pd.DatetimeIndex([timestamp]))

        def fake_ticker(requested_symbol):
            if currency == "USD" and requested_symbol == "USDINR=X":
                if not fx_available:
                    raise RuntimeError("FX provider unavailable")
                fx_bars = pd.DataFrame(
                    {"Close": [85]}, index=pd.DatetimeIndex(["2026-11-20T14:25:00Z"])
                )
                return SimpleNamespace(
                    history=lambda **kwargs: fx_bars,
                    history_metadata={"currency": "INR"},
                )
            assert requested_symbol == symbol
            return SimpleNamespace(
                history=lambda **kwargs: bars,
                history_metadata={"currency": currency},
            )

        def fake_search(payload):
            assert query in payload["query"]
            return {"results": articles}

        def fake_news_analysis(prompt):
            assert all(article["content"] in prompt for article in articles)
            return MarketNews(
                key_developments=proposed_claims,
                etf_updates=[],
                regulatory_updates=[],
                market_data_summary="",
            )

        monkeypatch.setattr(market_tools.yf, "Ticker", fake_ticker)
        monkeypatch.setattr(market_tools, "_tavily", SimpleNamespace(invoke=fake_search))
        monkeypatch.setattr(news_node.structured_news_llm, "invoke", fake_news_analysis)
        monkeypatch.setattr(
            summary_node.structured_summary_llm,
            "invoke",
            lambda prompt: ResearchReport(
                executive_summary="A hypothetical `$200` move is worth monitoring.",
                market_outlook="Mixed.",
                key_developments=proposed_claims,
                sentiment_summary="Neutral.",
                risk_summary="Medium.",
                watch_items=["Price movements"],
            ),
        )

        state = {"messages": [SimpleNamespace(content=query)]}
        state.update(yfinance_node.yfinance_mode(state))
        state.update(tavily_node.tavily_node(state))
        state.update(news_node.news_agent_node(state))
        state["sentiment"] = MarketSentiment(
            sentiment="Neutral", confidence="Moderate", drivers=[]
        )
        state["risk_analysis"] = MarketRisk(
            risk_level="Medium", key_risks=[], watch_signal="Price movements"
        )
        state.update(summary_node.summary_node(state))
        return state

    return run


def test_bitcoin_report_preserves_source_price(build_report, tmp_path, monkeypatch):
    timestamp = "2026-11-20T14:30:00+00:00"
    close = 87_654.32
    article = {
        "title": "Bitcoin ETF records inflows",
        "url": "https://example.test/bitcoin-etf",
        "content": "The Bitcoin ETF reported net inflows during the session.",
    }
    state = build_report(
        "Analyze Bitcoin", "BTC-USD", close, "USD", timestamp,
        [article], [article["content"]],
    )

    report = state["final_response"]
    expected_quote = f"BTC-USD: {close:,.2f} USD"
    for output in (state["market_price_data"], report):
        assert expected_quote in output
        assert "Yahoo Finance" in output
        assert timestamp in output
        assert "20 Nov 2026, 08:00:00 PM IST" in output

    assert f'{article["content"]} [Article](<{article["url"]}>)' in report
    assert "$200 move" in report
    assert "`$200`" not in report

    monkeypatch.setattr(research_history_store, "DB_PATH", tmp_path / "history.db")
    legacy = {"price": "Latest price of BTC-USD is $87654.32", "report": "Earlier report"}
    assert state["price_conversion"] == {
        "approx_inr": "7,450,617.20",
        "rate": "85",
        "source": "Yahoo Finance (USDINR=X)",
        "observed_at": "2026-11-20T14:25:00+00:00",
    }
    current = {
        "price": state["market_price_data"],
        "report": report,
        "price_conversion": state["price_conversion"],
    }
    research_history_store.save_research("test-user", "Earlier Bitcoin report", legacy)
    research_history_store.save_research("test-user", "Analyze Bitcoin", current)
    history = research_history_store.get_research_history("test-user")
    assert [row["result"] for row in history] == [current, legacy]


@pytest.mark.parametrize("include_synthetic_source", [False, True], ids=["missing", "different-wording"])
def test_bitcoin_theft_claim_is_unverifiable(build_report, include_synthetic_source):
    claim = "$6.3 billion in Bitcoin was stolen."
    # Synthetic counterexample. This does not establish what the original report retrieved.
    article = {
        "title": "Bitcoin theft investigation",
        "url": "https://example.test/bitcoin-investigation",
        "content": "The investigation estimated that $6.3 billion in Bitcoin was at risk.",
    }
    articles = [article] if include_synthetic_source else []
    state = build_report(
        "Analyze Bitcoin", "BTC-USD", 87_654.32, "USD",
        "2026-11-20T14:30:00+00:00", articles, [claim],
    )
    assert "unverifiable" in state["final_response"]
    assert claim not in state["final_response"]
    assert article["url"] not in state["final_response"]
    assert state["news_summary"].key_developments == []
    assert state["research_summary"].key_developments == []


def test_valid_ticker_without_relevant_news_keeps_price(build_report):
    timestamp = "2026-11-20T09:30:00+05:30"
    unrelated = {
        "title": "Bitcoin ETF records inflows",
        "url": "https://example.test/bitcoin-etf",
        "content": "The Bitcoin ETF reported net inflows during the session.",
    }
    state = build_report(
        "Analyze Nifty", "^NSEI", 25_123.45, "INR", timestamp, [unrelated], [],
    )

    report = state["final_response"]
    assert "Relevant news unavailable." in report
    assert unrelated["url"] not in report
    assert "^NSEI: 25,123.45 INR" in report
    assert "Yahoo Finance" in report
    assert "2026-11-20T04:00:00+00:00" in report
    assert "20 Nov 2026, 09:30:00 AM IST" in report
    assert state["price_conversion"] is None


def test_fx_failure_keeps_original_price(build_report):
    state = build_report(
        "Analyze Bitcoin", "BTC-USD", 87_654.32, "USD",
        "2026-11-20T22:30:00+00:00", [], [], fx_available=False,
    )
    assert "BTC-USD: 87,654.32 USD" in state["final_response"]
    assert "21 Nov 2026, 04:00:00 AM IST" in state["final_response"]
    assert state["price_conversion"] == {}
