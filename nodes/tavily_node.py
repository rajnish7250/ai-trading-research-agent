#tavily_node.py

import logging
import time
from urllib.parse import urlsplit

from state.market_state import MarketState
from tools.market_tools import search_tool

logger = logging.getLogger(__name__)


def tavily_node(state: MarketState):
    start_time = time.perf_counter()

    logger.info("Tavily node started")

    try:
        user_question = state["messages"][-1].content

        search_query = f"""
        Latest market news about:

        {user_question}

        Focus on:
        - Market outlook
        - ETF developments
        - Regulatory developments
        """

        results = search_tool.invoke(search_query)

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
                articles.append({"url": url, "title": title, "content": content})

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
