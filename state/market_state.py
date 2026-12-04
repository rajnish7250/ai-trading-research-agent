#market_state.py

from typing_extensions import TypedDict, Annotated
from langgraph.graph.message import add_messages
from state.schemas import (
    MarketSentiment,
    MarketRisk,
    MarketNews,
    ResearchReport
)

class MarketState(TypedDict):
    
    # Authenticated user identity
    user_id: str
    # Conversation messages
    messages: Annotated[list, add_messages]
    # Structured Sentiment output
    
    # For tavily
    market_news: str
    news_articles: list[dict[str, str]]
    news_evidence: str
    comparison_recent_news: str
    comparison_articles: dict[str, list[dict[str, str]]]
    market_price_data: str
    comparison_prices: list[dict[str, str | float]]
    price_conversion: dict[str, str] | None
    
    #News analysis output
    news_summary: MarketNews | None
    # sentiment:
    sentiment: MarketSentiment | None
    #Risk analysis output
    risk_analysis: MarketRisk | None
    #Retrieved RAG memory
    retrieved_context: str

    #Research Summary
    research_summary: ResearchReport | None 
    
    memory_text: str
    #Compressed, durable-only memory
    memory_summary: str 
    
    
    #Final response
    final_response: str   
    #Memory Status
    memory_saved: bool
    #Memory Filtering
    memory_approved: bool
    