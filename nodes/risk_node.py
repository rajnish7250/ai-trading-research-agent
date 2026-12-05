#Creating risk node

import logging
import time

from services.comparison_evidence import comparison_evidence, metric_observations, comparison_watch_items
from state.market_state import MarketState
from state.schemas import MarketRisk
from agents.specialized_agents import (
    risk_llm,
    RISK_AGENT_PROMPT,
)

logger = logging.getLogger(__name__)

structured_risk_llm = risk_llm.with_structured_output(
    MarketRisk,
)


def risk_agent_node(state: MarketState):
    start_time = time.perf_counter()

    logger.info("Risk agent node started")

    try:
        user_question = state["messages"][-1].content

        retrieved_context = state.get("retrieved_context", "")
        market_news = state.get("market_news", "")
        market_price_data = state.get("market_price_data", "")

        prompt = f"""
        {RISK_AGENT_PROMPT}

        User Question: {user_question}
        Historical Context: {retrieved_context}
        Latest Market News: {market_news}
        Current Market Data: {market_price_data}

        Analyze the market Risks using only the information provided.

        Return:
        -Overall Risk Assessment
        -Major Risks and Uncertainties
        -One important signal to monitor
        """

        if state.get("comparison_prices"):
            prompt += "\n" + comparison_evidence(state)

        response = structured_risk_llm.invoke(prompt)

        if state.get("comparison_prices"):
            observations = metric_observations(state["comparison_prices"], (("daily_volatility_pct", "daily volatility"),
                 ("max_drawdown_pct", "maximum drawdown")))
            response = response.model_copy(update={
                "key_risks": observations,
                "watch_signal": " ".join(comparison_watch_items(state)),
            })

        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.info(
            "Risk agent node completed | duration_ms=%s",
            duration_ms,
        )

        return {
            "risk_analysis": response
        }

    except Exception as exc:
        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.error(
            "Risk agent node failed | duration_ms=%s | error_type=%s",
            duration_ms,
            type(exc).__name__,
        )

        raise
