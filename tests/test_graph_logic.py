"""
Verifies the graph's routing/dedup/dispatch logic end-to-end using a fake
Supabase store and a fake scorer, so this runs in CI without live
ANTHROPIC_API_KEY / SUPABASE credentials.
"""

import os
import sys
from unittest.mock import patch

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

from src.graph import build_graph
from src.scraper import fetch_listings

# ---- Fake in-memory Supabase dedup store (no network needed for tests) ----
_fake_seen: set[str] = set()


def fake_get_seen_ids(candidate_ids):
    return {cid for cid in candidate_ids if cid in _fake_seen}


def fake_mark_many_seen(ids_and_sources):
    for lid, _src in ids_and_sources:
        _fake_seen.add(lid)


# ---- Fake Claude scorer (no network / API key needed for tests) ----
FAKE_SCORES = {
    0: {"market_value_estimate_lkr": 12500000, "roi_score": 78, "verdict": "strong_buy",
        "reasoning": "Clean GT86 below market with full history.", "red_flags": []},
    1: {"market_value_estimate_lkr": 16000000, "roi_score": 65, "verdict": "watch",
        "reasoning": "Fair price, unregistered import adds paperwork risk.", "red_flags": ["unregistered import"]},
    2: {"market_value_estimate_lkr": 9500000, "roi_score": 45, "verdict": "watch",
        "reasoning": "Slightly below market but AC and cosmetic issues.", "red_flags": ["AC needs regassing"]},
    3: {"market_value_estimate_lkr": 8000000, "roi_score": 15, "verdict": "pass",
        "reasoning": "Accident damage and engine warning light are serious risk.",
        "red_flags": ["front bumper damage", "engine light on", "as-is sale"]},
}


def fake_score_listings_concurrently(listings):
    from src.state import DealEvaluation
    titles = [l["title"] for l in fetch_listings()]
    results = []
    for listing in listings:
        idx = titles.index(listing["title"])
        fake = FAKE_SCORES[idx]
        results.append(DealEvaluation(listing_id=listing["listing_id"], **fake))
    return results


def test_full_run():
    with patch("src.graph.get_seen_ids", side_effect=fake_get_seen_ids), \
         patch("src.graph.mark_many_seen", side_effect=fake_mark_many_seen), \
         patch("src.graph.score_listings_concurrently", side_effect=fake_score_listings_concurrently):

        app = build_graph()
        result = app.invoke({"raw_listings": []})

        assert result["duplicate_count"] == 0
        assert len(result["evaluations"]) == 4
        # strong_buy (78) and watch (65) clear the 60 threshold; 45 and 15 don't
        assert result["dispatched_count"] == 2
        print("Run 1 PASSED:", result)

        # Second run: everything now in the fake seen-set, graph should short-circuit
        result2 = app.invoke({"raw_listings": []})
        assert result2["duplicate_count"] == 4
        assert result2.get("evaluations", []) == []
        print("Run 2 PASSED (dedup skip confirmed, zero extra Claude calls):", result2)


if __name__ == "__main__":
    test_full_run()
    print("\nAll tests passed.")
