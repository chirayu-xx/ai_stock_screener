"""How right the figures on the Drivers tab are, over every company at once: checked by code daily, scored weekly.

``python -m workers.figure_audit --due`` (a step of the hourly Company figures run) does whichever is due:

* the **audit**, once a day: every figure of every company through ``screener.figure_checks``, into
  ``live/NSE/figure-audit.json``: a company's counts, its doubted figures, and how much a wrong one would mislead.
  ``workers.company_facts --place`` takes the companies in that order. No model is asked.
* the **score**, once a week: ``SAMPLE`` figures drawn by lot from all of them, each looked at again with its passage
  and its company's memory by the free models that place figures. A figure is wrong only when two of them say so.
  ``live/NSE/figure-scores.json`` keeps a row a week: the share right, how far off that can be, and what was wrong.

Neither changes a figure or a page. Both objects are for the admin and the next run; the site's object gate serves neither.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import random
import time
from collections import Counter
from collections.abc import Callable, Iterable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

from screener import figure_checks
from screener.business_figures import business_name, drivers_of, fold, group_of
from screener.numeric import round_half_up
from sentiment import figure_placement
from workers.company_facts import AUDIT, PLACERS, Placers, deck

logger = logging.getLogger(__name__)

SCORES = "figure-scores"
#: Hourly runs start some minutes apart: a day and a week, less an hour.
AUDIT_EVERY, SCORE_EVERY = timedelta(hours=23), timedelta(days=6, hours=23)
#: Within 4 or 5 points of the truth for one week, 2 for the last four together.
SAMPLE = 120
WEEKS_TOGETHER, WEEKS_KEPT = 4, 104
#: Free requests left for the calls and decks.
RESERVE = 150
WORKERS = 6
SCORE_MINUTES = 25


def company(repository, symbol: str, industry: str | None, filings: list[dict[str, Any]]) -> tuple[dict[str, Any], list[dict[str, Any]]] | None:
    """A company's file as it would be published now, and its readings; None where it has none."""
    readings = repository.fact_readings(symbol)
    body = fold(symbol, industry, readings, filings)
    return (body, readings) if body else None


def audit(repository, symbols: Iterable[str], industries: dict[str, str]) -> dict[str, dict[str, Any]]:
    """Every company's row; one that fails is left out and said."""
    symbols = sorted(symbols)
    filings = repository.quarterly_filings(symbols)

    def one(symbol: str) -> dict[str, Any] | None:
        try:
            found = company(repository, symbol, industries.get(symbol), filings.get(symbol, []))
            return figure_checks.summary(symbol, figure_checks.checked(symbol, *found, filings.get(symbol, []))) if found else None
        except Exception as exc:  # noqa: BLE001 -- one company's failure must not cost the others their audit
            logger.error("%s not audited: %s", symbol, str(exc)[:200])
            return None

    with ThreadPoolExecutor(WORKERS) as pool:
        return {row["symbol"]: row for row in pool.map(one, symbols) if row}


def totals(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    rows = list(rows)
    return {"companies": len(rows), **{name: sum(row[name] for row in rows) for name in ("figures", "backed", "alone", "doubted")},
            "kinds": dict(Counter(why for row in rows for doubt in row["doubts"] for why in doubt["why"]).most_common())}


# --- the week's score ------------------------------------------------------

def drawn(rows: dict[str, dict[str, Any]], size: int, seed: str) -> dict[str, list[int]]:
    """``size`` figures drawn by lot from all the companies' together: the places in each company's list. Every figure is as
    likely as another, so a company with many is drawn more; the same seed draws the same."""
    every = [(symbol, place) for symbol in sorted(rows) for place in range(rows[symbol]["figures"])]
    found: dict[str, list[int]] = {}
    for symbol, place in random.Random(seed).sample(every, min(size, len(every))):
        found.setdefault(symbol, []).append(place)
    return found


def fact_of(one: dict[str, Any], body: dict[str, Any], readings: list[dict[str, Any]]) -> tuple[dict[str, Any], dict[str, Any]] | None:
    """The reading a shown figure came from and the fact itself."""
    source = body["sources"][one["source"]]
    reading = next((r for r in readings if (r["source"], r["source_id"]) == (source["kind"], source["id"])), None)
    fact = next((f for f in (reading or {}).get("facts", ()) if (f["figure"], f["quote"]) == (one["figure"], one["quote"])), None)
    return (reading, fact) if fact else None


def looked_at(one: dict[str, Any], symbol: str, body: dict[str, Any], readings: list[dict[str, Any]], promises: list[dict[str, Any]],
              text_of: Callable[[dict[str, Any]], str], placers) -> tuple[str, list[str]]:
    """``("right" | "wrong" | "undecided", what is wrong)``: up to two free models, neither told how the figure was read."""
    if (found := fact_of(one, body, readings)) is None:
        return "undecided", []
    reading, stored = found
    # A copy, with what an earlier look decided left out: this one must not lean on it, and nothing is stored.
    fact = {name: value for name, value in stored.items() if name != "placed"}
    drivers = drivers_of(body["group"])
    lines = figure_placement.memory(body, [fact], symbol, drivers)
    asked = figure_placement.about([fact], reading, text_of(reading), lines, symbol, drivers, promises)
    for question in asked[:1]:
        for _ in range(2):
            answered = placers.answer(question, figure_placement.heard(question), False)
            if answered is None or 0 not in answered[1]:
                return "undecided", []
            figure_placement.settle(fact, answered[1][0], question, answered[0], drivers)
            if fact["placed"]["does"] != "asked":
                break
    placed = fact.get("placed") or {}
    if placed.get("does") == "kept":
        return "right", []
    if placed.get("does") == "moved":
        return "wrong", ["on another line's place"]
    return ("wrong", placed["why"]) if placed.get("does") == "held" else ("undecided", [])


def share(right: int, looked: int) -> dict[str, float | None]:
    """The share right in %, and between what the truth lies 19 times in 20 (Wilson's interval)."""
    if not looked:
        return {"share": None, "low": None, "high": None}
    z, p = 1.96, right / looked
    middle, spread = p + z * z / (2 * looked), z * math.sqrt(p * (1 - p) / looked + z * z / (4 * looked * looked))
    return {"share": round_half_up(100 * p, 1), **{name: round_half_up(100 * (middle + sign * spread) / (1 + z * z / looked), 1)
                                                  for name, sign in (("low", -1), ("high", 1))}}


def score(repository, rows: dict[str, dict[str, Any]], industries: dict[str, str], placers, text_of, *, size: int, day: str,
          free_left: int | None = None, deadline: float | None = None) -> dict[str, Any]:
    """The week's row."""
    chosen = drawn(rows, size, day)
    filings = repository.quarterly_filings(sorted(chosen))
    promises = repository.commitment_ledgers(sorted(chosen))
    counts, kinds, by_state = Counter(), Counter(), {name: Counter() for name in ("backed", "alone", "doubted")}

    def stop() -> bool:
        return (free_left is not None and placers.asked >= free_left - RESERVE) or (deadline is not None and time.monotonic() > deadline)

    def of(symbol: str) -> list[tuple[str, str, list[str]]]:
        found = None if stop() else company(repository, symbol, industries.get(symbol), filings.get(symbol, []))
        if found is None:
            return []
        seen, said = figure_checks.checked(symbol, *found, filings.get(symbol, [])), []
        for place in chosen[symbol]:
            if place >= len(seen) or stop():  # the file has changed since the audit, or the run is over
                continue
            try:
                verdict, why = looked_at(seen[place], symbol, *found, promises.get(symbol, []), text_of, placers)
            except Exception as exc:  # noqa: BLE001 -- a document that cannot be had says nothing of the figure
                logger.warning("%s: a figure was not looked at: %s", symbol, str(exc)[:200])
                verdict, why = "undecided", []
            said.append((figure_checks.state(seen[place]), verdict, why))
        return said

    with ThreadPoolExecutor(WORKERS) as pool:
        for said in pool.map(of, sorted(chosen)):
            for state, verdict, why in said:
                counts[verdict] += 1
                by_state[state][verdict] += 1
                kinds.update(why)
    return {"week": day, "drawn": size, **{name: counts[name] for name in ("right", "wrong", "undecided")},
            **share(counts["right"], counts["right"] + counts["wrong"]), "kinds": dict(kinds.most_common()),
            "by_state": {name: [found["right"], found["wrong"]] for name, found in by_state.items()}}


def together(scores: list[dict[str, Any]]) -> dict[str, float | None]:
    """The last weeks as one sample."""
    last = scores[-WEEKS_TOGETHER:]
    return share(sum(row["right"] for row in last), sum(row["right"] + row["wrong"] for row in last))


# --- a run -----------------------------------------------------------------

def due(written: dict[str, Any] | None, every: timedelta, now: datetime) -> bool:
    return written is None or now - datetime.fromisoformat(written["written_at"]) >= every


def report(found: dict[str, Any], scores: list[dict[str, Any]]) -> str:
    """What the run's page shows."""
    if not found["figures"]:
        return "No figure is shown for any company."
    lines = [f"**{found['figures']:,} figures of {found['companies']:,} companies**", "", "| | Figures | Share |", "|---|---|---|",
             *(f"| {label} | {found[name]:,} | {100 * found[name] / found['figures']:.0f}% |" for label, name in
               (("Backed by something else", "backed"), ("On one reading", "alone"), ("Doubted", "doubted"))),
             "", "Doubts: " + (", ".join(f"{why} {n}" for why, n in found["kinds"].items()) or "none")]
    if scores and scores[-1]["share"] is not None:
        last, four = scores[-1], together(scores)
        lines += ["", f"**Right: {last['share']}%** of {last['right'] + last['wrong']} drawn by lot in the week of {last['week']} "
                  f"({last['low']} to {last['high']}); last {min(len(scores), WEEKS_TOGETHER)} weeks {four['share']}% ({four['low']} to {four['high']}). "
                  f"Wrong: {', '.join(f'{why} {n}' for why, n in last['kinds'].items()) or 'none'}."]
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--due", action="store_true", help="audit and score only where a day, or a week, has passed since the last")
    parser.add_argument("--score", action="store_true", help="score now, whatever is due")
    parser.add_argument("--sample", type=int, default=SAMPLE)
    parser.add_argument("--dry-run", action="store_true", help="store nothing")
    parser.add_argument("--out", type=Path, help="also write the rows and the score here")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    from storage.dashboard_repository import DashboardRepository

    started, now = time.monotonic(), datetime.now(UTC)
    repository = DashboardRepository.from_environment(args.market)
    held, past = repository.live_object(AUDIT), repository.live_object(SCORES)
    industries = {row["symbol"]: business_name(row["symbol"], row.get("basic")) for row in (repository.nse_sectors_object() or {}).get("rows") or []}
    if args.due and not due(held, AUDIT_EVERY, now):
        logger.info("Audited %s; not due", held["written_at"])
        rows = {row["symbol"]: row for row in held["rows"]}
    else:
        rows = audit(repository, {symbol for symbol in repository.fact_companies() if group_of(industries.get(symbol))}, industries)
        if rows and not args.dry_run:
            repository.put_live_rows(AUDIT, rows)
    scores = list((past or {}).get("rows") or [])
    if rows and (args.score or (args.due and due(past, SCORE_EVERY, now))):
        week = scored(repository, rows, industries, args.sample, now, started + SCORE_MINUTES * 60)
        scores = [*scores, week][-WEEKS_KEPT:]
        if week["share"] is not None and not args.dry_run:
            repository.put_figure_scores(scores)
    text = report(totals(rows.values()), scores)
    logger.info("%s", text)
    if path := os.environ.get("GITHUB_STEP_SUMMARY"):
        with open(path, "a", encoding="utf-8") as page:
            page.write(text + "\n")
    if args.out:
        args.out.write_text(json.dumps({"rows": list(rows.values()), "scores": scores}, ensure_ascii=False))
    return 0


def scored(repository, rows, industries, size: int, now: datetime, deadline: float) -> dict[str, Any]:
    """The score with production's models and documents."""
    import requests

    from sentiment.llm_provider import OPENROUTER, resolve_provider
    from storage.supabase_repository import SupabaseRepository
    from workers.commitments import filed_calls, free_requests_left

    transcripts = SupabaseRepository.from_environment(repository.market)
    calls = {call["id"]: call for call in filed_calls(transcripts)}

    def text_of(reading: dict[str, Any]) -> str:
        if reading["source"] == "presentation":
            return deck(reading["source_id"])[0]
        if not (text := transcripts.restore_transcript_text(calls[reading["source_id"]])):
            raise ValueError("transcript text is not in storage")
        return text

    session, provider = requests.Session(), resolve_provider(OPENROUTER)
    placers = Placers(session, [replace(provider, model=model) for model in PLACERS])
    return score(repository, rows, industries, placers, text_of, size=size, day=now.date().isoformat(),
                 free_left=free_requests_left(session, provider), deadline=deadline)


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
