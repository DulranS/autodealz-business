"""
RAG: retrieve similar historical deals to ground Claude's market-value estimate.

Without this, the scorer relies entirely on Claude's parametric knowledge of
Sri Lankan used-car pricing, which is generic and not grounded in your actual
deal history. This module embeds each new listing (local, free, no API cost -
sentence-transformers, not a paid embeddings API) and retrieves the top-k
most similar past deals from Supabase (pgvector), which get injected into the
scoring prompt as concrete comps.

Retrieval quality is what actually matters here, not just "RAG exists" - see
`retrieval_precision_at_k` in eval.py, which measures whether retrieved comps
are actually relevant (same model family / price band) against a labeled set.
"""

import os
from functools import lru_cache

from sentence_transformers import SentenceTransformer

from src.dedup_store import _get_client
from src.state import Listing

_MODEL_NAME = "all-MiniLM-L6-v2"  # 384-dim, fast, free, runs locally


@lru_cache(maxsize=1)
def _get_embedder() -> SentenceTransformer:
    """Loaded once per process - model load is the expensive part, not inference."""
    return SentenceTransformer(_MODEL_NAME)


def embed_text(text: str) -> list[float]:
    embedder = _get_embedder()
    return embedder.encode(text, normalize_embeddings=True).tolist()


def retrieve_similar_deals(listing: Listing, k: int = 3) -> list[dict]:
    """
    Return the top-k most similar historical deals for a listing, via
    Supabase's pgvector cosine similarity RPC.

    Returns [] gracefully if historical_deals is empty or unreachable -
    RAG should degrade to "no comps available", not break the pipeline.
    """
    query_text = f"{listing['title']} {listing['raw_description']}"
    query_embedding = embed_text(query_text)

    try:
        client = _get_client()
        resp = client.rpc(
            "match_historical_deals",
            {"query_embedding": query_embedding, "match_count": k},
        ).execute()
        return resp.data or []
    except Exception as e:
        print(f"RAG retrieval failed, continuing without comps: {e}")
        return []


def format_comps_for_prompt(comps: list[dict]) -> str:
    """Render retrieved comps as a short context block for the scoring prompt."""
    if not comps:
        return "No comparable historical deals available."

    lines = ["Comparable past deals (most similar first):"]
    for c in comps:
        outcome = f", outcome: {c['final_verdict']}" if c.get("final_verdict") else ""
        lines.append(
            f"- {c['title']} | LKR {c['price_lkr']:,.0f} | {c['year']} | "
            f"{c['mileage_km']:,} km | similarity {c['similarity']:.2f}{outcome}"
        )
    return "\n".join(lines)


def seed_historical_deal(
    title: str,
    price_lkr: float,
    year: int,
    mileage_km: int,
    final_verdict: str = "",
    notes: str = "",
) -> None:
    """
    Add a real closed deal to the historical_deals table with its embedding.
    Call this after a deal actually closes, to grow the comp set over time -
    the RAG layer gets more useful the more real deals feed back into it.
    """
    embedding = embed_text(f"{title}")
    client = _get_client()
    client.table("historical_deals").insert(
        {
            "title": title,
            "price_lkr": price_lkr,
            "year": year,
            "mileage_km": mileage_km,
            "final_verdict": final_verdict,
            "notes": notes,
            "embedding": embedding,
        }
    ).execute()
