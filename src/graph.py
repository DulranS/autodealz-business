"""
AutoDealz agent graph.

    fetch_listings -> dedup_filter -> [no new listings]---> END
                                    -> score_deals -> route_deals -> dispatch_deals -> END
                                                                   -> [nothing above threshold] -> END

This is the LangGraph rebuild of AutoDealz's original Make.com scenario:
scrape -> dedupe (cost control, skip listings already scored) -> score each
new listing with Claude -> only dispatch deals that clear the ROI bar -> post
to Discord. Same business logic as the original, expressed as an explicit,
inspectable state graph instead of a no-code automation chain.
"""

from langgraph.graph import StateGraph, END

from src.state import AgentState
from src.scraper import fetch_listings
from src.dedup_store import get_seen_ids, mark_many_seen
from src.scorer import score_listings_concurrently
from src.dispatcher import format_deal_message, dispatch

ROI_DISPATCH_THRESHOLD = 60  # only strong_buy / high-watch deals get posted


def node_fetch_listings(state: AgentState) -> dict:
    """Entry node: pull current listings from configured sources."""
    listings = fetch_listings()
    return {"raw_listings": listings}


def node_dedup_filter(state: AgentState) -> dict:
    """Drop listings we've already scored in a previous run (cost control)."""
    raw = state["raw_listings"]
    seen_ids = get_seen_ids([l["listing_id"] for l in raw])

    new_listings = [l for l in raw if l["listing_id"] not in seen_ids]
    duplicate_count = len(raw) - len(new_listings)

    return {
        "new_listings": new_listings,
        "duplicate_count": duplicate_count,
    }


def route_after_dedup(state: AgentState) -> str:
    """Conditional edge: skip straight to END if nothing new to score."""
    return "score_deals" if state["new_listings"] else "__end__"


def node_score_deals(state: AgentState) -> dict:
    """
    Score every new listing with Claude.

    Scoring runs with bounded concurrency (see scorer.py) rather than one
    request at a time — latency scales with batch size / concurrency limit
    instead of batch size * per-call latency, which matters once a scrape
    returns dozens of new listings instead of four.
    """
    listings = state["new_listings"]
    results = score_listings_concurrently(listings)

    evaluations = [r for r in results if r is not None]
    errors = [
        f"{listing['listing_id']}: scoring failed"
        for listing, r in zip(listings, results)
        if r is None
    ]

    # Mark every attempted listing seen regardless of success, so a listing
    # that fails to parse doesn't get retried (and re-billed) on every run.
    seen_updates = [(l["listing_id"], l["source"]) for l in listings]
    mark_many_seen(seen_updates)

    return {"evaluations": evaluations, "errors": errors}


def node_route_deals(state: AgentState) -> dict:
    """Filter evaluations down to the ones worth dispatching."""
    deals_to_dispatch = [
        e for e in state["evaluations"]
        if e["roi_score"] >= ROI_DISPATCH_THRESHOLD and e["verdict"] != "pass"
    ]
    return {"deals_to_dispatch": deals_to_dispatch}


def route_after_scoring(state: AgentState) -> str:
    """Conditional edge: only hit the dispatch node if something cleared the bar."""
    return "dispatch_deals" if state.get("deals_to_dispatch") else "__end__"


def node_dispatch_deals(state: AgentState) -> dict:
    """Post qualifying deals to Discord."""
    listings_by_id = {l["listing_id"]: l for l in state["new_listings"]}
    sent = 0

    for evaluation in state["deals_to_dispatch"]:
        listing = listings_by_id[evaluation["listing_id"]]
        message = format_deal_message(evaluation, listing)
        if dispatch(message):
            sent += 1

    return {"dispatched_count": sent}


def build_graph():
    graph = StateGraph(AgentState)

    graph.add_node("fetch_listings", node_fetch_listings)
    graph.add_node("dedup_filter", node_dedup_filter)
    graph.add_node("score_deals", node_score_deals)
    graph.add_node("route_deals", node_route_deals)
    graph.add_node("dispatch_deals", node_dispatch_deals)

    graph.set_entry_point("fetch_listings")
    graph.add_edge("fetch_listings", "dedup_filter")

    graph.add_conditional_edges(
        "dedup_filter",
        route_after_dedup,
        {"score_deals": "score_deals", "__end__": END},
    )

    graph.add_edge("score_deals", "route_deals")

    graph.add_conditional_edges(
        "route_deals",
        route_after_scoring,
        {"dispatch_deals": "dispatch_deals", "__end__": END},
    )

    graph.add_edge("dispatch_deals", END)

    return graph.compile()


if __name__ == "__main__":
    app = build_graph()
    final_state = app.invoke({"raw_listings": []})

    print(f"\nDuplicates skipped: {final_state.get('duplicate_count', 0)}")
    print(f"Listings scored:    {len(final_state.get('evaluations', []))}")
    print(f"Deals dispatched:   {final_state.get('dispatched_count', 0)}")
    if final_state.get("errors"):
        print(f"Errors:             {final_state['errors']}")
