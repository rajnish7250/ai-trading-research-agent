from typing import Literal
from pydantic import BaseModel, Field, StringConstraints
from typing import Annotated


class MarketSentiment(BaseModel):
    sentiment: Literal["Bullish", "Bearish", "Neutral"]
    confidence: Literal["Low", "Moderate", "High"]
    drivers: list[str] = Field(
        description="Top factors driving the market sentiment"
    )


class MarketRisk(BaseModel):
    risk_level: Literal["Low", "Medium", "High"]
    key_risks: list[str] = Field(
        description="Major risks and uncertainties"
    )
    watch_signal: str = Field(
        description="One important signal to monitor"
    )


class MarketNews(BaseModel):
    key_developments: list[str]
    etf_updates: list[str]
    regulatory_updates: list[str]
    market_data_summary: str
    

class ResearchReport(BaseModel):
    executive_summary: str
    market_outlook: str
    key_developments: list[str]
    sentiment_summary: str
    risk_summary: str
    watch_items: list[str]


class ResearchRequest(BaseModel):
    query: str


class ResearchFollowupRequest(BaseModel):
    question: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=600)]
    refresh: bool = False
