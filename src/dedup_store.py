"""
Deduplication store — Supabase backend.

Matches the original AutoDealz's Supabase-backed state management: checks
whether a listing was already scored before every LLM call, so re-runs don't
re-bill Claude for listings already evaluated.

Requires a `seen_listings` table in your Supabase project:

    create table seen_listings (
        listing_id text primary key,
        source text not null,
        first_seen_at timestamptz default now()
    );

Set SUPABASE_URL and SUPABASE_KEY (service role or anon key with insert/select
on this table) in your environment or .env file.
"""

import os
from functools import lru_cache
from typing import Set
from supabase import create_client, Client

TABLE_NAME = "seen_listings"


@lru_cache(maxsize=1)
def _get_client() -> Client:
    url = os.environ.get("SUPABASE_URL")
    key = os.environ.get("SUPABASE_KEY")
    if not url or not key:
        raise RuntimeError(
            "SUPABASE_URL and SUPABASE_KEY must be set. See .env.example."
        )
    return create_client(url, key)


def get_seen_ids(candidate_ids: list[str]) -> Set[str]:
    """
    Return the subset of candidate_ids already scored in a previous run.

    Deliberately scoped to just this run's ids via `WHERE listing_id IN (...)`
    rather than pulling the whole table — lookup cost stays flat as history
    grows, instead of scaling with total rows ever scored.
    """
    if not candidate_ids:
        return set()
    client = _get_client()
    response = (
        client.table(TABLE_NAME)
        .select("listing_id")
        .in_("listing_id", candidate_ids)
        .execute()
    )
    return {row["listing_id"] for row in response.data}


def mark_many_seen(listing_ids_and_sources: list[tuple[str, str]]) -> None:
    """Batch upsert — used after a scoring run to mark every processed listing."""
    if not listing_ids_and_sources:
        return
    client = _get_client()
    rows = [
        {"listing_id": lid, "source": source}
        for lid, source in listing_ids_and_sources
    ]
    client.table(TABLE_NAME).upsert(rows, on_conflict="listing_id").execute()
