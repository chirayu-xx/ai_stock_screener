"""Sort the promises whose words the plain rules do not know: what each measures, and of which part of the company.

    python -m workers.promise_measures --dry-run
    python -m workers.promise_measures

A step of the Commitments ledger workflow, so a new call's guidance is read within the hour. Each promise is asked
about once, and so is each planned sale, margin or profit read in a call or deck (`screener.planned_figures`),
of both free models (`sentiment.promise_measures`); what they agree on goes to
``live/NSE/promise-measures.json``, a row a company with the split of its sales the answers name
(`screener.company_parts`), which `workers.cupel_blend` reads. Free only: while a pool is busy, or the day's free
requests run low, the rest wait for the next run; one model's answers are kept until the other's come. Financials are left out: nothing reads their sales guidance.
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from collections.abc import Iterable
from concurrent.futures import ThreadPoolExecutor, as_completed
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from itertools import accumulate, zip_longest
from threading import Semaphore
from typing import Any

from screener import guidance, planned_figures
from screener.company_parts import filed_split, stated_split
from screener.cupel_blend import FINANCIAL
from sentiment.llm_provider import OPENROUTER, Provider, resolve_provider
from sentiment.promise_measures import PROMISES_A_REQUEST, Asked, agreed, key_of, request_measures
from workers.commitments import (
    BUSY_WAIT_SECONDS,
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
RUN_MINUTES = 25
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


def _settle(row: dict[str, Any], models: list[str]) -> None:
    """Move what every model has now answered out of ``half`` and into ``read``: what they agree on."""
    halves = [{key: {(part, measure): (low, high) for part, measure, low, high in given}
               for key, given in row["half"].get(model, {}).items()} for model in models]
    found = agreed(halves)
    row["read"] |= found
    row["half"] = {model: left for model, answers in row["half"].items()
                   if model in models and (left := {key: given for key, given in answers.items() if key not in found})}


def _patiently(reader: Reader, provider: Provider, group, deadline: float, sleep):
    """One model's answer for a group, its busy pool asked again until ``deadline``."""
    while True:
        if time.monotonic() > deadline:
            raise FreePoolBusy("left for the next run")
        try:
            return reader.one_free(provider, [one for _, one in group])
        except FreePoolBusy:
            sleep(BUSY_WAIT_SECONDS)


def run(repo, reader: Reader, today: date, *, limit: int, free_left: int | None = None,
        minutes: float = RUN_MINUTES, dry_run: bool = False, sleep=time.sleep) -> dict[str, int]:
    """Ask each model up to ``limit`` requests' worth of promises and keep every answer; counts of what happened.

    Each model goes on by itself and what it says is kept until the other has said its own: one pool is busy for hours
    while the other answers (the first run, 26 Dec 2026, stopped at the first refusal and sorted nothing).
    """
    deadline = time.monotonic() + minutes * 60
    _, snapshot = repo.latest_snapshot_fields(("company",))
    companies = {row["symbol"]: row["company"] for row in snapshot}
    sectors = {row["symbol"]: row.get("sector") for row in (repo.nse_sectors_object() or {}).get("rows", ())}
    planned = {symbol: row["figures"] for symbol, row in (repo.live_rows(planned_figures.OBJECT) or {}).items()}
    ledgers = {row["symbol"]: row["ledger"] for row in repo.commitment_timelines(None)}
    waiting = {symbol: {key_of(entry): entry for entry in found} for symbol in [*ledgers, *(planned.keys() - ledgers.keys())]
               if symbol in companies and sectors.get(symbol) != FINANCIAL
               and (found := to_sort([*ledgers.get(symbol, ()), *planned.get(symbol, ())], companies[symbol], symbol,
                                     standing_since(today)))}
    stored = repo.live_rows(MEASURES) or {}
    # A promise no longer standing goes with its answers.
    kept = {symbol: stored[symbol] | {
        "read": {key: said for key, said in stored[symbol]["read"].items() if key in found},
        "half": {model: {key: said for key, said in answers.items() if key in found}
                 for model, answers in stored[symbol].get("half", {}).items()}}
            for symbol, found in waiting.items() if symbol in stored}
    new = [symbol for symbol, found in waiting.items() if symbol not in kept or found.keys() - kept[symbol]["read"].keys()]
    counts = {"standing": sum(map(len, waiting.values())), "companies to ask": len(new), "answers": 0, "failed": 0}
    if free_left is not None:
        limit = min(limit, max(0, (free_left - FREE_RESERVE) // len(reader.free)))

    # Only the companies this run can ask about are looked up.
    before = [0, *accumulate(len(waiting[symbol]) for symbol in new)]
    turn = [symbol for symbol, ahead in zip(new, before) if dry_run or ahead < limit * PROMISES_A_REQUEST]
    for symbol, split in splits_of(repo, turn, today).items():
        row = kept.get(symbol)
        if row is None or row["parts"].keys() != split.keys():
            row = {"symbol": symbol, "read": {}, "half": {}}  # answers name the parts they were offered
        useless = {key: [] for key, entry in waiting[symbol].items() if not answerable(entry, split)}
        kept[symbol] = row | {"parts": split, "read": useless | row["read"]}

    def groups_for(model: str) -> list[list[tuple[str, Asked]]]:
        asked = []
        for symbol in turn:
            row = kept[symbol]
            if left := tuple(entry for key, entry in waiting[symbol].items()
                             if key not in row["read"] and key not in row["half"].get(model, {})):
                asked.append((symbol, Asked(companies[symbol] or symbol, tuple(sorted(row["parts"])), left)))
        return batches(asked)

    if dry_run:
        logger.info("Requests a run would send, by model: %s", {p.model: len(groups_for(p.model)) for p in reader.free})
        return counts

    models = [provider.model for provider in reader.free]
    with ThreadPoolExecutor(WORKERS * len(models)) as pool:
        # A model's requests keep to its own workers, so that one waiting on a busy pool holds none of the other's.
        lanes = {model: Semaphore(WORKERS) for model in models}

        def ask(provider, group):
            with lanes[provider.model]:
                return _patiently(reader, provider, group, deadline, sleep)

        sent = {pool.submit(ask, provider, group): (provider.model, group)
                for turns in zip_longest(*(groups_for(provider.model)[:limit] for provider in reader.free))
                for provider, group in zip(reader.free, turns) if group}
        for answer in as_completed(sent):
            model, group = sent[answer]
            try:
                found = answer.result()
            except FreePoolBusy:
                continue
            except Exception as exc:  # one request's failure is left for the next run
                counts["failed"] += 1
                logger.error("%s not sorted by %s: %s", ", ".join(symbol for symbol, _ in group), model, str(exc)[:300])
                continue
            for symbol, one in group:
                said = {key: [[*what, *figure] for what, figure in found[key].items()]
                        for key in map(key_of, one.promises) if key in found}
                kept[symbol]["half"].setdefault(model, {}).update(said)
                counts["answers"] += len(said)
                _settle(kept[symbol], models)
            repo.put_live_rows(MEASURES, kept)  # as it goes: a run cut off keeps what it has
    counts["sorted"] = sum(len(row["read"]) for row in kept.values())
    counts["waiting"] = counts["standing"] - counts["sorted"]
    if kept != stored and not counts["answers"]:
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
                    request=request_measures, busy_pause=BUSY_WAIT_SECONDS)
    counts = run(DashboardRepository.from_environment("NSE"), reader, datetime.now(UTC).date(), limit=args.limit,
                 free_left=free_requests_left(session, paid), minutes=args.minutes,
                 dry_run=args.dry_run)
    logger.info("Promises sorted: %s", counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
