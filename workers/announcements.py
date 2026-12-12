"""NSE announcements with their category and impact, into D1 and one R2 object.

Fed by the announcements feed ``workers.upcoming_events`` already reads each run
(``workers.nse_feeds``), so it costs no exchange call. Each record is read once by
``screener.announcements.classify``; routine notices are not stored. Nothing scores it.

* ``company_announcements``, a D1-only table (``storage/d1/company_announcements.sql``;
  the step sets ``TABLE_BACKEND_D1``): every kept row for 180 days, read one company at a
  time by the stock page's tab and a week at a time by the bell (``workers.market_events``).
  Rows are written once: a rule change applies to rows stored after it, and
  ``classifier_version`` says which rule read a row.
* ``live/NSE/announcements.json``: the positive and negative ones of the last
  ``OBJECT_DAYS``, for the Home card, the screener's filter and the Market page, so none reads D1.
  Each run merges its fresh rows into it; an absent one is rebuilt from the table.
* ``live/NSE/announcements-day/{YYYY-MM-DD}.json``: every kept one filed that India day, for the
  Market page's "All", which reads only the days its window covers (some 350 rows, ~16 KB, a day).
  Each run rebuilds the days its fresh rows fall on from the table, and any day of the last
  ``DAY_OBJECT_DAYS`` not yet written; ``announcements-days.json`` lists the days written, and
  a day past the window is removed.

A run that finds the table empty for its market (the first after it is laid) stores the
feed's whole window, ``nse_feeds.KEEP_DAYS``, so the pages open on two weeks, not two days.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from screener.announcements import CLASSIFIER_VERSION, NOT_STORED, classify, summary_text
from workers.company_documents import _announced_at
from workers.nse_feeds import KEEP_DAYS as FEED_DAYS

logger = logging.getLogger(__name__)

#: The tab shows six months; the screener's filter looks back at most 90 days.
RETENTION_DAYS = 180
#: Records newer than this are written each run; one already stored is left as it is.
FRESH_DAYS = 2
SUMMARY_CHARS = 500
#: The R2 object's window: the screener filter's longest.
OBJECT_DAYS = 90
#: The day objects' window (owner, 12 Dec 2026): "All" offers 1D, 7D and 30D.
DAY_OBJECT_DAYS = 30
DAYS_INDEX = "announcements-days"
IST = ZoneInfo("Asia/Kolkata")
TITLE_CHARS = 160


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
            "event": reading.event,
            "subject": str(record.get("desc") or "").strip()[:200],
            "summary": summary_text(record)[:SUMMARY_CHARS],
            "url": url if url.startswith("http") else None,
            "classifier_version": CLASSIFIER_VERSION,
        })
    return list(rows.values())


def object_row(row: dict[str, Any]) -> dict[str, Any]:
    """A stored row as the R2 object carries it: the filing's link, its title cut short."""
    return {
        "symbol": row["symbol"],
        "seq_id": row["seq_id"],
        "announced_at": row["announced_at"],
        "category": row["category"],
        "direction": int(row["direction"]),
        "event": row.get("event"),
        # The exchange's summary says what happened; the subject alone is often "Updates".
        "title": str(row.get("summary") or row.get("subject") or "")[:TITLE_CHARS],
        # The Market page's digest opens a stock's filings without a D1 read.
        "url": row.get("url"),
    }


def _instant(text: str) -> datetime:
    moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _newest_first(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda row: (_instant(row["announced_at"]), row["symbol"]), reverse=True)


def merged_object(kept: Iterable[dict[str, Any]], fresh: Iterable[dict[str, Any]], *, since: datetime) -> list[dict[str, Any]]:
    """The object's rows: kept and fresh directional rows since ``since``, once each, newest first."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for row in [*kept, *map(object_row, fresh)]:
        if int(row.get("direction") or 0) != 0 and _instant(row["announced_at"]) >= since:
            rows[(row["symbol"], row["seq_id"])] = row
    return _newest_first(rows.values())


def publish_object(repo, fresh: list[dict[str, Any]], *, now: datetime) -> int:
    """Merge the run's rows into the R2 object; an absent object is rebuilt from the table's last ``OBJECT_DAYS``."""
    since = now - timedelta(days=OBJECT_DAYS)
    kept = repo.announcements_object()
    if kept is None:
        kept = [object_row(row) for row in repo.recent_announcements(since.isoformat(timespec="seconds"))]
    rows = merged_object(kept, fresh, since=since)
    repo.put_announcements_object(rows)
    return len(rows)


def day_of(row: dict[str, Any]) -> str:
    """The India date a row was filed on: its day object's name."""
    return _instant(row["announced_at"]).astimezone(IST).date().isoformat()


def day_row(row: dict[str, Any]) -> dict[str, Any]:
    """A stored row as a day object carries it; its id is left out where it is the link (every archive filing)."""
    shown = object_row(row)
    if shown["seq_id"] == shown["url"]:
        del shown["seq_id"]
    return shown


def publish_days(repo, fresh: list[dict[str, Any]], *, now: datetime) -> int:
    """Rebuild from the table the day objects ``fresh`` falls on and those of the window not written; drop older ones."""
    today = now.astimezone(IST).date()
    # One day more than the window: 30 days back from now starts on the 31st date.
    window = [(today - timedelta(days=back)).isoformat() for back in range(DAY_OBJECT_DAYS + 1)]
    held = {row["day"] for row in repo.announcements_object(DAYS_INDEX) or []}
    wanted = ({day for day in window if day not in held} | {day_of(row) for row in fresh}) & set(window)
    written = held & set(window)
    if wanted:
        since = datetime.fromisoformat(min(wanted)).replace(tzinfo=IST)
        by_day: dict[str, list[dict[str, Any]]] = {day: [] for day in wanted}
        for row in repo.recent_announcements(since.isoformat(timespec="seconds"), every=True):
            if day_of(row) in by_day:
                by_day[day_of(row)].append(day_row(row))
        for day, rows in by_day.items():
            if repo.put_announcements_object(_newest_first(rows), f"announcements-day/{day}"):
                written.add(day)
    repo.put_announcements_object([{"day": day} for day in sorted(written, reverse=True)], DAYS_INDEX)
    gone = [f"announcements-day/{day}" for day in sorted(held - set(window))]
    # The 30-day object the day objects replaced (13 Dec 2026), removed by the run that first builds them.
    repo.remove_live_objects(gone if held else [*gone, "announcements-all"])
    return len(wanted)


def record(repo, announcements: list[dict[str, Any]], *, now: datetime, dry_run: bool = False) -> int:
    """Store the fresh announcements and drop those past retention; a failure warns and writes nothing."""
    if repo.market != "NSE":
        return 0
    try:
        universe = set(repo.snapshot_companies())
        if not universe:  # no list to keep to: write nothing rather than every symbol the exchange names
            logger.warning("Announcements not recorded: the universe is empty")
            return 0
        # An empty table is seeded with the feed's whole window; after that, the fresh days only.
        days = FRESH_DAYS if repo.has_rows("company_announcements") else FEED_DAYS
        rows = announcement_rows(announcements, since=now - timedelta(days=days), universe=universe)
        if dry_run:
            return 0
        if rows:
            repo.upsert_company_announcements(rows)
        repo.prune_company_announcements((now - timedelta(days=RETENTION_DAYS)).isoformat())
        shown = publish_object(repo, rows, now=now)
        days = publish_days(repo, rows, now=now)
        logger.info("Announcements: %d fresh rows written, %d in the R2 object, %d day objects rebuilt", len(rows), shown, days)
        return len(rows)
    except Exception as exc:  # noqa: BLE001 -- display evidence: never fail the step that fetched the announcements
        logger.warning("Announcements not recorded (%s). The D1 table is laid by `python -m tools.d1_tables apply`.", exc)
        return 0
