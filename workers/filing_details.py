"""Read the segments and balance sheet of filings stored before they were kept.

`workers.quarterly_filings` stores them as it stores each new filing. This reads what that
left: filings stored earlier, one whose write failed, and every filing again after a
`screener.filing_details.PARSER_VERSION` bump. Each document is fetched from the address its
``quarterly_filings`` row holds, newest quarter first, until the time budget is spent; the
next run carries on. A step of the Quarterly filings workflow's daily full run.
"""

from __future__ import annotations

import argparse
import logging
import time
from typing import Any

from screener.filing_details import BALANCE_TAGS, PARSER_VERSION, detail_row
from screener.quarterly_results import DocumentFetcher
from workers.quarterly_filings import BATCH_SIZE, FETCH_WORKERS, MIN_SECONDS_PER_BATCH

logger = logging.getLogger(__name__)


def due_details(
    filings: list[dict[str, Any]], state: dict[tuple[str, str, bool], tuple[str, int]]
) -> list[dict[str, Any]]:
    """Stored filings whose details were not read from their document by this parser."""
    due = [
        row
        for row in filings
        if row["taxonomy"] in BALANCE_TAGS
        and state.get((row["symbol"], str(row["period_end"])[:10], bool(row["is_consolidated"])))
        != (row["document_url"], PARSER_VERSION)
    ]
    return sorted(due, key=lambda row: str(row["period_end"]), reverse=True)


def run(
    repo, *, time_budget_seconds: float, fetcher=None, clock=time.monotonic, sleep=time.sleep, dry_run: bool = False
) -> dict[str, int]:
    due = due_details(repo.stored_filing_documents(), repo.filing_detail_state())
    counts = {"due": len(due), "stored": 0, "failed": 0}
    fetcher = fetcher or DocumentFetcher(workers=FETCH_WORKERS)
    started = clock()
    for start in range(0, len(due), BATCH_SIZE):
        asked_at = clock()
        if asked_at - started >= time_budget_seconds:
            break
        batch = due[start : start + BATCH_SIZE]
        texts = fetcher.fetch_many([row["document_url"] for row in batch])
        rows = [detail_row(row, text) for row, text in zip(batch, texts, strict=True) if text is not None]
        if not dry_run:
            repo.upsert_filing_details(rows)
        counts["stored"] += len(rows)
        counts["failed"] += len(batch) - len(rows)
        if getattr(fetcher, "forbidden", 0) * 2 > len(batch):
            logger.warning("The exchange archive is refusing requests (403); stopping")
            break
        sleep(max(MIN_SECONDS_PER_BATCH - (clock() - asked_at), 0))
    logger.info("Filing details: %s%s", counts, " (dry run, nothing written)" if dry_run else "")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default=None, help="NSE (default: $MARKET)")
    parser.add_argument("--time-budget-minutes", type=float, default=10)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository

    run(
        DashboardRepository.from_environment(args.market),
        time_budget_seconds=args.time_budget_minutes * 60,
        dry_run=args.dry_run,
    )
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
