#yfinance_node.py

import logging
import time

from state.market_state import MarketState
from tools.market_tools import (
    format_market_price,
    get_crypto_price,
    get_stock_price,
    get_usd_inr_conversion,
)
from utils.asset_mapper import detect_comparison, detect_symbol

logger = logging.getLogger(__name__)


def _comparison_quotes(symbols):
    rows = []
    prices = []
    for symbol in symbols:
        try:
            quote = get_crypto_price.invoke(symbol)
        except Exception as error:
            logger.warning(
                "Comparison quote unavailable | symbol=%s | error=%s",
                symbol, type(error).__name__,
            )
            quote = None

        if isinstance(quote, dict) and "observed_at" in quote:
            rows.append({**quote, "source": "Yahoo Finance"})
            prices.append(format_market_price(quote))
        else:
            rows.append({"symbol": symbol})
            prices.append(f"{symbol}: Price unavailable.")

    return {
        "market_price_data": "\n\n".join(prices),
        "comparison_prices": rows,
        "price_conversion": None,
    }


def yfinance_mode(state: MarketState):
    start_time = time.perf_counter()

    logger.info("YFinance node started")

    try:
        user_question = state["messages"][-1].content
        comparison = detect_comparison(user_question)
        if comparison:
            return _comparison_quotes(comparison)

        symbol = detect_symbol(user_question)

        if not symbol:
            logger.warning(
                "YFinance node skipped | reason=no_supported_asset_detected"
            )

            return {
                "market_price_data": "No supported asset detected.",
                "price_conversion": None,
                "comparison_prices": [],
            }

        if symbol.endswith("-USD"):
            asset_type = "crypto"
            result = get_crypto_price.invoke(symbol)
        else:
            asset_type = "stock"
            result = get_stock_price.invoke(symbol)

        conversion = None
        price_text = str(result)
        if isinstance(result, dict) and "observed_at" in result:
            price_text = format_market_price(result)
            if result["currency"] == "USD":
                try:
                    conversion = get_usd_inr_conversion(result["price"]) or {}
                except Exception:
                    logger.warning("USD/INR conversion unavailable", exc_info=True)
                    conversion = {}

        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.info(
            "YFinance node completed | asset_type=%s | "
            "duration_ms=%s",
            asset_type,
            duration_ms,
        )

        return {
            "market_price_data": price_text,
            "price_conversion": conversion,
            "comparison_prices": [],
        }

    except Exception as exc:
        duration_ms = round(
            (time.perf_counter() - start_time) * 1000,
            2,
        )

        logger.error(
            "YFinance node failed | duration_ms=%s | error_type=%s",
            duration_ms,
            type(exc).__name__,
        )

        raise
