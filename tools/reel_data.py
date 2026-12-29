"""Pick a day's story and write its data file: ``python -m tools.reel_data ipo|flows|filing|issues|bids [--date YYYY-MM-DD]``.

``ipo``: the mainboard issues that close that day, from ``live/NSE/ipos.json``. ``flows``: the session's
FII and DII cash-market activity and the foreign bulk and block deals of ``BIG_DEAL_CRORE`` or more, from
``live/NSE/fii-dii-flows.json`` and ``fpi-flows.json``. ``filing``: what ``tools/reel_filing.py`` chooses,
each with the time it goes out; with ``--next``, the best one not sent yet, to go out at once. ``issues``: the hour's
IPO card, for an hour with no filing (``issue_stories``). ``bids``: the day's one card of IPO subscriptions, from 17:00. Prints the files' names, or nothing when the day has
no such story (no issue closing, a holiday, figures not in yet). Reads R2 only. No price move (but what a company
listed at against its issue price, owner, 28 Dec 2026) and no opinion goes in a post, and a figure the exchange has not given is left out, never guessed.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
import tempfile
from collections.abc import Callable, Iterable
from datetime import date, datetime, time, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

from screener.numeric import round_half_up
from tools.build_reel import REELS, SENT
from tools.reel_filing import SLOTS, NoneOpened, filing_stories
from tools.reel_reading import Ask, reader
from tools.storage_peek import readable

logger = logging.getLogger(__name__)

IST = ZoneInfo("Asia/Kolkata")
SHOWN_ISSUES = 4
SHOWN_DEALS = 3
BIG_DEAL_CRORE = 100
BIDS_FROM = time(17)              # the day's bidding is over; one card a day, an issue's last day too (owner, 28 Dec 2026)
STALE_BIDS = timedelta(minutes=90)
ALL_LISTED_BY = time(12)          # until then the listings card waits for every company's opening price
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


def offer(issue: dict[str, Any]) -> dict[str, str]:
    """An issue's terms in words; one the exchange has not given is left out."""
    low, high, lot, size = (issue.get(k) for k in ("price_low", "price_high", "lot_size", "issue_size"))
    shown = {"name": short_name(issue["company"])}
    if high:
        shown["band"] = f"₹{plain(low)}–{plain(high)}" if low and low != high else f"₹{plain(high)}"
    if high and lot:
        shown |= {"lot": f"₹{grouped(lot * high)}", "shares": f"{grouped(lot)} shares"}
    if size:
        shown["size"] = f"₹{grouped(size / 1e7)} cr"
    return shown


def ipo_story(issues: Iterable[dict[str, Any]], day: date) -> dict[str, Any] | None:
    closing = [i for i in issues if i.get("board") == "Mainboard" and i.get("close_date") == day.isoformat()]
    if not closing:
        return None
    closing.sort(key=lambda issue: -(issue.get("issue_size") or 0))
    count = len(closing)

    def leaf(when: date) -> dict[str, str]:
        return {"day": str(when.day), "month": when.strftime("%B")}

    cards = [offer(issue) for issue in closing]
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


def times(value: float | None) -> str | None:
    return None if value is None else f"{round_half_up(value, 2):.2f}x"


def listing_change(issue: dict[str, Any]) -> float | None:
    """What a company listed at, in % over its issue price."""
    issued, opened = issue.get("issue_price") or issue.get("price_high"), issue.get("listing_open")
    return round_half_up((opened / issued - 1) * 100, 1) if issued and opened else None


def signed_percent(value: float) -> str:
    return f"{'+' if value > 0 else '−' if value < 0 else ''}{abs(value):.1f}%"


def issue_stories(issues: Iterable[dict[str, Any]], now: datetime) -> dict[str, dict[str, Any]]:
    """The IPO cards that are true at this hour, by name, each news once a day: who listed and at
    what premium, who opens and closes next, and from 17:00 the day's bids. Mainboard only. A listing is
    told by its opening price alone, never by what it has done since."""
    mainboard = sorted((i for i in issues if i.get("board") == "Mainboard"), key=lambda issue: -(issue.get("issue_size") or 0))
    today, tomorrow = now.date(), now.date() + timedelta(days=1)
    trading = now.time() < time(16)

    def on(field: str, day: date) -> list[dict[str, Any]]:
        return [i for i in mainboard if i.get(field) == day.isoformat()]

    def bids_at(issue: dict[str, Any]) -> datetime | None:
        """When the exchange gave the issue's bids, while they are still the latest."""
        at = issue.get("subscription_as_of") and datetime.fromisoformat(issue["subscription_as_of"])
        return at if at and issue.get("subscription_total") is not None and at.date() == today and now - at <= STALE_BIDS else None

    def terms(issue: dict[str, Any]) -> list[tuple[str, str | None]]:
        shown = offer(issue)
        return [("Price band", shown.get("band")), ("One lot", shown.get("lot")), ("Issue size", shown.get("size"))]

    def listing(issue: dict[str, Any]) -> list[tuple]:
        change = listing_change(issue) or 0.0
        return [("Listing discount" if change < 0 else "Listing premium", signed_percent(change), "up" if change > 0 else "down" if change < 0 else "flat"),
                ("Listed at", f"₹{plain(issue['listing_open'])}"),
                ("Issue price", f"₹{plain(issue.get('issue_price') or issue['price_high'])}"),
                ("Subscribed", times(issue.get("subscription_total")))]

    def listed(issues: list[dict[str, Any]]) -> str:
        if len(issues) > 1:
            return f"{len(issues)} companies listed on NSE today."
        change = listing_change(issues[0]) or 0.0
        beside = f"{abs(change):.1f}% {'above' if change > 0 else 'below'}" if change else "at"
        return f"{short_name(issues[0]['company'])} lists {beside} its issue price."

    def closing(issue: dict[str, Any]) -> list[tuple[str, str | None]]:
        return [*terms(issue)[:2], ("Subscribed so far", times(issue["subscription_total"]) if bids_at(issue) else None)]

    def bids(issue: dict[str, Any]) -> list[tuple[str, str | None]]:
        by = {row["category"]: row.get("times") for row in issue.get("subscription") or []}
        return [("Total", times(issue["subscription_total"])), *((who, times(by.get(who))) for who in ("QIB", "NII", "Retail"))]

    def count(n: int, verb: str, when: str) -> str:
        return f"{n} mainboard {'IPO' if n == 1 else 'IPOs'} {verb}{'s' if n == 1 else ''} {when}."

    def dated(day: date) -> str:
        return f"{day.strftime('%A')}, {day.day} {day.strftime('%B')}"

    def band(cell: dict[str, str]) -> str:
        return cell.get("Price band", "")

    found: dict[str, dict[str, Any]] = {}

    def add(name: str, group: list[dict[str, Any]], headline: str, when: str, cells: Callable[..., list[tuple]],
            told: Callable[[dict[str, str]], str]) -> None:
        """One card; ``told`` is what the caption gives beside each name, from its cells."""
        if not group:
            return
        shown = [{"name": short_name(i["company"]), "cells": [list(cell) for cell in cells(i) if cell[1]]} for i in group]
        lines = [": ".join(filter(None, [s["name"], told({cell[0]: cell[1] for cell in s["cells"]})])) for s in shown]
        found[f"issues-{name}"] = {
            "kind": "issues", "headline": headline, "when": when, "issues": shown[:SHOWN_ISSUES],
            "note": "Source: NSE. Not investment advice.",
            "caption": "\n\n".join([f"{headline.rstrip('.')}: {when}.", "\n".join(lines), "Source: NSE. Not investment advice."]),
            "tags": [*(tag(s["name"]) for s in shown[:SHOWN_DEALS]), "IPO", "NSE"],
        }

    if trading:
        lists = on("listing_date", today)
        priced = sorted((i for i in lists if listing_change(i) is not None), key=lambda issue: -(listing_change(issue) or 0.0))
        if priced and (len(priced) == len(lists) or now.time() >= ALL_LISTED_BY):
            add(f"{today}-listed", priced, listed(priced), dated(today), listing,
                lambda cell: f"{cell['Listed at']} ({cell.get('Listing premium') or cell['Listing discount']})")
        opens = on("open_date", today)
        add(f"{today}-opens", opens, count(len(opens), "open", "today"), dated(today), terms, band)
    closes = on("close_date", tomorrow)
    add(f"{today}-closes", closes, count(len(closes), "close", "tomorrow"), dated(tomorrow), closing, band)
    ahead = next((day for day in (today + timedelta(days=n) for n in (1, 2, 3)) if on("open_date", day)), None)
    if ahead:  # named by the day they open, so a weekend tells it once
        nexts = on("open_date", ahead)
        add(f"{ahead}-ahead", nexts, count(len(nexts), "open", "tomorrow" if ahead == tomorrow else f"on {ahead.strftime('%A')}"),
            f"{ahead.day} {ahead.strftime('%B')}", terms, band)
    if now.time() >= BIDS_FROM:
        bidding = [i for i in mainboard if (i.get("open_date") or "9") <= today.isoformat() <= (i.get("close_date") or "0") and bids_at(i)]
        if bidding:
            at = min(filter(None, map(bids_at, bidding)))
            clock = f"{at.hour % 12 or 12}:{at:%M} {'AM' if at.hour < 12 else 'PM'}"
            add(f"{today}-bids", bidding, "IPO subscription so far", f"{today.day} {today.strftime('%B')}, {clock}", bids, lambda cell: cell["Total"])
    return found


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


def yearly_sales(read, day: date) -> Callable[[str], float | None]:
    """A company's sales, in rupees, over its last four filed quarters, all on one basis (the group's first), from the
    Results page's objects; None for a bank, a half-yearly filer or a company with a quarter missing."""
    ends: list[date] = []
    end = date(day.year, 3 * ((day.month - 1) // 3) + 1, 1) - timedelta(days=1)
    while len(ends) < 5:
        ends.append(end)
        end = date(end.year, end.month - 2, 1) - timedelta(days=1)
    held: dict[tuple[str, int], dict[str, float]] = {}
    for end in ends:
        try:
            lines = read(f"live/NSE/results-lines/{end}.json")
        except FileNotFoundError:
            continue
        for row in (dict(zip(lines["fields"], cells, strict=False)) for cells in lines["rows"]):
            if row.get("revenue") and not row.get("period_days") and row.get("net_interest_income") is None:
                held.setdefault((row["symbol"], row["is_consolidated"]), {})[row["period_end"]] = row["revenue"]

    def sales(symbol: str) -> float | None:
        for basis in (1, 0):
            quarters = held.get((symbol, basis), {})
            for first in (0, 1):  # the last quarter may not be filed yet
                year = [quarters.get(end.isoformat()) for end in ends[first:first + 4]]
                if all(year):
                    return sum(year)  # type: ignore[arg-type]
        return None

    return sales


def filings(day: date, read, sent: Callable[[str], bool], *, at_once: bool = False, ask: Ask | None = None) -> dict[str, dict[str, Any]]:
    """The day's filings not sent yet, by name: each with the time it goes out, or the best one, to go out at once."""
    from screener.nse_archive import download

    sectors = read("sectors/NSE/weights.json")
    caps = {member[0]: member[1] for sector in sectors.values() for member in sector["members"] if member[1]}

    def name_of(symbol: str) -> str:
        slug = read("sectors/NSE/symbols.json")["symbols"][symbol]
        return next(short_name(m["c"]) for m in read(f"sectors/NSE/{slug}.json")["members"] if m["s"] == symbol)

    def name(symbol: str) -> str:
        return f"filing-{day}-{tag(symbol)}"

    with tempfile.TemporaryDirectory() as folder:
        found = filing_stories(
            read("live/NSE/announcements.json")["rows"], caps, day, name_of=name_of,
            fetch=lambda url: download(url, Path(folder)),
            read_that_day=lambda filed: len(read(f"live/NSE/announcements-day/{filed}.json")["rows"]),
            sales=yearly_sales(read, day), ask=ask, sent=lambda symbol: sent(name(symbol)), **({"limit": 1} if at_once else {}))
    if at_once:
        return {name(story["symbol"]): story for story in found}
    return {name(story["symbol"]): {**story, "publish_at": datetime.combine(day + timedelta(days=after), at, IST).isoformat()}
            for story, (after, at) in zip(found, SLOTS, strict=False)}


def stories(kind: str, day: date, read, sent: Callable[[str], bool], *, at_once: bool = False, now: datetime | None = None,
            ask: Ask | None = None) -> dict[str, dict[str, Any]]:
    """The day's stories of a kind, by the name of their files."""
    if kind == "filing":
        return filings(day, read, sent, at_once=at_once, ask=ask)
    if kind in ("issues", "bids"):  # the bids go out at their hour, whatever else the run sends
        cards = issue_stories(read("live/NSE/ipos.json")["rows"], datetime.combine(day, (now or datetime.now(IST)).time(), IST))
        return dict(next(([(name, card)] for name, card in cards.items() if name.endswith("-bids") == (kind == "bids") and not sent(name)), []))
    if kind == "ipo":
        story = ipo_story(read("live/NSE/ipos.json")["rows"], day)
    else:
        story = flows_story(read("live/NSE/fii-dii-flows.json")["rows"], (read("live/NSE/fpi-flows.json").get("deal_windows") or {}).get("day"), day)
    return {f"{kind}-{day}": story} if story else {}


def main() -> int:
    import requests

    from storage.object_backend import r2_from_env
    from workers.announcement_details import credentials

    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("kind", choices=["ipo", "flows", "filing", "issues", "bids"])
    parser.add_argument("--date", type=date.fromisoformat, default=datetime.now(IST).date())
    parser.add_argument("--next", action="store_true", help="filing: only the best one not sent yet, to go out at once")
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(message)s")  # to stderr: the names alone are printed
    store = r2_from_env(read_only=True)

    def read(path: str) -> dict[str, Any]:
        body = store.get(path)
        if body is None:
            raise FileNotFoundError(f"{path} is not in R2")
        return json.loads(readable(body))

    try:
        picked = stories(args.kind, args.date, read, lambda name: store.get(SENT.format(name)) is not None, at_once=args.next,
                         ask=reader(requests.Session(), credentials()) if os.environ.get("REELS_AI_IMPACT") == "true" else None)
    except NoneOpened as exc:  # the workflow turns the run red, and still sends what else it has
        logger.error("%s", exc)
        return 1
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
