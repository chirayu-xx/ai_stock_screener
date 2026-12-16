-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin
-- (workers/commitments.py). One company's commitments ledger after every call
-- applied to it, oldest first; "call_ids" says which calls those were, so a
-- call is applied once.
-- Created by `python -m tools.d1_tables apply`.
CREATE TABLE IF NOT EXISTS "commitment_ledgers" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "symbol" TEXT NOT NULL,
    "ledger" TEXT NOT NULL,
    "call_ids" TEXT NOT NULL,
    "call_dates" TEXT NOT NULL,
    "updated_at" TEXT NOT NULL,
    PRIMARY KEY ("market", "symbol")
) WITHOUT ROWID;
