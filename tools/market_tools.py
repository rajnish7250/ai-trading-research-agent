'''tools/
External capabilities
Example:search,APIs,database,trading APIs'''
from datetime import datetime, timedelta, timezone
from decimal import Decimal
from math import isfinite

import yfinance as yf
from dotenv import load_dotenv
from langchain_tavily import TavilySearch
from langchain.tools import tool

load_dotenv()
_tavily =TavilySearch(max_results=5)

@tool
def search_market_news(query: str, topic: str | None = None) -> dict:
    """Search for the web for latest financial, stock and crypto market news"""
    payload = {"query": query}
    if topic:
        payload["topic"] = topic
    return _tavily.invoke(payload)


search_tool = search_market_news


def _latest_price(symbol: str, period: str = "1d") -> dict[str, str] | str:
    ticker = yf.Ticker(symbol)
    bars = ticker.history(period=period, interval="1m", auto_adjust=False)
    if bars.empty and symbol == "SI=F" and period == "1d":
        bars = ticker.history(period="5d", interval="1m", auto_adjust=False)
    
    if bars.empty:
        return f"No price data found for {symbol}."

    closes = bars["Close"].dropna()
    closes = closes[closes.map(isfinite)]
    if closes.empty:
        return f"No price data found for {symbol}."

    currency = ticker.history_metadata.get("currency") or "currency unavailable"
    bar_start = closes.index[-1]
    observed_at = bar_start.tz_convert("UTC").isoformat() if bar_start.tzinfo else "unavailable"
    price = Decimal(str(closes.iloc[-1]))
    return {
        "symbol": symbol,
        "price": str(price),
        "currency": currency,
        "observed_at": observed_at,
    }


def format_market_price(quote: dict[str, str]) -> str:
    symbol = quote["symbol"]
    price = Decimal(quote["price"])
    precision = max(2, -price.as_tuple().exponent)
    currency = quote["currency"]
    observed_at = quote["observed_at"]
    ist_line = ""
    if observed_at != "unavailable":
        # For modern market timestamps, IST is always UTC+05:30.
        ist = datetime.fromisoformat(observed_at).astimezone(
            timezone(timedelta(hours=5, minutes=30))
        )
        ist_line = f"  \nTimestamp (IST): {ist:%d %b %Y, %I:%M:%S %p} IST"
    return (
        f"{symbol}: {price:,.{precision}f} {currency}  \n"
        f"Source: Yahoo Finance  \n"
        f"Timestamp (1-minute bar start, UTC): {observed_at}{ist_line}"
    )


def get_usd_inr_conversion(usd_price: str) -> dict[str, str] | None:
    # Look back several days so a weekend can use the last available FX quote.
    quote = _latest_price("USDINR=X", period="5d")
    if isinstance(quote, str) or quote["currency"] != "INR":
        return None

    rate = Decimal(quote["price"])
    if rate <= 0 or quote["observed_at"] == "unavailable":
        return None

    return {
        "approx_inr": f"{Decimal(usd_price) * rate:,.2f}",
        "rate": str(rate),
        "source": "Yahoo Finance (USDINR=X)",
        "observed_at": quote["observed_at"],
    }


@tool
def get_crypto_price(symbol: str) -> dict[str, str] | str:
    """Get the latest available Yahoo Finance bar for a cryptocurrency like BTC-USD."""
    return _latest_price(symbol)


@tool
def get_stock_price(symbol: str) -> dict[str, str] | str:
    """Get the latest available Yahoo Finance bar for a stock or ETF like AAPL or TATAGOLD.NS."""
    return _latest_price(symbol)


stock_tool = get_stock_price
