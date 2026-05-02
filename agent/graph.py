"""
LangGraph StateGraph definition — the Cronisphere agent pipeline.
5 nodes: intake → fetch_news → generate_copy → generate_images → post_instagram
"""

from __future__ import annotations
from langgraph.graph import StateGraph, START, END
from agent.state import AgentState
from agent.nodes.intake import intake
from agent.nodes.fetch_news import fetch_news
from agent.nodes.generate_copy import generate_copy
from agent.nodes.generate_images import generate_images
from agent.nodes.post_instagram import post_instagram


def build_graph(fast_mode: bool = False):
    """
    Build and compile the Cronisphere LangGraph.

    Args:
        fast_mode: If True, use sdxl-turbo for faster (lower quality) images.

    Returns:
        Compiled LangGraph runnable.
    """
    builder = StateGraph(AgentState)

    # ── Register all 5 nodes ──────────────────────────────────────────────────
    builder.add_node("intake", intake)
    builder.add_node("fetch_news", fetch_news)
    builder.add_node("generate_copy", generate_copy)
    builder.add_node("generate_images", generate_images)
    builder.add_node("post_instagram", post_instagram)

    # ── Sequential edges ──────────────────────────────────────────────────────
    builder.add_edge(START, "intake")
    builder.add_edge("intake", "fetch_news")
    builder.add_edge("fetch_news", "generate_copy")
    builder.add_edge("generate_copy", "generate_images")
    builder.add_edge("generate_images", "post_instagram")
    builder.add_edge("post_instagram", END)

    return builder.compile()
