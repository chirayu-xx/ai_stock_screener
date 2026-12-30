"""Where each table lives in D1, and the tables whose D1 rows differ from Supabase's.

Shared by the backfill (``tools.d1_tables``) and the table backend
(``storage.d1_backend``), so a row is laid out the same way whichever writes it.
"""

from __future__ import annotations

import json
from functools import cache
from pathlib import Path
from typing import Any

#: Table -> D1 database, as docs/d1_migration_plan.md section 6 groups them.
TABLES: dict[str, str] = {
    **dict.fromkeys(
        (
            "concall_feed", "valuation_basis", "quarterly_filings", "financial_statements",
            "upcoming_events", "market_events", "new_listings", "universe_index",
            "market_breadth", "screener_runs", "screener_snapshot",
        ),
        "core",
    ),
    **dict.fromkeys(
        (
            "bulk_block_deals", "shareholding_patterns", "company_documents", "transcripts",
            "transcript_documents", "transcript_sentiments", "transcript_outlooks",
            "transcript_filings", "transcript_filing_documents", "estimate_history", "red_flag_snapshots", "fii_dii_flows", "ipo_issues",
            "company_announcements", "commitment_readings", "commitment_ledgers",
            "filing_details", "fact_readings", "bank_quality", "growth_filings",
        ),
        "evidence",
    ),
    "screener_history": "history",
}

SCHEMA_DIR = Path(__file__).resolve().parent / "d1"

#: Laid out by hand (Dwight, 14 Nov 2026): 156 columns pass D1's 100. Its real
#: columns are the file's; every other column goes into the "extra" JSON object,
#: and "payload" (in Storage since Oct 2026) is not carried.
HAND_LAID = {
    "screener_snapshot": SCHEMA_DIR / "screener_snapshot.sql",
    # D1 only: written there by its worker, never copied from Supabase (not in ORDER).
    "fii_dii_flows": SCHEMA_DIR / "market_flows.sql",
    "ipo_issues": SCHEMA_DIR / "ipo_issues.sql",
    "company_announcements": SCHEMA_DIR / "company_announcements.sql",
    "commitment_readings": SCHEMA_DIR / "commitment_readings.sql",
    "commitment_ledgers": SCHEMA_DIR / "commitment_ledgers.sql",
    "filing_details": SCHEMA_DIR / "filing_details.sql",
    "fact_readings": SCHEMA_DIR / "fact_readings.sql",
    "bank_quality": SCHEMA_DIR / "bank_quality.sql",
    "growth_filings": SCHEMA_DIR / "growth_filings.sql",
}
EXTRA_COLUMN = "extra"
SKIPPED_COLUMNS = {"screener_snapshot": {"payload"}}

#: D1 keeps only what the pages read of history; the full rows are archived in R2
#: (human, 14 Nov 2026: option a).
HISTORY_COLUMNS = (
    "market", "observed_on", "symbol", "company", "current_price", "volume", "stage",
    "investment_rank", "rating", "decision_score", "final_score", "fundamental_score",
    "technical_score", "advance_age_days", "market_cap",  # the Returns page's pick filters
)
COLUMNS: dict[str, tuple[str, ...]] = {"screener_history": HISTORY_COLUMNS}


@cache
def real_columns(table: str) -> tuple[str, ...]:
    """A hand-laid table's real columns, read from its CREATE TABLE."""
    body = HAND_LAID[table].read_text().split("CREATE TABLE", 1)[1].split(") WITHOUT ROWID", 1)[0]
    return tuple(line.split('"')[1] for line in body.splitlines() if line.startswith('    "'))


def packed(table: str) -> bool:
    """Whether the table keeps its overflow columns in one JSON "extra" column."""
    return table in HAND_LAID and EXTRA_COLUMN in real_columns(table)


def to_d1(table: str, row: dict[str, Any]) -> dict[str, Any]:
    """A Supabase row as its D1 table holds it."""
    if table in COLUMNS:
        return {key: value for key, value in row.items() if key in COLUMNS[table]}
    if not packed(table):
        return row
    real = set(real_columns(table)) - {EXTRA_COLUMN}
    skipped = SKIPPED_COLUMNS.get(table, set())
    extra = {key: value for key, value in row.items() if key not in real and key not in skipped}
    return {
        **{key: row[key] for key in real if key in row},
        EXTRA_COLUMN: json.dumps(extra, separators=(",", ":"), default=str),
    }
