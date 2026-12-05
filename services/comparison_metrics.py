"""Compute comparable crypto metrics from fully closed UTC daily bars."""

from datetime import datetime, timedelta, timezone
from math import isfinite
from statistics import stdev

import yfinance as yf


def comparison_window():
    end = datetime.now(timezone.utc).date()
    return end - timedelta(days=8), end


def calculate_metrics(symbol, start, end):
    """Seven daily returns from eight consecutive closes, with exclusive end."""
    window = {"start_date": start.isoformat(), "end_date": (end - timedelta(days=1)).isoformat()}
    bars = yf.Ticker(symbol).history(
        start=start.isoformat(), end=end.isoformat(), interval="1d", auto_adjust=False,
    )
    if bars.empty or "Close" not in bars:
        return window

    closes = {
        stamp.date(): float(close)
        for stamp, close in bars["Close"].items()
        if isfinite(close) and close > 0
    }
    dates = [start + timedelta(days=offset) for offset in range((end - start).days)]
    if len(dates) < 3 or any(day not in closes for day in dates):
        return window

    prices = [closes[day] for day in dates]
    returns = [right / left - 1 for left, right in zip(prices, prices[1:])]
    peak = prices[0]
    worst_drawdown = 0.0
    for price in prices:
        peak = max(peak, price)
        worst_drawdown = min(worst_drawdown, price / peak - 1)

    return {
        **window,
        "return_pct": round(100 * (prices[-1] / prices[0] - 1), 2),
        "daily_volatility_pct": round(100 * stdev(returns), 2),
        "max_drawdown_pct": round(100 * worst_drawdown, 2),
    }
