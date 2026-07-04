# AutoDealz Agent — LangGraph Rebuild

An agentic deal-sourcing pipeline for used sports car listings, built as an
explicit [LangGraph](https://github.com/langchain-ai/langgraph) state graph:
scrape → deduplicate → evaluate with Claude → route by ROI score → dispatch
qualifying deals to Discord.

This is a code-first rebuild of an earlier Make.com automation
([AutoDealz](https://github.com/dulransam)), reimplemented with explicit
orchestration, typed state, conditional routing, and cost-control dedup —
instead of a no-code scenario chain.

## Architecture

```
fetch_listings
      │
      ▼
dedup_filter ──────[no new listings]──────► END
      │
      ▼ (new listings only)
score_deals  (retrieve similar past deals → Claude evaluates: fair value,
              ROI score, red flags, grounded in real comps)
      │
      ▼
route_deals ───[nothing clears ROI threshold]───► END
      │
      ▼ (deals ≥ 60 ROI score)
dispatch_deals  (post structured summary to Discord)
      │
      ▼
     END
```

Each node is a plain Python function that reads and returns partial updates
to a typed `AgentState`. LangGraph merges the updates and handles the
conditional branching — the graph structure above is defined explicitly in
[`src/graph.py`](src/graph.py), not implied by a chain of no-code modules.

## Why this exists

The original AutoDealz proved the business logic works: deduplicate before
every LLM call to control cost, score listings against a fair-value model,
only surface deals worth acting on. This version keeps that logic but moves
the orchestration into code, so the reasoning and routing are inspectable,
testable, and version-controlled — not hidden inside a visual automation
builder.

## RAG — grounding estimates in real comps

Without retrieval, the scorer estimates market value purely from Claude's
general knowledge of the Sri Lankan used-car market — generic, not grounded
in your actual deal history. `src/rag.py` embeds each new listing locally
(`sentence-transformers`, free, no API cost) and retrieves the top-k most
similar past deals from `historical_deals` in Supabase (pgvector cosine
similarity), which get injected into the scoring prompt as concrete
comparables.

Retrieval degrades gracefully — if `historical_deals` is empty or Supabase
is unreachable, scoring falls back to Claude's general knowledge rather than
failing the whole pipeline. Seed real closed deals over time via
`seed_historical_deal()` in the same module; retrieval quality improves as
the comp set grows.

## Eval — measuring accuracy, not just uptime

`src/eval.py` runs the scorer against a small labeled dataset
(`tests/eval_dataset.json`) and reports what actually matters for an LLM
pipeline, which error logging alone doesn't catch:

- **Verdict accuracy** — did strong_buy/watch/pass match the expected label
- **ROI bound compliance** — did the numeric score land in the expected range
- **Red-flag recall** — were the flags a human would expect actually surfaced
- **Latency** (p50/max) — so a slower model swap is visible before it ships

```bash
python -m src.eval
```

Exits non-zero if accuracy drops below 0.8 — usable as a CI gate so a prompt
or model change that quietly degrades quality gets caught before it reaches
production, not after.

## MCP server

`src/mcp_server.py` exposes the pipeline's capabilities as MCP tools, so any
MCP-compatible client can call into deal-scoring directly without knowing
anything about LangGraph or Supabase underneath:

- `score_listing` — score a single listing on demand
- `find_similar_deals` — retrieve comps for a given description
- `check_duplicate` — check which listing ids have already been scored

```bash
python -m src.mcp_server
```

Point an MCP client (e.g. Claude Desktop's config) at this server to call
these tools directly from a chat interface.

## Cost & performance

- **Dedup lookup is scoped, not a full-table scan.** `get_seen_ids()` queries
  `WHERE listing_id IN (...)` against just the current batch's ids — lookup
  cost stays flat as the seen-listings table grows into the thousands,
  instead of pulling every row ever recorded on every run.
- **Scoring runs concurrently, bounded.** New listings are scored in
  parallel (`ThreadPoolExecutor`, default 6 workers) instead of one Claude
  call at a time — a 20-listing batch takes roughly as long as ~4 sequential
  calls, not 20.
- **Prompt caching on the system prompt.** The scoring rules/schema are
  identical on every call, marked `cache_control: ephemeral` so repeat calls
  bill a fraction of the input tokens for that block instead of re-paying
  for it on every request.
- **Bounded retries, not infinite ones.** Transient API/network errors get
  2 retries with backoff; malformed model output fails fast instead of
  retrying a prompt that will keep failing the same way.
- **Batch upserts, not per-row writes.** `mark_many_seen()` writes a run's
  entire results to Supabase in one round trip.
- **Local embeddings, not a paid embeddings API.** RAG retrieval uses
  `sentence-transformers` running on-device — no per-call cost or extra
  API dependency for the comp-lookup step.
- **Retrieval degrades gracefully.** If Supabase or `historical_deals` is
  unavailable, scoring proceeds without comps rather than failing the run —
  RAG is an enhancement to accuracy, not a hard dependency for uptime.

## Running it

1. Create a free project at [supabase.com](https://supabase.com)
2. Run `supabase_schema.sql` in the Supabase SQL editor — creates the
   `seen_listings` dedup table, the `historical_deals` table with pgvector,
   and the `match_historical_deals` similarity search function
3. Install and configure:

```bash
pip install -r requirements.txt
cp .env.example .env    # add ANTHROPIC_API_KEY, SUPABASE_URL, SUPABASE_KEY
python -m src.graph
```

Without a `DISCORD_WEBHOOK_URL` set, dispatched deals print to the console
instead of posting — the graph runs end-to-end with zero external services
required beyond the Anthropic API.

Sample listings are provided in `src/scraper.py` so the project runs
standalone. Swap `fetch_listings()` for a real riyasewana.com/ikman.lk
scraper to go live — every downstream node is unchanged.

## Testing without live services

`tests/test_graph_logic.py` verifies the graph's dedup, conditional routing,
and dispatch-threshold logic using a mocked scorer and an in-memory fake
dedup store, so CI doesn't need a live Anthropic key or Supabase project to
confirm the orchestration is correct:

```bash
python tests/test_graph_logic.py
```

## Stack

- **LangGraph** — state graph orchestration, conditional edges
- **Claude (Anthropic API)** — structured deal evaluation
- **Supabase (Postgres + pgvector)** — dedup store, and RAG comp storage/retrieval
- **sentence-transformers** — local embeddings for RAG (no per-call API cost)
- **MCP** — exposes scoring/retrieval/dedup as tools for other clients
- **Discord webhooks** — deal delivery

## Project structure

```
src/
  state.py       # typed state schema (Listing, DealEvaluation, AgentState)
  scraper.py      # listing source (sample data + live-scraper seam)
  dedup_store.py  # Supabase dedup layer
  rag.py          # embedding + historical-deal retrieval (pgvector)
  scorer.py       # Claude-based deal evaluation, RAG-grounded
  eval.py         # accuracy/latency evaluation harness
  mcp_server.py   # MCP tools: score_listing, find_similar_deals, check_duplicate
  dispatcher.py   # Discord webhook delivery
  graph.py        # graph wiring — nodes, conditional edges, entry point
tests/
  test_graph_logic.py
  eval_dataset.json     # labeled cases used by src/eval.py
supabase_schema.sql  # run once in your Supabase project before first use
```
