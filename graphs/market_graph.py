#Workflows orchestration

from langgraph.graph import (StateGraph,START,END)

from langgraph.prebuilt import (ToolNode, tools_condition)
from langgraph.checkpoint.memory import MemorySaver

# Graph State
from state.market_state import MarketState
from services.workflow_trace import timed_node
# Nodes
from nodes.retriever_node import retriever_node
from nodes.tavily_node import tavily_node
from nodes.yfinance_node import yfinance_mode
from nodes.sentiment_node import sentiment_node
from nodes.news_node import news_agent_node
from nodes.risk_node import risk_agent_node
from nodes.memory_writer_node import memory_writer_node
from nodes.summary_node import summary_node
from nodes.memory_filter_node import memory_filter_node
from nodes.memory_compression_node import memory_compression_node
# Tools
from tools.market_tools import (search_tool, get_crypto_price, get_stock_price)
# ---------------------------------------------------
# TOOLS
# ---------------------------------------------------
tools = [search_tool, get_crypto_price, get_stock_price]
tool_node = ToolNode(tools=tools)
# ---------------------------------------------------
# GRAPH BUILDER
# ---------------------------------------------------
graph_builder = StateGraph(MarketState)

# ---------------------------------------------------
# ADD NODES
# ---------------------------------------------------
graph_builder.add_node("retriever", timed_node("retriever", retriever_node))
graph_builder.add_node("tavily", timed_node("tavily", tavily_node))
graph_builder.add_node("yfinance", timed_node("yfinance", yfinance_mode))

# graph_builder.add_node("tools", tool_node)
graph_builder.add_node("sentiment", timed_node("sentiment", sentiment_node))
graph_builder.add_node("news_agent", timed_node("news_agent", news_agent_node))
graph_builder.add_node("risk_agent", timed_node("risk_agent", risk_agent_node))
graph_builder.add_node("memory_writer", timed_node("memory_writer", memory_writer_node))
graph_builder.add_node("summary", timed_node("summary", summary_node))
graph_builder.add_node("memory_filter", timed_node("memory_filter", memory_filter_node))
graph_builder.add_node("memory_compression", timed_node("memory_compression", memory_compression_node))
# ---------------------------------------------------
# GRAPH FLOW
# ---------------------------------------------------
graph_builder.add_edge(START,"retriever")
graph_builder.add_edge(START,"tavily")
graph_builder.add_edge(START,"yfinance")

graph_builder.add_edge(
    ["retriever", "tavily", "yfinance"],
    "news_agent"
)
graph_builder.add_edge(
    ["retriever", "tavily", "yfinance"],
    "sentiment"
)
graph_builder.add_edge(
    ["retriever", "tavily", "yfinance"],
    "risk_agent"
)

graph_builder.add_edge(
    ["news_agent", "sentiment", "risk_agent"],
    "summary"
)

graph_builder.add_edge("summary", "memory_filter")
graph_builder.add_edge("memory_filter", "memory_compression")
graph_builder.add_edge("memory_compression","memory_writer" )
graph_builder.add_edge("memory_writer", END)
# ---------------------------------------------------
# MEMORY
# ---------------------------------------------------
memory = MemorySaver()

# ---------------------------------------------------
# COMPILE GRAPH
# ---------------------------------------------------
graph = graph_builder.compile(
    checkpointer=memory
)

# ---------------------------------------------------
# VISUALIZATION (run this file directly to preview the graph)
# ---------------------------------------------------

if __name__ == "__main__":
    print(graph.get_graph().draw_ascii())

    from IPython.display import Image, display

    display(Image(graph.get_graph().draw_mermaid_png()))