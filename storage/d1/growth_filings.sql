-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin
-- (workers/growth_filings.py). One row per NSE filing that may say something of a
-- company's growth: an order, a plant, a business bought, a tie-up, or a press release
-- a model chose from its heading. Kept for good, where company_announcements, which the
-- site's feed reads, drops a filing after 180 days: a five-year order outlives that.
-- "items" is what the filing states (sentiment/growth_items.py), null until it is read and
-- [] when it announces nothing; those are dropped after 180 days. "queue" is what is
-- still to be done: "sort" the heading, "read" the filing, null when done; "tries" the
-- times that failed, so one that cannot be read never holds up the rest. "read_by" is
-- "form" (NSE's structured form, by code), a model, or the filing this one repeats.
-- Created by `python -m tools.d1_tables apply`.
CREATE TABLE IF NOT EXISTS "growth_filings" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "symbol" TEXT NOT NULL,
    "seq_id" TEXT NOT NULL,
    "announced_at" TEXT NOT NULL,
    "category" TEXT NOT NULL,
    "heading" TEXT NOT NULL,
    "url" TEXT NOT NULL,
    "queue" TEXT,
    "tries" INTEGER NOT NULL DEFAULT 0,
    "items" TEXT,
    "read_by" TEXT,
    "version" TEXT,
    "read_at" TEXT,
    PRIMARY KEY ("market", "symbol", "seq_id")
) WITHOUT ROWID;

-- What waits. "queue = ?" implies it is not null, so a bound parameter still uses this index.
CREATE INDEX IF NOT EXISTS "growth_filings_queue_idx"
    ON "growth_filings" ("market", "queue", "tries", "announced_at") WHERE "queue" IS NOT NULL;
-- The newest row taken in, and the prune: a range, never a scan.
CREATE INDEX IF NOT EXISTS "growth_filings_time_idx"
    ON "growth_filings" ("market", "announced_at");
