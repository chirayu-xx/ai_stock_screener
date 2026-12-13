-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin
-- (workers/announcements.py). Created by `python -m tools.d1_tables apply`.
-- One row per NSE announcement the classifier keeps (routine notices are not
-- stored), 180 days by announced_at. "category" is screener.announcements.CATEGORIES;
-- "direction" the impact: 1 positive, -1 negative, 0 neutral; "event" what happened
-- (screener.announcements.EVENTS, null where the category says it all). Written once: a rule
-- change applies to rows stored after it ("classifier_version").
CREATE TABLE IF NOT EXISTS "company_announcements" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "symbol" TEXT NOT NULL,
    "seq_id" TEXT NOT NULL,
    "announced_at" TEXT NOT NULL,
    "category" TEXT NOT NULL,
    "direction" INTEGER NOT NULL DEFAULT 0,
    "event" TEXT,
    "subject" TEXT NOT NULL,
    "summary" TEXT NOT NULL,
    "url" TEXT,
    "classifier_version" INTEGER NOT NULL,
    -- One line of what the filing says, for a positive or negative row (workers/announcement_details.py):
    -- null until read, "" when the filing says nothing more. Added 13 Dec 2026 by ALTER TABLE ADD COLUMN.
    "detail" TEXT,
    -- The figure it states, in crore (the top of a range), or null.
    "value_cr" REAL,
    PRIMARY KEY ("market", "symbol", "seq_id")
) WITHOUT ROWID;

-- The stock page's tab: one company's rows, newest first (/api/d1).
CREATE INDEX IF NOT EXISTS "company_announcements_symbol_idx"
    ON "company_announcements" ("market", "symbol", "announced_at");
-- The prune and the bell's read of the last week: a range, never a scan.
CREATE INDEX IF NOT EXISTS "company_announcements_time_idx"
    ON "company_announcements" ("market", "announced_at");
-- The rows still to describe (workers/announcement_details.py), newest first: a neutral row is stored
-- with "" and a described one gets its line, so only those waiting are in it and a run reads its dozen
-- (96 runs a day). A literal condition: SQLite ignores a partial index against a bound parameter.
CREATE INDEX IF NOT EXISTS "company_announcements_undescribed_idx"
    ON "company_announcements" ("market", "announced_at") WHERE "detail" IS NULL;
