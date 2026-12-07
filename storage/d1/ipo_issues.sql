-- cupel-evidence, laid by hand: a D1-only table with no Supabase twin
-- (workers/ipos.py). Created by `python -m tools.d1_tables apply`.
-- One row per NSE issue (mainboard and SME), open, upcoming or listed within a
-- year. "subscription" is a JSON array of the book's top-level categories;
-- "financials" a JSON object of the restated figures the GMP tracker prints
-- (added 19 Nov 2026: ALTER TABLE "ipo_issues" ADD COLUMN "financials" TEXT);
-- "strengths" a JSON array of the RHP's competitive strengths as the tracker
-- prints them (added 20 Nov 2026: ALTER TABLE "ipo_issues" ADD COLUMN "strengths" TEXT);
-- "risk_factors" a JSON array of the headings of the RHP's Risk Factors chapter
-- (added 20 Nov 2026: ALTER TABLE "ipo_issues" ADD COLUMN "risk_factors" TEXT);
-- "website" the company's domain from the RHP's cover, "" when it names none, for its logo
-- before it lists (added 7 Dec 2026: ALTER TABLE "ipo_issues" ADD COLUMN "website" TEXT);
-- "issue_size" the whole offer in rupees, anchor portion included, as the GMP tracker prints it
-- (added 7 Dec 2026: ALTER TABLE "ipo_issues" ADD COLUMN "issue_size" REAL).
CREATE TABLE IF NOT EXISTS "ipo_issues" (
    "market" TEXT NOT NULL DEFAULT 'NSE',
    "symbol" TEXT NOT NULL,
    "company" TEXT,
    "board" TEXT,
    "open_date" TEXT,
    "close_date" TEXT,
    "listing_date" TEXT,
    "price_low" REAL,
    "price_high" REAL,
    "issue_price" REAL,
    "lot_size" INTEGER,
    "face_value" REAL,
    "book_shares" REAL,
    "registrar" TEXT,
    "rhp_url" TEXT,
    "detail_read" INTEGER,
    "subscription" TEXT,
    "subscription_total" REAL,
    "subscription_as_of" TEXT,
    "book_final" INTEGER,
    "listing_open" REAL,
    "listing_close" REAL,
    "listing_checked" INTEGER,
    "gmp" REAL,
    "gmp_pct" REAL,
    "gmp_peak" REAL,
    "gmp_as_of" TEXT,
    "financials" TEXT,
    "strengths" TEXT,
    "risk_factors" TEXT,
    "website" TEXT,
    "issue_size" REAL,
    PRIMARY KEY ("market", "symbol")
) WITHOUT ROWID;
