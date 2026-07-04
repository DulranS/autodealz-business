"""
MCP server exposing AutoDealz's capabilities as tools other systems can call.

Rather than AutoDealz only running as a standalone scheduled job, this lets
any MCP-compatible client (Claude Desktop, another agent, an internal tool)
call into the deal-scoring pipeline directly - e.g. "score this listing I
just found" or "what similar deals have we seen before" - without needing
to know anything about LangGraph, Supabase, or the internals underneath.

Run: python -m src.mcp_server
Then point an MCP client (e.g. Claude Desktop's config) at this server.
"""

import json
import uuid

from mcp.server.fastmcp import FastMCP

from src.scorer import _score_one
from src.rag import retrieve_similar_deals, format_comps_for_prompt
from src.dedup_store import get_seen_ids

mcp = FastMCP("autodealz")


@mcp.tool()
def score_listing(
    title: str,
    price_lkr: float,
    year: int,
    mileage_km: int,
    location: str,
    description: str,
) -> str:
    """
    Score a used sports car listing: estimated fair value, ROI score,
    verdict (strong_buy/watch/pass), and any red flags in the description.
    """
    listing = {
        "listing_id": str(uuid.uuid4())[:16],
        "source": "mcp",
        "title": title,
        "price_lkr": price_lkr,
        "year": year,
        "mileage_km": mileage_km,
        "location": location,
        "raw_description": description,
        "url": "",
    }
    result = _score_one(listing)
    if result is None:
        return json.dumps({"error": "Scoring failed after retries."})
    return json.dumps(result, indent=2)


@mcp.tool()
def find_similar_deals(title: str, description: str, top_k: int = 3) -> str:
    """
    Retrieve the most similar historical deals for a given listing
    description, using vector similarity search over past closed deals.
    """
    fake_listing = {
        "listing_id": "query",
        "source": "mcp",
        "title": title,
        "raw_description": description,
        "price_lkr": 0,
        "year": 0,
        "mileage_km": 0,
        "location": "",
        "url": "",
    }
    comps = retrieve_similar_deals(fake_listing, k=top_k)
    return format_comps_for_prompt(comps)


@mcp.tool()
def check_duplicate(listing_ids: list[str]) -> str:
    """
    Check which of the given listing_ids have already been scored in a
    previous AutoDealz run (dedup lookup, same check used before every
    Claude call in the main pipeline).
    """
    seen = get_seen_ids(listing_ids)
    return json.dumps(
        {
            "checked": len(listing_ids),
            "already_seen": sorted(seen),
            "new": sorted(set(listing_ids) - seen),
        },
        indent=2,
    )


if __name__ == "__main__":
    mcp.run()
