"""Describe the evidence available for each asset in a comparison."""

METRIC_FIELDS = ("return_pct", "daily_volatility_pct", "max_drawdown_pct")


def news_coverage(articles):
    if any(article.get("freshness") == "recent" for article in articles):
        return ""
    if not articles:
        return "Relevant news unavailable."
    if all(article.get("freshness") == "historical" for article in articles):
        return "No recent articles were found. Older coverage is listed below."
    return "No recent dated articles were found. Older or undated coverage is listed below."


def comparison_evidence(state):
    rows = []
    grouped = state.get("comparison_articles", {})
    for price in state.get("comparison_prices") or []:
        symbol = price["symbol"]
        articles = grouped.get(symbol, [])
        rows.append({
            "symbol": symbol,
            "latest_quote_available": "price" in price,
            "daily_history": (
                {key: price[key] for key in (*METRIC_FIELDS, "start_date", "end_date") if key in price}
                if all(key in price for key in METRIC_FIELDS) else "Unavailable"
            ),
            "news_coverage": news_coverage(articles),
            "recent_headlines": [
                article["title"] for article in articles if article.get("freshness") == "recent"
            ],
        })
    return (
        f"Evidence per asset: {rows}\n"
        "The latest quote is a snapshot. Use available daily history for historical comparisons "
        "and distinguish it from the quote. Older or undated coverage is background only. "
        "When recent news is missing, describe the coverage gap without claiming there is no news."
    )
