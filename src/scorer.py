"""
Deal scoring via Claude — cost and latency optimized.

Three things matter here, in order of impact:

1. Concurrency: listings are independent, so they're scored in parallel with
   a bounded thread pool instead of one request at a time. A 20-listing batch
   at ~1.5s/call is ~30s sequential vs ~5s at concurrency=6.

2. Prompt caching: the system prompt (rules, schema, scoring guide) is
   identical on every single call in every run. Marked with
   `cache_control: ephemeral` so Anthropic caches it server-side — repeat
   calls within the cache TTL pay a fraction of the input-token cost for
   that ~200-token block instead of re-billing it every time.

3. Bounded retries: a transient network/rate-limit error on one listing
   shouldn't silently drop that listing or crash the whole batch. Retries
   are capped (2 attempts, short backoff) so a genuinely broken listing
   fails fast instead of burning calls indefinitely.
"""

import json
import os
import time
from concurrent.futures import ThreadPoolExecutor
from typing import Optional

from anthropic import Anthropic, APIError, APIConnectionError, RateLimitError

from src.state import Listing, DealEvaluation
from src.rag import retrieve_similar_deals, format_comps_for_prompt

_client = Anthropic(api_key=os.environ.get("ANTHROPIC_API_KEY", ""))

# Tune to your Anthropic tier's rate limits — this is a safe default for
# most tiers without tripping 429s, while still cutting batch latency hard.
MAX_CONCURRENT_SCORING_CALLS = 6
MAX_RETRIES = 2
RETRY_BACKOFF_SECONDS = 1.5

_SYSTEM_PROMPT = """You are a used sports car deal evaluator for the Sri Lankan \
market, specialising in RWD sports cars (Toyota GT86/GR86, Nissan 370Z, Mazda \
MX-5). Given a listing, estimate fair market value, compute an ROI score, and \
flag any red flags mentioned or implied in the description (accident damage, \
engine issues, unclear ownership history, "as-is" sales, etc).

Respond ONLY with valid JSON matching this exact schema, no other text:
{
  "market_value_estimate_lkr": <number>,
  "roi_score": <number 0-100>,
  "verdict": "<strong_buy | watch | pass>",
  "reasoning": "<one or two sentences>",
  "red_flags": [<list of strings, empty list if none>]
}

Scoring guide: roi_score above 70 with no serious red flags = strong_buy.
40-70 = watch. Below 40 or serious red flags (accident damage, "as-is", \
engine warning lights) = pass regardless of price.

If comparable historical deals are provided below, weigh them when estimating
market value - real past deals are stronger evidence than general market
knowledge. If none are provided, fall back to your general knowledge of the
Sri Lankan used sports car market."""


def _score_one(listing: Listing, use_rag: bool = True) -> Optional[DealEvaluation]:
    """
    Score a single listing, with bounded retries. Returns None on final failure.

    use_rag=False skips comp retrieval (embedding + Supabase RPC round trip) -
    useful for eval/tests where you want to isolate scoring quality from
    retrieval, or when historical_deals hasn't been seeded yet.
    """
    comps_block = ""
    if use_rag:
        comps = retrieve_similar_deals(listing, k=3)
        comps_block = "\n\n" + format_comps_for_prompt(comps)

    user_prompt = (
        f"Title: {listing['title']}\n"
        f"Price: LKR {listing['price_lkr']:,.0f}\n"
        f"Year: {listing['year']}\n"
        f"Mileage: {listing['mileage_km']:,} km\n"
        f"Location: {listing['location']}\n"
        f"Description: {listing['raw_description']}"
        f"{comps_block}"
    )

    last_error = None
    for attempt in range(MAX_RETRIES + 1):
        try:
            response = _client.messages.create(
                model="claude-haiku-4-5-20251001",
                max_tokens=300,
                system=[
                    {
                        "type": "text",
                        "text": _SYSTEM_PROMPT,
                        "cache_control": {"type": "ephemeral"},
                    }
                ],
                messages=[{"role": "user", "content": user_prompt}],
            )

            raw_text = response.content[0].text.strip()
            if raw_text.startswith("```"):
                raw_text = raw_text.strip("`").removeprefix("json").strip()

            parsed = json.loads(raw_text)

            return DealEvaluation(
                listing_id=listing["listing_id"],
                market_value_estimate_lkr=parsed["market_value_estimate_lkr"],
                roi_score=parsed["roi_score"],
                verdict=parsed["verdict"],
                reasoning=parsed["reasoning"],
                red_flags=parsed["red_flags"],
            )

        except (RateLimitError, APIConnectionError, APIError) as e:
            last_error = e
            if attempt < MAX_RETRIES:
                time.sleep(RETRY_BACKOFF_SECONDS * (attempt + 1))
                continue
        except (json.JSONDecodeError, KeyError) as e:
            last_error = e
            break

    print(f"Scoring failed for {listing['listing_id']} after retries: {last_error}")
    return None


def score_listings_concurrently(
    listings: list[Listing], use_rag: bool = True
) -> list[Optional[DealEvaluation]]:
    """
    Score a batch of listings in parallel, bounded by MAX_CONCURRENT_SCORING_CALLS.

    Returns a list positionally aligned with `listings` — None at any index
    whose listing failed to score after retries.
    """
    if not listings:
        return []

    with ThreadPoolExecutor(max_workers=MAX_CONCURRENT_SCORING_CALLS) as pool:
        return list(pool.map(lambda l: _score_one(l, use_rag=use_rag), listings))
