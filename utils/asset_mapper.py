import re


ASSET_MAP = {
    # Crypto
    "btc": "BTC-USD",
    "bitcoin": "BTC-USD",
    "eth": "ETH-USD",
    "ethereum": "ETH-USD",
    "dogecoin": "DOGE-USD",
    "doge": "DOGE-USD",

    # Commodities
    "gold": "GC=F",
    "silver": "SI=F",
    "oil": "CL=F",

    # Stocks
    "apple": "AAPL",
    "tesla": "TSLA",
    "microsoft": "MSFT",
    "nvidia": "NVDA",

    # Indexes
    "nasdaq": "^IXIC",
    "sp500": "^GSPC",
    "s&p500": "^GSPC",
    "nifty": "^NSEI",
    "sensex": "^BSESN",
}


def detect_symbol(query: str):
    query = query.lower()
    for keyword, symbol in ASSET_MAP.items():
        if keyword in query:
            return symbol
    return None

def detect_comparison(query: str) -> list[str]:
    if not re.search(r"\b(?:compare|versus|vs)\b", query, re.IGNORECASE):
        return []

    aliases = {**ASSET_MAP, **{symbol.lower(): symbol for symbol in ASSET_MAP.values()}}
    pattern = "|".join(re.escape(alias) for alias in sorted(aliases, key=len, reverse=True))
    matches = re.finditer(rf"(?<![\w])(?:{pattern})(?![\w])", query.lower())
    symbols = list(dict.fromkeys(aliases[match.group()] for match in matches))
    return symbols if set(symbols) == {"BTC-USD", "ETH-USD"} else []
