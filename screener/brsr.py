"""What a company sells, from its Business Responsibility and Sustainability Report (BRSR).

SEBI requires a BRSR from the top 1,000 listed companies (others file one by
choice), as XBRL. Section A lists the products and services making up 90% of
turnover, each with its NIC 2008 code and share of turnover: the filed facts
the sub-industry tags are read from (workers/sub_industries.py).

NIC alone is too coarse to split an industry (18 Dec 2026: 65 of 76 pharma
filers give 2100, 25 of 41 auto-parts filers 2930), so the product's own name
is kept beside the code. Some filers give a 2, 3 or 4-digit code; it is kept
as filed.
"""

from __future__ import annotations

import html
import re
from typing import Any

from screener.numeric import round_half_up, safe_float

INDEX_URL = "https://www.nseindia.in/api/corporate-bussiness-sustainabilitiy?index=equities"
INDEX_REFERER = "https://www.nseindia.in/companies-listing/corporate-filings-bussiness-sustainabilitiy-reports"

_PRODUCT_TAGS = {
    "ProductOrServiceSoldByTheEntity": "name",
    "NICCodeOfProductOrServiceSoldByTheEntity": "nic",
    "PercentageOfTotalTurnoverForProductOrServiceSold": "share",
}
_FACT = re.compile(
    r'<in-capmkt:(' + "|".join(_PRODUCT_TAGS) + r')\b[^>]*?contextRef="([^"]+)"[^>]*>(.*?)</in-capmkt:\1>',
    re.S,
)
# The product facts follow every context definition, one product after another, and the
# next section follows them (about 45% into a 700 KB file): a read stops at the first other fact.
_OTHER_FACT = re.compile(r"<in-capmkt:(?!" + "|".join(_PRODUCT_TAGS) + r")[A-Za-z]+\b[^>]*contextRef")
MAX_NAME = 160


def filings(index: dict[str, Any] | list[dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """The latest filing per symbol from NSE's BRSR listing: ``{symbol: {xbrl, fy, filed}}``.

    The listing holds one filing per company (its latest); a revision replaces it, so a
    changed ``xbrl`` address is a new filing.
    """
    rows = index.get("data") if isinstance(index, dict) else index
    latest: dict[str, dict[str, Any]] = {}
    for row in rows or []:
        symbol, xbrl = (row.get("symbol") or "").strip(), (row.get("xbrlFile") or "").strip()
        if not symbol or not xbrl.startswith("http"):
            continue
        entry = {"xbrl": xbrl, "fy": row.get("fyTo"), "filed": row.get("submissionDate")}
        held = latest.get(symbol)
        if held is None or (entry["fy"] or 0) >= (held["fy"] or 0):
            latest[symbol] = entry
    return latest


def _text(value: str) -> str:
    return re.sub(r"\s+", " ", html.unescape(value)).strip()


def product_lines(xml: str) -> list[dict[str, Any]]:
    """The filed products, largest share first: ``[{name, nic, share}]`` (share 0-100, or None).

    A line with neither a name nor a code is dropped; a share filed as a fraction (0.5004)
    is read as a percentage, as the filings mostly are.
    """
    lines: dict[str, dict[str, Any]] = {}
    for tag, context, value in _FACT.findall(xml):
        lines.setdefault(context, {})[_PRODUCT_TAGS[tag]] = _text(value)
    shares = [safe_float(line.get("share")) for line in lines.values()]
    fractions = all(share is None or share <= 1 for share in shares)
    out = []
    for line, share in zip(lines.values(), shares, strict=True):
        name, nic = (line.get("name") or "")[:MAX_NAME], re.sub(r"\D", "", line.get("nic") or "")
        if not name and not nic:
            continue
        if share is not None and fractions:
            share *= 100
        out.append({"name": name, "nic": nic or None, "share": None if share is None else round_half_up(share, 1)})
    return sorted(out, key=lambda line: -(line["share"] or 0))


def read_product_lines(session, url: str, *, timeout: int = 60, chunk: int = 64 * 1024) -> list[dict[str, Any]]:
    """Download a filing only as far as its product lines, and read them."""
    response = session.get(url, timeout=timeout, stream=True)
    response.raise_for_status()
    text = ""
    try:
        for piece in response.iter_content(chunk):
            text += piece.decode("utf-8", errors="replace")
            last = max(text.rfind(f"<in-capmkt:{tag}") for tag in _PRODUCT_TAGS)
            if last >= 0 and _OTHER_FACT.search(text, last + 1):
                break
    finally:
        response.close()
    return product_lines(text)
