-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin
-- (workers/company_facts.py). One reading of one call or investor deck: every
-- figure it states, with its quote, what it was converted to and, where it
-- failed a check, why ("held"). A company's series are folded from these rows
-- (screener/business_figures.py), so a better dictionary needs no new reading.
-- Keyed by symbol first: a company's documents are read together.
-- Created by `python -m tools.d1_tables apply`.
CREATE TABLE IF NOT EXISTS "fact_readings" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "symbol" TEXT NOT NULL,
    "source" TEXT NOT NULL,
    "source_id" TEXT NOT NULL,
    "filed_on" TEXT NOT NULL,
    "facts" TEXT NOT NULL,
    "model_name" TEXT NOT NULL,
    "prompt_version" TEXT NOT NULL,
    "completion_tokens" INTEGER,
    "cost_usd" REAL,
    "read_at" TEXT NOT NULL,
    PRIMARY KEY ("market", "symbol", "source", "source_id")
) WITHOUT ROWID;
