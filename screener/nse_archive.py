"""NSE's archive host, which still serves a script where ``www.nseindia.com/api`` refuses one (3 Dec 2026).

Its RSS feeds list the latest filings of a kind, each with a link to the
filing's document on the same host. A feed holds a fixed number of items --
the results feed 20, which at the November 2026 peak was some 15 minutes of
filings -- so ``workers.nse_feeds`` reads them every few minutes and keeps
what it saw. A feed item names the company, not its symbol; the document
names both, so each document is read once for the fields an index needs and
turned into the record the API used to serve (``results_record``,
``shareholding_record``). Everything after that is unchanged.
"""

from __future__ import annotations

import csv
import html
import io
import re
import xml.etree.ElementTree as ET
from datetime import date, datetime

ARCHIVE = "https://nsearchives.nseindia.com"
FEEDS = {
    "results": f"{ARCHIVE}/content/RSS/Integrated_Filing_Financials.xml",
    "shareholding": f"{ARCHIVE}/content/RSS/Shareholding_Pattern.xml",
}
SYMBOL_CHANGES_URL = f"{ARCHIVE}/content/equities/symbolchange.csv"
_NUMBER = re.compile(r"_(\d+)_\d+_WEB\.xml$", re.IGNORECASE)
_AS_ON = re.compile(r"AS ON DATE\s*:\s*(\d{1,2}-[A-Za-z]{3}-\d{4})")


def parse_feed(text: str) -> list[dict[str, str]]:
    """A feed's items, newest first as served: title, link, description and ``published``."""
    return [
        {
            "title": (item.findtext("title") or "").strip(),
            "link": (item.findtext("link") or "").strip(),
            "description": (item.findtext("description") or "").strip(),
            "published": (item.findtext("pubDate") or "").strip(),
        }
        for item in ET.fromstring(text).iter("item")
    ]


def document_fact(text: str, tag: str) -> str | None:
    """The first value of ``tag`` in an XBRL document, any prefix, as text."""
    match = re.search(rf"<[\w-]+:{tag}\b[^>]*>\s*([^<]+?)\s*</", text or "")
    # XML escapes its text: GMR Power and Urban Infra files as GMRP&amp;UI.
    return html.unescape(match.group(1)) if match else None


def symbol_changes(text: str) -> dict[str, str]:
    """Old symbol to the one it trades under now, from NSE's list of changes.

    A document keeps the symbol the company filed under (ICICIPRULI, renamed
    ICICILIFE on 23 Oct 2026). A symbol later taken up again is current, not renamed.
    """
    changes = []
    for raw in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
        row = {(k or "").strip(): (v or "").strip().upper() for k, v in raw.items()}
        try:
            when = datetime.strptime(row.get("EFFECTIVE DATE", ""), "%d-%b-%Y")
        except ValueError:
            continue
        if row.get("OLD SYMBOL") and row.get("NEW SYMBOL"):
            changes.append((when, row["OLD SYMBOL"], row["NEW SYMBOL"]))
    renamed: dict[str, str] = {}
    for _, old, new in sorted(changes):
        renamed.pop(new, None)
        renamed[old] = new
    current = {}
    for old in renamed:
        symbol, seen = old, {old}
        while symbol in renamed and renamed[symbol] not in seen:
            symbol = renamed[symbol]
            seen.add(symbol)
        current[old] = symbol
    return current


def _number(link: str) -> str | None:
    match = _NUMBER.search(link)
    return match.group(1) if match else None


def results_record(item: dict[str, str], text: str) -> dict | None:
    """A results feed item and its document as an integrated-filing index record.

    The id is the document's number, prefixed so it never equals an API
    ``seq_Id``: a filing first stored from the API is read once more. A
    revision's time goes where the API put it, so it never counts as the
    quarter's first broadcast.
    """
    symbol = document_fact(text, "Symbol")
    end = document_fact(text, "DateOfEndOfReportingPeriod")
    number = _number(item["link"])
    if not (symbol and end and number):
        return None
    try:
        period_end = date.fromisoformat(end)
    except ValueError:
        return None
    revision = "|revision|" in item["description"].lower()
    return {
        "symbol": symbol.upper(),
        "qe_Date": period_end.strftime("%d-%b-%Y"),
        "consolidated": document_fact(text, "NatureOfReportStandaloneConsolidated") or "",
        "seq_Id": f"if:{number}",
        "xbrl": item["link"],
        "cmName": item["title"] or None,
        "revised_Date" if revision else "broadcast_Date": item["published"],
    }


def shareholding_record(item: dict[str, str], text: str) -> dict | None:
    """A shareholding feed item and its document as the index record ``quarter_filings`` reads."""
    symbol = document_fact(text, "Symbol")
    as_on = _AS_ON.search(item["description"])
    number = _number(item["link"])
    if not (symbol and as_on and number):
        return None
    return {
        "symbol": symbol.upper(),
        "date": as_on.group(1),
        "broadcastDate": item["published"],
        "xbrl": item["link"],
        "recordId": f"shp:{number}",
        "name": item["title"] or None,
    }


RECORDS = {"results": results_record, "shareholding": shareholding_record}
