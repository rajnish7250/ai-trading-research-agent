from datetime import date, datetime, timezone
from types import SimpleNamespace

import pytest

from nodes import news_node, risk_node, sentiment_node, summary_node, tavily_node, yfinance_node
from services import research_history_store
from state.schemas import MarketRisk, MarketSentiment
from utils.asset_mapper import detect_comparison


@pytest.mark.parametrize(
    ("query", "symbols"),
    [
        ("Compare Bitcoin and Ethereum", ["BTC-USD", "ETH-USD"]),
        ("ETH-USD vs. BTC-USD", ["ETH-USD", "BTC-USD"]),
        ("Compare Bitcoin and its BTC ticker", []),
        ("Analyze Bitcoin", []),
        ("Compare Bitcoin, Ethereum and Dogecoin", []),
    ],
)
def test_detect_comparison(query, symbols):
    assert detect_comparison(query) == symbols


@pytest.mark.parametrize("ethereum_available", [True, False])
def test_comparison_keeps_sources_separate(monkeypatch, tmp_path, ethereum_available):
    quotes = {
        "BTC-USD": {
            "symbol": "BTC-USD", "price": "60000.00", "currency": "USD",
            "observed_at": "2026-12-04T04:00:00+00:00",
        },
        "ETH-USD": {
            "symbol": "ETH-USD", "price": "3000.00", "currency": "USD",
            "observed_at": "2026-12-04T04:01:00+00:00",
        },
    }

    def quote(symbol):
        if symbol == "ETH-USD" and not ethereum_available:
            raise TimeoutError()
        return quotes[symbol]

    monkeypatch.setattr(tavily_node, "datetime", type("FixedDateTime", (datetime,), {
        "now": classmethod(lambda cls, tz: datetime(2026, 12, 4, tzinfo=timezone.utc)),
    }))

    btc_news = {
        "title": "Bitcoin market coverage", "content": "Bitcoin report",
        "url": "https://example.test/btc",
        "published_date": "Thu, 03 Dec 2026 10:00:00 GMT",
    }
    eth_news = {
        "title": "Ethereum market coverage", "content": "Ethereum report",
        "url": "https://example.test/eth",
        "published_date": "2026-11-01T00:00:00Z",
    }

    undated = {
        "title": "Undated Ethereum market coverage", "content": "Undated price claim",
        "url": "https://example.test/undated",
    }

    def search(payload):
        assert payload["topic"] == "news"
        if "Ethereum" in payload["query"]:
            return {"results": [btc_news, eth_news, undated] if ethereum_available else [btc_news]}
        return {"results": [btc_news]}

    monkeypatch.setattr(yfinance_node, "get_crypto_price", SimpleNamespace(invoke=quote))
    monkeypatch.setattr(
        yfinance_node, "comparison_window", lambda: (date(2026, 11, 26), date(2026, 12, 4)),
    )
    metrics = {
        "start_date": "2026-11-26",
        "end_date": "2026-12-03",
        "return_pct": -14.97,
        "daily_volatility_pct": 4.56,
        "max_drawdown_pct": -15.08,
    }
    monkeypatch.setattr(yfinance_node, "calculate_metrics", lambda *args: metrics)
    monkeypatch.setattr(tavily_node, "search_tool", SimpleNamespace(invoke=search))
    monkeypatch.setattr(summary_node, "structured_summary_llm", None)
    monkeypatch.setattr(risk_node, "structured_risk_llm", SimpleNamespace(
        invoke=lambda prompt: MarketRisk(
            risk_level="High", key_risks=["ETH lost over 15%."],
            watch_signal="BTC support at $40k.",
        ),
    ))
    monkeypatch.setattr(sentiment_node, "structured_sentiment_llm", SimpleNamespace(
        invoke=lambda prompt: MarketSentiment(
            sentiment="Bearish", confidence="Moderate", drivers=["There is no news."],
        ),
    ))
    state = {"messages": [SimpleNamespace(content="Compare Bitcoin and Ethereum")]}
    state.update(yfinance_node.yfinance_mode(state))
    state.update(tavily_node.tavily_node(state))
    state.update(news_node.news_agent_node(state))
    state.update(sentiment_node.sentiment_node(state))
    state.update(risk_node.risk_agent_node(state))
    result = summary_node.summary_node(state)

    assert "ETH-USD: window return -14.97%" in result["final_response"]
    assert "maximum drawdown -15.08%" in result["final_response"]
    assert "$40k" not in result["final_response"]
    assert "$40k" not in state["risk_analysis"].watch_signal
    assert "over 15%" not in " ".join(state["risk_analysis"].key_risks)
    assert "There is no news." not in state["sentiment"].drivers

    btc, eth = state["comparison_prices"]
    assert btc == {**quotes["BTC-USD"], "source": "Yahoo Finance", **metrics}
    btc_evidence, eth_evidence = state["news_evidence"].split("### ETH-USD")
    assert btc_news["url"] in btc_evidence
    assert "Published 2026-12-03" in btc_evidence
    assert eth_news["title"] not in state["market_news"]
    assert undated["title"] not in state["market_news"]
    assert btc_news["url"] not in eth_evidence
    if ethereum_available:
        assert eth == {**quotes["ETH-USD"], "source": "Yahoo Finance", **metrics}
        assert "No recent dated articles were retrieved." in eth_evidence
        assert eth_news["url"] in eth_evidence
        assert "Published 2026-11-01 · Older coverage" in eth_evidence
        assert undated["url"] in eth_evidence
        assert "Publication date unavailable" in eth_evidence
    else:
        assert eth == {"symbol": "ETH-USD", **metrics}
        assert "ETH-USD: Price unavailable." in result["final_response"]
        assert "Relevant news unavailable." in eth_evidence

    monkeypatch.setattr(research_history_store, "DB_PATH", tmp_path / "history.db")
    saved = {"comparison_prices": state["comparison_prices"], "report": result["final_response"]}
    research_history_store.save_research("comparison-user", "Compare BTC and ETH", saved)
    assert research_history_store.get_research_history("comparison-user")[0]["result"] == saved
