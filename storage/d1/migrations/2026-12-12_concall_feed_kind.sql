-- cupel-core, by hand, once, before the code that writes `kind` runs (12 Dec 2026).
--
-- concall_feed's key gains `kind` (earnings | investor). SQLite cannot change a
-- primary key in place, so the table is rebuilt in core.sql's new layout and its
-- rows copied as earnings calls: every row before this was one. Copying keeps
-- each call's held date, which the worker reads back (concall_call_dates) and
-- could not rebuild once a recording's transcript is gone.
--
--   cd dashboard && npx wrangler d1 execute cupel-core --remote \
--     --file ../storage/d1/migrations/2026-12-12_concall_feed_kind.sql
--
-- A second run fails on the first statement ("duplicate column name: kind")
-- and changes nothing.

ALTER TABLE "concall_feed" ADD COLUMN "kind" TEXT;
ALTER TABLE "concall_feed" RENAME TO "concall_feed_old";

CREATE TABLE "concall_feed" (
    "market" TEXT NOT NULL,
    "symbol" TEXT NOT NULL,
    "quarter" TEXT NOT NULL,
    "company" TEXT,
    "call_date" TEXT NOT NULL,
    "source" TEXT NOT NULL,
    "tone_score" REAL,
    "tone_percentile" REAL,
    "guidance_direction" TEXT,
    "outlook_score" REAL,
    "highlights" TEXT NOT NULL,
    "updated_at" TEXT NOT NULL DEFAULT (strftime('%Y-%m-%dT%H:%M:%S+00:00', 'now')),
    "management_stance" TEXT,
    "management_stance_quote" TEXT,
    "outlook_detail" TEXT,
    "stored_at" TEXT,
    "kind" TEXT NOT NULL DEFAULT 'earnings',
    PRIMARY KEY ("market", "symbol", "quarter", "kind")
) WITHOUT ROWID;

INSERT INTO "concall_feed" (
    "market", "symbol", "quarter", "company", "call_date", "source", "tone_score", "tone_percentile",
    "guidance_direction", "outlook_score", "highlights", "updated_at", "management_stance",
    "management_stance_quote", "outlook_detail", "stored_at", "kind"
)
SELECT
    "market", "symbol", "quarter", "company", "call_date", "source", "tone_score", "tone_percentile",
    "guidance_direction", "outlook_score", "highlights", "updated_at", "management_stance",
    "management_stance_quote", "outlook_detail", "stored_at", 'earnings'
FROM "concall_feed_old";

DROP TABLE "concall_feed_old";

CREATE INDEX IF NOT EXISTS "concall_feed_call_date_idx" ON "concall_feed" ("market", "call_date");
