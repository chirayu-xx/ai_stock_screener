"""Keep what NSE's archive feeds list, so a filing is not lost when a feed moves on.

Each feed in ``screener.nse_archive.FEEDS`` holds a fixed number of items
(results: 20). The R2 object ``live/NSE/feed-{feed}.json`` is the store:
every run reads the feed, reads each new item's document once for the
fields an index needs (``nse_archive.DOCUMENT_RECORDS``), or for a feed
of PDFs looks its company up in NSE's equity lists (``NAMED_RECORDS``;
an item no list names, such as a fund's NAV, is not kept), and keeps items
for ``KEEP_DAYS``. The Quarterly filings workers read their index from it
(``index_loader``) and run it too, so the store is fed every 15 minutes
even if nothing else runs; the NSE feeds workflow runs it every 5, which
the November 2026 peak needed (19 filings in the busiest 5 minutes). No
table, so no D1 reads. Display evidence only: nothing scores it.
"""

from __future__ import annotations

import argparse
import logging
import time
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from screener import nse_archive
from screener.markets import resolve as resolve_market
from screener.quarterly_results import REQUEST_HEADERS, DocumentFetcher
from screener.universe import NSE_EQUITY_L_URL, NSE_SME_URL

logger = logging.getLogger(__name__)

# As long as the longest window a reader asks of it: call notices, 14 days.
KEEP_DAYS = 14
# A document asked for this many times and never read is left alone.
MAX_TRIES = 3
# The archive's CDN refused a hosted runner fetching ~12 documents a second
# (18 Oct 2026); the `nse` package throttles to 3 a second.
REQUESTS_PER_SECOND = 3
_STAMP = "%d-%b-%Y %H:%M:%S"


class PacedFetcher:
    """Documents one at a time, no faster than ``rate`` a second."""

    def __init__(self, rate: float = REQUESTS_PER_SECOND, *, fetcher=None,
                 clock=time.monotonic, sleep=time.sleep):
        self.interval = 1.0 / rate
        self.fetcher = fetcher or DocumentFetcher(workers=1)
        self.clock = clock
        self.sleep = sleep
        self._next = 0.0

    def fetch_many(self, urls: list[str]) -> list[str | None]:
        texts = []
        for url in urls:
            wait = self._next - self.clock()
            if wait > 0:
                self.sleep(wait)
            self._next = self.clock() + self.interval
            texts.append(self.fetcher.fetch_one(url))
        return texts


def fetch_text(url: str) -> str:
    import requests

    response = requests.get(url, headers=REQUEST_HEADERS, timeout=60)
    response.raise_for_status()
    return response.content.decode("utf-8-sig", "replace")


def _published(item: dict[str, Any]) -> datetime | None:
    try:
        return datetime.strptime(item.get("published", ""), _STAMP)
    except ValueError:
        return None


def renames(fetch: Callable[[str], str] = fetch_text) -> dict[str, str]:
    """Old symbol to current; {} when the list cannot be read (a document's own symbol stands)."""
    try:
        return nse_archive.symbol_changes(fetch(nse_archive.SYMBOL_CHANGES_URL))
    except Exception as exc:  # noqa: BLE001 -- renames are rare; the filing still counts
        logger.warning("NSE symbol changes not read: %s", exc)
        return {}


def company_symbols(fetch: Callable[[str], str] = fetch_text) -> dict[str, str]:
    """Company name to symbol, both boards. A list that cannot be read leaves its companies out."""
    lists = []
    for url in (NSE_EQUITY_L_URL, NSE_SME_URL):
        try:
            lists.append(fetch(url))
        except Exception as exc:  # noqa: BLE001 -- the next run reads them again
            logger.warning("NSE equity list %s not read: %s", url, exc)
    return nse_archive.company_symbols(*lists)


def _named(fresh, kept, feed, symbols) -> list[dict[str, Any]]:
    """The new items a company name places, kept as their record alone."""
    added = []
    for item in fresh:
        if item["link"] in kept:
            continue
        symbol = nse_archive.symbol_for(item, symbols)
        record = symbol and nse_archive.NAMED_RECORDS[feed](item, symbol)
        if record:
            kept[item["link"]] = {"link": item["link"], "published": item["published"], "record": record}
            added.append(item)
    return added


def collect(
    repo, feed: str, *, today: date, fetch: Callable[[str], str] = fetch_text,
    fetcher=None, renamed: dict[str, str] | None = None, symbols: dict[str, str] | None = None,
    dry_run: bool = False,
) -> list[dict[str, Any]]:
    """The feed's items kept so far plus this run's, newest first; written back unless a dry run."""
    held = repo.feed_object(feed)
    kept = {row["link"]: row for row in held or []}
    try:
        fresh = nse_archive.parse_feed(fetch(nse_archive.FEEDS[feed]))
    except Exception as exc:  # noqa: BLE001 -- what is kept is still an index
        logger.warning("NSE %s feed not read: %s", feed, exc)
        fresh = []
    if feed in nse_archive.NAMED_RECORDS:
        todo = [item for item in fresh if item["link"] not in kept]
        if todo:
            todo = _named(fresh, kept, feed, company_symbols(fetch) if symbols is None else symbols)
    else:
        todo = [item for item in fresh if item["link"] not in kept]
        todo += [row for row in kept.values() if row.get("record") is None and row.get("tries", 0) < MAX_TRIES]
    if todo and feed not in nse_archive.NAMED_RECORDS:
        renamed = renames(fetch) if renamed is None else renamed
        texts = (fetcher or PacedFetcher()).fetch_many([item["link"] for item in todo])
        for item, text in zip(todo, texts, strict=True):
            record = nse_archive.DOCUMENT_RECORDS[feed](item, text) if text else None
            if record:
                record["symbol"] = renamed.get(record["symbol"], record["symbol"])
            kept[item["link"]] = {**item, "record": record, "tries": item.get("tries", 0) + 1}
    oldest = datetime.combine(today - timedelta(days=KEEP_DAYS), datetime.min.time())
    rows = sorted(
        (row for row in kept.values() if (_published(row) or datetime.max) >= oldest),
        key=lambda row: _published(row) or datetime.max,
        reverse=True,
    )
    if held is not None and not dry_run and (todo or len(rows) != len(held)):
        repo.put_feed_object(feed, rows)
    logger.info(
        "NSE %s feed: %d listed, %d new or retried, %d kept (%d unread)",
        feed, len(fresh), len(todo), len(rows), sum(row.get("record") is None for row in rows),
    )
    return rows


def index_loader(repo, feed: str, *, today: date, dry_run: bool = False, **kwargs):
    """``(start, end) -> records`` in the API's index shape, from the kept feed: the workers' default."""
    def load(start: date, end: date) -> list[dict[str, Any]]:
        rows = collect(repo, feed, today=today, dry_run=dry_run, **kwargs)
        return [
            row["record"] for row in rows
            if row.get("record") and (stamp := _published(row)) and start <= stamp.date() <= end
        ]
    return load


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    profile = resolve_market(args.market)
    if profile.code != "NSE":
        logger.info("%s has no archive feeds; nothing to keep", profile.code)
        return 0
    from storage.dashboard_repository import DashboardRepository

    repo = DashboardRepository.from_environment(args.market)
    today = datetime.now(ZoneInfo(profile.timezone)).date()
    renamed, symbols = renames(), company_symbols()
    for feed in nse_archive.FEEDS:
        collect(repo, feed, today=today, renamed=renamed, symbols=symbols, dry_run=args.dry_run)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
