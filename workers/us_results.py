"""The US Results page's data: each stock's last quarters, as filings rows.

The Results page reads ``quarterly_filings`` as the objects
``workers/result_objects.py`` publishes from it. The US has no filing index, so this fills
the same table for ``market = 'US'`` from the quarterly income the Financial
statements workflow has already stored in ``financial_statements`` -- nothing
is fetched, and the page, the feed view and the YoY arithmetic need no US
branch.

What a US row is, against an NSE one:

* ``period_end`` is the company's fiscal quarter end, at the nearest month end
  (Yahoo's label, which ``screener.edgar.month_end`` gives EDGAR's quarters too).
* ``broadcast_at`` is when the bell first recorded the quarter
  (``market_events``), else when the statements row that first held it was
  fetched: the time *we* first saw it, never moved by a later run.
  ``filed_at`` is the date of the 10-Q or 10-K that first reported it
  (``quarterly.income.filed_on``, from EDGAR), else that first-seen time.
* One basis (``is_consolidated`` true); ``document_url`` is empty and there is
  no viewer link -- the vendor names no filing.
* ``lines`` are the stored quarterly income lines (EDGAR's 10-Q facts first,
  Yahoo's for the rest), whole USD; a line neither has is null.

A stored quarter is drawn again from the stock's statements whenever they were
fetched in the last day (``REDRAW_WITHIN``), keeping its first-seen time: a
quarter first stored before Yahoo or EDGAR had its EBITDA showed no operating
profit for good (8 Dec 2026).
"""

from __future__ import annotations

import argparse
import logging
import math
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from typing import Any

from workers import result_objects

logger = logging.getLogger(__name__)

#: The vendor's quarterly rows that become a filing's ``lines``.
LINE_NAMES = (
    "revenue", "other_income", "interest", "depreciation", "pbt", "tax", "net_profit", "eps", "operating_profit",
)
#: Marks a row as the vendor's, for the NSE parser which ignores it by market anyway.
TAXONOMY = "US"
PARSER_VERSION = 1
#: A stock whose statements were fetched this recently has its stored quarters drawn again.
REDRAW_WITHIN = timedelta(days=1)


def _number(value: Any) -> float | int | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not math.isfinite(value):
        return None
    return value


def quarter_lines(rows: dict[str, list[Any]], index: int) -> dict[str, float | int | None]:
    """One quarter's ``lines``: the vendor's income rows at ``index``, plus ``pat`` (the profit growth is measured on)."""
    lines = {name: _number((rows.get(name) or [None] * (index + 1))[index]) for name in LINE_NAMES}
    lines["pat"] = lines["net_profit"]
    return lines


def filing_rows(
    statement: dict[str, Any],
    stored: dict[str, dict[str, Any]],
    first_seen: dict[tuple[str, str], str],
    company: str | None,
) -> list[dict[str, Any]]:
    """One stock's statements row as ``quarterly_filings`` rows: the quarters after
    the latest stored, and the stored ones (``stored``: quarter end -> its row)
    drawn again with their first-seen ``broadcast_at``.

    An older quarter not stored (EDGAR serves one more than Yahoo did) is not
    written: it would carry today's time and show on the page as a new result.
    """
    income = (statement.get("statements") or {}).get("quarterly", {}).get("income") or {}
    periods = income.get("periods") or []
    rows = income.get("rows") or {}
    filed_on = income.get("filed_on") or {}
    symbol = str(statement["symbol"])
    through = max(stored, default="")
    out = []
    for index, period in enumerate(periods):
        period = str(period)[:10]
        lines = quarter_lines(rows, index)
        held = stored.get(period)
        # A quarter that reported neither revenue nor profit is not a result to show.
        if (held is None and period <= through) or (lines["revenue"] is None and lines["net_profit"] is None):
            continue
        seen = (held or {}).get("broadcast_at") or first_seen.get((symbol, period)) or statement.get("fetched_at")
        out.append(
            {
                "symbol": symbol,
                "period_end": period,
                "is_consolidated": True,
                "seq_id": f"vendor:{period}",
                "filed_at": filed_on.get(period) or seen,
                "broadcast_at": seen,
                "taxonomy": TAXONOMY,
                "document_url": "",
                "viewer_url": None,
                "company": company,
                "lines": lines,
                "parser_version": PARSER_VERSION,
            }
        )
    return out


def stocks_to_read(state: dict[str, dict[str, Any]], stored_through: dict[str, str], fetched_since: str) -> list[str]:
    """Stocks whose statements hold a later quarter than the filings stored for them,
    or were fetched since ``fetched_since`` (ISO time)."""
    return [
        symbol
        for symbol, row in sorted(state.items())
        if row.get("has_data") and (
            str(row.get("latest_quarter") or "")[:10] > stored_through.get(symbol, "")
            or str(row.get("fetched_at") or "") >= fetched_since
        )
    ]


def run(repo, *, dry_run: bool = False, now: datetime | None = None) -> dict[str, int]:
    counts = {"stocks": 0, "rows": 0, "written": 0}
    if repo.market != "US":
        logger.warning("US results are written for the US only (market %s)", repo.market)
        return counts
    try:
        filings = repo.quarterly_filing_state(keys_only=True)
    except Exception as exc:
        logger.warning("US results not stored: quarterly_filings is unreadable (%s). Apply storage/quarterly_filings_schema.sql.", exc)
        return counts
    through: dict[str, str] = {}
    for symbol, period, _ in filings:
        through[symbol] = max(through.get(symbol, ""), period)
    since = ((now or datetime.now(UTC)) - REDRAW_WITHIN).isoformat(timespec="seconds")
    symbols = stocks_to_read(repo.financial_statement_state(), through, since)
    if not symbols:
        logger.info("US results: nothing new")
        return counts
    stored: dict[str, dict[str, dict[str, Any]]] = {}
    for (symbol, period, _), row in repo.quarterly_filing_state(symbols).items():
        stored.setdefault(symbol, {})[period] = row

    first_seen = repo.result_first_seen()
    companies = repo.snapshot_companies()
    rows: list[dict[str, Any]] = []
    for statement in repo.financial_statement_rows(symbols):
        rows += filing_rows(statement, stored.get(str(statement["symbol"]), {}), first_seen, companies.get(str(statement["symbol"])))
    counts.update(stocks=len(symbols), rows=len(rows))
    if rows and not dry_run:
        counts["written"] = repo.upsert_quarterly_filings(rows)
    logger.info("US results: %s%s", counts, " (dry run, nothing written)" if dry_run else "")
    return counts


def publish(repo, *, dry_run: bool = False) -> int:
    """The US Results page's objects, every quarter's: a run is a few a day and redraws stocks across all of them."""
    return 0 if dry_run or repo.market != "US" else result_objects.publish(repo)


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="US", help="US (the only market with no filing index)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository

    repo = DashboardRepository.from_environment(args.market)
    run(repo, dry_run=args.dry_run)
    publish(repo, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
