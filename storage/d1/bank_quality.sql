-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin (workers/bank_quality.py).
-- One row for each of a bank's stored results filings: bad loans, return on assets, capital and the
-- balances behind them, read from the filing (screener/bank_quality.py), no model.
-- Ratios are fractions (0.0061 is 0.61%), null where left blank or contradicted by the filing's own amounts;
-- amounts are rupees. nim_calc, credit_cost and roa_calc are worked out, a year's rate, on balances
-- interpolated between the half-yearly balance sheets: a trend, not the bank's own stated figure.
CREATE TABLE IF NOT EXISTS "bank_quality" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "symbol" TEXT NOT NULL,
    "period_end" TEXT NOT NULL,
    "is_consolidated" INTEGER NOT NULL,
    "gnpa" REAL,
    "nnpa" REAL,
    "gnpa_amount" REAL,
    "nnpa_amount" REAL,
    "roa" REAL,
    "cet1" REAL,
    "nim_calc" REAL,
    "credit_cost" REAL,
    "roa_calc" REAL,
    "interest_earned" REAL,
    "interest_expended" REAL,
    "other_income" REAL,
    "operating_profit" REAL,
    "provisions" REAL,
    "net_profit" REAL,
    "advances" REAL,
    "deposits" REAL,
    "investments" REAL,
    "cash" REAL,
    "total_assets" REAL,
    "borrowings" REAL,
    "capital" REAL,
    "reserves" REAL,
    "document_url" TEXT NOT NULL,
    PRIMARY KEY ("market", "symbol", "period_end", "is_consolidated")
) WITHOUT ROWID;
