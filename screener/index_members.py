"""Index constituent lists, for the Market page's movers by index.

One function per source, behind a registry keyed by the prefix of
``LiveIndex.members_source`` (``"nse:ind_nifty50list"``). Display only: no
score reads index membership.

NSE publishes each index's constituents as a CSV on its archive host, the same
host the universe master comes from (``screener.universe``). The file changes
when the index is reconstituted, twice a year plus the odd replacement, so the
quote worker re-reads it once a day rather than every five minutes.

The index pages' constituents of NSE's other indices come from niftyindices.com
(``nifty_constituents``, called by workers/index_bars.py into R2, never into
``index_members``, which stays the Movers indices alone).

US lists come from Wikipedia, the same tables the US universe is built from
(``screener.universe``). They name no company in a fixed column, so the
company is left empty: a rated member shows the screener's name, an unrated
one its ticker alone.
"""

from __future__ import annotations

import csv
import html
import io
import logging
import re
from collections.abc import Callable, Mapping
from typing import Any
from urllib.parse import urljoin

import requests

from screener import universe

logger = logging.getLogger(__name__)

NSE_INDEX_CSV_URL = "https://nsearchives.nseindia.com/content/indices/{name}.csv"
NIFTY_INDICES_URL = "https://www.niftyindices.com"
_MENU_LINK = re.compile(r'<a[^>]*href="([^"]*/indices/equity/[^"]*)"[^>]*>(.*?)</a>', re.S)
_PAGE_NAME = re.compile(r'id="hdnSet"\s+value="([^"]*)"')
_PAGE_FILE = re.compile(r'href="([^"]*/IndexConstituent/[^"]+\.csv)"')

_TIMEOUT_SECONDS = 30
# The archive host refuses requests that name no browser.
_USER_AGENT = "Mozilla/5.0 (compatible; cupel-screener/1.0)"


def parse_nse_index_csv(text: str) -> list[tuple[str, str | None]]:
    """``(symbol, company)`` pairs from one NSE constituent file, in file order.

    Headers are matched after stripping, as in the EQUITY_L master, and a row
    with no symbol is skipped rather than failing the list.
    """
    reader = csv.DictReader(io.StringIO(text.lstrip("﻿")))
    if reader.fieldnames is None:
        return []
    reader.fieldnames = [name.strip() for name in reader.fieldnames]
    members: list[tuple[str, str | None]] = []
    seen: set[str] = set()
    for row in reader:
        symbol = (row.get("Symbol") or "").strip().upper()
        if not symbol or symbol in seen:
            continue
        seen.add(symbol)
        company = (row.get("Company Name") or "").strip() or None
        members.append((symbol, company))
    return members


def nse_index(name: str) -> list[tuple[str, str | None]]:
    response = requests.get(
        NSE_INDEX_CSV_URL.format(name=name),
        timeout=_TIMEOUT_SECONDS,
        headers={"User-Agent": _USER_AGENT},
    )
    response.raise_for_status()
    return parse_nse_index_csv(response.text)


def _index_key(name: str) -> str:
    """Letters and digits alone, ``&`` as AND and "Index" dropped: NSE and niftyindices.com
    spell one index differently ("NIFTY OIL & GAS" / "Nifty Oil and Gas Index")."""
    return re.sub(r"[^A-Z0-9]", "", name.upper().replace("&", "AND").replace("INDEX", ""))


def nifty_index_pages(menu_html: str) -> dict[str, list[str]]:
    """Candidate index pages by ``_index_key``, from the menu every niftyindices.com page
    carries: under the link's text and under its slug, which disagree for some indices."""
    pages: dict[str, list[str]] = {}
    for href, text in _MENU_LINK.findall(menu_html):
        label = " ".join(html.unescape(re.sub(r"<[^>]+>", "", text)).split())
        for key in {_index_key(label), _index_key(href.rstrip("/").rsplit("/", 1)[-1])}:
            if key and href not in pages.setdefault(key, []):
                pages[key].append(href)
    return pages


def nifty_page_file(page_html: str) -> tuple[str | None, str | None]:
    """``(index name, constituent file URL)`` an index page states, either None if absent."""
    name = _PAGE_NAME.search(page_html)
    link = _PAGE_FILE.search(page_html)
    url = re.sub(r"(?<!:)/{2,}", "/", link.group(1)) if link else None
    return (html.unescape(name.group(1)).strip() if name else None), url


def nifty_constituents(
    sizes: Mapping[str, int | None], get: Callable[[str], Any]
) -> dict[str, list[tuple[str, str | None]]]:
    """Each index in ``sizes`` (NSE's name -> NSE's member count, or None where unknown)
    whose constituents niftyindices.com publishes.

    NSE's archive lacks many of these files (``ind_niftycapitalmarkets_list`` 404s, 6 Dec
    2026), and their names follow no rule, so none is guessed: a page from the site's menu
    is taken only when it names the same index, and its own link names the file. The site
    errs (one "Nifty Top 15 Equal Weight" page links Nifty Mobility's file), so a list
    must also be NSE's size, give or take one (NSE counts 501 in the Nifty 500). An index
    with no such page, or whose file fails, is left out and logged.
    """
    menu = get(f"{NIFTY_INDICES_URL}/")
    menu.raise_for_status()
    pages = nifty_index_pages(menu.text)
    found: dict[str, list[tuple[str, str | None]]] = {}
    for name, size in sizes.items():
        for href in pages.get(_index_key(name), []):
            try:
                page = get(urljoin(NIFTY_INDICES_URL, href))
                page.raise_for_status()
                title, url = nifty_page_file(page.text)
                if not url or title is None or _index_key(title) != _index_key(name):
                    continue
                listed = get(url)
                listed.raise_for_status()
                members = parse_nse_index_csv(listed.text)
            except Exception as exc:  # noqa: BLE001 -- one index's page never costs the rest
                logger.warning("Constituents of %s from %s failed: %s", name, href, exc)
                continue
            if members and (not size or abs(len(members) - size) <= 1):
                found[name] = members
                break
        else:
            logger.warning("No niftyindices.com constituents for %s", name)
    return found


def wikipedia_index(key: str) -> list[tuple[str, str | None]]:
    return [(symbol, None) for symbol in universe.wikipedia_index_members(key)]


SOURCES: dict[str, Callable[[str], list[tuple[str, str | None]]]] = {
    "nse": nse_index,
    "wiki": wikipedia_index,
}


def fetch(members_source: str) -> list[tuple[str, str | None]]:
    """Constituents named by a ``"<source>:<name>"`` key."""
    prefix, _, name = members_source.partition(":")
    try:
        source = SOURCES[prefix]
    except KeyError:
        raise ValueError(f"Unknown index members source {members_source!r}") from None
    return source(name)
