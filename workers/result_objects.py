"""The Results pages' data as R2 objects, one pair per quarter end.

``live/{market}/results/{quarter end}.json`` is who reported that quarter, newest
announcement first; ``live/{market}/results-lines/{quarter end}.json`` is every filing's
figures. A card needs the lines of three quarters (its own, the one before, the year-ago
one) and the Analysis tab those of up to twelve, so a quarter's figures are stored once.

Written from ``quarterly_filings`` by the jobs that write that table, so no page view reads
it: an incremental run rewrites only the quarters it stored a filing for, the daily full run
every one. Rows are arrays in ``fields`` order. Display evidence; nothing scores from it.
"""

from __future__ import annotations

import calendar
import logging
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any

logger = logging.getLogger(__name__)

# The Analysis tab's eight quarters and their year-ago ones, and the running quarter, whose
# empty object is there on the day it ends.
QUARTERS_KEPT = 13
# dashboard/lib/results.mjs WINDOW_DAYS: how far past a calendar quarter a US fiscal quarter may end.
US_WINDOW_DAYS = 45
# dashboard/lib/results.mjs isHalfYear.
HALF_YEAR_MIN_DAYS = 100
# dashboard/lib/results.mjs RESULT_LINES.
LINES = ("revenue", "net_interest_income", "operating_profit", "net_profit", "eps")
FEED_FIELDS = ("symbol", "period_end", "announced_at", "company", "filings")
LINE_FIELDS = ("symbol", "period_end", "is_consolidated", "period_days", *LINES)


def _quarter_end(day: date) -> date:
    month = (day.month + 2) // 3 * 3
    return date(day.year, month, calendar.monthrange(day.year, month)[1])


def _quarter_before(end: date) -> date:
    return date(end.year, end.month - 2, 1) - timedelta(days=1)


def quarters_kept(today: date) -> list[str]:
    """The quarter ends with an object, newest (the running quarter's) first."""
    ends = [_quarter_end(today)]
    while len(ends) < QUARTERS_KEPT:
        ends.append(_quarter_before(ends[-1]))
    return [end.isoformat() for end in ends]


def quarter_of(period_end: Any, market: str) -> str | None:
    """The calendar quarter end a filing is listed under: its own date, or the US window's (``quarterWindow``)."""
    day = date.fromisoformat(str(period_end)[:10])
    if market == "US":
        return _quarter_end(day - timedelta(days=US_WINDOW_DAYS)).isoformat()
    return day.isoformat() if day == _quarter_end(day) else None


def _figures(lines: dict[str, Any]) -> tuple[int | None, dict[str, Any]]:
    """A filing's figures, with its length in days when it is a half year's (``lines.cumulative``)."""
    if (lines.get("period_days") or 0) > HALF_YEAR_MIN_DAYS and lines.get("cumulative"):
        return lines["period_days"], lines["cumulative"]
    return None, lines


def line_rows(filings: Iterable[dict[str, Any]]) -> list[list[Any]]:
    rows = []
    for row in filings:
        days, figures = _figures(row.get("lines") or {})
        rows.append([row["symbol"], str(row["period_end"])[:10], int(bool(row["is_consolidated"])), days,
                     *(figures.get(line) for line in LINES)])
    return sorted(rows, key=lambda row: row[:3])


def feed_rows(filings: Iterable[dict[str, Any]]) -> list[list[Any]]:
    """One row a company and quarter that reports revenue or profit: the ``quarterly_result_feed`` view's rule."""
    companies: dict[tuple[str, str], list[dict[str, Any]]] = {}
    for row in filings:
        companies.setdefault((row["symbol"], str(row["period_end"])[:10]), []).append(row)
    rows = []
    for (symbol, period), own in companies.items():
        reporting = [row for row in own if any(
            _figures(row.get("lines") or {})[1].get(line) is not None for line in ("revenue", "net_profit"))]
        if not reporting:
            continue
        announced = min((str(row["broadcast_at"]) for row in reporting if row.get("broadcast_at")), default=None) \
            or min((str(row["filed_at"]) for row in reporting if row.get("filed_at")), default=None)
        company = max((row["company"] for row in reporting if row.get("company")), default=None)
        links = [[int(bool(row["is_consolidated"])), row.get("filed_at"), row.get("viewer_url") or row.get("document_url")]
                 for row in own]
        rows.append([symbol, period, announced, company, links])
    # Newest first; a result with no time after those with one; ties by symbol (stable sorts, last key first).
    rows.sort(key=lambda row: row[0])
    rows.sort(key=lambda row: row[2] or "", reverse=True)
    rows.sort(key=lambda row: row[1], reverse=True)
    return rows


def publish(repo, periods: Iterable[Any] | None = None, *, today: date | None = None) -> int:
    """Rewrite the objects of the quarters ``periods`` fall in, or of every quarter kept; how many were written.

    A failure is logged, never raised: the table is written, and the next run writes the object.
    """
    try:
        kept = quarters_kept(today or datetime.now(UTC).date())
        wanted = set(kept) if periods is None else {quarter_of(period, repo.market) for period in periods} & set(kept)
        if not wanted or not repo.writes_objects():
            return 0
        since = _quarter_before(date.fromisoformat(min(wanted)))
        found: dict[str, list[dict[str, Any]]] = {end: [] for end in wanted}
        for row in repo.result_filings_after(since.isoformat()):
            end = quarter_of(row["period_end"], repo.market)
            if end in found:
                found[end].append(row)
        written = sum(repo.put_result_quarter(end, FEED_FIELDS, feed_rows(rows), LINE_FIELDS, line_rows(rows))
                      for end, rows in found.items())
        logger.info("%s results objects: %d quarter(s) written", repo.market, written)
        return written
    except Exception as exc:  # noqa: BLE001 -- the stored filings stand
        logger.warning("%s results objects not written (%s)", repo.market, exc)
        return 0
