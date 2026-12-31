"""Names the plans on the stock page's Growth plans card, once each, and says which were made bigger or smaller.

``python -m workers.plan_names`` (a step of the Commitments ledger workflow, hourly) takes each company's open plants, projects and
launches that have no answer yet, or whose words have changed, and asks Cloudflare's model, a third of a cent for forty. Then
those whose figure moved on the last call are asked about, once a call (`sentiment.plan_changes`).
``MOST_SPENT`` is all it may ever cost; past it, or while Cloudflare refuses, OpenRouter's free models are asked. The answers
are kept in ``live/NSE/plan-names.json`` and the companies named are published again (`workers.commitments.publish_ledgers`
puts the names on their plans). Nobody to ask, the card keeps what it has.
"""

from __future__ import annotations

import argparse
import logging
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from threading import Lock
from typing import Any

import requests

from screener.numeric import round_half_up
from sentiment.plan_changes import NEITHER, Changes, moved
from sentiment.plan_names import Plans, ask_cloudflare, request_names

logger = logging.getLogger(__name__)

OBJECT, SPENT = "plan-names", "plan-names-spent"
KINDS = frozenset({"capacity", "launch", "capex"})
CLOSED = frozenset({"done", "dropped"})
A_REQUEST, REQUESTS, SIDE_BY_SIDE = 40, 40, 4
#: Plans a request asks of whether they changed: each brings two sentences.
CHANGES_A_REQUEST = 20
#: Dollars: all that naming may ever cost, and the most one request can (its whole output used).
MOST_SPENT, A_REQUEST_AT_MOST = 1.0, 0.012
#: OpenRouter's free requests of a day left for the jobs that have no other model.
RESERVE = 150
MODELS = ("particle-ai/particle-1:free", "nvidia/nemotron-3.5-super-vl:free", "z-ai/glm-5.3:free")


class Models:
    """Who is asked: Cloudflare's model within ``budget`` dollars, then OpenRouter's free ones within ``free`` requests."""

    def __init__(self, cloudflare=None, budget: float = 0.0, openrouter=None, free: int = 0):
        self.cloudflare, self.budget, self.openrouter, self.free = cloudflare, budget, openrouter, free
        self.spent, self._lock = 0.0, Lock()

    def _reserved(self) -> bool:
        with self._lock:
            if self.cloudflare is None or self.spent + A_REQUEST_AT_MOST > self.budget:
                return False
            self.spent += A_REQUEST_AT_MOST
            return True

    def _paid(self, cost: float) -> None:
        with self._lock:
            self.spent += cost - A_REQUEST_AT_MOST

    def answer(self, asked: Plans | Changes) -> dict[int, Any] | None:
        if self._reserved():
            try:
                said, cost = self.cloudflare(asked)
                self._paid(cost)
                return said
            except requests.HTTPError as exc:  # refused, so not charged, and it would refuse the next one too
                self._paid(0.0)
                self.cloudflare = None
                logger.warning("Cloudflare refused: %s", str(exc)[:200])
            except Exception as exc:  # noqa: BLE001 -- an answer that cannot be read was still charged
                logger.warning("Cloudflare's answer was not used: %s", str(exc)[:200])
        if self.openrouter is None or self.openrouter.asked >= self.free:
            return None
        return (self.openrouter.answer(asked, set(), False) or (None, None))[1]


def waiting(ledgers: dict[str, list[dict[str, Any]]], held: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """The plans the card can show with no answer for the words they have now, the companies whose calls are newest first:
    the open ones, and those the last call said were done or dropped."""
    last = {symbol: max((entry["last_call"] for entry in ledger), default="") for symbol, ledger in ledgers.items()}
    found = [(symbol, entry) for symbol, ledger in ledgers.items() for entry in ledger
             if entry["type"] in KINDS and (entry["status"] not in CLOSED or entry["last_call"] == last[symbol])
             and ((held.get(symbol) or {}).get("plans", {}).get(entry["id"]) or {}).get("title") != entry["title"]]
    newest: dict[str, str] = {}
    for symbol, entry in found:
        newest[symbol] = max(newest.get(symbol, ""), entry["last_call"])
    return sorted(sorted(found, key=lambda one: one[0]), key=lambda one: newest[one[0]], reverse=True)


def changed(ledgers: dict[str, list[dict[str, Any]]], held: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """The open plans whose figure moved on their company's last call, not yet asked about for that call."""
    last = {symbol: max((entry["last_call"] for entry in ledger), default="") for symbol, ledger in ledgers.items()}
    return [(symbol, entry) for symbol, ledger in sorted(ledgers.items()) for entry in ledger
            if entry["type"] in KINDS and entry["status"] not in CLOSED and entry["last_call"] == last[symbol] and moved(entry)
            and ((held.get(symbol) or {}).get("sizes", {}).get(entry["id"]) or {}).get("call") != entry["last_call"]]


def _ask(models: Models, due: list, size: int, question, most: int) -> list[tuple[str, dict[str, Any], Any]]:
    """``(symbol, plan, answer)`` for what is answered, ``size`` plans a request; stops once nobody would answer one."""
    parts = [due[start:start + size] for start in range(0, min(len(due), most * size), size)]
    found = []
    with ThreadPoolExecutor(SIDE_BY_SIDE) as pool:
        for start in range(0, len(parts), SIDE_BY_SIDE):
            together = parts[start:start + SIDE_BY_SIDE]
            replies = list(pool.map(lambda some: models.answer(question(some)), together))
            found += [(*some[place], answer) for some, said in zip(together, replies, strict=True) for place, answer in (said or {}).items()]
            if None in replies:
                logger.info("Nobody to ask: what is left waits for the next run")
                break
    return found


def run(ledgers, held: dict[str, dict[str, Any]], industries: dict[str, str], models: Models, *, most: int = REQUESTS) -> set[str]:
    """Answer what waits, into ``held``; the companies that gained an answer."""

    def names(some) -> Plans:
        return Plans(tuple((symbol, industries.get(symbol) or "", entry["title"], f"{entry['value_high']} {entry.get('unit') or ''}".strip()
                            if entry.get("value_high") is not None else "", entry.get("due") or "") for symbol, entry in some))

    def changes(some) -> Changes:
        return Changes(tuple((symbol, entry["title"], *moved(entry)) for symbol, entry in some))

    named = set()
    for symbol, entry, answer in _ask(models, waiting(ledgers, held), A_REQUEST, names, most):
        held.setdefault(symbol, {"symbol": symbol, "plans": {}})["plans"][entry["id"]] = {"title": entry["title"], **answer}
        named.add(symbol)
    for symbol, entry, says in _ask(models, changed(ledgers, held), CHANGES_A_REQUEST, changes, most):
        held.setdefault(symbol, {"symbol": symbol, "plans": {}}).setdefault("sizes", {})[entry["id"]] = {"call": entry["last_call"], "says": says}
        named.add(symbol)
    return named


def with_names(ledger: list[dict[str, Any]], row: dict[str, Any] | None) -> list[dict[str, Any]]:
    """A ledger's plans with the name and growth given to the words they still have, and whether the last call resized them."""
    plans, sizes = (row or {}).get("plans", {}), (row or {}).get("sizes", {})

    def told(entry):
        named, size = plans.get(entry["id"]) or {}, sizes.get(entry["id"]) or {}
        more = {field: named[field] for field in ("name", "growth")} if named and named["title"] == entry["title"] else {}
        return entry | more | ({"resized": size["says"]} if size and size["call"] == entry["last_call"] and size["says"] != NEITHER else {})

    return [told(entry) for entry in ledger]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--requests", type=int, default=REQUESTS)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    from sentiment.llm_provider import OPENROUTER, resolve_provider
    from storage.dashboard_repository import DashboardRepository
    from workers.announcement_details import credentials
    from workers.commitments import feed_days, free_requests_left, publish_ledgers
    from workers.company_facts import Placers

    repository = DashboardRepository.from_environment("NSE")
    if (held := repository.live_rows(OBJECT)) is None:
        logger.warning("No object store: nothing to name for")
        return 0
    industries = {row["symbol"]: row.get("basic") for row in (repository.nse_sectors_object() or {}).get("rows") or []}
    ledgers = repository.commitment_ledgers(sorted(repository.commitment_call_ids()))
    session, provider, keys = requests.Session(), resolve_provider(OPENROUTER), credentials()
    before = ((repository.live_rows(SPENT) or {}).get(OBJECT) or {}).get("usd", 0.0)

    def keep(usd: float) -> bool:
        return repository.put_live_rows(SPENT, {OBJECT: {"symbol": OBJECT, "usd": round_half_up(usd, 4)}})

    # Set down as spent before it is: a run that dies half way has then not spent what nobody counted.
    budget = min(MOST_SPENT - before, args.requests * A_REQUEST_AT_MOST)
    may_pay = keys is not None and budget >= A_REQUEST_AT_MOST and bool(waiting(ledgers, held) or changed(ledgers, held)) and keep(before + budget)
    left = free_requests_left(session, provider)
    models = Models((lambda asked: ask_cloudflare(session, *keys, asked)) if may_pay else None, budget,
                    Placers(session, [replace(provider, model=model) for model in MODELS], request=request_names),
                    REQUESTS if left is None else left - RESERVE)
    named = run(ledgers, held, industries, models, most=args.requests)
    if may_pay:
        keep(before + models.spent)
        logger.info("Cloudflare: $%.4f this run, $%.4f of $%.2f in all", models.spent, before + models.spent, MOST_SPENT)
    if named:
        repository.put_live_rows(OBJECT, held)
        publish_ledgers(repository, sorted(named), feed_days(repository))
    logger.info("Plans named for %d companies; %d wait, and %d whose figure moved", len(named), len(waiting(ledgers, held)), len(changed(ledgers, held)))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
