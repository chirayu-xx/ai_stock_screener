"""NSE index candles: each equity index's daily bars, from the exchange's own files.

    python -m workers.index_bars              # top up the history, write the objects
    python -m workers.index_bars --max-fetches 50   # a short run

NSE's archive host publishes one file a session, ``ind_close_all_DDMMYYYY.csv``, with
every index NSE computes: open, high, low, close and volume (170 indices on 4 Dec
2026; files go back to 2012). This job keeps all of them as one history in R2
(``index-bars/NSE/history.csv.gz``), fetching only the sessions it lacks -- the newest
first, so a run cut short still leaves the latest years -- and writes, for
each index on NSE's live indices page, ``index-bars/NSE/{slug}.json.gz``, which the
dashboard's candle chart reads (dashboard/components/stock/candle-chart.tsx), then
``lines.json.gz`` and ``lines-long.json.gz``, every index's closes in one object for the
Indices page's charts, then ``index-bars/NSE/directory.json`` naming them with NSE's group and, where known, how many
constituents ``index-members/NSE/{slug}.json`` lists for the index page's table. The lists
are niftyindices.com's (``screener.index_members.nifty_constituents``; NSE's archive lacks
many); ``index_members`` keeps only the Movers indices, so nothing else changes for them.

The groups are NSE's own (``allIndices`` on nseindia.in); when it refuses, the last
directory's stand. Fixed-income indices, India VIX and the leveraged, inverse and
dividend-points versions of Nifty 50 are left out (owner, 6 Dec 2026). Yahoo is not
read. Display only: nothing scores it.
"""

from __future__ import annotations

import argparse
import csv
import gzip
import io
import json
import logging
import os
import re
from collections.abc import Callable, Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from screener.markets import NSE, resolve
from screener.numeric import round_half_up

logger = logging.getLogger(__name__)

# A missing day is a 404: a holiday, or a session NSE has not published yet.
NSE_INDEX_FILE_URL = "https://nsearchives.nseindia.com/content/indices/ind_close_all_{day:%d%m%Y}.csv"
NSE_GROUPS_URL = "https://www.nseindia.in/api/allIndices"
NSE_HEADERS = {
    "User-Agent": (
        "Mozilla/5.0 (X11; Linux x86_64) AppleWebKit/537.36 "
        "(KHTML, like Gecko) Chrome/124.0 Safari/537.36"
    ),
    "Accept": "application/json, text/csv, */*",
}

PREFIX = "index-bars/NSE"
HISTORY_KEY = f"{PREFIX}/history.csv.gz"
DIRECTORY_KEY = f"{PREFIX}/directory.json"
# The Indices page's charts: a year of daily closes, which it opens on, and every week's last
# close for its longer ranges, read only when one is picked (75 KB and 65 KB gzipped, 23 Dec 2026).
LINES_KEY = "index-bars/{market}/lines.json.gz"
LONG_LINES_KEY = "index-bars/{market}/lines-long.json.gz"
LINE_SESSIONS = 260
DAYS_KEY = "live/NSE/index-days.json"
MEMBERS_PREFIX = "index-members/NSE"
SYMBOLS_KEY = f"{MEMBERS_PREFIX}/symbols.json"
# 1D, 1M and 1Y as the screener's movers count them (workers/period_movers.py): sessions back.
CHANGE_LOOKBACKS = {"d1": 1, "m1": 21, "y1": 252}
HISTORY_DAYS = 10 * 366
# About 0.14 s a file (6 Dec 2026): ten years, ~2,600 files, is a six-minute first run; then one a day.
MAX_FETCHES = 3000

# NSE's group keys in its own page order, as the dashboard names them.
GROUPS = {
    "INDICES ELIGIBLE IN DERIVATIVES": "Derivatives",
    "BROAD MARKET INDICES": "Broad market",
    "SECTORAL INDICES": "Sectoral",
    "THEMATIC INDICES": "Thematic",
    "STRATEGY INDICES": "Strategy",
}
EXCLUDED = frozenset({
    "INDIA VIX",
    "NIFTY50 TR 2X LEVERAGE",
    "NIFTY50 PR 2X LEVERAGE",
    "NIFTY50 TR 1X INVERSE",
    "NIFTY50 PR 1X INVERSE",
    "NIFTY50 DIVIDEND POINTS",
})
_FIELDS = ("open", "high", "low", "close", "volume")
_COLUMNS = {
    "open": "Open Index Value",
    "high": "High Index Value",
    "low": "Low Index Value",
    "close": "Closing Index Value",
    "volume": "Volume",
}

Bars = dict[str, dict[str, tuple[float, ...]]]


def name_key(name: str) -> str:
    """The case- and space-blind form both NSE sources share ("NIFTY 50" / "Nifty 50")."""
    return " ".join(name.upper().split())


def index_slug(name: str) -> str:
    """The dashboard's ``indexSlug`` (dashboard/lib/indices.mjs), which names the page and the object."""
    return re.sub(r"^-+|-+$", "", re.sub(r"[^a-z0-9]+", "-", name.lower().replace("&", "")))


def _number(value: Any) -> float | None:
    try:
        number = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    return number if number == number else None


def parse_index_file(text: str, day: date) -> dict[str, dict[str, float | None]]:
    """``{index name: {open, high, low, close, volume}}`` from one session's file.

    Only rows dated ``day`` with a positive close: the file must be the session asked
    for. A missing open, high, low or volume is None (test fixtures carry the close
    alone); the caller decides whether a close is enough.
    """
    out: dict[str, dict[str, float | None]] = {}
    for row in csv.DictReader(io.StringIO(text.lstrip("﻿"))):
        name = (row.get("Index Name") or "").strip()
        try:
            stamp = datetime.strptime((row.get("Index Date") or "").strip(), "%d-%m-%Y").date()
        except ValueError:
            continue
        values = {field: _number(row.get(column)) for field, column in _COLUMNS.items()}
        if name and stamp == day and values["close"] and values["close"] > 0:
            out[name] = values
    return out


def nse_groups(payload: Any) -> dict[str, str]:
    """``{name_key: group}`` for every equity index on NSE's live indices page."""
    rows = payload.get("data") if isinstance(payload, dict) else None
    out: dict[str, str] = {}
    for row in rows if isinstance(rows, list) else []:
        group = GROUPS.get(str(row.get("key") or "").strip().upper())
        key = name_key(str(row.get("index") or ""))
        if group and key and key not in EXCLUDED:
            out.setdefault(key, group)
    return out


def nse_sizes(payload: Any) -> dict[str, int]:
    """``{name_key: members}`` as NSE counts them: the index's advances, declines and unchanged."""
    rows = payload.get("data") if isinstance(payload, dict) else None
    out: dict[str, int] = {}
    for row in rows if isinstance(rows, list) else []:
        try:
            size = sum(int(row.get(field) or 0) for field in ("advances", "declines", "unchanged"))
        except (TypeError, ValueError):
            continue
        if size:
            out.setdefault(name_key(str(row.get("index") or "")), size)
    return out


def read_history(body: bytes | None) -> Bars:
    """``{date: {name: (open, high, low, close, volume)}}`` from the stored history."""
    history: Bars = {}
    if not body:
        return history
    for row in csv.DictReader(io.StringIO(gzip.decompress(body).decode())):
        values = tuple(_number(row.get(field)) for field in _FIELDS)
        if all(value is not None for value in values):
            history.setdefault(row["date"], {})[row["name"]] = values  # type: ignore[assignment]
    return history


def write_history(history: Bars) -> bytes:
    out = io.StringIO()
    writer = csv.writer(out, lineterminator="\n")
    writer.writerow(("date", "name", *_FIELDS))
    for day in sorted(history):
        for name, values in sorted(history[day].items()):
            writer.writerow((day, name, *(f"{value:.2f}" for value in values[:4]), f"{values[4]:.0f}"))
    return gzip.compress(out.getvalue().encode(), mtime=0)


def sessions_to_fetch(have: Iterable[str], today: date, history_days: int = HISTORY_DAYS) -> list[list[date]]:
    """The weekdays the history lacks, as two passes: forward from its newest day to
    ``today``, then back from its oldest day to ``history_days`` ago, newest first.

    A day inside the stored span is never asked again: it was a holiday or NSE did not
    publish it. Each pass stops at its first failed download (fetch_sessions), so a
    day a timeout skipped is not left behind a later stored one.
    """
    stored = sorted(have)
    start = today - timedelta(days=history_days)
    if not stored:
        return [[], _weekdays(today, start)]
    newest, oldest = date.fromisoformat(stored[-1]), date.fromisoformat(stored[0])
    return [sorted(_weekdays(today, newest + timedelta(days=1))), _weekdays(oldest - timedelta(days=1), start)]


def _weekdays(latest: date, earliest: date) -> list[date]:
    """Weekdays from ``latest`` down to ``earliest``, inclusive."""
    days, day = [], latest
    while day >= earliest:
        if day.weekday() < 5:
            days.append(day)
        day -= timedelta(days=1)
    return days


def fetch_sessions(passes: list[list[date]], get: Callable[[str], Any], limit: int = MAX_FETCHES) -> Bars:
    """Each fetched session's complete bars, ``{date: {name: (o, h, l, c, v)}}``, at most ``limit`` requests."""
    found: Bars = {}
    asked = 0
    for days in passes:
        for day in days:
            if asked >= limit:
                return found
            asked += 1
            try:
                response = get(NSE_INDEX_FILE_URL.format(day=day))
            except Exception as error:  # noqa: BLE001 -- the next run resumes from here
                logger.warning("NSE index file for %s failed: %s; pass stopped", day, error)
                break
            if response.status_code == 404:
                continue
            if response.status_code != 200:
                logger.warning("NSE index file for %s: HTTP %s; pass stopped", day, response.status_code)
                break
            # Some indices print "-" for volume (Nifty50 USD, Nifty SME Emerge): no volume bar, as on the stock chart.
            rows = {
                name: (*(values[field] for field in _FIELDS[:4]), values["volume"] or 0.0)
                for name, values in parse_index_file(response.text, day).items()
                if all(values[field] is not None for field in _FIELDS[:4])
            }
            if rows:
                found[day.isoformat()] = rows  # type: ignore[assignment]
    return found


def index_object(name: str, group: str, history: Bars) -> dict[str, Any]:
    """One index's bars, ascending, as column arrays (``d`` dates; ``o h l c`` levels; ``v`` volume)."""
    columns: dict[str, list[Any]] = {"d": [], "o": [], "h": [], "l": [], "c": [], "v": []}
    for day in sorted(history):
        values = history[day].get(name)
        if values is None:
            continue
        columns["d"].append(day)
        for key, value in zip("ohlcv", values, strict=True):
            columns[key].append(int(value) if key == "v" else value)
    return {"name": name, "group": group, **columns}


def directory_entries(history: Bars, groups: dict[str, str]) -> list[dict[str, Any]]:
    """Every grouped index the history holds, by NSE's group order then name, under its archive name."""
    names: dict[str, str] = {}
    last: dict[str, str] = {}
    for day in sorted(history):
        for name in history[day]:
            if name_key(name) in groups:
                names[name_key(name)] = name
                last[name] = day
    order = list(GROUPS.values())
    entries = [
        {"name": name, "slug": index_slug(name), "group": groups[key], "last_session": last[name], **changes(name, history)}
        for key, name in names.items()
    ]
    return sorted(entries, key=lambda entry: (order.index(entry["group"]), entry["name"].lower()))


def changes(name: str, history: Bars) -> dict[str, float | None]:
    """The index's last close and its percent change over each ``CHANGE_LOOKBACKS``, None where
    its own bars do not reach that far back."""
    closes = [history[day][name][3] for day in sorted(history) if name in history[day]]
    out: dict[str, float | None] = {"close": closes[-1] if closes else None}
    for key, back in CHANGE_LOOKBACKS.items():
        base = closes[-1 - back] if len(closes) > back else None
        out[key] = round_half_up((closes[-1] / base - 1) * 100) if base else None
    return out


Closes = dict[str, dict[str, float]]


def lines_object(entries: list[dict[str, Any]], closes: Closes, days: list[str]) -> bytes:
    """Every index's closes on ``days`` in one gzipped object (dashboard/lib/index-lines.mjs reads it).

    ``closes`` is ``{index name: {date: close}}``. ``c`` holds, by slug, each day's close in
    hundredths as the difference from the index's last one, null where it has no close that day.
    An entry's ``headline`` is its place among the market's own indices, null for the rest.
    """
    columns: dict[str, list[int | None]] = {}
    for entry in entries:
        row: list[int | None] = []
        last = 0
        for day in days:
            close = closes[entry["name"]].get(day)
            if close is None:
                row.append(None)
                continue
            level = int(round_half_up(close * 100, 0))
            row.append(level - last)
            last = level
        columns[entry["slug"]] = row
    indices = [{key: entry.get(key) for key in ("name", "slug", "group", "headline")} for entry in entries]
    body = json.dumps({"indices": indices, "d": days, "c": columns}, separators=(",", ":")).encode()
    return gzip.compress(body, mtime=0)


def week_ends(days: list[str]) -> list[str]:
    """The last session of each week in ``days`` (ascending)."""
    weeks = {date.fromisoformat(day).isocalendar()[:2]: day for day in days}
    return sorted(weeks.values())


def put_lines(store, market: str, entries: list[dict[str, Any]], closes: Closes) -> None:
    """Write a market's two line objects from its indices' closes."""
    days = sorted({day for entry in entries for day in closes[entry["name"]]})
    store.put(LINES_KEY.format(market=market), lines_object(entries, closes, days[-LINE_SESSIONS:]), "application/gzip")
    store.put(LONG_LINES_KEY.format(market=market), lines_object(entries, closes, week_ends(days)), "application/gzip")


def symbol_indices(entries: list[dict[str, Any]], lists: dict[str, list[dict[str, Any]]]) -> dict[str, list[str]]:
    """``{symbol: [slug, ...]}``: the indices each stock is listed in, in the directory's order,
    for the stock page's links."""
    out: dict[str, list[str]] = {}
    for entry in entries:
        for row in lists.get(entry["slug"], []):
            out.setdefault(row["symbol"], []).append(entry["slug"])
    return out


Members = dict[str, list[tuple[str, str | None]]]


def run(
    store,
    get: Callable[[str], Any],
    today: date,
    *,
    limit: int = MAX_FETCHES,
    groups_payload: Any = None,
    fetch_members: Callable[[dict[str, int | None]], Members] | None = None,
) -> int:
    """Top up the history and write each index's object, then the directory. Returns the indices written.

    ``fetch_members`` (name -> NSE's size, to constituents) adds each index's list; one it
    misses keeps the last directory's count, whose list is still stored.
    """
    history = read_history(store.get(HISTORY_KEY))
    found = fetch_sessions(sessions_to_fetch(history, today), get, limit)
    if found:
        history.update(found)
        store.put(HISTORY_KEY, write_history(history), "application/gzip")
    logger.info("Index history: %d sessions (%d new)", len(history), len(found))

    previous = store.get(DIRECTORY_KEY)
    last = json.loads(previous)["indices"] if previous else []
    groups = nse_groups(groups_payload)
    if not groups:
        groups = {name_key(entry["name"]): entry["group"] for entry in last}
        logger.warning("NSE index groups unavailable; %d kept from the last directory", len(groups))
    entries = directory_entries(history, groups)
    if not entries:
        logger.warning("No index to publish")
        return 0
    members: Members = {}
    if fetch_members:
        sizes = nse_sizes(groups_payload)
        try:
            members = fetch_members({entry["name"]: sizes.get(name_key(entry["name"])) for entry in entries})
        except Exception as error:  # noqa: BLE001 -- the last lists stand; the candles go on
            logger.warning("Index constituents unavailable: %s", error)
    counted = {entry["name"]: entry["members"] for entry in last if entry.get("members")}
    lists: dict[str, list[dict[str, Any]]] = {}
    for entry in entries:
        body = json.dumps(index_object(entry["name"], entry["group"], history), separators=(",", ":")).encode()
        store.put(f"{PREFIX}/{entry['slug']}.json.gz", gzip.compress(body, mtime=0), "application/gzip")
        listed = members.get(entry["name"])
        if listed:
            rows = [{"symbol": symbol, "company": company} for symbol, company in listed]
            body = json.dumps({"name": entry["name"], "members": rows}, separators=(",", ":")).encode()
            store.put(f"{MEMBERS_PREFIX}/{entry['slug']}.json", body, "application/json")
            entry["members"] = len(rows)
            lists[entry["slug"]] = rows
        elif entry["name"] in counted:
            entry["members"] = counted[entry["name"]]
            stored = store.get(f"{MEMBERS_PREFIX}/{entry['slug']}.json")
            lists[entry["slug"]] = json.loads(stored)["members"] if stored else []
    if lists:
        store.put(SYMBOLS_KEY, json.dumps(symbol_indices(entries, lists), separators=(",", ":")).encode(), "application/json")
    logger.info("Constituents: %d of %d indices listed afresh", len(members), len(entries))
    headline = {name_key(index.label): place for place, index in enumerate(resolve(NSE).live_indices)}
    put_lines(
        store,
        NSE,
        [{**entry, "headline": headline.get(name_key(entry["name"]))} for entry in entries],
        {entry["name"]: {day: rows[entry["name"]][3] for day, rows in history.items() if entry["name"] in rows} for entry in entries},
    )
    # Last, so it never names an index whose object is not there yet.
    directory = {
        "market": "NSE",
        "written_at": datetime.now(UTC).isoformat(timespec="seconds"),
        "last_session": max(history) if history else None,
        "indices": entries,
    }
    store.put(DIRECTORY_KEY, json.dumps(directory, separators=(",", ":")).encode(), "application/json")
    logger.info("Wrote %d index objects", len(entries))
    return len(entries)


def main(argv: Iterable[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--max-fetches", type=int, default=MAX_FETCHES, help="archive files to read at most")
    args = parser.parse_args(list(argv) if argv is not None else None)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(name)s: %(message)s")

    import requests

    from screener.index_members import nifty_constituents
    from storage.object_backend import r2_from_env

    if not os.getenv("R2_BUCKET"):
        logger.warning("No R2 secrets: index bars not written")
        return 0
    session = requests.Session()
    session.headers.update(NSE_HEADERS)

    def get(url: str):
        return session.get(url, timeout=30)

    try:
        payload = get(NSE_GROUPS_URL).json()
    except Exception as error:  # noqa: BLE001 -- the last directory's groups stand
        logger.warning("NSE allIndices refused: %s", error)
        payload = None
    today = datetime.now(ZoneInfo("Asia/Kolkata")).date()
    store = r2_from_env(timeout_seconds=60)
    run(
        store,
        get,
        today,
        limit=args.max_fetches,
        groups_payload=payload,
        fetch_members=lambda sizes: nifty_constituents(sizes, get),
    )
    publish_day(store, payload)
    return 0


def publish_day(store, payload: Any) -> None:
    """The session's whole line of every index, once the day is over (workers/index_days.py), so the
    Indices page's 1D charts do not depend on every quote run having landed. Never fails the run."""
    from workers.index_days import day_object, nse_chart, whole_day

    try:
        stamp = payload["timestamp"] if payload else None
        body = store.get(LINES_KEY.format(market=NSE))
        if not stamp or not body:
            return
        session = datetime.strptime(stamp.split()[0], "%d-%b-%Y").date().isoformat()
        names = [entry["name"] for entry in json.loads(gzip.decompress(body))["indices"]]
        day = whole_day(names, payload, session, nse_chart)
        if day:
            store.put(DAYS_KEY, json.dumps(day_object(day, session), separators=(",", ":")).encode(), "application/json")
    except Exception as error:  # noqa: BLE001 -- the quote runs' lines stand
        logger.warning("Index day lines not written: %s", error)


if __name__ == "__main__":
    raise SystemExit(main())
