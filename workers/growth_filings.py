"""What NSE filings say of a company's growth, read once and kept for good (D1 ``growth_filings``).

``python -m workers.growth_filings`` (a step of the Company figures workflow, hourly):

* **takes in** the filings ``company_announcements`` has gained: every order, plant, deal and tie-up, and the press
  releases and updates the rules leave in "other". That table is the site's feed and drops a filing after 180 days;
  a five-year order has to outlive it.
* **sorts** the "other" ones by their headings, sixty a request: most say nothing of growth.
* **reads** the rest. NSE's structured form is read by code (``sentiment.growth_items.read_form``). A PDF whose form
  is here and states the same sums is not read again. Any other PDF is read by a free model, once.

The free models are OpenRouter's, a thousand requests a day for all of Cupel, so a run asks for at most ``LIMIT`` and
stops short of ``RESERVE``. Nothing is ever paid for. A filing that cannot be read waits behind the others.
Nothing scores what is read, and no page shows it yet.
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from collections import Counter, defaultdict
from concurrent.futures import ThreadPoolExecutor
from dataclasses import replace
from datetime import UTC, datetime, timedelta
from pathlib import Path
from tempfile import TemporaryDirectory
from typing import Any

from sentiment import growth_filings as question
from sentiment.growth_items import confirmed, form_fields, read_form
from workers.announcements import RETENTION_DAYS, _instant, day_of, is_form

logger = logging.getLogger(__name__)

#: What ``screener.announcements`` files growth under, and where it leaves a press release.
GROWTH = frozenset({"orders", "capacity", "deals", "tie_ups"})
UNSORTED = "other"
SORT, READ = "sort", "read"
#: Filings taken in again each run: one may be stored, or given its category, some days late.
OVERLAP = timedelta(days=3)
#: The first run's reach for the unsorted ones; the rest are all taken.
UNSORTED_DAYS = 30
#: PDFs a model reads a run, forms read by code, and requests spent on headings.
LIMIT, FORMS, SORTS = 12, 80, 2
#: Free requests left for the calls and decks, which are read by the same allowance.
RESERVE = 150
#: A filing tried this often is let be.
MOST_TRIES = 6
#: The days each prune looks over: the filings kept for good are not read through every hour.
PRUNE_DAYS = 14
RUN_MINUTES = 10
WORKERS = 4
PAGES = 8
HEADING_CHARS, OPENING_CHARS = 220, 500
#: Free, in turn: the first to answer is heard.
MODELS = ("particle-ai/particle-1:free", "z-ai/glm-5.3:free", "nvidia/nemotron-3.5-super-vl:free")
#: A heading of these words alone says nothing, nor does a press release titled "Press Release".
_NOTHING_SAID = r"(?:general|company|business|other|media)?\s*(?:updates?|(?:press )?release|intimation|disclosure|announcement)?"
_BARE = re.compile(rf"\W*{_NOTHING_SAID}(?:\s*(?:under|pursuant to|of) regulation 30.*)?\W*"
                   rf"|\W*a press release dated [\w\s,]*?(?:titled\W*{_NOTHING_SAID})?\W*", re.IGNORECASE)
#: The regulation every letter opens with, and the letter's own words about itself.
_BOILERPLATE = re.compile(r"(?:pursuant to|in terms of|in compliance with|disclosure under|under|intimation under|ref\w*\W+)\s*(?:the )?(?:provisions of )?"
                          r"regulations? 30.{0,220}?(?:regulations?,? ?2015|schedule iii)\W*(?:as amended)?(?:\s*\([^)]*\))?", re.IGNORECASE)


def taken_in(rows: list[dict[str, Any]], *, unsorted_since: str) -> list[dict[str, Any]]:
    """The announcements that may say something of growth, as they are put in line."""
    return [{"symbol": row["symbol"], "seq_id": row["seq_id"], "announced_at": row["announced_at"], "category": row["category"],
             "heading": str(row.get("summary") or "")[:300], "url": row["url"], "queue": READ if row["category"] in GROWTH else SORT, "tries": 0}
            for row in rows
            if str(row.get("url") or "").startswith("http")
            and (row["category"] in GROWTH or (row["category"] == UNSORTED and row["announced_at"] >= unsorted_since))]


def take(repo, now: datetime) -> int:
    """Put in line what the feed's table has gained since the last run; how many rows were offered."""
    newest = repo.newest_growth_filing()
    since = _instant(newest) - OVERLAP if newest else now - timedelta(days=RETENTION_DAYS)
    rows = taken_in(repo.recent_announcements(since.isoformat(timespec="seconds"), every=True),
                    unsorted_since=(now - timedelta(days=UNSORTED_DAYS)).isoformat(timespec="seconds"))
    repo.take_growth_filings(rows)
    return len(rows)


def document(url: str) -> str:
    """A filing as it stands: a form's XML, or the text of a PDF's first pages ("" for a scan, or one the archive no longer has)."""
    import pymupdf
    import requests

    from screener.nse_archive import download

    with TemporaryDirectory() as folder:
        try:
            path = download(url, Path(folder))
        except requests.HTTPError as exc:
            if exc.response is not None and exc.response.status_code == 404:
                return ""
            raise
        if path.suffix.lower() == ".xml":
            return path.read_text(encoding="utf-8", errors="replace")
        try:
            with pymupdf.open(path) as opened:
                if "HTML" in (opened.metadata or {}).get("format", ""):
                    raise ValueError("the archive sent a web page, not the filing")
                pages = [] if opened.needs_pass else [opened[number].get_text("text") for number in range(min(len(opened), PAGES))]
        except pymupdf.FileDataError:
            return ""
    return " ".join(" ".join(pages).split())


def form_words(xml: str) -> str:
    """A form the code does not know, as lines a model can read."""
    return "\n".join(f"{name}: {value}" for name, value in form_fields(xml))


def _done(row: dict[str, Any], items: list[dict[str, Any]], read_by: str) -> dict[str, Any]:
    return {**row, "queue": None, "items": items, "read_by": read_by, "version": question.VERSION,
            "read_at": datetime.now(UTC).isoformat(timespec="seconds")}


def _again(row: dict[str, Any]) -> dict[str, Any]:
    """A filing that could not be read, sent behind those not yet tried; let be after ``MOST_TRIES``."""
    tries = int(row.get("tries") or 0) + 1
    return {**row, "tries": tries, "queue": row["queue"] if tries < MOST_TRIES else None}


def _event(row: dict[str, Any]) -> tuple[str, str, str]:
    return row["symbol"], day_of(row), row["category"]


class Run:
    """One run: what it has read, what it may still ask, and when it must stop."""

    def __init__(self, repo, models, *, limit: int = LIMIT, free_left: int | None = None, fetch=document, deadline: float | None = None):
        self.repo, self.models, self.fetch, self.deadline = repo, models, fetch, deadline
        self.limit = limit if free_left is None else max(0, min(limit, free_left - RESERVE))
        self.counts: Counter = Counter()

    def _late(self) -> bool:
        return self.deadline is not None and time.monotonic() > self.deadline

    def _open(self, row: dict[str, Any]) -> str | None:
        """The filing's text; None when the archive would not give it."""
        try:
            return self.fetch(row["url"])
        except Exception as exc:  # noqa: BLE001 -- one filing refused is tried another run
            logger.warning("%s %s not opened: %s", row["symbol"], row["url"], str(exc)[:160])
            return None

    def _ask(self, row: dict[str, Any], text: str) -> dict[str, Any]:
        """The row read by a model, or sent back."""
        if len(text) < 100:
            self.counts["no text"] += 1
            return _done(row, [], "no text")
        answered = self.models.answer(question.Filing(row["symbol"], row["announced_at"], row["heading"], text), set(), False)
        if answered is None:
            self.counts["not answered"] += 1
            return _again(row)
        model, items = answered
        self.counts["read by a model"] += 1
        return _done(row, items, model)

    def forms(self, rows: list[dict[str, Any]]) -> tuple[list[dict[str, Any]], list[tuple[dict[str, Any], str]]]:
        """The forms code can read, read; and those it does not know, with their text."""
        read, unknown, said = [], [], {}
        for row, xml in zip(rows, self._opened(rows), strict=True):
            if xml is None:
                read.append(_again(row))
                continue
            items = read_form(xml, row["announced_at"])
            if items is None:
                unknown.append((row, form_words(xml)))
            elif first := next((seq_id for seq_id, same in said.get(_event(row), []) if same == items), None):
                self.counts["filed twice"] += 1  # UltraTech's 30 mtpa, twice within the hour (14 Dec 2026)
                read.append(_done(row, [], f"same as {first}"))
            else:
                self.counts["read from the form"] += 1
                said.setdefault(_event(row), []).append((row["seq_id"], items))
                read.append(_done(row, items, "form"))
        return read, unknown

    def _opened(self, rows: list[dict[str, Any]]) -> list[str | None]:
        with ThreadPoolExecutor(WORKERS) as pool:
            return list(pool.map(self._open, rows))

    def read(self) -> None:
        """Read what waits: forms by code, then PDFs, one filing said twice read once."""
        waiting = self.repo.waiting_growth_filings(READ, FORMS + 4 * self.limit)
        read, unknown = self.forms([row for row in waiting if is_form(row)][:FORMS])
        self.repo.store_growth_filings(read)
        pdfs = [row for row in waiting if not is_form(row)][: 2 * self.limit]
        forms = self._forms_of(pdfs, read)
        asked, repeats, seen = list(unknown), [], {}
        for row, text in zip(pdfs, self._opened(pdfs), strict=True):
            if text is None:
                repeats.append(_again(row))
            elif form := next((form for form in forms[_event(row)] if confirmed(form["items"], text)), None):
                self.counts["the form says it"] += 1
                repeats.append(_done(row, [], f"same as {form['seq_id']}"))
            elif len(text) >= 100 and (first := seen.get((row["symbol"], text))):
                self.counts["filed twice"] += 1
                repeats.append(_done(row, [], f"same as {first}"))
            else:
                seen[(row["symbol"], text)] = row["seq_id"]
                asked.append((row, text))
        self.repo.store_growth_filings(repeats)
        with ThreadPoolExecutor(WORKERS) as pool:
            for row in pool.map(lambda pair: None if self._late() else self._ask(*pair), asked[: self.limit]):
                if row is not None:  # stored one by one: a run that is stopped keeps what it has read
                    self.repo.store_growth_filings([row])

    def _forms_of(self, pdfs: list[dict[str, Any]], read: list[dict[str, Any]]) -> dict[tuple, list[dict[str, Any]]]:
        """The forms read, now or before, by the event they are of: a company, a day and a category."""
        forms = defaultdict(list)
        earlier = [row for symbol in sorted({row["symbol"] for row in pdfs}) for row in self.repo.growth_filings(symbol)]
        for row in [*read, *earlier]:
            if row.get("read_by") == "form" and row.get("items"):
                forms[_event(row)].append(row)
        return forms

    def sort(self) -> None:
        """Send on the press releases worth opening; the others are done."""
        for _ in range(SORTS if self.limit else 0):
            rows = [] if self._late() else self.repo.waiting_growth_filings(SORT, question.HEADINGS_A_REQUEST)
            if not rows:
                return
            bare = [row for row in rows if _BARE.fullmatch(row["heading"])]
            openings = dict(zip((row["seq_id"] for row in bare), self._opened(bare), strict=True))
            lines = tuple(heading_line(row, openings.get(row["seq_id"])) for row in rows)
            answered = self.models.answer(question.Headings(lines), set(), False)
            if answered is None:
                return  # every model is busy: nothing was judged, so nothing is counted against them
            model, worth = answered
            self.counts["headings sorted"] += len(rows)
            self.counts["worth opening"] += len(worth)
            self.repo.store_growth_filings([{**row, "queue": READ, "tries": 0} if place in worth else _done(row, [], model)
                                            for place, row in enumerate(rows)])


def heading_line(row: dict[str, Any], opening: str | None = None) -> str:
    """A heading as a model is shown it; one that says nothing is followed by the filing's own subject."""
    heading = f"{row['symbol']}: {row['heading'][:HEADING_CHARS]}"
    if not opening:
        return heading
    subject = re.search(r"\bsub(?:ject)?\s*[.:–-]+\s*", opening, re.IGNORECASE)
    start = subject.end() if subject else opening.lower().find("dear ")
    return f"{heading} | {' '.join(_BOILERPLATE.sub(' ', opening[max(0, start):][:3 * OPENING_CHARS]).split())[:OPENING_CHARS]}"


def request(session, provider, asked: question.Filing | question.Headings):
    """Either question, so one set of free models, and one count of what was asked, serves both."""
    return (question.request_headings if isinstance(asked, question.Headings) else question.request_items)(session, provider, asked)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n\n")[0])
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--limit", type=int, default=LIMIT, help="PDFs a model may read this run")
    parser.add_argument("--dry-run", action="store_true", help="say what waits; take in, read and store nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    import requests

    from sentiment.llm_provider import OPENROUTER, resolve_provider
    from storage.dashboard_repository import DashboardRepository
    from workers.commitments import free_requests_left
    from workers.company_facts import Placers

    started, now = time.monotonic(), datetime.now(UTC)
    repo = DashboardRepository.from_environment(args.market)
    if repo.market != "NSE":
        return 0
    if args.dry_run:
        for queue in (SORT, READ):
            logger.info("Waiting to be %s: %d", "sorted" if queue == SORT else "read", len(repo.waiting_growth_filings(queue, 100_000)))
        return 0
    logger.info("Taken in: %d filings offered", take(repo, now))
    session, provider = requests.Session(), resolve_provider(OPENROUTER)
    models = Placers(session, [replace(provider, model=model) for model in MODELS], request=request)
    run = Run(repo, models, limit=args.limit, free_left=free_requests_left(session, provider), deadline=started + RUN_MINUTES * 60)
    run.sort()
    run.read()
    old = (now - timedelta(days=RETENTION_DAYS)).date()
    repo.prune_growth_filings((old - timedelta(days=PRUNE_DAYS)).isoformat(), old.isoformat())
    logger.info("Growth filings: %s; %d requests sent", dict(run.counts), models.asked)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
