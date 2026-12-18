"""Commitments ledger: read each company's next filed call and carry its ledger forward.

One worker does the backfill and the daily reading alike. A run lists every
filed (not recorded) NSE call, takes each company's oldest call not yet
applied to its ledger, reads those calls in parallel given each company's open
ledger (`sentiment.commitments`), and stores every reading and ledger in D1
(``commitment_readings``, ``commitment_ledgers``; D1 only, routed by
``TABLE_BACKEND_D1``). It repeats round by round until ``--limit`` calls are
read, so the backfill drains over several runs and a quiet day reads nothing.

The reader is OpenRouter's free GLM 5.3 (owner, 16 Dec 2026): 1,000 requests a
UTC day for an account that bought $10 of credits, no token cap. A call the
free model fails on is read by the paid GLM 5.3 Flash, until the run has spent
``--max-cost``. A run stops when the free day's requests run low, rather than
paying for the rest. Display evidence: nothing scores it.

Dispatch-only (``.github/workflows/commitments.yml``), started by cron-job.org.

Usage::

    python -m workers.commitments --limit 20 --symbols DIXON KMEW   # a trial
    python -m workers.commitments --dry-run                         # plan only
"""

from __future__ import annotations

import argparse
import logging
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime
from typing import Any

from sentiment.commitments import (
    CLOSED,
    PROMPT_VERSION,
    apply_call,
    ledger_matches,
    request_extract,
    verify_extraction,
)
from sentiment.llm_provider import OPENROUTER, Provider, resolve_provider
from sentiment.outlook import ExtractionError

logger = logging.getLogger(__name__)

FREE_MODEL = "z-ai/glm-5.3:free"
KEY_URL = "https://openrouter.ai/api/v1/key"
#: Free requests left for the day below which a run stops: room for retries and a person's checks.
FREE_RESERVE = 25
#: The free model is one provider's pool shared by every OpenRouter user; fewer at once adds less to it.
DEFAULT_WORKERS = 4
#: A call the busy pool refuses is asked again this many times, a minute apart, before the next run takes it.
BUSY_RETRIES = 5
BUSY_WAIT_SECONDS = 60
#: Minutes a run starts calls for. A started call can take ~15 more (busy retries, a free timeout,
#: the paid model, D1 retries), so the run ends near the hour, inside the step's 80 minutes.
RUN_MINUTES = 45


class OutOfTime(Exception):
    """The run's minutes are spent; the call waits for the next run."""


def next_calls(calls: list[dict[str, Any]], applied: dict[str, list[str]], symbols=None) -> list[dict[str, Any]]:
    """Each company's oldest filed call not yet applied to its ledger.

    shortcut: a call filed after a later-held call was applied is never read (a
    ledger is applied in call order); rare, and the next call carries the ledger on.
    """
    by_symbol: dict[str, list[dict[str, Any]]] = {}
    for call in calls:
        if not symbols or call["symbol"] in symbols:
            by_symbol.setdefault(call["symbol"], []).append(call)
    chosen = []
    for symbol, history in by_symbol.items():
        done = set(applied.get(symbol) or [])
        last = max((c["call_date"] for c in history if c["id"] in done), default="")
        unread = [c for c in sorted(history, key=lambda c: (c["call_date"], c["id"]))
                  if c["id"] not in done and c["call_date"] >= last]
        if unread:
            chosen.append(unread[0])
    return sorted(chosen, key=lambda c: (c["call_date"], c["symbol"]))


def filed_calls(repository, page: int = 1000) -> list[dict[str, Any]]:
    """Every filed (not recorded) call of the repository's market: id, symbol and date, no text."""
    calls, offset = [], 0
    while True:
        rows = repository._request("GET", "transcripts", params={
            "select": "id,market,symbol,call_date,transcript_documents!inner(extraction_method)",
            "market": f"eq.{repository.market}",
            # A recording's transcript is replaced by the filed one: read only that.
            "transcript_documents.extraction_method": "not.like.speech:*",
            "order": "id.asc", "limit": str(page), "offset": str(offset),
        }) or []
        calls += [{"id": str(r["id"]), "market": r["market"], "symbol": r["symbol"],
                   "call_date": str(r["call_date"])[:10]} for r in rows]
        if len(rows) < page:
            return calls
        offset += page


def free_requests_left(session, provider: Provider) -> int | None:
    """Free-model requests left today, as OpenRouter counts them; None when it does not say."""
    try:
        response = session.get(KEY_URL, headers={"Authorization": f"Bearer {provider.api_key}"}, timeout=30)
        response.raise_for_status()
        return int(response.json()["data"]["free_model_daily_requests"]["remaining"])
    except Exception as exc:  # an unreadable counter must not stop the run
        logger.warning("Free-request counter unreadable (%s); reading on", exc)
        return None


class FreePoolBusy(RuntimeError):
    """The free model's shared pool refused the call; the next run reads it, unpaid."""


def pool_busy(exc: Exception) -> bool:
    """Whether a failure is the free model's shared upstream pool being overloaded.

    OpenRouter answers 429 with ``limit_source: upstream_provider_shared_pool``
    (z-ai/glm-5.3:free, one provider, Decart; 16 Dec 2026): not our daily
    allowance, and nothing a paid read should be bought for.
    """
    response = getattr(exc, "response", None)
    if response is None or response.status_code != 429:
        return False
    try:
        metadata = (response.json().get("error") or {}).get("metadata") or {}
    except ValueError:
        return False
    return metadata.get("limit_source") == "upstream_provider_shared_pool" or (
        metadata.get("provider_error_code") == "overloaded")


class Reader:
    """Reads one call on the free model; the paid one only after a failure that is not a busy pool."""

    def __init__(self, session, free: Provider, paid: Provider, max_cost: float, *, sleep=time.sleep):
        self.session, self.free, self.paid, self.max_cost, self.sleep = session, free, paid, max_cost, sleep
        self.spent = 0.0

    def _free(self, args):
        for attempt in range(BUSY_RETRIES + 1):
            try:
                return request_extract(self.session, self.free, *args)
            except Exception as exc:
                if not pool_busy(exc):
                    raise
                if attempt == BUSY_RETRIES:
                    raise FreePoolBusy("free model's shared pool is busy") from exc
                self.sleep(BUSY_WAIT_SECONDS)
        raise AssertionError("unreachable")

    def read(self, call, ledger):
        args = (call["symbol"], call["symbol"], call["call_date"], call["text"], ledger)
        try:
            return (self.free, *self._free(args))
        except FreePoolBusy:
            raise
        except Exception as exc:
            if self.spent >= self.max_cost:
                raise
            logger.warning("%s %s: free model failed (%s); reading with %s",
                           call["symbol"], call["call_date"], str(exc)[:200], self.paid.model)
        try:
            extraction, usage = request_extract(self.session, self.paid, *args)
        except ExtractionError as exc:
            self.spent += exc.cost_usd
            raise
        self.spent += float(usage.get("cost") or 0.0)
        return self.paid, extraction, usage


def read_and_store(reader: Reader, repository, call, ledger) -> list[dict[str, Any]]:
    """Read one call given its company's ledger; store the reading, then the ledger after it."""
    open_entries = [entry for entry in ledger if entry["status"] not in CLOSED]
    provider, extraction, usage = reader.read(call, open_entries)
    verified, dropped = verify_extraction(extraction, call["text"])
    matches = ledger_matches(verified["commitments"], open_entries)
    after = apply_call(ledger, call, verified["commitments"], matches, call["symbol"])
    now = datetime.now(UTC).isoformat(timespec="seconds")
    reading = {
        "transcript_id": call["id"], "symbol": call["symbol"], "call_date": call["call_date"],
        "model_name": provider.stored_model_name, "prompt_version": PROMPT_VERSION,
        "commitments": verified["commitments"], "highlights": verified["highlights"],
        "quotes_not_found": dropped,
        "prompt_tokens": int(usage.get("prompt_tokens") or 0),
        "completion_tokens": int(usage.get("completion_tokens") or 0),
        "cost_usd": float(usage.get("cost") or 0.0),
        "read_at": now,
    }
    stored = {
        "symbol": call["symbol"], "ledger": after,
        "call_ids": call["applied_ids"] + [call["id"]],
        "call_dates": call["applied_dates"] + [call["call_date"]],
        "updated_at": now,
    }
    repository.store_commitment_reading(reading, stored)
    return after


def run(transcripts, repository, reader: Reader, *, limit: int, workers: int = DEFAULT_WORKERS,
        symbols=None, dry_run: bool = False, free_left=lambda: None,
        deadline: float | None = None) -> dict[str, int]:
    """Read up to ``limit`` calls, a round at a time (each company's next call); counts of what happened."""
    calls = filed_calls(transcripts)
    dates = {c["id"]: c["call_date"] for c in calls}
    applied = repository.commitment_call_ids()
    counts = {"read": 0, "failed": 0, "busy": 0, "deferred": 0, "rounds": 0}

    def out_of_time() -> bool:
        return deadline is not None and time.monotonic() > deadline

    failed: set[str] = set()
    # Read once, then counted down here: OpenRouter's counter may lag a round's requests.
    left = free_left()
    if left is not None:
        limit = min(limit, max(0, left - FREE_RESERVE))
        logger.info("Free requests left today: %d; reading at most %d", left, limit)
    while counts["read"] + counts["failed"] + counts["busy"] < limit and not out_of_time():
        due = [c for c in next_calls(calls, applied, symbols) if c["symbol"] not in failed]
        due = due[: limit - counts["read"] - counts["failed"] - counts["busy"]]
        if not due:
            break
        logger.info("Round %d: %d calls%s", counts["rounds"] + 1, len(due), " (dry run)" if dry_run else "")
        if dry_run:
            for call in due:
                logger.info("  %s %s (transcript %s)", call["symbol"], call["call_date"], call["id"])
            break
        ledgers = repository.commitment_ledgers([c["symbol"] for c in due])

        def one(call, ledgers=ledgers):
            if out_of_time():
                raise OutOfTime
            text = transcripts.restore_transcript_text(call)
            if not text:
                raise ExtractionError("transcript text is not in storage")
            ids = list(applied.get(call["symbol"]) or [])
            job = call | {"text": text, "applied_ids": ids, "applied_dates": [dates.get(i, "") for i in ids]}
            return read_and_store(reader, repository, job, ledgers.get(call["symbol"]) or [])

        busy = 0
        with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
            futures = [(pool.submit(one, call), call) for call in due]
            for future, call in futures:
                try:
                    future.result()
                    applied[call["symbol"]] = (applied.get(call["symbol"]) or []) + [call["id"]]
                    counts["read"] += 1
                except FreePoolBusy:
                    failed.add(call["symbol"])
                    busy += 1
                except OutOfTime:
                    counts["deferred"] += 1
                except Exception as exc:
                    # Left for the next run; this run does not try the company again.
                    failed.add(call["symbol"])
                    counts["failed"] += 1
                    logger.error("%s %s (transcript %s) not read: %s",
                                 call["symbol"], call["call_date"], call["id"], str(exc)[:300])
        counts["rounds"] += 1
        counts["busy"] += busy
        if busy == len(due):
            logger.warning("The free model's shared pool refused every call of the round; the next run goes on")
            break
    waiting = len(next_calls(calls, applied, symbols))
    logger.info("Read %d calls in %d rounds, %d failed, %d left for a busy free pool, %d for want of time; "
                "paid fallback spent $%.4f; %d companies have a call waiting",
                counts["read"], counts["rounds"], counts["failed"], counts["busy"], counts["deferred"],
                reader.spent, waiting)
    return counts | {"waiting": waiting}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--market", default="NSE", choices=("NSE",), help="the prompt is written for Indian filings")
    parser.add_argument("--limit", type=int, default=150, help="calls to read this run")
    parser.add_argument("--symbols", nargs="*", help="only these companies")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--max-cost", type=float, default=0.10, help="US$ the paid fallback may spend this run")
    parser.add_argument("--minutes", type=float, default=RUN_MINUTES, help="start no call after this many minutes")
    parser.add_argument("--dry-run", action="store_true", help="list the calls a run would read; read none")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    import requests

    from storage.dashboard_repository import DashboardRepository
    from storage.supabase_repository import SupabaseRepository

    paid = resolve_provider(OPENROUTER)
    free = replace(paid, model=FREE_MODEL)
    session = requests.Session()
    reader = Reader(session, free, paid, args.max_cost)
    started = time.monotonic()
    counts = run(
        SupabaseRepository.from_environment(args.market), DashboardRepository.from_environment(args.market),
        reader, limit=args.limit, workers=args.workers, symbols=set(args.symbols or []) or None,
        dry_run=args.dry_run, free_left=lambda: free_requests_left(session, free),
        deadline=started + args.minutes * 60,
    )
    logger.info("Done in %.0f s: %s", time.monotonic() - started, counts)
    # Red in the workflow log only when the run read calls and every one failed.
    return 1 if counts["failed"] and not counts["read"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
