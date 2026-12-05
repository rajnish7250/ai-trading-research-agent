
import logging
import re
import time

from agents.research_llm import mock_calls
from services.comparison_evidence import comparison_watch_items, metric_observations
from state.market_state import MarketState
from state.schemas import ResearchReport
from agents.specialized_agents import summary_llm
from services.research_stream import summary_preview

logger = logging.getLogger(__name__)

structured_summary_llm = summary_llm.with_structured_output(
    ResearchReport,
)


def summary_node(state: MarketState):
    start_time = time.perf_counter()

    logger.info("Summary node started")

    try:
        sentiment = state.get("sentiment")
        risk = state.get("risk_analysis")
        price_data = state.get("market_price_data", "")

        news_section = state.get("news_evidence", "Relevant news unavailable.")

        comparison = state.get("comparison_prices")
        publish = summary_preview.get()
        if comparison:
            returns = metric_observations(comparison, (("return_pct", "window return"),))
            risks = metric_observations(comparison, (
                ("daily_volatility_pct", "daily volatility"),
                ("max_drawdown_pct", "maximum drawdown"),
            ))
            response = ResearchReport(
                executive_summary=" ".join(returns),
                market_outlook=(
                    "The comparison reflects historical daily closes. "
                    "See Key Developments for retrieved coverage and publication dates."
                ),
                key_developments=[],
                sentiment_summary=f"AI assessment: {sentiment.sentiment} ({sentiment.confidence} confidence).",
                risk_summary=f"AI assessment: {risk.risk_level}. " + " ".join(risks),
                watch_items=comparison_watch_items(state),
            )
            if publish is not None:
                publish(response.executive_summary)
        else:
            prior_fallback = mock_calls.get() or set()
            prompt = f"""
            You are a senior market research analyst.

            Synthesize the following structured research results into
            one clear and balanced market research report.

            CURRENT MARKET DATA:
            {price_data}

            NEWS ANALYSIS:
            {news_section}

            SENTIMENT ANALYSIS:
            {sentiment.model_dump() if "MarketSentiment" not in prior_fallback else "Unavailable"}

            RISK ANALYSIS:
            {risk.model_dump() if "MarketRisk" not in prior_fallback else "Unavailable"}

            Requirements:

            1. Provide a concise executive summary.
            2. Explain the current market outlook.
            3. Return an empty key_developments list. The report inserts checked evidence.
            4. Summarize the sentiment and its main drivers.
            5. Summarize the major risks.
            6. Identify important signals to monitor.
            7. Do not invent facts that are not present in the supplied data.
            8. Do not provide personalized financial advice or guaranteed predictions.

            The report already displays the source price and linked news separately.
            Keep the other sections interpretive. Do not repeat specific prices or
            factual news claims, even if they appear in the sentiment or risk analysis.

            Return the structured research report.
            """

            response = (
                structured_summary_llm.stream_summary(prompt, publish)
                if publish is not None
                else structured_summary_llm.invoke(prompt)
            )
        fallback = mock_calls.get() or set()
        if "ResearchReport" in fallback:
            response = response.model_copy(update={
                "executive_summary": "AI summary unavailable.",
                "market_outlook": "AI outlook unavailable.",
            })
        unavailable = {
            field: message
            for operation, field, message in (
                ("MarketSentiment", "sentiment_summary", "AI sentiment analysis unavailable."),
                ("MarketRisk", "risk_summary", "AI risk analysis unavailable."),
            )
            if operation in fallback
        }
        if unavailable:
            response = response.model_copy(update=unavailable)
        news = state.get("news_summary")
        if "news_evidence" in state:
            response = response.model_copy(update={"key_developments": [
                *news.key_developments, *news.etf_updates, *news.regulatory_updates,
            ]})

        final_response = f"""
# Market Research Report

## Market Price
{price_data or "Price data unavailable."}

## Executive Summary
{response.executive_summary}

## Market Outlook
{response.market_outlook}

## Key Developments
{news_section}

## Sentiment
{response.sentiment_summary}

## Risks
{response.risk_summary}

## Watch Items
{chr(10).join("- " + item for item in response.watch_items)}
"""

        # Some models wrap dollar amounts in inline-code markers.
        final_response = re.sub(
            r"`+(\$[0-9][0-9,.]*(?: (?:million|billion|trillion))?)`+",
            r"\1",
            final_response,
        )

        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.info(
            "Summary node completed | duration_ms=%s",
            duration_ms,
        )

        return {
            "research_summary": response,
            "final_response": final_response,
        }

    except Exception as exc:
        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.error(
            "Summary node failed | duration_ms=%s | error_type=%s",
            duration_ms,
            type(exc).__name__,
        )

        raise
