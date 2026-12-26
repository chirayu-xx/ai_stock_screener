"""Pick a day's story and write its data file: ``python -m tools.reel_data ipo|flows|filing [--date YYYY-MM-DD]``.

``ipo``: the mainboard issues that close that day, from ``live/NSE/ipos.json``. ``flows``: the session's
FII and DII cash-market activity and the foreign bulk and block deals of ``BIG_DEAL_CRORE`` or more, from
``live/NSE/fii-dii-flows.json`` and ``fpi-flows.json``. ``filing``: what ``tools/reel_filing.py`` chooses,
each with the time it goes out. Prints the files' names, or nothing when the day has
no such story (no issue closing, a holiday, figures not in yet). Reads R2 only. No price move and no
opinion goes in a post, and a figure the exchange has not given is left out, never guessed.
"""

from __future__ import annotations

import argparse
import json
import logging
import re
import tempfile
from collections.abc import Iterable
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from screener.numeric import round_half_up
from tools.build_reel import REELS
from tools.reel_filing import SLOTS, filing_stories
from tools.storage_peek import readable

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
SHOWN_ISSUES = 4
SHOWN_DEALS = 3
BIG_DEAL_CRORE = 100
_LEGAL_FORM = re.compile(r"\s*(\(India\))?\s*(Limited|Ltd\.?)$", re.IGNORECASE)


def grouped(number: float) -> str:
    """A whole number with Indian digit grouping: 1234567 -> 12,34,567."""
    digits = str(int(round_half_up(abs(number), 0)))
    head, tail = digits[:-3], digits[-3:]
    pairs = [head[max(0, end - 2):end] for end in range(len(head), 0, -2)][::-1]
    return ",".join([*pairs, tail])


def signed_crore(value: float) -> str:
    return f"{'+' if value > 0 else '−'}₹{grouped(value)} cr"


def plain(number: float) -> str:
    return grouped(number) if float(number).is_integer() else f"{number:.2f}"


def short_name(company: str) -> str:
    return _LEGAL_FORM.sub("", company.strip())


def tag(words: str) -> str:
    """A symbol or a name as a hashtag, which takes letters and digits only."""
    return re.sub(r"[^A-Za-z0-9]", "", words.removesuffix(".BO"))


def ipo_story(issues: Iterable[dict[str, Any]], day: date) -> dict[str, Any] | None:
    closing = [i for i in issues if i.get("board") == "Mainboard" and i.get("close_date") == day.isoformat()]
    if not closing:
        return None
    closing.sort(key=lambda issue: -(issue.get("issue_size") or 0))
    count = len(closing)

    def leaf(when: date) -> dict[str, str]:
        return {"day": str(when.day), "month": when.strftime("%B")}

    def card(issue: dict[str, Any]) -> dict[str, str]:
        low, high, lot, size = (issue.get(k) for k in ("price_low", "price_high", "lot_size", "issue_size"))
        shown = {"name": short_name(issue["company"])}
        if high:
            shown["band"] = f"₹{plain(low)}–{plain(high)}" if low and low != high else f"₹{plain(high)}"
        if high and lot:
            shown |= {"lot": f"₹{grouped(lot * high)}", "shares": f"{grouped(lot)} shares"}
        if size:
            shown["size"] = f"₹{grouped(size / 1e7)} cr"
        return shown

    cards = [card(issue) for issue in closing]
    lines = [f"{c['name']}: {c['band']}" if "band" in c else c["name"] for c in cards]
    closes = "mainboard IPO closes" if count == 1 else "mainboard IPOs close"
    return {
        "kind": "ipo",
        "headline": f"{count} {closes} today.",
        "today": leaf(day),
        "weekday": day.strftime("%A"),
        "gone": [leaf(day - timedelta(days=2)), leaf(day - timedelta(days=1))],
        "ipos": cards[:SHOWN_ISSUES],
        "note": "Source: NSE. Read the RHP before applying. Not investment advice.",
        "caption": "\n\n".join([f"{count} {closes} today, {day.day} {day.strftime('%B')}.", "\n".join(lines),
                                "Source: NSE. Not investment advice."]),
        "tags": [*(tag(c["name"]) for c in cards[:SHOWN_DEALS]), "IPO", "NSE"],
    }


def flows_story(rows: list[dict[str, Any]], deal_day: dict[str, Any] | None, day: date) -> dict[str, Any] | None:
    session, month = day.isoformat(), day.isoformat()[:7]
    net = {row["category"]: row["net_value"] for row in rows if row["session_date"] == session}
    if not {"FII", "DII"} <= net.keys():
        return None
    totals = {who: sum(row["net_value"] for row in rows
                       if row["category"] == who and row["session_date"][:7] == month and row["session_date"] <= session)
              for who in ("FII", "DII")}
    deals = []
    if deal_day and deal_day.get("until") == session:  # an older session's deals are not today's
        deals = sorted((d for side in ("bought", "sold") for d in deal_day[side] if abs(d["net"]) >= BIG_DEAL_CRORE),
                       key=lambda d: -abs(d["net"]))[:SHOWN_DEALS]
    when = f"{day.day} {day.strftime('%b %Y')}"

    def verb(value: float) -> str:
        return "bought" if value > 0 else "sold"

    named = [(short_name(d.get("company") or d["symbol"]), d["net"]) for d in deals]
    caption = [f"FIIs net {verb(net['FII'])} ₹{grouped(net['FII'])} cr and DIIs net {verb(net['DII'])} "
               f"₹{grouped(net['DII'])} cr in the cash market on {when}."]
    if named:
        caption.append("Big foreign bulk and block deals (net):\n" + "\n".join(f"{n}: {signed_crore(v)}" for n, v in named))
    caption.append("Source: NSE provisional. Not investment advice.")
    return {
        "kind": "flows",
        "headline": "FII and DII activity",
        "when": f"{when} · cash market, net · NSE provisional",
        "flows": [{"who": who, "net": signed_crore(net[who]), "size": abs(net[who]), "sign": net[who],
                   "monthLabel": f"{day.strftime('%B')} so far", "month": signed_crore(totals[who])} for who in ("FII", "DII")],
        "deals": [{"name": n, "net": signed_crore(v), "sign": v} for n, v in named],
        "note": "Not investment advice.",
        "caption": "\n\n".join(caption),
        "tags": ["FII", "DII", "NSE", "Nifty", *(tag(d["symbol"]) for d in deals)],
    }


def filings(day: date, read) -> list[dict[str, Any]]:
    """The day's filings, each with the time it goes out."""
    from screener.nse_archive import download

    sectors = read("sectors/NSE/weights.json")
    caps = {member[0]: member[1] for sector in sectors.values() for member in sector["members"] if member[1]}

    def name_of(symbol: str) -> str:
        slug = read("sectors/NSE/symbols.json")["symbols"][symbol]
        return next(short_name(m["c"]) for m in read(f"sectors/NSE/{slug}.json")["members"] if m["s"] == symbol)

    with tempfile.TemporaryDirectory() as folder:
        stories = filing_stories(
            read("live/NSE/announcements.json")["rows"], caps, day, name_of=name_of,
            fetch=lambda url: download(url, Path(folder)),
            read_that_day=lambda filed: len(read(f"live/NSE/announcements-day/{filed}.json")["rows"]))
    return [{**story, "publish_at": datetime.combine(day + timedelta(days=after), at, IST).isoformat()}
            for story, (after, at) in zip(stories, SLOTS, strict=False)]


def stories(kind: str, day: date, read) -> dict[str, dict[str, Any]]:
    """The day's stories of a kind, by the name of their files."""
    if kind == "filing":
        return {f"filing-{day}-{tag(story['symbol'])}": story for story in filings(day, read)}
    if kind == "ipo":
        story = ipo_story(read("live/NSE/ipos.json")["rows"], day)
    else:
        story = flows_story(read("live/NSE/fii-dii-flows.json")["rows"], (read("live/NSE/fpi-flows.json").get("deal_windows") or {}).get("day"), day)
    return {f"{kind}-{day}": story} if story else {}


def main() -> int:
    from storage.object_backend import r2_from_env

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("kind", choices=["ipo", "flows", "filing"])
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(IST).date())
    args = parser.parse_args()
    store = r2_from_env(read_only=True)

    def read(path: str) -> dict[str, Any]:
        body = store.get(path)
        if body is None:
            raise FileNotFoundError(f"{path} is not in R2")
        return json.loads(readable(body))

    picked = stories(args.kind, args.date, read)
    if not picked:
        logger.warning("No %s story for %s", args.kind, args.date)
    (REELS / "data").mkdir(exist_ok=True)
    for name, story in picked.items():
        body = json.dumps({**story, "day": args.date.isoformat()}, ensure_ascii=False, indent=2)
        (REELS / "data" / f"{name}.json").write_text(f"{body}\n", encoding="utf-8")
        print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
