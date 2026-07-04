-- Run this in your Supabase project's SQL editor before first run.
-- Dashboard: Project > SQL Editor > New query > paste > Run.

create table if not exists seen_listings (
    listing_id text primary key,
    source text not null,
    first_seen_at timestamptz default now()
);

-- Optional: index for querying by source (e.g. "how many riyasewana listings seen")
create index if not exists idx_seen_listings_source on seen_listings (source);

-- RAG: historical deals with embeddings, for grounding market-value estimates
-- in real past comps instead of relying purely on the model's parametric
-- knowledge of the Sri Lankan used-car market.
create extension if not exists vector;

create table if not exists historical_deals (
    id bigint generated always as identity primary key,
    title text not null,
    price_lkr numeric not null,
    year int not null,
    mileage_km int not null,
    final_verdict text,          -- what the deal actually turned out to be, if known
    notes text,
    embedding vector(384)        -- all-MiniLM-L6-v2 output dimension
);

create index if not exists idx_historical_deals_embedding
    on historical_deals using ivfflat (embedding vector_cosine_ops)
    with (lists = 100);

-- RPC function for similarity search, called via supabase-py's .rpc()
create or replace function match_historical_deals(
    query_embedding vector(384),
    match_count int default 3
)
returns table (
    id bigint,
    title text,
    price_lkr numeric,
    year int,
    mileage_km int,
    final_verdict text,
    notes text,
    similarity float
)
language sql stable
as $$
    select
        id, title, price_lkr, year, mileage_km, final_verdict, notes,
        1 - (embedding <=> query_embedding) as similarity
    from historical_deals
    order by embedding <=> query_embedding
    limit match_count;
$$;
