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
import zipfile
from datetime import date, datetime
from pathlib import Path

ARCHIVE = "https://nsearchives.nseindia.com"
FEEDS = {
    "results": f"{ARCHIVE}/content/RSS/Integrated_Filing_Financials.xml",
    "shareholding": f"{ARCHIVE}/content/RSS/Shareholding_Pattern.xml",
    # Announcements hold the whole day; board meetings the latest 10.
    "announcements": f"{ARCHIVE}/content/RSS/Online_announcements.xml",
    "board-meetings": f"{ARCHIVE}/content/RSS/Board_Meetings.xml",
}
SYMBOL_CHANGES_URL = f"{ARCHIVE}/content/equities/symbolchange.csv"
_NUMBER = re.compile(r"_(\d+)_\d+_WEB\.xml$", re.IGNORECASE)
_AS_ON = re.compile(r"AS ON DATE\s*:\s*(\d{1,2}-[A-Za-z]{3}-\d{4})")
_MEETING = re.compile(r"^(.*?)\s*\|\s*Meeting Date:\s*(\d{1,2}-[A-Za-z]{3}-\d{4})", re.DOTALL)
_SUBJECT = "|SUBJECT:"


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


def _company_key(name) -> str:
    words = re.sub(r"[^A-Z0-9]+", " ", str(name or "").upper()).split()
    return " ".join("LIMITED" if word == "LTD" else word for word in words)


def company_symbols(*lists: str) -> dict[str, str]:
    """Company name to symbol, from NSE's equity lists (mainboard and SME headers alike).

    A name two symbols share -- a company and its DVR shares -- maps to neither.
    """
    found: dict[str, set[str]] = {}
    for text in lists:
        for raw in csv.DictReader(io.StringIO(text.lstrip("\ufeff"))):
            # A row with more fields than the header keeps the extras under None, as a list.
            record = {k.strip().replace("_", " "): (v or "").strip() for k, v in raw.items() if k is not None}
            key, symbol = _company_key(record.get("NAME OF COMPANY")), record.get("SYMBOL", "").upper()
            if key and symbol:
                found.setdefault(key, set()).add(symbol)
    return {key: symbols.pop() for key, symbols in found.items() if len(symbols) == 1}


def symbol_for(item: dict[str, str], symbols: dict[str, str]) -> str | None:
    """A PDF-only item's symbol: its company's name, else the symbol its file is named by.

    None for a company NSE's equity lists do not carry (a fund declaring its NAV).
    """
    found = symbols.get(_company_key(item["title"]))
    if found:
        return found
    prefix = item["link"].rsplit("/", 1)[-1].split("_", 1)[0].upper()
    return prefix if prefix in set(symbols.values()) else None


def announcement_record(item: dict[str, str], symbol: str) -> dict:
    """An announcements feed item as the API's announcement record.

    The id is the attachment's address: the feed carries no ``seq_id``, and a
    filing stored from the API is known by the same address.
    """
    text, _, subject = item["description"].rpartition(_SUBJECT)
    if not _:
        text, subject = item["description"], ""
    return {
        "symbol": symbol,
        "sm_name": item["title"] or None,
        "desc": subject.strip(),
        "attchmntText": text.strip().rstrip("|").strip(),
        "attchmntFile": item["link"],
        "an_dt": item["published"],
        "sort_date": item["published"],
        "seq_id": item["link"],
    }


def meeting_record(item: dict[str, str], symbol: str) -> dict | None:
    """A board-meetings feed item as the API's board-meeting record; None when it names no meeting date."""
    match = _MEETING.match(item["description"])
    if not match:
        return None
    return {
        "bm_symbol": symbol,
        "bm_date": match.group(2),
        "bm_purpose": match.group(1).strip(),
        "bm_timestamp": item["published"],
        "sm_name": item["title"] or None,
    }


def download(url: str, folder: Path, *, timeout: int = 60) -> Path:
    """An archive document saved in ``folder`` (a zip's first file, extracted), as ``nse``'s
    ``download_document`` did before NSE's session request was refused."""
    import requests

    from screener.quarterly_results import REQUEST_HEADERS

    response = requests.get(url, headers=REQUEST_HEADERS, timeout=timeout)
    response.raise_for_status()
    path = Path(folder) / url.rsplit("/", 1)[-1].split("?", 1)[0]
    path.write_bytes(response.content)
    if path.suffix.lower() == ".zip":
        with zipfile.ZipFile(path) as archive:
            name = archive.namelist()[0]
            archive.extract(name, folder)
        path.unlink()
        return Path(folder) / name
    return path


# Records built from the item and its document (DOCUMENT_RECORDS), or from the
# item and the symbol its company's name gives (NAMED_RECORDS).
DOCUMENT_RECORDS = {"results": results_record, "shareholding": shareholding_record}
NAMED_RECORDS = {"announcements": announcement_record, "board-meetings": meeting_record}
