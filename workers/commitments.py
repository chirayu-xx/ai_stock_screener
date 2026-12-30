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
free model fails on, or its shared pool is too busy for, is read by the paid
GLM 5.3 Flash (~$0.002 a call), until the run has spent ``--max-cost`` (0: free
only). A run stops when the free day's requests run low, rather than paying for
the rest. Display evidence: nothing scores it.

Dispatch-only (``.github/workflows/commitments.yml``), started by cron-job.org.

Usage::

    python -m workers.commitments --limit 20 --symbols DIXON KMEW   # a trial
    python -m workers.commitments --dry-run                         # plan only
"""

from __future__ import annotations

import argparse
import logging
import os
import time
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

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
from transcripts.periods import FILED_WITHIN_DAYS

logger = logging.getLogger(__name__)

FREE_MODEL = "z-ai/glm-5.3:free"
#: Asked where GLM's pool is busy, which it was all evening on 19 Dec 2026. Free alone: it always thinks first,
#: some 16,000 tokens a call, so its paid version costs four times GLM Flash.
SECOND_FREE_MODEL = "prime-intellect/intellect-4:free"
KEY_URL = "https://openrouter.ai/api/v1/key"
#: Free requests left for the day below which a run stops: room for retries and a person's checks.
FREE_RESERVE = 25
#: The free model is one provider's pool shared by every OpenRouter user; fewer at once adds less to it.
DEFAULT_WORKERS = 4
#: A call the busy pool refuses is asked again this many times, a minute apart, before the next run takes it.
BUSY_RETRIES = 5
BUSY_WAIT_SECONDS = 60
#: Where another model may be asked, a pool found busy is left alone, as each refusal takes ~50 s: a minute, then
#: twice as long at every refusal in a row, up to this. GLM's is busy for hours; intellect-4's was for a moment, and
#: a first pause of 15 minutes sent 57 calls of 75 to the paid model (19 Dec 2026).
BUSY_PAUSE_SECONDS = 15 * 60
FIRST_PAUSE_SECONDS = 60
#: Minutes a run starts calls for. A started call can take ~15 more (busy retries, a free timeout,
#: the paid model, D1 retries), so the run ends near the hour, inside the step's 80 minutes.
RUN_MINUTES = 45


class OutOfTime(Exception):
    """The run's minutes are spent; the call waits for the next run."""


IST = ZoneInfo("Asia/Kolkata")
# A call explains the result filed at most this long before it; an older one is a previous quarter's.
RESULT_WINDOW_DAYS = 45
PUBLISH_CHUNK = 100
PUBLISH_WORKERS = 8


def next_calls(calls: list[dict[str, Any]], applied: dict[str, list[str]], symbols=None) -> list[dict[str, Any]]:
    """Each company's oldest filed call not yet applied to its ledger, the latest of them first.

    A company's own calls are read in order, but a call held this week goes before another company's from May:
    it is the one a reader opens from Concalls (20 Dec 2026: no December call was read, 324 companies waiting).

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
    return sorted(sorted(chosen, key=lambda c: c["symbol"]), key=lambda c: c["call_date"], reverse=True)


def _by_id(repository, table: str, params: dict[str, str], page: int) -> list[dict[str, Any]]:
    """Every row of a query, each page starting after the last id: D1 counts the rows an offset skips."""
    rows: list[dict[str, Any]] = []
    while True:
        after = {"id": f"gt.{rows[-1]['id']}"} if rows else {}
        batch = repository._request("GET", table, params={**params, **after, "order": "id.asc", "limit": str(page)}) or []
        rows += batch
        if len(batch) < page:
            return rows


def filed_calls(repository, page: int = 1000) -> list[dict[str, Any]]:
    """Every filed (not recorded) call of the repository's market: id, symbol and date, no text.

    Two plain reads, not one joined: D1 has no form for a join and would send it to Supabase.
    """
    calls = _by_id(repository, "transcripts", {"select": "id,market,symbol,call_date,document_id",
                                               "market": f"eq.{repository.market}"}, page)
    # A recording's transcript is replaced by the filed one: read only that.
    filed = {row["id"] for row in _by_id(repository, "transcript_documents", {
        "select": "id", "extraction_method": "not.like.speech:*"}, page)}
    return [{"id": str(r["id"]), "market": r["market"], "symbol": r["symbol"], "call_date": str(r["call_date"])[:10]}
            for r in calls if r["document_id"] in filed]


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
    """The free model's shared pool refused the call, and no paid reading was allowed; the next run reads it."""


def pool_busy(exc: Exception) -> bool:
    """Whether a failure is the free model's shared upstream pool being overloaded.

    OpenRouter answers 429 with ``limit_source: upstream_provider_shared_pool``
    (z-ai/glm-5.3:free, one provider, Decart; 16 Dec 2026): not our daily
    allowance, so `Reader` buys a paid read for it only when told to.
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


def _day_spent(exc: Exception) -> bool:
    """Whether the account's own free requests ran out: one daily count for every free model, so no other is asked."""
    response = getattr(exc, "response", None)
    return response is not None and response.status_code == 429 and not pool_busy(exc)


def _usage_cost(result) -> float:
    return (result[1] or {}).get("cost") or 0.0


class Reader:
    """Reads one call on the free model, then on ``second``, free too; the paid one after both fail, within ``max_cost``.

    A busy pool is waited out (~10 minutes) and left unpaid, unless ``pay_when_busy`` or there is a ``second``:
    then it is a failure like another, given up after one request's own retries (~50 s).
    On 19 Dec 2026 the waiting held all four workers and runs read 1-33 calls of 75.

    ``busy_pause`` is the longest a pool found busy is not asked again (0: every call asks it).

    ``request(session, provider, *args)`` is the one-call request (the commitments
    reading unless given another: `tools.extract_transcript_outlook --free-first`
    gives the outlook's), and ``cost(result)`` what its result was billed.
    """

    def __init__(self, session, free: Provider, paid: Provider, max_cost: float, *, second: Provider | None = None,
                 request=None, cost=_usage_cost, sleep=time.sleep, pay_when_busy: bool = False,
                 busy_pause: float = 0.0):
        self.session, self.paid, self.max_cost, self.sleep = session, paid, max_cost, sleep
        self.free = [free, second] if second else [free]
        # Looked up when called, so a test that patches request_extract reaches it.
        self.request = request or (lambda *args: request_extract(*args))
        self.cost = cost
        self.pay_when_busy = pay_when_busy
        self.busy_pause, self.busy_until, self.refusals = busy_pause, {}, {}
        self.spent = 0.0

    def _leave_alone(self, model: str) -> None:
        if time.monotonic() < self.busy_until.get(model, 0.0):
            return  # another worker's request, sent before the pause and refused in it, is the same refusal
        pause = min(self.busy_pause, FIRST_PAUSE_SECONDS * 2 ** self.refusals.get(model, 0))
        self.refusals[model] = self.refusals.get(model, 0) + 1
        self.busy_until[model] = time.monotonic() + pause

    def _ask_free(self, provider: Provider, args):
        if time.monotonic() < self.busy_until.get(provider.model, 0.0):
            raise FreePoolBusy("free model's shared pool was busy minutes ago")
        retries = 0 if self.pay_when_busy or len(self.free) > 1 else BUSY_RETRIES
        for attempt in range(retries + 1):
            try:
                result = self.request(self.session, provider, *args)
                self.refusals.pop(provider.model, None)
                return result
            except Exception as exc:
                if not pool_busy(exc):
                    raise
                if attempt == retries:
                    self._leave_alone(provider.model)
                    raise FreePoolBusy("free model's shared pool is busy") from exc
                self.sleep(BUSY_WAIT_SECONDS)
        raise AssertionError("unreachable")

    def one_free(self, provider: Provider, *args) -> Any:
        """One free model's own answer, for a caller that keeps it till the other's; `FreePoolBusy` while its pool is."""
        return self._ask_free(provider, args)

    def every_free(self, *args) -> list[Any]:
        """Each free model's own answer to one question, where two must agree; `FreePoolBusy` while one is busy."""
        return [self._ask_free(provider, args) for provider in self.free]

    def read(self, call, ledger):
        provider, (extraction, usage) = self.read_with(
            f"{call['symbol']} {call['call_date']}",
            call["symbol"], call["symbol"], call["call_date"], call["text"], ledger,
        )
        return provider, extraction, usage

    def read_with(self, label: str, *args):
        """``(provider, result)`` of ``request`` for one call: each free model, then the paid one, within budget."""
        failure: Exception | None = None
        for provider in self.free:
            try:
                return provider, self._ask_free(provider, args)
            except Exception as exc:
                logger.warning("%s: %s failed (%s)", label, provider.model, str(exc)[:200])
                # Busy is what is told only where every pool is: a run stops for that.
                if failure is None or isinstance(failure, FreePoolBusy):
                    failure = exc
                if _day_spent(exc):
                    break
        if self.spent >= self.max_cost or (isinstance(failure, FreePoolBusy) and not self.pay_when_busy):
            raise failure
        logger.warning("%s: reading with %s", label, self.paid.model)
        try:
            result = self.request(self.session, self.paid, *args)
        except ExtractionError as exc:
            self.spent += exc.cost_usd
            raise
        self.spent += float(self.cost(result) or 0.0)
        return self.paid, result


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


def result_before(call_date: str, broadcasts: list[str]) -> str | None:
    """The latest result announced on or before the call's India date, within ``RESULT_WINDOW_DAYS``; else None."""
    held = date.fromisoformat(call_date[:10])
    within = [(datetime.fromisoformat(at), at) for at in broadcasts]
    within = [(when, at) for when, at in within
              if held - timedelta(days=RESULT_WINDOW_DAYS) <= when.astimezone(IST).date() <= held]
    return max(within)[1] if within else None


def highlights_rows(readings: list[dict[str, Any]], broadcasts: list[str]) -> list[dict[str, Any]]:
    """One company's object rows: each read call's highlights and the result it followed, newest call first."""
    rows = [{"call_date": str(r["call_date"])[:10], "result_at": result_before(str(r["call_date"]), broadcasts),
             "highlights": r["highlights"]} for r in readings]
    return sorted(rows, key=lambda row: row["call_date"], reverse=True)


def held_days(read: list[str], feed: list[str]) -> dict[str, str]:
    """The day each read call was held, by the date it was read under: the Concalls feed's, where it has the call.

    A reading carries its transcript's date, the day the company filed it; the feed keeps the day of the call.
    Of 2,227 read calls 616 were apart, by 1-13 days, and a link from Concalls missed them (20 Dec 2026).
    """
    left, days = sorted(set(feed)), {}
    for filed in sorted(set(read)):
        since = (date.fromisoformat(filed) - timedelta(days=FILED_WITHIN_DAYS)).isoformat()
        held = max((day for day in left if since <= day <= filed), default=filed)
        days[filed] = held
        if held in left:
            left.remove(held)
    return days


def feed_days(repository) -> dict[str, list[str]]:
    """Each company's call dates on the Concalls feed."""
    days: dict[str, list[str]] = {}
    for (symbol, _quarter, _kind), day in repository.concall_call_dates().items():
        days.setdefault(symbol, []).append(day)
    return days


def redated(ledger: list[dict[str, Any]], days: dict[str, str]) -> list[dict[str, Any]]:
    """The ledger with each call under the day it was held; the stored one is left as it is."""
    return [entry | {key: days.get(entry[key], entry[key]) for key in ("first_call", "last_call") if entry.get(key)}
            | {"checks": [check | {"call_date": days.get(check["call_date"], check["call_date"])}
                          for check in entry.get("checks") or []]}
            for entry in ledger]


def publish_highlights(repository, symbols: list[str], feed: dict[str, list[str]] | None = None) -> int:
    """Rewrite each company's call-highlights object from its stored readings; how many were written."""
    written = 0
    for start in range(0, len(symbols), PUBLISH_CHUNK):
        chunk = symbols[start:start + PUBLISH_CHUNK]
        readings: dict[str, list[dict[str, Any]]] = {}
        for row in repository.commitment_highlights(chunk):
            readings.setdefault(row["symbol"], []).append(row)
        broadcasts: dict[str, list[str]] = {}
        for row in repository.result_broadcasts(chunk):
            if row.get("broadcast_at"):
                broadcasts.setdefault(row["symbol"], []).append(str(row["broadcast_at"]))
        for symbol, rows in readings.items():
            days = held_days([str(row["call_date"])[:10] for row in rows], (feed or {}).get(symbol, []))
            rows = [row | {"call_date": days[str(row["call_date"])[:10]]} for row in rows]
            written += repository.put_call_highlights_object(symbol, highlights_rows(rows, broadcasts.get(symbol, [])))
    return written


def publish_ledgers(repository, symbols: list[str], feed: dict[str, list[str]] | None = None) -> int:
    """Rewrite each company's commitments object (the stock page's Timeline) from its stored ledger; how many were written."""
    from workers.plan_names import OBJECT, with_names  # it publishes through here

    written, names = 0, repository.live_rows(OBJECT) or {}
    for start in range(0, len(symbols), PUBLISH_CHUNK):
        for row in repository.commitment_timelines(symbols[start:start + PUBLISH_CHUNK]):
            days = held_days(row["call_dates"], (feed or {}).get(row["symbol"], []))
            written += repository.put_commitments_object(
                row["symbol"], redated(with_names(row["ledger"], names.get(row["symbol"])), days), sorted(days.values()))
    return written


def publish(repository, symbols: list[str]) -> None:
    """Both of a company's objects, for each of ``symbols``, then the list of every call that has highlights."""
    feed = feed_days(repository)
    chunks = [symbols[start:start + PUBLISH_CHUNK] for start in range(0, len(symbols), PUBLISH_CHUNK)]
    with ThreadPoolExecutor(max_workers=PUBLISH_WORKERS) as pool:
        highlights = sum(pool.map(lambda chunk: publish_highlights(repository, chunk, feed), chunks))
        ledgers = sum(pool.map(lambda chunk: publish_ledgers(repository, chunk, feed), chunks))
    logger.info("Published %d companies' call highlights and %d ledgers, of %d", highlights, ledgers, len(symbols))
    read: dict[str, list[str]] = {}
    for symbol, day in repository.calls_with_highlights():
        read.setdefault(symbol, []).append(day)
    repository.put_read_calls_object(
        [[symbol, day] for symbol, dates in read.items() for day in sorted(held_days(dates, feed.get(symbol, [])).values())])


def run(transcripts, repository, reader: Reader, *, limit: int, workers: int = DEFAULT_WORKERS,
        symbols=None, dry_run: bool = False, free_left=lambda: None,
        deadline: float | None = None, read_symbols: set[str] | None = None) -> dict[str, int]:
    """Read up to ``limit`` calls, a round at a time (each company's next call); counts of what happened.

    Every company a call was read for is added to ``read_symbols``, for the caller to publish."""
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
                    if read_symbols is not None:
                        read_symbols.add(call["symbol"])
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


def read_nothing(counts: dict[str, int]) -> bool:
    """Whether a run had calls to read and read none: red, whatever stopped it. A run with none due is green."""
    return not counts["read"] and bool(counts["failed"] or counts["busy"] or counts["deferred"])


def write_summary(counts: dict[str, int], spent: float) -> None:
    """The run's counts on its GitHub page, so a run that read few calls says so without opening the log."""
    path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not path:
        return
    with open(path, "a", encoding="utf-8") as handle:
        handle.write(
            "| Read | Free pool busy | Out of time | Failed | Paid | Companies waiting |\n"
            "|---|---|---|---|---|---|\n"
            f"| {counts['read']} | {counts['busy']} | {counts['deferred']} | {counts['failed']} "
            f"| ${spent:.4f} | {counts['waiting']} |\n")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--market", default="NSE", choices=("NSE",), help="the prompt is written for Indian filings")
    parser.add_argument("--limit", type=int, default=150, help="calls to read this run")
    parser.add_argument("--symbols", nargs="*", help="only these companies")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS)
    parser.add_argument("--max-cost", type=float, default=0.20,
                        help="US$ the paid fallback may spend this run; 0 reads on the free models alone")
    parser.add_argument("--minutes", type=float, default=RUN_MINUTES, help="start no call after this many minutes")
    parser.add_argument("--dry-run", action="store_true", help="list the calls a run would read; read none")
    parser.add_argument("--publish-all", action="store_true",
                        help="rewrite every company's call-highlights and commitments objects from what is stored; read no call")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    import requests

    from storage.dashboard_repository import DashboardRepository
    from storage.supabase_repository import SupabaseRepository

    dashboard = DashboardRepository.from_environment(args.market)
    if args.publish_all:
        publish(dashboard, sorted(dashboard.commitment_call_ids()))
        return 0

    paid = resolve_provider(OPENROUTER)
    free = replace(paid, model=FREE_MODEL)
    session = requests.Session()
    reader = Reader(session, free, paid, args.max_cost, second=replace(paid, model=SECOND_FREE_MODEL),
                    pay_when_busy=True, busy_pause=BUSY_PAUSE_SECONDS)
    started = time.monotonic()
    read: set[str] = set()
    counts = run(
        SupabaseRepository.from_environment(args.market), dashboard,
        reader, limit=args.limit, workers=args.workers, symbols=set(args.symbols or []) or None,
        dry_run=args.dry_run, free_left=lambda: free_requests_left(session, free), read_symbols=read,
        deadline=started + args.minutes * 60,
    )
    if read:
        publish(dashboard, sorted(read))
    logger.info("Done in %.0f s: %s", time.monotonic() - started, counts)
    write_summary(counts, reader.spent)
    return 1 if read_nothing(counts) else 0


if __name__ == "__main__":
    raise SystemExit(main())
