"""Sort the promises whose words the plain rules do not know: what each measures, and of which part of the company.

    python -m workers.promise_measures --dry-run
    python -m workers.promise_measures

A step of the Commitments ledger workflow, so a new call's guidance is read within the hour. Each promise is asked
about once, and so is each planned sale, margin or profit read in a call or deck (`screener.planned_figures`),
of both free models (`sentiment.promise_measures`); what they agree on goes to
``live/NSE/promise-measures.json``, a row a company with the split of its sales the answers name
(`screener.company_parts`), which `workers.cupel_blend` reads. Free only: while a pool is busy, or the day's free
requests run low, the rest wait for the next run. Financials are left out: nothing reads their sales guidance.
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import accumulate
from typing import Any

from screener import guidance, planned_figures
from screener.company_parts import filed_split, stated_split
from screener.cupel_blend import FINANCIAL
from sentiment.llm_provider import OPENROUTER, resolve_provider
from sentiment.promise_measures import PROMISES_A_REQUEST, Asked, agreed, key_of, request_measures
from workers.commitments import (
    BUSY_PAUSE_SECONDS,
    FREE_MODEL,
    FREE_RESERVE,
    SECOND_FREE_MODEL,
    FreePoolBusy,
    Reader,
    free_requests_left,
)
from workers.cupel_blend import MEASURES, standing_since

logger = logging.getLogger(__name__)

UNITS = {"%", "bps", "basis points", "rs crore"}
#: What a promise must speak of to be worth a question.
_MONEY = re.compile(r"revenue|sales|top ?line|turnover|ebitda|\bpat\b|profit|margin|income|growth|cagr")
#: Five quarters back: the last four are filed by then.
SEGMENTS_SINCE_DAYS = 460
RUN_MINUTES = 20
WORKERS = 3


def answerable(entry: dict[str, Any], split: dict[str, float]) -> bool:
    """Whether an answer could be used: a figure of one part of a company needs the company's split."""
    return entry.get("part") is None or bool(split)


def to_sort(ledger: Iterable[dict[str, Any]], company: str | None, symbol: str, since: str) -> list[dict[str, Any]]:
    """The standing targets about money that the plain rules cannot read."""
    names = guidance.name_words(company, symbol)
    return [entry for entry in guidance.standing(ledger, since)
            if (entry["unit"] or "").lower() in UNITS and _MONEY.search(f"{entry['metric']} {entry['title']}".lower())
            and not guidance.plain(entry, names)]


def splits_of(repo, symbols: list[str], today: date) -> dict[str, dict[str, float]]:
    """Each company's split of its sales: as filed, else as management states it."""
    tables = repo.segment_tables(symbols, (today - timedelta(days=SEGMENTS_SINCE_DAYS)).isoformat())
    return {symbol: filed_split(tables.get(symbol, ())) or stated_split(
        repo.fact_readings(symbol)) for symbol in symbols}


def batches(asked: list[tuple[str, Asked]]) -> list[list[tuple[str, Asked]]]:
    """Companies put together up to a request's worth of promises; a company is never split."""
    found: list[list[tuple[str, Asked]]] = []
    size = PROMISES_A_REQUEST
    for symbol, one in asked:
        if size + len(one.promises) > PROMISES_A_REQUEST:
            found.append([])
            size = 0
        found[-1].append((symbol, one))
        size += len(one.promises)
    return found


def run(repo, reader: Reader, today: date, *, limit: int, free_left: int | None = None,
        deadline: float | None = None, dry_run: bool = False) -> dict[str, int]:
    """Ask up to ``limit`` requests' worth of promises and store what was agreed; counts of what happened."""
    _, snapshot = repo.latest_snapshot_fields(("company",))
    companies = {row["symbol"]: row["company"] for row in snapshot}
    sectors = {row["symbol"]: row.get("sector") for row in (repo.nse_sectors_object() or {}).get("rows", ())}
    planned = {symbol: row["figures"] for symbol, row in (repo.live_rows(planned_figures.OBJECT) or {}).items()}
    ledgers = {row["symbol"]: row["ledger"] for row in repo.commitment_timelines(None)}
    waiting = {symbol: found for symbol in [*ledgers, *(planned.keys() - ledgers.keys())]
               if symbol in companies and sectors.get(symbol) != FINANCIAL
               and (found := to_sort([*ledgers.get(symbol, ()), *planned.get(symbol, ())], companies[symbol], symbol,
                                     standing_since(today)))}
    stored = repo.live_rows(MEASURES) or {}
    # A promise no longer standing goes with its company's row.
    kept = {symbol: stored[symbol] | {"read": {key: stored[symbol]["read"][key] for key in map(key_of, found)
                                              if key in stored[symbol]["read"]}}
            for symbol, found in waiting.items() if symbol in stored}
    new = [symbol for symbol, found in waiting.items() if len(kept.get(symbol, {"read": ()})["read"]) < len(found)]
    counts = {"standing": sum(map(len, waiting.values())), "companies to ask": len(new), "asked": 0, "agreed": 0,
              "failed": 0, "waiting": 0}
    if free_left is not None:
        limit = min(limit, max(0, (free_left - FREE_RESERVE) // len(reader.free)))
    asked = []
    # Only the companies this run can ask about are looked up.
    before = [0, *accumulate(len(waiting[symbol]) for symbol in new)]
    turn = [symbol for symbol, ahead in zip(new, before) if dry_run or ahead < limit * PROMISES_A_REQUEST]
    for symbol, split in splits_of(repo, turn, today).items():
        row = kept.get(symbol)
        if row is None or row["parts"].keys() != split.keys():
            row = {"symbol": symbol, "read": {}}  # answers name the parts they were offered
        useless = {key_of(entry): [] for entry in waiting[symbol] if not answerable(entry, split)}
        kept[symbol] = row = row | {"parts": split, "read": useless | row["read"]}
        if promises := tuple(entry for entry in waiting[symbol] if key_of(entry) not in row["read"]):
            asked.append((symbol, Asked(companies[symbol] or symbol, tuple(sorted(split)), promises)))
    groups = batches(asked)
    if dry_run:
        logger.info("%d promises of %d companies would be asked in %d requests a model", sum(
            len(one.promises) for _, one in asked), len(asked), len(groups))
        return counts
    busy = False

    def ask(group):
        if busy or (deadline is not None and time.monotonic() > deadline):
            raise FreePoolBusy("left for the next run")
        return agreed(reader.every_free([one for _, one in group]))

    with ThreadPoolExecutor(WORKERS) as pool:
        for group, answer in [(group, pool.submit(ask, group)) for group in groups[:limit]]:
            try:
                found = answer.result()
            except FreePoolBusy as exc:
                busy = True
                logger.warning("%d companies wait: %s", len(group), exc)
                continue
            except Exception as exc:  # one request's failure is left for the next run
                counts["failed"] += 1
                logger.error("%s not sorted: %s", ", ".join(symbol for symbol, _ in group), str(exc)[:300])
                continue
            for symbol, one in group:
                read = {key: found[key] for key in map(key_of, one.promises) if key in found}
                kept[symbol]["read"] |= read
                counts["asked"] += len(read)
                counts["agreed"] += sum(map(bool, read.values()))
    counts["waiting"] = counts["standing"] - sum(len(row["read"]) for row in kept.values())
    # A company none of whose promises were answered is asked whole next time.
    kept = {symbol: row for symbol, row in kept.items() if row["read"]}
    if kept != stored:
        repo.put_live_rows(MEASURES, kept)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--limit", type=int, default=30, help="requests a model this run")
    parser.add_argument("--minutes", type=float, default=RUN_MINUTES, help="start no request after this many minutes")
    parser.add_argument("--dry-run", action="store_true", help="count what a run would ask; ask and write nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    import requests

    from storage.dashboard_repository import DashboardRepository

    session, paid = requests.Session(), resolve_provider(OPENROUTER)
    reader = Reader(session, replace(paid, model=FREE_MODEL), paid, 0.0, second=replace(paid, model=SECOND_FREE_MODEL),
                    request=request_measures, busy_pause=BUSY_PAUSE_SECONDS)
    counts = run(DashboardRepository.from_environment("NSE"), reader, datetime.now(UTC).date(), limit=args.limit,
                 free_left=free_requests_left(session, paid), deadline=time.monotonic() + args.minutes * 60,
                 dry_run=args.dry_run)
    logger.info("Promises sorted: %s", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
