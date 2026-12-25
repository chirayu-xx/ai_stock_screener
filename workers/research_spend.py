"""Keep each NSE company's yearly research spend, read from its annual report (``screener.research_spend``).

A step of the Company figures workflow, no model and no cost. Each run takes the few newest annual
reports it has not read (``company_documents`` holds the links), downloads one at a time to memory, reads
it and lets it go: only the answer is kept, one row a company in the R2 object
``live/NSE/research-spend.json`` (about 1 MB for the whole market, rewritten in place, no table). A report
is read once a year; one the archive refuses is tried ``MAX_TRIES`` times.

Reading only the pages it needs does not help: the text is spread through the file, and page-by-page range
requests still took two thirds of it (24 Dec 2026). So the first fill (~1,900 reports, ~25 GB in all) runs
on GitHub's runner (the workflow's ``research`` mode, by hand), and the hourly step takes what is new. Companies of a sector
that makes nothing are not read. Cupel's Blend adds it back in the future PEG (`screener.cupel_blend`).
"""

from __future__ import annotations

import argparse
import logging
import time
import zipfile
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, datetime
from io import BytesIO
from typing import Any

from screener.research_spend import MENTIONS, read

logger = logging.getLogger(__name__)

OBJECT = "research-spend"
#: Raise it when the reader changes: every report held is then read once more, a run's share at a time.
READER = 2
MAX_BYTES = 300_000_000
MAX_TRIES = 3
TIMEOUT = (10, 60)
BUDGET_SECONDS = 420.0
DOWNLOADS = 4  # at once; the PDFs of one batch are all that is held in memory
SAVE_EVERY = 40
RUPEES_PER_CRORE = 1e7
REPORTS_SINCE = "2025-01-01"
# Sectors whose reports say "not applicable" or nothing: 1 of 52 read on 24 Dec 2026 gave an amount (L&T, 0.06% of sales).
NO_RESEARCH = {
    "Construction", "Consumer Services", "Financial Services", "Media Entertainment & Publication", "Realty", "Services",
}


def due_reports(documents: list[dict[str, Any]], held: dict[str, dict[str, Any]], sectors: dict[str, str]) -> list[dict[str, Any]]:
    """Each company's newest report where it is not the one held, newest first."""
    newest: dict[str, dict[str, Any]] = {}
    for row in documents:
        if row["announced_at"] > newest.get(row["symbol"], {}).get("announced_at", ""):
            newest[row["symbol"]] = row

    def waiting(row: dict[str, Any]) -> bool:
        kept = held.get(row["symbol"]) or {}
        if kept.get("url") != row["url"]:
            return True
        return (kept["state"] == "unread" or kept.get("reader") != READER) and kept.get("tries", 0) < MAX_TRIES

    return sorted((row for row in newest.values() if sectors.get(row["symbol"]) not in NO_RESEARCH and waiting(row)),
                  key=lambda row: row["announced_at"], reverse=True)


def download(url: str) -> bytes:
    """The report's PDF (a zip's largest one). Raises where the archive refuses it, cuts it off or it is too large."""
    import requests

    from screener.quarterly_results import REQUEST_HEADERS

    with requests.get(url, headers=REQUEST_HEADERS, timeout=TIMEOUT, stream=True) as response:
        response.raise_for_status()
        size, body = int(response.headers.get("Content-Length") or 0), BytesIO()
        for chunk in response.iter_content(1 << 20):
            body.write(chunk)
            if body.tell() > MAX_BYTES:
                raise ValueError(f"over {MAX_BYTES // 1_000_000} MB")
    if size and body.tell() != size:  # a cut-off file opens, and reads as a report that names no research
        raise ValueError(f"cut off at {body.tell()} of {size} bytes")
    if body.getvalue()[:2] == b"PK":
        with zipfile.ZipFile(body) as archive:
            files = [item for item in archive.infolist() if item.filename.lower().endswith(".pdf") and item.file_size <= MAX_BYTES]
            return archive.read(max(files, key=lambda item: item.file_size))
    return body.getvalue()


def answer(pdf: bytes, sales: float | None) -> dict[str, Any]:
    """What the report says of research. Raises where too little of it is text to say it says nothing."""
    import pymupdf

    with pymupdf.open(stream=pdf, filetype="pdf") as document:
        pages = [(number, page.get_text()) for number, page in enumerate(document, start=1)]
    said = read([(number, text) for number, text in pages if MENTIONS.search(text)], sales)
    if said["state"] == "nothing found" and sum(len(text.strip()) > 40 for _, text in pages) <= len(pages) / 2:
        raise ValueError("mostly scanned pages")
    return said


def yearly_sales(repo, symbols: list[str]) -> dict[str, float]:
    """Each company's latest stored year of sales, Rs crore: what tells a group's figure, and an absurd one."""
    sales = {}
    for row in repo.financial_statement_rows(symbols):
        annual = ((row.get("statements") or {}).get("annual") or {}).get("income") or {}
        filed = [value for value in (annual.get("rows") or {}).get("revenue") or [] if value]
        if filed:
            sales[row["symbol"]] = filed[-1] / RUPEES_PER_CRORE
    return sales


def _entry(row: dict[str, Any], pdf: bytes | Exception, before: dict[str, Any], sales: float | None) -> dict[str, Any]:
    """The company's row: what its report says, or that it could not be read and how often it was tried."""
    entry = {"symbol": row["symbol"], "url": row["url"], "read_at": datetime.now(UTC).date().isoformat()}
    try:
        if isinstance(pdf, Exception):
            raise pdf
        return entry | {"reader": READER} | answer(pdf, sales)
    except Exception as exc:  # noqa: BLE001 -- as above
        tries = before.get("tries", 0) + 1 if before.get("url") == row["url"] else 1
        logger.warning("%s: annual report not read (%s), try %s of %s", row["symbol"], exc, tries, MAX_TRIES)
        if before.get("url") == row["url"] and before["state"] != "unread":
            return before | {"tries": tries}  # what an earlier reader made of the same report still stands
        return entry | {"state": "unread", "tries": tries}


def run(repo, *, limit: int, symbols: list[str] | None = None, budget: float = BUDGET_SECONDS, fetch=download) -> dict[str, int]:
    held = repo.live_rows(OBJECT)
    if held is None:
        logger.warning("Research spend: no R2, nothing read")
        return {}
    documents = repo.dated_documents("annual_report", REPORTS_SINCE)
    if symbols:  # asked for by name: read again whatever is held
        documents, kept = [row for row in documents if row["symbol"] in symbols], {}
    else:
        kept = held
    sectors = {row["symbol"]: row.get("sector", "") for row in (repo.nse_sectors_object() or {}).get("rows") or []}
    due = due_reports(documents, kept, sectors)
    counts, deadline = {"due": len(due), "read": 0, "amounts": 0, "failed": 0}, time.monotonic() + budget
    fresh: dict[str, dict[str, Any]] = {}
    sales = yearly_sales(repo, [row["symbol"] for row in due[:limit]])

    def save() -> None:
        # Over what is held now: the hourly step and a long run by hand may overlap.
        repo.put_live_rows(OBJECT, (repo.live_rows(OBJECT) or {}) | fresh)

    def body(row: dict[str, Any]) -> bytes | Exception:
        try:
            return fetch(row["url"])
        except Exception as exc:  # noqa: BLE001 -- one report must not stop the rest; it is tried again
            return exc

    with ThreadPoolExecutor(DOWNLOADS) as pool:
        for start in range(0, min(limit, len(due)), DOWNLOADS):
            if time.monotonic() > deadline:
                break
            batch = due[start: min(limit, start + DOWNLOADS)]
            for row, pdf in zip(batch, pool.map(body, batch), strict=True):  # PyMuPDF is read on this thread alone
                fresh[row["symbol"]] = _entry(row, pdf, held.get(row["symbol"]) or {}, sales.get(row["symbol"]))
                state = fresh[row["symbol"]]["state"]
                counts["failed" if state == "unread" else "read"] += 1
                counts["amounts"] += state == "amount"
            if len(fresh) % SAVE_EVERY == 0:
                save()
    if fresh:
        save()
    logger.info("Research spend: %s, %s companies held", counts, len(held | fresh))
    return counts


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--limit", type=int, default=40, help="reports to read this run")
    parser.add_argument("--symbols", nargs="*", help="only these companies, read again")
    parser.add_argument("--minutes", type=float, default=BUDGET_SECONDS / 60, help="start no report after this long")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository

    run(DashboardRepository.from_environment("NSE"), limit=args.limit, symbols=args.symbols, budget=args.minutes * 60)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
