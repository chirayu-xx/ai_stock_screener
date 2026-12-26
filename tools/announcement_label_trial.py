"""Measure the event label of an announcement against filings whose right label is known.

The sheet (tests/fixtures/announcements/known_labels.json) holds 208 filings of June to December 2026, each read by hand;
``truth`` lists every label the filing supports, "none" for no event. The ``tune`` half is for writing the prompt and the
rules, the ``check`` half for judging them. Each filing is fetched from NSE's archive and read by the worker's own request
(~60 neurons); nothing is stored. The last lines score the rules alone, the model alone and the label a row would be given.

Usage::

    python -m tools.announcement_label_trial --split tune --out answers.json
    python -m tools.announcement_label_trial --split tune --answers answers.json   # score kept answers, no request

Needs ``WORKERS_AI_API_TOKEN`` and ``D1_ACCOUNT_ID``.
"""

from __future__ import annotations

import argparse
import json
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from tempfile import TemporaryDirectory

import requests

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from screener.announcements import classify  # noqa: E402
from workers.announcement_details import credentials, describe, filing_text, heading, model_reading  # noqa: E402

SHEET = Path("tests/fixtures/announcements/known_labels.json")


def answer(filing: dict, keys: tuple[str, str], folder: Path) -> dict:
    """The filing's text and the model's reading of it."""
    try:
        text = filing_text(filing["url"], folder)
        reading = model_reading(requests.Session(), *keys, heading(filing), text) if len(text) >= 200 else {}
    except Exception as exc:  # noqa: BLE001 -- one failure is a missing answer, printed as such
        return {"url": filing["url"], "error": str(exc)[:200]}
    return {"url": filing["url"], "text": text[:8000], "reading": reading}


def labels(filing: dict, kept: dict) -> dict[str, str]:
    """The event each way of deciding gives a filing, "none" for no event."""
    rules = classify({"desc": filing["subject"], "attchmntText": filing["summary"]})
    row = {**filing, "category": rules.category, "direction": rules.direction, "event": rules.event}
    row = describe(row, kept["text"], lambda *_: kept["reading"], market_cap_crore=None)
    return {"rules": rules.event or "none", "model": str(kept["reading"].get("event") or "none"), "final": row["event"] or "none"}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--split", choices=("tune", "check"), default="tune")
    parser.add_argument("--out", type=Path)
    parser.add_argument("--answers", type=Path)
    args = parser.parse_args(argv)
    sheet = [filing for filing in json.loads(SHEET.read_text()) if filing["split"] == args.split]
    if args.answers:
        answers = json.loads(args.answers.read_text())
    else:
        keys = credentials()
        if keys is None:
            parser.error("no Workers AI account or token")
        with TemporaryDirectory() as folder, ThreadPoolExecutor(4) as pool:
            answers = list(pool.map(lambda filing: answer(filing, keys, Path(folder)), sheet))
        if args.out:
            args.out.write_text(json.dumps(answers, ensure_ascii=False))
    kept = {one["url"]: one for one in answers if "error" not in one}
    print(f"{len(kept)} of {len(sheet)} filings answered")
    for one in answers:
        if "error" in one:
            print("  failed", one["url"].rsplit("/", 1)[-1], one["error"])
    score = {way: {"right": 0, "wrong": 0, "missed": 0} for way in ("rules", "model", "final")}
    for filing in sheet:
        if filing["url"] not in kept:
            continue
        found = labels(filing, kept[filing["url"]])
        for way, label in found.items():
            score[way]["right" if label in filing["truth"] else "missed" if label == "none" else "wrong"] += 1
        if any(label not in filing["truth"] for label in found.values()):
            print(f"  {filing['symbol']} {filing['date']} truth {'/'.join(filing['truth'])}: "
                  + ", ".join(f"{way} {label}" for way, label in found.items()) + f" | {kept[filing['url']]['reading'].get('line')}")
    for way, counts in score.items():
        print(f"{way:>6}: {counts['right']} right, {counts['wrong']} wrong, {counts['missed']} missed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
