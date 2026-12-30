"""Measure the growth filings reader (`sentiment.growth_filings`) against filings read by hand.

The sheet (tests/fixtures/growth_filings/sheet.json) holds filings of July to December 2026. ``truth`` is what a person
read in each: one entry an item, its kind, stage and figures as they should be converted; [] for a filing that announces
nothing. ``group`` says how a filing came to the sheet: "study" and "pair" were used to write the question, "random" and
"fresh" were drawn by lot and read by hand before the model's answers were seen::

    python -m tools.growth_filings_trial fetch --out texts.json                      # from NSE's archive, which refuses a home line
    python -m tools.growth_filings_trial read --texts texts.json --out answers.json  # one free request a filing
    python -m tools.growth_filings_trial score --texts texts.json --answers answers.json   # no request

``read`` keeps a model's own words, so a change to the code that converts and checks them is scored again without asking.

Nothing is stored. ``read`` needs ``OPENROUTER_API_KEY`` and goes on from the answers already in ``--out``.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import time
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from pathlib import Path
from typing import Any

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

SHEET = Path("tests/fixtures/growth_filings/sheet.json")
#: Figures compared, each by its larger end; and how near is the same.
FIGURES = ("amount", "yearly", "sales", "adds", "today", "becomes", "used")
NEAR = 0.01


def fetch(sheet: list[dict[str, Any]], out: Path) -> None:
    from workers.growth_filings import document

    def one(filing):
        time.sleep(0.5)
        try:
            return filing["url"], document(filing["url"])
        except Exception as exc:  # noqa: BLE001 -- one missing filing is printed as such
            print("not fetched:", filing["url"], str(exc)[:120])
            return filing["url"], None

    with ThreadPoolExecutor(4) as pool:
        out.write_text(json.dumps({url: text for url, text in pool.map(one, sheet) if text is not None}, ensure_ascii=False))


def read(sheet: list[dict[str, Any]], texts: dict[str, str], out: Path, minutes: float) -> None:
    import requests

    from sentiment.growth_filings import Filing, request_answers
    from sentiment.llm_provider import OPENROUTER, resolve_provider
    from workers.company_facts import Placers
    from workers.growth_filings import MODELS

    provider, session = resolve_provider(OPENROUTER), requests.Session()
    models = Placers(session, [replace(provider, model=model) for model in MODELS], request=request_answers)
    answers = json.loads(out.read_text()) if out.exists() else {}
    until = time.monotonic() + minutes * 60

    def one(filing):
        asked = Filing(filing["symbol"], filing["date"], f"{filing['subject']}. {filing['summary']}", texts[filing["url"]])
        while time.monotonic() < until:
            if answered := models.answer(asked, set(), False):
                return filing["url"], {"model": answered[0], "said": answered[1]}
            time.sleep(10)
        return filing["url"], None

    waiting = [filing for filing in sheet if filing["url"] in texts and filing["url"] not in answers and ".xml" not in filing["url"]]
    with ThreadPoolExecutor(3) as pool:
        for url, answer in pool.map(one, waiting):
            if answer:
                answers[url] = answer
                out.write_text(json.dumps(answers, ensure_ascii=False))
    print(f"{len(answers)} read, {models.asked} requests sent")


def compared(said: dict[str, Any], truth: dict[str, Any]) -> Counter:
    """How each figure and date of one item stands against the truth: right, wrong, missed."""
    counts: Counter = Counter()
    values = {field: (said.get(field) or {}).get("high") for field in FIGURES}
    values |= {"months": (said.get("lasts") or {}).get("months"), "by": (said.get("due") or {}).get("by"), "from": (said.get("due") or {}).get("from")}
    for field in {field for field, value in values.items() if value is not None} | {field for field in truth if field in values}:
        found, true = values.get(field), truth.get(field)
        near = found == true or (isinstance(found, (int, float)) and isinstance(true, (int, float)) and abs(found - true) <= NEAR * abs(true))
        # A day a filing was reckoned from ("within 24 months") may fall a day either side.
        near = near or (field in ("by", "from") and found and true and found[:7] == true[:7])
        counts["right" if near else "missed" if found is None else "wrong"] += 1
        if not near:
            print(f"    {field}: said {found}, is {true}")
    return counts


def score(sheet: list[dict[str, Any]], answers: dict[str, Any], texts: dict[str, str]) -> Counter:
    from sentiment.growth_items import checked

    counts: Counter = Counter()
    for filing in sheet:
        if filing.get("truth") is None or filing["url"] not in answers:
            continue
        items = checked(answers[filing["url"]]["said"], texts[filing["url"]], filing["date"])
        # "tie_up|acquisition": a venture that buys a plant is either, and right as either.
        truth = [{**item, "kind": next((kind for kind in item["kind"].split("|") if kind in {one["kind"] for one in items}), item["kind"].split("|")[0])}
                 for item in filing["truth"]]
        kinds = sorted(item["kind"] for item in items) == sorted(item["kind"] for item in truth)
        counts["filings"] += 1
        counts["kind right" if kinds else "kind wrong"] += 1
        if not kinds:
            print(f"{filing['symbol']} {filing['date']}: said {[item['kind'] for item in items]}, is {[item['kind'] for item in truth]}")
            continue
        for said, true in zip(sorted(items, key=lambda i: i["kind"]), sorted(truth, key=lambda i: i["kind"]), strict=True):
            print(f"{filing['symbol']} {filing['date']} {true['kind']}")
            counts += compared(said, true)
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("do", choices=("fetch", "read", "score"))
    parser.add_argument("--groups", nargs="+", default=["random", "fresh"])
    parser.add_argument("--texts", type=Path)
    parser.add_argument("--answers", type=Path)
    parser.add_argument("--out", type=Path)
    parser.add_argument("--minutes", type=float, default=20)
    args = parser.parse_args(argv)
    sheet = [filing for filing in json.loads(SHEET.read_text()) if filing["group"] in args.groups]
    if args.do == "fetch":
        fetch(sheet, args.out)
    elif args.do == "read":
        os.environ.setdefault("OUTLOOK_PROVIDER", "openrouter")
        read(sheet, json.loads(args.texts.read_text()), args.out, args.minutes)
    else:
        print(dict(score(sheet, json.loads(args.answers.read_text()), json.loads(args.texts.read_text()))))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
