"""NSE announcements with their category, into ``company_announcements``.

Fed by the announcements feed ``workers.upcoming_events`` already reads each run
(``workers.nse_feeds``), so it costs no exchange call. Each record is read once by
``screener.announcements.classify`` and stored with its reading; routine notices are
not stored. The dashboard's Announcements tab reads the table by category, and the
screener's Events block (off unless ``ANNOUNCEMENT_SCORE_ENABLED``) reads the rows
with a direction. Rows are written once: a rule change applies to rows stored after
it, and ``classifier_version`` says which rule read a row.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import datetime, timedelta
from typing import Any

from screener.announcements import CLASSIFIER_VERSION, NOT_STORED, classify, summary_text
from workers.company_documents import _announced_at

logger = logging.getLogger(__name__)

#: Twice the signal's 90-day window; the tab shows the last six months.
RETENTION_DAYS = 180
#: Records newer than this are written each run; one already stored is left as it is.
FRESH_DAYS = 2
SUMMARY_CHARS = 500


def announcement_rows(records: Iterable[dict[str, Any]], *, since: datetime, universe: set[str]) -> list[dict[str, Any]]:
    """Classified rows for the records filed since ``since`` by companies in ``universe``, once each."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for record in records:
        symbol = str(record.get("symbol") or "").strip().upper()
        filed = _announced_at(record.get("an_dt"))
        url = str(record.get("attchmntFile") or "").strip()
        key = str(record.get("seq_id") or url).strip()
        if not (symbol and filed and key) or filed < since or symbol not in universe:
            continue
        reading = classify(record)
        if reading.category in NOT_STORED:
            continue
        rows.setdefault((symbol, key), {
            "symbol": symbol,
            "seq_id": key,
            "announced_at": filed.isoformat(),
            "category": reading.category,
            "direction": reading.direction,
            "weight": reading.weight,
            "amount_cr": reading.amount_cr,
            "subject": str(record.get("desc") or "").strip()[:200],
            "summary": summary_text(record)[:SUMMARY_CHARS],
            "url": url if url.startswith("http") else None,
            "classifier_version": CLASSIFIER_VERSION,
        })
    return list(rows.values())


def record(repo, announcements: list[dict[str, Any]], *, now: datetime, dry_run: bool = False) -> int:
    """Store the fresh announcements and drop those past retention; a failure warns and writes nothing."""
    if repo.market != "NSE":
        return 0
    try:
        universe = set(repo.snapshot_companies())
        if not universe:  # no list to keep to: write nothing rather than every symbol the exchange names
            logger.warning("Announcements not recorded: the universe is empty")
            return 0
        rows = announcement_rows(announcements, since=now - timedelta(days=FRESH_DAYS), universe=universe)
        if dry_run:
            return 0
        if rows:
            repo.upsert_company_announcements(rows)
        repo.prune_company_announcements((now - timedelta(days=RETENTION_DAYS)).isoformat())
        return len(rows)
    except Exception as exc:  # noqa: BLE001 -- display evidence: never fail the step that fetched the announcements
        logger.warning("Announcements not recorded (%s). Apply storage/company_announcements_schema.sql.", exc)
        return 0
