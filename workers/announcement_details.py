"""A one-line fact for each positive or negative announcement, read from its filing.

``python -m workers.announcement_details`` (a step of every Quarterly filings run) takes the
newest stored rows with no line yet, ``BUDGET`` a run, downloads each filing's PDF from the
archive, and stores ``detail`` and ``value_cr`` on the row in D1. The figure is read by rule
(``screener.announcement_detail``); the words come from Cloudflare Workers AI's free Llama 3.1 8B,
asked for no figure. The objects are then redrawn for the days touched, so every reader shows
the line in place of NSE's heading. A row whose filing has no text (a scan) or says nothing
beyond its heading is stored with an empty line and not asked again. Display evidence: nothing
scores it.

Workers AI's free allowance is 10,000 neurons a day; a filing costs about 5 (950 tokens in, 30
out, 13 Dec 2026), so ``BUDGET`` x 96 runs a day stays under it, the backlog included.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
from datetime import UTC, datetime
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from screener.announcement_detail import detail_line, stated_amount
from screener.numeric import round_half_up

logger = logging.getLogger(__name__)

MODEL = "@cf/meta/llama-3.1-8b-instruct-fp8-fast"
#: Filings described a run: 15 x 96 runs = ~1,440 a day, ~7,200 neurons of the free 10,000.
BUDGET = 15
#: The text a filing is read for: its first pages hold the disclosure table.
PAGES = 3
TEXT_CHARS = 3500
WORDS_CHARS = 110
SYSTEM = """You read one Indian stock-exchange filing and say what it discloses, in ONE line for an investor scanning a feed.
Rules: at most 90 characters; name the counterparty, person, authority or place, and what was ordered, resigned, levied or built; \
never write the total rupee value of the order, deal, penalty, buyback or investment (it is added separately), \
though a price per share, a face value, dates, MW and tonnes are fine; never name the filing company; \
no "the company has informed"; no opinion. If the filing says nothing beyond its heading, the line is NONE.
Reply with JSON only: {"line": "..."}"""
_RUPEES = re.compile(r"(?:₹|\bRs\.?|\bINR|\bRupees)\s*([0-9][0-9,.]*)\s*(crores?|cr\b|lakhs?|million|mn\b|m\b|billion|bn\b)?", re.IGNORECASE)
#: A bare figure from here up is a total, not a price per share (₹1,00,000).
_TOTAL_RUPEES = 100_000


def _strip_total(match: re.Match) -> str:
    """A total the model wrote anyway goes (the code's own figure leads the line); a share's price or face value stays."""
    try:
        bare = float(match.group(1).replace(",", "").rstrip("."))
    except ValueError:
        return match.group(0)
    return "" if match.group(2) or bare >= _TOTAL_RUPEES else match.group(0)


class AIRefused(RuntimeError):
    """Workers AI said no (no permission, or the day's allowance spent): stop asking this run."""


def credentials(environ=os.environ) -> tuple[str, str] | None:
    """The account and token for Workers AI: its own secret, else the D1 token given Workers AI permission."""
    account = environ.get("WORKERS_AI_ACCOUNT_ID") or environ.get("D1_ACCOUNT_ID")
    token = environ.get("WORKERS_AI_API_TOKEN") or environ.get("D1_API_TOKEN")
    return (account, token) if account and token else None


def clean_words(text: str | None) -> str | None:
    """The model's line without any total it wrote anyway, or None when it found nothing.

    Totals only: stripping every rupee figure left "buyback of 82,50,000 shares at each" (13 Dec 2026)."""
    words = _RUPEES.sub(_strip_total, str(text or "")).strip(" .·-–,;:")
    words = re.sub(r"\s{2,}", " ", re.sub(r"\(\s*\)", "", words)).strip()
    # A total stripped from the end leaves its preposition: "ordered GST penalty of" (13 Dec 2026).
    words = re.sub(r"\s+(?:of|worth|for|at|to|by|with|amounting|valued)$", "", words, flags=re.IGNORECASE).strip(" ,;:-–")
    return words[:WORDS_CHARS] if words and words.upper() != "NONE" else None


def model_words(session, account: str, token: str, event: str, text: str) -> str | None:
    """What the filing discloses, in the model's words; raises AIRefused when Workers AI refuses."""
    response = session.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{MODEL}",
        headers={"Authorization": f"Bearer {token}"},
        json={"messages": [{"role": "system", "content": SYSTEM}, {"role": "user", "content": f"Event: {event}\nFiling:\n{text[:TEXT_CHARS]}"}],
              "max_tokens": 80, "temperature": 0},
        timeout=60,
    )
    if response.status_code in (401, 403, 429):
        raise AIRefused(f"{response.status_code} {response.text[:200]}")
    response.raise_for_status()
    answer = response.json()["result"]["response"]
    if isinstance(answer, str):
        found = re.search(r"\{.*\}", answer, re.S)
        try:
            answer = json.loads(found.group(0)) if found else {"line": answer}
        except ValueError:
            answer = {"line": answer}
    return clean_words(answer.get("line") if isinstance(answer, dict) else None)


def filing_text(url: str, folder: Path) -> str:
    """The first pages' text of a filing's PDF; empty for a scan or a file the archive no longer has."""
    from screener.nse_archive import download

    try:
        path = download(url, folder)
    except Exception as exc:  # noqa: BLE001 -- a missing file is nothing to describe; a network error is retried
        if "404" in str(exc):
            return ""
        raise
    return first_pages_text(path)


def first_pages_text(path: Path) -> str:
    """The text of a PDF's first ``PAGES`` pages, whatever its length; empty for a file it cannot open.

    Not transcripts.extractor: that refuses a file over its page limit, and refused every filing
    over three pages here, a board meeting's outcome or an order's intimation (13 Dec 2026)."""
    import pymupdf

    try:
        with pymupdf.open(path) as document:
            if document.needs_pass:
                return ""
            text = " ".join(document[number].get_text("text") for number in range(min(len(document), PAGES)))
    except Exception:  # noqa: BLE001 -- an unreadable file has nothing to describe
        return ""
    return re.sub(r"\s+", " ", text).strip()


def describe(row: dict[str, Any], text: str, ask, *, market_cap_crore: float | None) -> dict[str, Any]:
    """The row with its line and figure; ``ask(event, text)`` is the model."""
    amount = stated_amount(text) if text else None
    words = ask(row.get("event") or row["category"], text) if len(text) >= 200 else None
    return {**row, "detail": detail_line(amount, words, market_cap_crore=market_cap_crore), "value_cr": round_half_up(amount[1], 4) if amount else None}


def run(repo, *, now: datetime, budget: int = BUDGET, session=None, environ=os.environ, dry_run: bool = False) -> int:
    """Describe up to ``budget`` rows; the rows stored."""
    from workers import announcements

    keys = credentials(environ)
    if keys is None:
        logger.warning("Announcement details not read: no Workers AI account or token")
        return 0
    pending = repo.announcements_to_describe(budget)
    if not pending:
        return 0
    if session is None:
        import requests

        session = requests.Session()
    caps = repo.market_caps_crore(sorted({row["symbol"] for row in pending}))
    described = []
    with TemporaryDirectory(prefix="announcement_details_") as folder:
        for row in pending:
            try:
                text = filing_text(row["url"], Path(folder))
                described.append(describe(row, text, lambda event, body: model_words(session, *keys, event, body),
                                          market_cap_crore=caps.get(row["symbol"])))
            except AIRefused as exc:
                logger.warning("Workers AI refused (%s); the rest wait for the next run", exc)
                break
            except Exception as exc:  # noqa: BLE001 -- one filing's failure leaves it for the next run
                logger.warning("Announcement %s %s not described: %s", row["symbol"], row["url"], exc)
    logger.info("Announcement details: %d of %d described%s", len(described), len(pending), " (dry run)" if dry_run else "")
    for row in described:
        logger.info("  %s %s: %s", row["symbol"], row.get("event"), row["detail"] or "(nothing)")
    if described and not dry_run:
        repo.describe_company_announcements(described)
        announcements.publish_object(repo, described, now=now)
        announcements.publish_days(repo, described, now=now)
    return len(described)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--budget", type=int, default=BUDGET)
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository

    repo = DashboardRepository.from_environment(args.market)
    if repo.market != "NSE":
        return 0
    try:
        run(repo, now=datetime.now(UTC), budget=args.budget, dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001 -- display evidence: never fail the filings run
        logger.warning("Announcement details not read (%s)", exc)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
