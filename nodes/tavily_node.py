#tavily_node.py

import logging
import re
import time
from datetime import datetime, timedelta, timezone
from email.utils import parsedate_to_datetime
from urllib.parse import urlsplit

from state.market_state import MarketState
from tools.market_tools import search_tool
from utils.asset_mapper import detect_comparison

logger = logging.getLogger(__name__)


COMPARISON_ASSETS = {"BTC-USD": "Bitcoin", "ETH-USD": "Ethereum"}


def _publication_date(article):
    value = article.get("published_date") or article.get("published_at")
    if not isinstance(value, str):
        return None
    try:
        stamp = datetime.fromisoformat(value.strip())
    except ValueError:
        try:
            stamp = parsedate_to_datetime(value)
        except (TypeError, ValueError, OverflowError):
            return None
    if stamp.tzinfo is not None:
        stamp = stamp.astimezone(timezone.utc)
    return stamp.date()


def _valid_articles(results):
    items = results.get("results", []) if isinstance(results, dict) else results
    articles = []
    if isinstance(items, list):
        for item in items:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            title = item.get("title")
            content = item.get("content")
            if not all(
                isinstance(value, str) and value.strip()
                for value in (url, title, content)
            ):
                continue
            if any(char.isspace() or char in "<>\\" for char in url):
                continue
            try:
                parsed = urlsplit(url)
                if parsed.scheme not in {"http", "https"} or not parsed.hostname:
                    continue
            except ValueError:
                continue
            article = {"url": url, "title": title, "content": content}
            published = _publication_date(item)
            if published is not None:
                article["published_date"] = published.isoformat()
            articles.append(article)

    return articles


def _comparison_articles(symbols):
    grouped = {}
    today = datetime.now(timezone.utc).date()
    recent_since = (today - timedelta(days=6)).isoformat()
    for symbol in symbols:
        name = COMPARISON_ASSETS[symbol]
        try:
            results = search_tool.invoke({
                "query": f"Latest market news about {name} ({symbol})",
                "topic": "news",
            })
        except Exception as error:
            logger.warning(
                "Comparison news unavailable | symbol=%s | error=%s",
                symbol, type(error).__name__,
            )
            grouped[symbol] = []
            continue

        aliases = rf"\b(?:{name}|{symbol.split('-')[0]})\b"
        relevant = []
        for article in _valid_articles(results):
            if not re.search(aliases, article["title"], re.IGNORECASE):
                continue
            published = article.get("published_date", "")
            if published and published <= today.isoformat():
                article["freshness"] = "recent" if published >= recent_since else "historical"
            else:
                article.pop("published_date", None)
                article["freshness"] = "undated"
            relevant.append(article)
        # Give the three slots to the newest dated coverage first.
        relevant.sort(key=lambda item: item.get("published_date", ""), reverse=True)
        grouped[symbol] = relevant[:3]
    return grouped


def tavily_node(state: MarketState):
    start_time = time.perf_counter()

    logger.info("Tavily node started")

    try:
        user_question = state["messages"][-1].content

        comparison = detect_comparison(user_question)
        if comparison:
            grouped = _comparison_articles(comparison)
            recent = {
                symbol: [article for article in articles if article["freshness"] == "recent"]
                for symbol, articles in grouped.items()
            }
            return {
                "market_news": str(recent),
                "news_articles": [],
                "comparison_articles": grouped,
            }

        search_query = f"""
        Latest market news about:

        {user_question}

        Focus on:
        - Market outlook
        - ETF developments
        - Regulatory developments
        """

        results = search_tool.invoke(search_query)

        articles = _valid_articles(results)

        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.info(
            "Tavily node completed | result_count=%s | duration_ms=%s",
            len(articles),
            duration_ms,
        )

        return {
            "market_news": str(results),
            "news_articles": articles,
            "comparison_articles": {},
        }

    except Exception as exc:
        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.error(
            "Tavily node failed | duration_ms=%s | error_type=%s",
            duration_ms,
            type(exc).__name__,
        )

        raise
