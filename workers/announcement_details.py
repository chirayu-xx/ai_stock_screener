"""A one-line fact for each positive or negative announcement, read from its filing.

``python -m workers.announcement_details`` (a step of every Quarterly filings run) takes the
newest stored rows with no line yet, ``BUDGET`` a run, downloads each filing's PDF from the
archive, and stores ``detail`` and ``value_cr`` on the row in D1. Cloudflare Workers AI's free
Llama 3.3 70B writes the words and copies the figure the filing is about as written; code converts
it to crore (``screener.announcement_detail.quoted_amount``). The model also names what happened, without being
told what the heading suggests, and that is the row's label (``screener.announcements.decided``). The objects are then redrawn for the days touched, so every reader shows
the line in place of NSE's heading. A row the rules left in "other" is first given an event by the
same model from NSE's subject and summary alone (``HEADING_EVENTS``, ~12 neurons; 80-200 a weekday),
and described as above when it names one. A row whose filing has no text (a scan) or says nothing
beyond its heading is stored with an empty line and not asked again. Display evidence: nothing
scores it.

A label is given once, so one an older reader got wrong stays: until 26 Dec 2026 words decided, and Subex's order for
its fraud-detection software stood as "Fraud" (9 Oct 2026). ``--read-again fraud`` puts the filings such a reader
labelled so back in line; what this reader labels is not put back again.

Workers AI's free allowance is 10,000 neurons a day; a filing costs about 60
(42 measured on 30 filings of 7-12 Dec 2026, and the event list's ~600 tokens since), so ~160 a day. A weekday brings 27-44
(median and most, 13 Nov-12 Dec 2026), so until ``BACKLOG_FROM_HOUR`` UTC only the last
``RECENT_DAYS`` are described and the older rows get ``BACKLOG_HOURS`` (8 runs, ~120 rows, ~7,000
neurons): worked first, they spent the day's allowance by mid-morning and the evening's filings waited
a day; drained until refused, they left the allowance spent past 03:00 UTC the next day (14 Dec 2026),
though the dashboard showed the new day unused, so the allowance is held over 24 hours, not reset.
"""

from __future__ import annotations

import argparse
import json
import logging
import os
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from screener.announcement_detail import (
    detail_line,
    form_figure,
    form_text,
    fund_raise,
    payout_text,
    per_share_rupees,
    quoted_amount,
)
from screener.announcements import (
    CLASSIFIER_VERSION,
    HEADING_EVENTS,
    MODEL_LABELS,
    Reading,
    decided,
    payout_kind,
    rating_grade,
    rating_move,
)
from screener.numeric import round_half_up

logger = logging.getLogger(__name__)

MODEL = "@cf/meta/llama-3.3-70b-instruct-fp8-fast"
#: The 8B, asked the same, marked 43 of 51 routine filings an event (14 Dec 2026: security cover
#: certificates as approvals, a loan repaid as a default); the 70B with ``EVENT_SYSTEM`` marked none
#: of them and found 6 of 8 real ones. ~12 neurons a row.
EVENT_MODEL = MODEL
#: "Other" rows read for an event a run, besides ``BUDGET`` described.
EVENT_BUDGET = 30
#: Filings described a run (~630 neurons); the allowance, not this, bounds a day.
BUDGET = 15
#: Older rows are described only in these hours UTC (00:30-02:30 in India), after the day's filings.
BACKLOG_HOURS = range(19, 21)
RECENT_DAYS = 2
#: The text a filing is read for: its first pages hold the disclosure table.
PAGES = 3
TEXT_CHARS = 6000
WORDS_CHARS = 110
#: Events with no deal size: a figure the model finds there is reserves capitalised or a share's
#: price (Prime Focus's 3:1 bonus read as ₹234 cr, 13 Dec 2026).
NO_SIZE_EVENTS = frozenset({
    "bonus", "stock_split", "dividend", "rating_upgrade", "rating_downgrade",
    "auditor_resigned", "ceo_resigned", "cfo_resigned", "chair_resigned", "coo_resigned", "director_resigned", "md_resigned",
})
SYSTEM = """You read one Indian stock-exchange filing and report what it discloses, for an investor scanning a feed.
Reply with JSON only: {"line": "...", "event": "...", "amount": "...", "parts": [], "per_share": "...", "rating_from": "...", "rating_to": "..."}
line: one plain sentence of 60 to 90 characters saying who did what, and to what: the counterparty, person, authority or place, AND the product, \
project, shares or plant concerned and where. Use the space: a bare "Won order" or "Board approved buyback" says nothing the heading does not. \
Examples: "Won 3 civil packages of the 1,125 MW Dorjilung hydro project in Bhutan"; \
"Indian Navy ordered an IP/MPLS network". These examples show the form only: never mention them. \
Never write the total rupee value (it is shown separately), though a price per share, a face value, dates, MW and tonnes are fine; \
never name the filing company; no opinion. A plan, proposal or board approval has not happened yet: write "To add" or "Approved", never "Added". \
NONE if the filing says nothing beyond its heading.
event: what happened to the filing company, as the ONE name below that the filing's own words prove, or "none". \
Judge by what the filing says happened, not by its heading: a heading's category is often wrong. \
A product about fraud or fire is no fraud or fire. An order terminated, a meeting, a notice of procedure, another company's trouble, \
or anything you are unsure of is "none".
""" + "\n".join(f"- {event}: {meaning}" for event, (_, _, meaning) in MODEL_LABELS.items()) + """
amount: the ONE figure that is the size of what is disclosed (an order's or contract's value, a deal's consideration, a penalty or tax demand, \
a buyback's size, an investment, a loss or damage), copied exactly as the filing writes it with its currency and unit, e.g. "INR 2,58,06,235" or "Rs. 1,861 Crore". \
Never a price per share, a face value, share capital, turnover, or an amount received or paid so far. Empty when there is no such figure.
parts: only when the filing gives no total but lists the values of the parts of one order (packages, lots), each part copied as written, and amount empty; otherwise [].
per_share: for a buyback, the price per share it offers (for an open-market buyback, the maximum price); for a dividend, the dividend per share; \
copied as written, e.g. "Rs. 1,450 per share". Never a percentage or a face value. Empty for any other filing.
rating_from, rating_to: for a credit rating, the company's main long-term rating before and after this action, each with its outlook, as written, \
e.g. "CRISIL AA-/Stable" and "CRISIL AA/Positive"; the same in both when it was reaffirmed or confirmed; rating_from empty for a first rating. \
Empty for any other filing."""
#: Names only a prompt's example holds: a line with one the filing does not print was copied from the prompt
#: ("CFO Vikas Kapoor is not mentioned, but ...", seven resignations of 23 Nov-17 Dec 2026).
EXAMPLE_NAMES = ("Dorjilung", "IP/MPLS", "Indian Navy", "Vikas Kapoor")
_RUPEES = re.compile(r"(?:₹|\bRs\.?|\bINR|\bRupees)\s*([0-9][0-9,.]*)\s*(crores?|cr\b|lakhs?|million|mn\b|m\b|billion|bn\b)?", re.IGNORECASE)
#: The same with the words that lead into it: a total goes with its preposition, or "penalty order of ₹5.57 lakh
#: from Uttarakhand" is left as "penalty order of from Uttarakhand" (28 Dec 2026).
_LED_RUPEES = re.compile(
    r"(?:\b(?:of|worth|for|at|to|by|with|from|amounting|aggregating|totalling|valued|up|about|around|approximately)\s+)*" + _RUPEES.pattern,
    re.IGNORECASE,
)
#: A bare figure from here up is a total, not a price per share (₹1,00,000).
_TOTAL_RUPEES = 100_000


def _strip_total(match: re.Match) -> str:
    """A total the model wrote anyway goes (the code's own figure leads the line); a share's price or face value stays."""
    try:
        bare = float(match.group(1).replace(",", "").rstrip("."))
    except ValueError:
        return match.group(0)
    return "" if match.group(2) or bare >= _TOTAL_RUPEES else match.group(0)


EVENT_SYSTEM = """You read the subject and summary of one Indian stock-exchange announcement and say whether it reports one of these business events for the company:
order_win: the company received or won an order, contract or work order from a customer (never an order passed by a tax officer, court, tribunal or regulator).
capacity_added: the company commissioned or started production at a plant, unit, line or project.
launch: the company launched a product.
approval_granted: a regulator approved one of the company's products or plants (e.g. a drug approval).
patent: the company was granted a patent.
operations_disrupted: a fire, flood, accident, strike or shutdown stopped the company's operations.
penalty: a regulator or tax authority imposed a fine, penalty or demand on the company.
payment_default: the company failed to pay a loan or interest when due.
insolvency: an insolvency or bankruptcy proceeding was admitted against the company.
fraud: fraud, a forensic audit or an arrest at the company.
none: anything else. These are always none: security cover certificates; debenture, NCD, bond or loan issues and repayments; \
borrowing or lending; allotment of shares; ESOP or stock option grants; listing or trading approvals; incorporating or acquiring \
a subsidiary; selling an asset, unit or stake; opening a branch, office or showroom; a licence surrendered or renewed; meetings, \
notices, summons, hearings and clarifications.
If unsure, say none.
Reply with JSON only: {"event": "..."}"""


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
    words = _LED_RUPEES.sub(_strip_total, str(text or "")).strip(" .·-–,;:")
    words = re.sub(r"\s{2,}", " ", re.sub(r"\(\s*\)", "", words)).strip()
    # A total stripped from the end leaves its preposition: "ordered GST penalty of" (13 Dec 2026).
    words = re.sub(r"\s+(?:of|worth|for|at|to|by|with|amounting|valued)$", "", words, flags=re.IGNORECASE).strip(" ,;:-–")
    return words[:WORDS_CHARS] if words and words.upper() != "NONE" else None


def model_reading(session, account: str, token: str, heading: str, text: str) -> dict[str, Any]:
    """The model's ``line``, ``event``, ``amount`` and ``parts`` for a filing; raises AIRefused when Workers AI refuses.

    It is given NSE's heading, never the event the rules read: told "Event: order_win", it wrote "Won order from
    Candour" of an order GLOBAL had placed (26 Dec 2026)."""
    return _ask(session, account, token, MODEL, SYSTEM, f"Heading: {heading}\nFiling:\n{text[:TEXT_CHARS]}", 220)


def model_event(session, account: str, token: str, row: dict[str, Any]) -> str | None:
    """The event the small model reads in a row's subject and summary, when it is one of ``HEADING_EVENTS``."""
    answer = _ask(session, account, token, EVENT_MODEL, EVENT_SYSTEM, f"Subject: {row.get('subject') or ''}\nSummary: {row.get('summary') or ''}", 20)
    event = str(answer.get("event") or answer.get("line") or "").strip().lower()
    return event if event in HEADING_EVENTS else None


def _ask(session, account: str, token: str, model: str, system: str, user: str, max_tokens: int) -> dict[str, Any]:
    """One Workers AI chat request, its JSON reply as a dict; raises AIRefused when Workers AI refuses."""
    response = session.post(
        f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
        headers={"Authorization": f"Bearer {token}"},
        json={"messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
              "max_tokens": max_tokens, "temperature": 0},
        timeout=60,
    )
    # 4006: the day's free neurons are spent (sent with a 4xx; the status alone does not say which). Only a
    # failed response is read for it: a reply's id or timestamp can hold those digits (14 Dec 2026).
    if response.status_code in (401, 403, 429) or (not response.ok and ("4006" in response.text or "daily free allocation" in response.text)):
        raise AIRefused(f"{response.status_code} {response.text[:200]}")
    response.raise_for_status()
    answer = response.json()["result"]["response"]
    if isinstance(answer, str):
        found = re.search(r"\{.*\}", answer, re.S)
        try:
            answer = json.loads(found.group(0)) if found else {"line": answer}
        except ValueError:
            answer = {"line": answer}
    return answer if isinstance(answer, dict) else {}


def filing_text(url: str, folder: Path) -> str:
    """The first pages' text of a filing's PDF; empty for a scan or a file the archive no longer has."""
    from screener.nse_archive import download

    try:
        path = download(url, folder)
    except Exception as exc:  # noqa: BLE001 -- a missing file is nothing to describe; a network error is retried
        if "404" in str(exc):
            return ""
        raise
    if path.suffix.lower() == ".xml":
        return form_text(path.read_text(encoding="utf-8", errors="replace"))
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


def printed(grade: str | None, text: str) -> tuple[str, str | None] | None:
    """The model's grade, when the filing prints it."""
    found = rating_grade(grade)
    return found if found and re.search(rf"(?<![A-Za-z0-9]){re.escape(found[0])}(?![A-Za-z0-9+-])", text) else None


def rating_fact(row: dict[str, Any], reading: dict[str, Any], text: str) -> tuple[dict[str, Any], str | None]:
    """The row moved to an upgrade or downgrade when the filing's grades say so, and its grades as "AA-/Stable → AA/Stable"."""
    old, new = printed(reading.get("rating_from"), text), printed(reading.get("rating_to"), text)
    if not new:
        return row, None
    shown = ["/".join(filter(None, grade)) for grade in (old, new) if grade]
    moved = rating_move(*shown) if old else None
    if moved:
        row = {**row, "direction": moved[0], "event": moved[1]}
    return row, " → ".join(shown) if moved else shown[-1]


def heading(row: dict[str, Any]) -> str:
    """NSE's subject and summary, once where the summary only repeats the subject."""
    subject, summary = str(row.get("subject") or ""), str(row.get("summary") or "")
    return subject if summary.strip(" .'").lower() in ("", subject.lower()) else f"{subject}. {summary}"


def describe(row: dict[str, Any], text: str, ask, *, market_cap_crore: float | None, price: float | None = None) -> dict[str, Any]:
    """The row with its line and figure; ``ask(heading, text)`` is the model's reading; ``price`` the last close, for a payout's share of it."""
    reading = ask(heading(row), text) if len(text) >= 200 else {}
    words = clean_words(reading.get("line"))
    if words and any(name.lower() in words.lower() and name.lower() not in text.lower() for name in EXAMPLE_NAMES):
        words = None
    named = str(reading["event"]).strip().lower() if reading.get("event") else None
    label = decided(Reading(row["category"], int(row.get("direction") or 0), row.get("event")), named, line=words, filing=text)
    row = {**row, "category": label.category, "direction": label.direction, "event": label.event}
    # A rating's figure is the debt rated, not the event's size.
    sized = row.get("event") not in NO_SIZE_EVENTS and row["category"] != "rating"
    amount = quoted_amount(reading.get("amount"), reading.get("parts"), text) if sized else None
    stated = form_figure(row["category"], text) if sized else None
    # An order's form can be wrong where its text is right (Blue Cloud's ₹1,425 crore order is ₹95 crore in the
    # field, 22 Dec 2026), so it only fills a gap; the model misread the other forms' bare rupees tenfold.
    if stated and (amount is None or row["category"] != "orders"):
        amount = (stated, stated)
    fact = None
    if row["category"] == "rating":
        row, fact = rating_fact(row, reading, text)
    elif kind := payout_kind(row["category"], row.get("event"), row.get("subject") or "", row.get("summary") or ""):
        rupees = per_share_rupees(reading.get("per_share"), text)
        fact = payout_text(kind, rupees, price) if rupees else None
    return {**row, "detail": detail_line(amount, words, market_cap_crore=market_cap_crore, fact=fact),
            "value_cr": round_half_up(amount[1], 4) if amount else None}


def share_issue(row: dict[str, Any], text: str, market_cap_crore: float | None) -> dict[str, Any]:
    """A fund-raising form's row with the kind of issue and its size, from the form alone: no model is asked."""
    event, crore = fund_raise(text) or (None, None)
    line = detail_line((crore, crore), None, market_cap_crore=market_cap_crore) if crore else ""
    return {**row, "event": event or row.get("event"), "detail": f"Up to {line}" if line else "",
            "value_cr": round_half_up(crore, 4) if crore else None}


def twin_line(row: dict[str, Any], text: str, described: list[dict[str, Any]]) -> dict[str, Any] | None:
    """A form's row with its PDF's line and reading, when both state one figure for one kind of event that India date:
    the model is not asked to read a filing twice, nor given the chance to read it differently."""
    from workers.announcements import day_of, same_figure

    stated = form_figure(row["category"], text)
    if stated is None:
        return None
    for other in described:
        if (other.get("detail") and other.get("value_cr") is not None and other["symbol"] == row["symbol"]
                and other["category"] == row["category"] and day_of(other) == day_of(row)
                and same_figure(float(other["value_cr"]), stated)):
            return {**row, **{field: other.get(field) for field in ("direction", "event", "detail", "value_cr")}}
    return None


def run(repo, *, now: datetime, budget: int = BUDGET, session=None, environ=os.environ, dry_run: bool = False) -> int:
    """Describe up to ``budget`` rows; the rows stored."""
    from workers import announcements

    keys = credentials(environ)
    if keys is None:
        logger.warning("Announcement details not read: no Workers AI account or token")
        return 0
    since = None if now.hour in BACKLOG_HOURS else (now - timedelta(days=RECENT_DAYS)).isoformat(timespec="seconds")
    pending = repo.announcements_to_describe(budget + EVENT_BUDGET, since=since)
    if not pending:
        logger.info("Announcement details: nothing waiting")
        return 0
    if session is None:
        import requests

        session = requests.Session()
    sizes = repo.market_caps_and_prices(sorted({row["symbol"] for row in pending}))
    # The forms last: each may take the line of a PDF read before it.
    pending.sort(key=announcements.is_form)
    forms = [row for row in pending if announcements.is_form(row) and row["category"] != "fund_raise"]
    earlier = repo.recent_announcements(min(announcements.day_of(row) for row in forms), every=True) if forms else []
    described = []
    with TemporaryDirectory(prefix="announcement_details_") as folder:
        asked = 0
        for row in pending:
            try:
                if row["category"] == "other":
                    event = model_event(session, *keys, row)
                    if event is None:
                        described.append({**row, "detail": ""})
                        continue
                    category, direction, _ = MODEL_LABELS[event]
                    row = {**row, "category": category, "direction": direction, "event": event}
                cap, price = sizes.get(row["symbol"], (None, None))
                text = None
                if announcements.is_form(row):
                    text = filing_text(row["url"], Path(folder))
                    if row["category"] == "fund_raise":
                        described.append(share_issue(row, text, cap))
                        continue
                    if twin := twin_line(row, text, [*described, *earlier]):
                        described.append(twin)
                        continue
                if asked >= budget:
                    continue  # waits for the next run; an "other" row read now is read again then
                asked += 1
                text = filing_text(row["url"], Path(folder)) if text is None else text
                described.append(describe(row, text, lambda title, body: model_reading(session, *keys, title, body),
                                          market_cap_crore=cap, price=price))
            except AIRefused as exc:
                logger.warning("Workers AI refused (%s); the rest wait for the next run", exc)
                break
            except Exception as exc:  # noqa: BLE001 -- one filing's failure leaves it for the next run
                logger.warning("Announcement %s %s not described: %s", row["symbol"], row["url"], exc)
    logger.info("Announcement details: %d of %d described%s", len(described), len(pending), " (dry run)" if dry_run else "")
    for row in described:
        logger.info("  %s %s: %s", row["symbol"], row.get("event"), row["detail"] or "(nothing)")
    if described and not dry_run:
        # The label is this reader's now, whichever set it before: `--read-again` leaves it alone.
        repo.describe_company_announcements([{**row, "classifier_version": CLASSIFIER_VERSION} for row in described])
        announcements.publish_object(repo, described, now=now)
        announcements.publish_days(repo, described, now=now)
    return len(described)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--budget", type=int, default=BUDGET)
    parser.add_argument("--dry-run", action="store_true")
    parser.add_argument("--read-again", nargs="+", metavar="EVENT", choices=sorted(MODEL_LABELS),
                        help="put the filings an older reader gave these labels back in line, and read none now")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository

    repo = DashboardRepository.from_environment(args.market)
    if repo.market != "NSE":
        return 0
    if args.read_again:
        if not args.dry_run:
            repo.read_announcements_again(args.read_again, CLASSIFIER_VERSION)
        logger.info("Labels to be read again: %s%s", ", ".join(args.read_again), " (dry run)" if args.dry_run else "")
        return 0
    try:
        run(repo, now=datetime.now(UTC), budget=args.budget, dry_run=args.dry_run)
    except Exception as exc:  # noqa: BLE001 -- display evidence: never fail the filings run
        logger.warning("Announcement details not read (%s)", exc)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
