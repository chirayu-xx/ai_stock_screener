"""Keep every bank's NPAs, margin, return and capital in D1's ``bank_quality``, from its stored filings.

A step of the Quarterly filings workflow's daily full run. It reads the documents of BANKING filings in
``quarterly_filings`` it has not read, or whose address a revision changed, and rewrites those banks'
quarters (`screener.bank_quality.series`). An empty table fills itself: 449 filings took 11 seconds.
"""

from __future__ import annotations

import argparse
import logging
from itertools import groupby
from typing import Any

from screener.bank_quality import parse, series
from screener.quarterly_results import DocumentFetcher
from workers.quarterly_filings import FETCH_WORKERS

logger = logging.getLogger(__name__)
TAXONOMY = "BANKING"


def _key(row: dict[str, Any]) -> tuple[str, bool, str]:
    return str(row["symbol"]), bool(row["is_consolidated"]), str(row["period_end"])[:10]


def run(repo, *, fetcher=None, dry_run: bool = False) -> dict[str, int]:
    held = {_key(row): row for row in repo.bank_quality()}
    due = [
        row for row in repo.stored_filing_documents()
        if row["taxonomy"] == TAXONOMY and held.get(_key(row), {}).get("document_url") != row["document_url"]
    ]
    counts = {"due": len(due), "stored": 0, "failed": 0}
    if due:
        fetcher = fetcher or DocumentFetcher(workers=FETCH_WORKERS)
        texts = fetcher.fetch_many([row["document_url"] for row in due])
        changed = set()
        for filing, text in zip(due, texts, strict=True):
            if text is None:  # the archive refused it: due again tomorrow
                counts["failed"] += 1
                continue
            symbol, consolidated, period_end = key = _key(filing)
            held[key] = {
                "symbol": symbol, "period_end": period_end, "is_consolidated": consolidated,
                **parse(text), "document_url": filing["document_url"],
            }
            changed.add(key[:2])
            counts["stored"] += 1
        rows = [
            row for bank, quarters in groupby(sorted(held), key=lambda key: key[:2]) if bank in changed
            for row in series([held[key] for key in quarters])
        ]
        if not dry_run:
            repo.upsert_bank_quality(rows)
    logger.info("Bank quality: %s%s", counts, " (dry run, nothing written)" if dry_run else "")
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default=None, help="NSE (default: $MARKET)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository

    run(DashboardRepository.from_environment(args.market), dry_run=args.dry_run)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
