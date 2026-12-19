-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin
-- (screener/filing_details.py). What a results filing states beside its income
-- statement: the segment table and, every half year, the
-- balance sheet, as JSON in rupees. One row for each quarterly_filings row but an
-- insurer's; kept apart from it because the dashboard reads that table's lines whole.
-- document_url is the filing it was read from: a revision's differs, and is read again.
-- Created by `python -m tools.d1_tables apply`.
CREATE TABLE IF NOT EXISTS "filing_details" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "symbol" TEXT NOT NULL,
    "period_end" TEXT NOT NULL,
    "is_consolidated" INTEGER NOT NULL,
    "document_url" TEXT NOT NULL,
    "period_days" INTEGER,
    "segments" TEXT,
    "balance" TEXT,
    "parser_version" INTEGER NOT NULL,
    "parsed_at" TEXT NOT NULL,
    PRIMARY KEY ("market", "symbol", "period_end", "is_consolidated")
) WITHOUT ROWID;
