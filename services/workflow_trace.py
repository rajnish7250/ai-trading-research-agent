"""Record per-node elapsed time for a single research request."""

import logging
from contextvars import ContextVar
from time import perf_counter

from services.research_stream import step_progress

logger = logging.getLogger(__name__)
active_trace = ContextVar("research_workflow_trace", default=None)


def timed_node(name, node):
    def run(state):
        started = perf_counter()
        status = "ok"
        try:
            result = node(state)
        except Exception:
            status = "error"
            raise
        else:
            if name == "yfinance":
                prices = result.get("comparison_prices")
                text = result.get("market_price_data", "")
                if (prices and any("price" not in row for row in prices)) or (
                    not prices and text.startswith(("No price data", "No supported asset"))
                ):
                    status = "incomplete"
            elif name == "tavily":
                if not result.get("news_articles") and not any(result.get("comparison_articles", {}).values()):
                    status = "no_results"
            return result
        finally:
            publish = step_progress.get()
            if publish is not None and name in {"yfinance", "tavily", "sentiment", "risk_agent"}:
                publish(name, status)
            elapsed = round((perf_counter() - started) * 1000, 2)
            trace = active_trace.get()
            if trace is not None:
                trace[name] = {"step": name, "duration_ms": elapsed, "status": status}
                logger.info("Research step | step=%s | duration_ms=%s | status=%s", name, elapsed, status)

    return run
