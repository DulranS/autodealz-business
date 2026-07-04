-- Run this in your Supabase project's SQL editor before first run.
-- Dashboard: Project > SQL Editor > New query > paste > Run.

create table if not exists seen_listings (
    listing_id text primary key,
    source text not null,
    first_seen_at timestamptz default now()
);

-- Optional: index for querying by source (e.g. "how many riyasewana listings seen")
create index if not exists idx_seen_listings_source on seen_listings (source);
