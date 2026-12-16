-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin
-- (workers/commitments.py). One model reading of one filed call: the
-- commitments and highlights it found, quotes checked against the transcript.
-- Created by `python -m tools.d1_tables apply`.
CREATE TABLE IF NOT EXISTS "commitment_readings" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "transcript_id" INTEGER NOT NULL,
    "symbol" TEXT NOT NULL,
    "call_date" TEXT NOT NULL,
    "model_name" TEXT NOT NULL,
    "prompt_version" TEXT NOT NULL,
    "commitments" TEXT NOT NULL,
    "highlights" TEXT NOT NULL,
    "quotes_not_found" INTEGER NOT NULL DEFAULT 0,
    "prompt_tokens" INTEGER,
    "completion_tokens" INTEGER,
    "cost_usd" REAL,
    "read_at" TEXT NOT NULL,
    PRIMARY KEY ("market", "transcript_id")
) WITHOUT ROWID;
