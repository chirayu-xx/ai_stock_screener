"""Measure the naming step (`sentiment/figure_names.py`) against the hand-made answer sheet.

The sheet (tests/fixtures/company_facts/figure_names.json) holds, for 30 companies, the names their decks and calls
used that the dictionary did not know, with the chart each belongs on; a name not under ``right`` belongs on none,
and one ending "?" may go there or nowhere. ``test`` companies were kept apart while the prompt was written. Run it
after a change to the prompt or to a driver's meaning. Both free models are asked; nothing is stored in any table.

Usage::

    python -m tools.figure_names_trial --out reports_advanced/figure_names          # the companies tuned on
    python -m tools.figure_names_trial --out reports_advanced/figure_names --test   # the ones kept apart

A model's answer is kept under ``--out`` by question, so a run stopped by a busy pool carries on from there.
Needs ``OPENROUTER_API_KEY`` from the environment or ``.env``.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import sys
import time
from dataclasses import replace
from pathlib import Path

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from sentiment.figure_names import question, request_names, settle, version  # noqa: E402
from sentiment.llm_provider import OPENROUTER, resolve_provider  # noqa: E402
from tools.publish_price_series import load_env_file  # noqa: E402
from workers.commitments import FREE_MODEL, SECOND_FREE_MODEL, pool_busy  # noqa: E402

SHEET = Path("tests/fixtures/company_facts/figure_names.json")
WAIT_SECONDS = 90


def kept_answer(session, provider, asked, folder: Path):
    """One model's answer, from an earlier run where that answered every name now asked."""
    name = hashlib.sha256(f"{provider.model} {asked['symbol']} {version(asked['group'])}".encode()).hexdigest()[:16]
    file, keys = folder / f"{name}.json", [one["key"] for one in asked["names"]]
    charts, pairs = {}, []
    if file.exists():
        rows, pairs = json.loads(file.read_text())
        charts = {(name, unit): chart for name, unit, chart in rows}
    if not file.exists() or not set(keys) <= set(charts):
        charts, pairs = request_names(session, provider, asked)
        file.write_text(json.dumps([[[*key, chart] for key, chart in charts.items()], [sorted(p) for p in pairs]]))
    # A unit read otherwise since may have left fewer names and parts to ask.
    return {key: charts[key] for key in keys}, {frozenset(pair) for pair in pairs if set(pair) <= set(asked["parts"])}


def mark(right: str, chart: str) -> str:
    """"right", "wrong" (on a chart it does not belong on) or "missed"."""
    if chart:
        return "right" if chart in right.rstrip("?").split("|") else "wrong"
    return "right" if not right or right.endswith("?") else "missed"


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--test", action="store_true", help="the companies kept apart, not the ones tuned on")
    parser.add_argument("--minutes", type=float, default=60)
    args = parser.parse_args()
    load_env_file(Path(".env"))
    args.out.mkdir(parents=True, exist_ok=True)
    paid = resolve_provider(OPENROUTER)
    models = [replace(paid, model=model) for model in (FREE_MODEL, SECOND_FREE_MODEL)]
    session, deadline = requests.Session(), time.monotonic() + args.minutes * 60
    left = {(row["symbol"], model.model): (row, model) for row in json.loads(SHEET.read_text())
            if row["test"] == args.test for model in models}
    rows = {row["symbol"]: row for row, _ in left.values()}
    answers: dict[str, dict[str, object]] = {symbol: {} for symbol in rows}
    while left and time.monotonic() < deadline:
        busy = set()
        for key, (row, model) in list(left.items()):
            if model.model in busy:
                continue
            try:
                answers[key[0]][key[1]] = kept_answer(
                    session, model, question([{"facts": row["facts"]}], row["symbol"], row["group"]), args.out)
                del left[key]
            except Exception as exc:
                # Never the error's own text: a malformed header's holds the key.
                status = getattr(getattr(exc, "response", None), "status_code", "")
                print(f"  {key[0]} {model.model}: {type(exc).__name__} {status}", flush=True)
                if pool_busy(exc):
                    busy.add(model.model)
        if left:
            time.sleep(WAIT_SECONDS)
    totals = {who: {"right": 0, "wrong": 0, "missed": 0, "charted": 0} for who in (*(m.model for m in models), "both")}
    for symbol, said in answers.items():
        if len(said) < len(models):
            print(f"{symbol}: not answered by both")
            continue
        row = rows[symbol]
        asked, readings = question([{"facts": row["facts"]}], symbol, row["group"]), [{"facts": row["facts"]}]
        settle(readings, symbol, row["group"], asked, list(said.values()))
        for name in asked["names"]:
            right = row["right"].get(name["key"][0], "")
            charts = {model: answer[0][name["key"]] for model, answer in said.items()}
            first, second = charts.values()
            charts["both"] = first if first == second else ""
            for who, chart in charts.items():
                outcome = mark(right, chart)
                totals[who][outcome] += 1
                totals[who]["charted"] += bool(chart)
                if outcome != "right":
                    print(f"  {symbol} {who.split('/')[-1]}: {outcome}: {' '.join(name['key'])} -> {chart or 'none'} "
                          f"(sheet: {right or 'none'})")
        joined = {(fact["scope"], fact["part"]) for fact in readings[0]["facts"] if fact.get("part")}
        if joined:
            print(f"  {symbol} one part: {sorted(joined)}")
    for who, counts in totals.items():
        print(who, counts)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
