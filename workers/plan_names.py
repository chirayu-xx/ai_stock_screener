"""Names the plans on the stock page's Growth plans card, once each, with free models only.

``python -m workers.plan_names`` (a step of the Commitments ledger workflow, hourly) takes each company's open plants and
launches that have no answer yet, or whose words have changed, asks OpenRouter's free models and, while they are all busy,
Cloudflare's, and keeps the answers in ``live/NSE/plan-names.json``. The companies named are then published again
(`workers.commitments.publish_ledgers` puts the names on their plans). Both busy, the card keeps what it has.
"""

from __future__ import annotations

import argparse
import logging
from dataclasses import replace
from typing import Any

from sentiment.plan_names import Plans, ask_cloudflare, request_names

logger = logging.getLogger(__name__)

OBJECT = "plan-names"
KINDS = frozenset({"capacity", "launch"})
CLOSED = frozenset({"done", "dropped"})
A_REQUEST, REQUESTS = 40, 12
#: Requests a run may make of Cloudflare's allowance, most of which the announcements need.
BACKUP_REQUESTS = 2
RESERVE = 150
MODELS = ("particle-ai/particle-1:free", "nvidia/nemotron-3.5-super-vl:free", "z-ai/glm-5.3:free")


def waiting(ledgers: dict[str, list[dict[str, Any]]], held: dict[str, dict[str, Any]]) -> list[tuple[str, dict[str, Any]]]:
    """The open plans with no answer for the words they have now, the companies whose calls are newest first."""
    found = [(symbol, entry) for symbol, ledger in ledgers.items() for entry in ledger
             if entry["type"] in KINDS and entry["status"] not in CLOSED
             and ((held.get(symbol) or {}).get("plans", {}).get(entry["id"]) or {}).get("title") != entry["title"]]
    newest: dict[str, str] = {}
    for symbol, entry in found:
        newest[symbol] = max(newest.get(symbol, ""), entry["last_call"])
    return sorted(sorted(found, key=lambda one: one[0]), key=lambda one: newest[one[0]], reverse=True)


def run(ledgers, held: dict[str, dict[str, Any]], industries: dict[str, str], models, backup=None, *, requests: int = REQUESTS) -> set[str]:
    """Answer what waits, into ``held``; the companies that gained a name. Stops at the first request nobody would answer."""
    named: set[str] = set()
    due, backups = waiting(ledgers, held), 0
    for start in range(0, min(len(due), requests * A_REQUEST), A_REQUEST):
        some = due[start:start + A_REQUEST]
        asked = Plans(tuple((symbol, industries.get(symbol) or "", entry["title"], f"{entry['value_high']} {entry.get('unit') or ''}".strip()
                             if entry.get("value_high") is not None else "", entry.get("due") or "") for symbol, entry in some))
        said = (models.answer(asked, set(), False) or (None, None))[1]
        if said is None and backup and backups < BACKUP_REQUESTS:
            backups += 1
            try:
                said = backup(asked)
            except Exception as exc:  # noqa: BLE001 -- its allowance is spent, or it is down: the cards keep what they have
                logger.warning("The backup did not answer: %s", str(exc)[:200])
        if said is None:
            logger.info("Every free model is busy: %d plans wait for the next run", len(due) - start)
            break
        for place, answer in said.items():
            symbol, entry = some[place]
            held.setdefault(symbol, {"symbol": symbol, "plans": {}})["plans"][entry["id"]] = {"title": entry["title"], **answer}
            named.add(symbol)
    return named


def with_names(ledger: list[dict[str, Any]], row: dict[str, Any] | None) -> list[dict[str, Any]]:
    """A ledger's plans with the name, growth and weight given to the words they still have."""
    plans = (row or {}).get("plans", {})
    return [entry | {field: answer[field] for field in ("name", "growth", "weight")}
            if (answer := plans.get(entry["id"])) and answer["title"] == entry["title"] else entry for entry in ledger]


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--requests", type=int, default=REQUESTS)
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    import requests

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
    session, provider = requests.Session(), resolve_provider(OPENROUTER)
    left, keys = free_requests_left(session, provider), credentials()
    models = Placers(session, [replace(provider, model=model) for model in MODELS], request=request_names)
    named = run(ledgers, held, industries, models, (lambda asked: ask_cloudflare(session, *keys, asked)) if keys else None,
                requests=args.requests if left is None else max(0, min(args.requests, left - RESERVE)))
    if named:
        repository.put_live_rows(OBJECT, held)
        publish_ledgers(repository, sorted(named), feed_days(repository))
    logger.info("Plans named for %d companies; %d wait", len(named), len(waiting(ledgers, held)))
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
