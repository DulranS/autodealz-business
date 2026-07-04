"""
State schema for the AutoDealz agent graph.

This is the shared object every node in the graph reads from and writes to.
LangGraph passes this between nodes and merges partial updates automatically.
"""

from typing import TypedDict, Optional, List
from typing_extensions import NotRequired


class Listing(TypedDict):
    """A single scraped vehicle listing before scoring."""
    listing_id: str          # stable hash/id used for dedup
    source: str               # "riyasewana" | "ikman"
    title: str
    price_lkr: float
    year: int
    mileage_km: int
    location: str
    url: str
    raw_description: str


class DealEvaluation(TypedDict):
    """Structured output from the Claude scoring node."""
    listing_id: str
    market_value_estimate_lkr: float
    roi_score: float           # 0-100, higher = better deal
    verdict: str                # "strong_buy" | "watch" | "pass"
    reasoning: str
    red_flags: List[str]


class AgentState(TypedDict):
    """
    The full state threaded through the graph.

    LangGraph nodes receive this dict, return a partial dict of updates,
    and the framework merges it into the running state automatically.
    """
    raw_listings: List[Listing]
    new_listings: NotRequired[List[Listing]]        # after dedup filtering
    duplicate_count: NotRequired[int]
    evaluations: NotRequired[List[DealEvaluation]]
    deals_to_dispatch: NotRequired[List[DealEvaluation]]
    dispatched_count: NotRequired[int]
    errors: NotRequired[List[str]]
