"""Company figures: read each call and investor deck once, then rebuild that company's file.

A run takes the calls and decks of companies whose industry has drivers written
(`screener/industry_drivers.json`) that have no row in ``fact_readings`` yet, newest first, reads each in
parts (`sentiment.company_facts`), stores every figure with its quote and the check it failed (D1 only,
``TABLE_BACKEND_D1``), and folds the company's readings into ``business/{market}/{symbol}.json`` in R2
(`screener/business_figures.py`). A document is stored only once every part of it was read.

Read by OpenRouter's free GLM 5.3, whose 1,000 requests a UTC day are shared with the commitments ledger;
a part it fails on or is too busy for is read by GLM 5.3 Flash, at its providers' slow-lane price, within
``--max-cost``, which is 0 unless given (by hand, 19 Dec 2026: 93 figures of 100 right, the full model 94). Display evidence: nothing scores it.

Names the dictionary does not hold are then sorted into its charts by both free models (`sentiment.figure_names`):
two small requests a company whose documents brought a new one, none where nothing is new.

Dispatch-only (``.github/workflows/company-facts.yml``).

Usage::

    python -m workers.company_facts --symbols KIMS --limit 2   # a trial
    python -m workers.company_facts --dry-run                  # what a run would read
    python -m workers.company_facts --publish-all              # re-fold after a dictionary edit; reads nothing
    python -m workers.company_facts --recheck                  # stored figures through today's checks; asks no model
    python -m workers.company_facts --names                    # sort the stored names, then re-fold; reads no document
    python -m workers.company_facts --place --symbols LLOYDSME # put stored figures on the company's own lines, then re-fold
    python -m workers.company_facts --unplace --symbols LLOYDSME  # take that back: every figure as it was read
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

from screener import planned_figures
from screener.business_figures import (
    business_name,
    drivers_of,
    fold,
    group_of,
    names_a_driver,
    of_another_size,
    quarter_reported,
    said_by,
    said_in,
    uncharted,
    with_its_businesses,
)
from sentiment import figure_placement
from sentiment.company_facts import PROMPT_VERSION, UNREAD, parts, read_part, slide_text, verified_facts
from sentiment.figure_names import question, request_names, settle
from sentiment.llm_provider import OPENROUTER, resolve_provider
from sentiment.slide_panels import Slide
from workers.commitments import (
    BUSY_PAUSE_SECONDS,
    DEFAULT_WORKERS,
    FREE_MODEL,
    FREE_RESERVE,
    SECOND_FREE_MODEL,
    FreePoolBusy,
    Reader,
    filed_calls,
    free_requests_left,
)

logger = logging.getLogger(__name__)

#: The latest quarter's documents, which print the quarters before them too; the year's older 6,670 were $30 more (22 Dec 2026).
SINCE_DAYS = 90
RUN_MINUTES = 45
#: For sorting names, after the reading: a company takes two requests of seconds each.
NAMES_MINUTES = 20
PLACE_MINUTES = 40
#: Who places a figure (`sentiment.figure_placement`), in turn: free, thinking, and none a GLM, which is what read them.
PLACERS = ("particle-ai/particle-1:free", "nvidia/nemotron-3.5-super-vl:free", SECOND_FREE_MODEL)
#: How long a placer whose pool was full is passed over: the others are asked meanwhile.
PLACER_PAUSE_SECONDS = 20
#: Asked only within ``--place-max-cost``, and only what no free model answered this long after it was read.
PAID_PLACER = "deepseek/deepseek-v4.1-flash"
PAID_AFTER = timedelta(hours=3)
MAX_DECK_PAGES = 150
#: Measures a document must name before it is read with another business's list too: words alone are weaker than figures.
TELLING_WORDS = 3
#: The share of an industry's companies that print a measure before a rebuild says its list lacks it.
OFTEN = 0.25
#: The object `workers.figure_audit` keeps its rows in.
AUDIT = "figure-audit"
#: Not worth saying: the stock page has both from the filings.
FILED_ANYWAY = {"revenue growth yoy", "roce"}


def reported_quarter(filed_on: str) -> str:
    """The quarter a document filed on a day reports: the last one ended, "Q2 FY27 (July to September 2026)"."""
    name, ended = quarter_reported(filed_on)
    months = {6: "April to June", 9: "July to September", 12: "October to December", 3: "January to March"}
    return f"{name} ({months[ended.month]} {ended.year})"


def _file(source_id: str) -> str:
    """A document whichever of the exchange's hosts its link names: 58 decks were read, and paid for, once from
    nsearchives.nseindia.com and again from .in (22 Dec 2026)."""
    return re.sub(r"^https?://[^/]+/", "", source_id)


def due_documents(decks, calls, industries: dict[str, str], read: set[str], symbols=None) -> list[dict[str, Any]]:
    """The documents no run has read, of companies an industry's drivers are written for, newest first."""
    found = [{"symbol": d["symbol"], "source": "presentation", "source_id": d["url"], "filed_on": d["announced_at"][:10]}
             for d in decks]
    found += [{"symbol": c["symbol"], "source": "transcript", "source_id": c["id"], "filed_on": c["call_date"]}
              for c in calls]
    known = {_file(source_id) for source_id in read}
    due = {_file(d["source_id"]): d for d in found if _file(d["source_id"]) not in known
           and group_of(industries.get(d["symbol"])) and (not symbols or d["symbol"] in symbols)}
    due = list(due.values())
    due.sort(key=lambda d: (d["symbol"], d["source_id"]))
    return sorted(due, key=lambda d: d["filed_on"], reverse=True)


def deck(url: str) -> tuple[str, list[Slide]]:
    """An investor deck's slides as text laid out as they look, a form feed between them, and where every word stands;
    "" where the file is not a readable PDF, so it is stored as read and not met again every run."""
    import pymupdf

    from screener.nse_archive import download

    with TemporaryDirectory() as folder:
        path = download(url, Path(folder))
        try:
            opened = pymupdf.open(path)
        except pymupdf.FileDataError:
            return "", []
        with opened:
            if "HTML" in (opened.metadata or {}).get("format", ""):
                # The archive's "Access Denied" opens as a one-page document; the deck is there another day.
                raise ValueError("the archive sent a web page, not the deck")
            if opened.needs_pass:
                return "", []
            pages = [opened[number] for number in range(min(len(opened), MAX_DECK_PAGES))]
            return "\f".join(map(slide_text, pages)), [Slide(page.get_text("words"), page.rect.width) for page in pages]


def charted_slides(text: str, group: str) -> str:
    """A deck with the slides that name none of its industry's drivers left blank, so the page numbers hold.

    They are half of what would be sent and held 2% of the figures charted (27 documents, 19 Dec 2026). A driver added
    later needs those decks read again.
    """
    return "\f".join(slide if names_a_driver(slide, group) else "" for slide in text.split("\f"))


def _out_of_money(exc: Exception) -> bool:
    return getattr(getattr(exc, "response", None), "status_code", None) == 402


def read_document(reader: Reader, pool: ThreadPoolExecutor, document: dict[str, Any], text: str,
                  slides: list[Slide] | None = None) -> dict[str, Any]:
    """One document's row: every figure in it, checked. A document with no text is stored with none, read once.

    Its parts are read side by side: Axis Bank's deck has 21, half an hour one after another on a busy pool.
    """
    source, quarter = document["source"], reported_quarter(document["filed_on"])
    facts, tokens, cost, models = [], 0, 0.0, set()

    def ask(part: str):
        return reader.read_with(f"{document['symbol']} {source} {document['filed_on']}",
                                document["symbol"], source, document["filed_on"], quarter, part)

    for provider, (found, usages) in pool.map(ask, parts(text, source)):
        facts += found
        tokens += sum(int((usage or {}).get("completion_tokens") or 0) for usage in usages)
        cost += sum(float((usage or {}).get("cost") or 0.0) for usage in usages)
        models.add(provider.stored_model_name)
    if facts and all(fact.get("held") == UNREAD for fact in facts):
        raise ValueError("no section of it could be read")
    return {
        **{key: document[key] for key in ("symbol", "source", "source_id", "filed_on")},
        "facts": verified_facts(facts, text, source, slides, quarter_reported(document["filed_on"])[0]), "model_name": ",".join(sorted(models)) or "none",
        "prompt_version": PROMPT_VERSION, "completion_tokens": tokens, "cost_usd": cost,
        "read_at": datetime.now(UTC).isoformat(timespec="seconds"),
    }


def publish(repository, symbols, industries: dict[str, str]) -> int:
    """Rebuild each company's file from its stored readings; how many were written."""
    # Beside the companies' files, what they plan for sales, margin and profit: a second source of guidance for
    # Cupel's Blend (`workers.cupel_blend`), None where R2 is off.
    held = repository.live_rows(planned_figures.OBJECT)
    plans = dict(held or {})
    written, filings = 0, repository.quarterly_filings(sorted(symbols)) if symbols else {}
    companies: Counter = Counter()
    printed: dict[str, Counter] = defaultdict(Counter)
    for symbol in sorted(symbols):
        readings = repository.fact_readings(symbol)
        wrong = of_another_size(readings, symbol, filings.get(symbol, []))
        plans[symbol] = {"symbol": symbol, "figures": planned_figures.planned(symbol, [r for r in readings if r not in wrong])}
        body = fold(symbol, industries.get(symbol), readings, filings.get(symbol, []))
        if group := group_of(industries.get(symbol)):
            lists = with_its_businesses(group, said_by(readings))
            if lists != group:
                logger.info("%s (%s) is read as %s", symbol, industries[symbol], lists)
            companies[group] += 1
            printed[group].update(uncharted(lists, readings))
        if body is None:  # what an earlier rule or reading let through must not stay up
            repository.remove_business_object(symbol)
        else:
            written += repository.put_business_object(symbol, body)
    plans = {symbol: row for symbol, row in plans.items() if row["figures"]}
    if held is not None and plans != held:
        repository.put_live_rows(planned_figures.OBJECT, plans)
    # What an industry's list lacks shows here, not when someone opens a page.
    for group, names in sorted(printed.items()):
        often = [f"{name} [{unit}] {n}" for (name, unit), n in names.most_common()
                 if name not in FILED_ANYWAY and n >= max(3, companies[group] * OFTEN)]
        if often:
            logger.warning("No chart for what %d %s companies print: %s", companies[group], group, ", ".join(often))
    return written


def recheck(repository, symbols, slides_of, *, workers: int = DEFAULT_WORKERS) -> dict[str, int]:
    """Put each stored deck's figures through today's checks of the slide itself; the models are asked nothing.

    A deck that cannot be fetched, or has no text today, keeps the checks it has.
    """
    counts = {"checked": 0, "changed": 0, "failed": 0}

    def check(asked: tuple[str, dict[str, Any]]) -> list[dict[str, Any]]:
        symbol, reading = asked
        text, slides = slides_of(symbol, reading["source_id"])
        if not text.strip():
            raise ValueError("no text")
        read = [{**fact, "period": fact["period_read"]} if fact.get("period_read") else fact for fact in reading["facts"]]
        return verified_facts(read, text, "presentation", slides, quarter_reported(reading["filed_on"])[0])

    decks = [(symbol, reading) for symbol in sorted(symbols) for reading in repository.fact_readings(symbol)
             if reading["source"] == "presentation" and reading["facts"]]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for (symbol, reading), checking in [(asked, pool.submit(check, asked)) for asked in decks]:
            try:
                facts = checking.result()
                if facts != reading["facts"]:
                    repository.store_settled_facts(symbol, {**reading, "facts": facts})
                    counts["changed"] += 1
                counts["checked"] += 1
            except Exception as exc:  # one deck's failure leaves it as it was
                counts["failed"] += 1
                logger.error("%s %s not checked again: %s", symbol, reading["source_id"], str(exc)[:300])
    return counts


def settle_names(repository, reader: Reader, symbols, industries: dict[str, str], *, free_left: int | None = None,
                 deadline: float | None = None) -> dict[str, int]:
    """Give each company's figures the chart their name belongs to, asking both free models about the new names.

    One left out for want of an answer keeps its figures, charted by the dictionary alone, and is asked next time.
    """
    counts, asked_of = {"settled": 0, "asked": 0, "failed": 0, "deferred": 0}, sorted(symbols)
    for number, symbol in enumerate(asked_of):
        group = group_of(industries.get(symbol))
        if group is None:
            continue
        readings = repository.fact_readings(symbol)
        group = with_its_businesses(group, said_by(readings))
        asked = question(readings, symbol, group)
        if asked and ((free_left is not None and 2 * (counts["asked"] + 1) > free_left - FREE_RESERVE)
                      or (deadline is not None and time.monotonic() > deadline)):
            counts["deferred"] = len(asked_of) - number
            break
        try:
            answers = reader.every_free(asked) if asked else ()
        except FreePoolBusy as exc:
            counts["deferred"] = len(asked_of) - number
            logger.warning("Names left for the next run: %s", exc)
            break
        except Exception as exc:  # one company's failure is left for the next run
            counts["failed"] += 1
            logger.error("%s names not sorted: %s", symbol, str(exc)[:300])
            continue
        counts["asked"] += bool(asked)
        for changed in settle(readings, symbol, group, asked, answers):
            repository.store_settled_facts(symbol, readings[changed])
        counts["settled"] += 1
    return counts


class Placers:
    """The models that place figures: free ones in turn, and a paid one for what they left, within its budget."""

    def __init__(self, session, free, paid=None, max_cost: float = 0.0, request=figure_placement.request_placements):
        self.free = [Reader(session, provider, provider, 0.0, second=provider, request=request, busy_pause=PLACER_PAUSE_SECONDS)
                     for provider in free]
        self.session, self.paid, self.max_cost, self.request = session, paid, max_cost, request
        self.spent, self.asked = 0.0, 0

    def answer(self, asked, but: set[str], pay: bool) -> tuple[str, dict[int, dict[str, Any]]] | None:
        """``(model, answers)`` of the first model that answers and is not in ``but``, those already heard on these figures."""
        for reader in self.free:
            model = reader.paid.model
            if model in but:
                continue
            try:
                answers, _ = reader.one_free(reader.paid, asked)
                self.asked += 1
                return model, answers
            except FreePoolBusy:
                continue
            except Exception as exc:  # this model's failure is the next one's turn
                self.asked += 1
                logger.warning("%s: %s failed (%s)", asked.symbol, model, str(exc)[:200])
        if not pay or self.paid is None or self.paid.model in but or self.spent >= self.max_cost:
            return None
        try:
            answers, usage = self.request(self.session, self.paid, asked)
        except Exception as exc:
            self.spent += getattr(exc, "cost_usd", 0.0)
            logger.warning("%s: %s failed (%s)", asked.symbol, self.paid.model, str(exc)[:200])
            return None
        self.spent += float((usage or {}).get("cost") or 0.0)
        return self.paid.model, answers


def place(repository, placers: Placers, symbols, industries: dict[str, str], text_of, *, workers: int = DEFAULT_WORKERS,
          free_left: int | None = None, deadline: float | None = None) -> dict[str, int]:
    """Put the figures of each company's calls, and the plans of its decks, on its own lines; oldest document first, so
    that what one settles is known to the next. Companies side by side."""
    counts: Counter = Counter()

    def spent() -> bool:
        out = free_left is not None and placers.asked >= free_left - FREE_RESERVE
        return out or (deadline is not None and time.monotonic() > deadline)

    def company(symbol: str) -> Counter:
        did: Counter = Counter()
        if spent() or (group := group_of(industries.get(symbol))) is None:
            return did
        readings = repository.fact_readings(symbol)
        filings = repository.quarterly_filings([symbol]).get(symbol, [])
        promises = repository.commitment_ledgers([symbol]).get(symbol, [])
        drivers = drivers_of(with_its_businesses(group, said_by(readings)))
        for reading in sorted(readings, key=lambda r: (r["filed_on"], r["source_id"])):
            if not any(map(figure_placement.waiting, figure_placement.placeable(reading, symbol, drivers))):
                continue
            try:
                text = text_of(symbol, reading)
            except Exception as exc:  # the archive refused it: asked for again next run
                did["documents not to be had"] += 1
                logger.warning("%s %s not placed: %s", symbol, reading["source_id"], str(exc)[:200])
                continue
            pay = datetime.now(UTC) - datetime.fromisoformat(reading["read_at"]) > PAID_AFTER
            for _ in range(2):  # a first model, and a second about what surprised it
                body = fold(symbol, industries.get(symbol), readings, filings)
                asked = figure_placement.questions(reading, text, body, symbol, drivers, promises)
                # One document's questions share one memory, so none waits for another.
                heard = list(asking.map(
                    lambda one, pay=pay: None if spent() else placers.answer(one, figure_placement.heard(one), pay), asked))
                for one, said in zip(asked, heard, strict=True):
                    for number, answer in (said[1] if said else {}).items():
                        if number < len(one.facts):
                            figure_placement.settle(one.facts[number], answer, one, said[0], drivers)
                if any(heard):
                    repository.store_settled_facts(symbol, reading)
            did["documents"] += 1
            did.update((fact.get("placed") or {}).get("does", "left") for fact in figure_placement.placeable(reading, symbol, drivers))
        return did

    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool, ThreadPoolExecutor(max_workers=max(1, workers)) as asking:
        for symbol, answered in [(symbol, pool.submit(company, symbol)) for symbol in (symbols if isinstance(symbols, list) else sorted(symbols))]:
            try:
                counts.update(answered.result())
            except Exception as exc:  # one company's failure is left for the next run
                counts["failed"] += 1
                logger.error("%s figures not placed: %s", symbol, str(exc)[:300])
    return dict(counts)


def unplace(repository, symbols) -> int:
    """Take back every placing of these companies' figures: each is again as it was read. How many documents changed."""
    changed = 0
    for symbol in sorted(symbols):
        for reading in repository.fact_readings(symbol):
            if any("placed" in fact for fact in reading["facts"]):
                facts = [{name: value for name, value in fact.items() if name != "placed"} for fact in reading["facts"]]
                repository.store_settled_facts(symbol, {**reading, "facts": facts})
                changed += 1
    return changed


def run(documents, repository, reader: Reader, text_of, *, limit: int, workers: int = DEFAULT_WORKERS,
        free_left: int | None = None, deadline: float | None = None) -> tuple[dict[str, int], set[str]]:
    """``(counts, symbols read)`` after reading up to ``limit`` documents; ``text_of`` gives one's text and, for a deck,
    where its words stand."""
    asked = [0]
    ask = reader.request

    def counted(session, provider, *args):
        asked[0] += provider in reader.free
        return ask(session, provider, *args)

    reader.request = counted

    def spent() -> bool:
        out_of_requests = free_left is not None and asked[0] >= free_left - FREE_RESERVE
        return out_of_requests or (deadline is not None and time.monotonic() > deadline)

    counts = {"read": 0, "failed": 0, "deferred": 0, "figures": 0, "held": 0, "nothing found": 0}
    read: set[str] = set()
    documents = documents[:limit]
    with ThreadPoolExecutor(max_workers=max(1, workers)) as pool:
        for number, document in enumerate(documents):
            if spent():
                counts["deferred"] = len(documents) - number
                break
            try:
                row = read_document(reader, pool, document, *text_of(document))
                repository.store_fact_reading(row)
            except FreePoolBusy as exc:  # and nothing may be paid: every document after it would wait as long
                counts["deferred"] = len(documents) - number
                logger.warning("Stopped: %s; %d documents left for the next run", exc, counts["deferred"])
                break
            except Exception as exc:  # one document's failure is left for the next run
                counts["failed"] += 1
                logger.error("%s %s %s not read: %s", document["symbol"], document["source"], document["source_id"],
                             str(exc)[:300])
                if _out_of_money(exc):  # 493 decks were fetched to be refused, one by one (22 Dec 2026)
                    counts["deferred"] = len(documents) - number - 1
                    logger.error("Stopped: OpenRouter's balance is spent; %d documents left", counts["deferred"])
                    break
                continue
            counts["read"] += 1
            counts["figures"] += len(row["facts"])
            counts["nothing found"] += not row["facts"]  # pictures, or no slide names a driver as the dictionary does
            counts["held"] += sum(bool(fact["held"]) for fact in row["facts"])
            read.add(document["symbol"])
            logger.info("%s %s %s: %d figures", document["symbol"], document["source"], document["filed_on"],
                        len(row["facts"]))
    return counts, read


def worst_first(symbols, audit: dict[str, dict[str, Any]]) -> list[str]:
    """Companies by how much their unchecked figures could mislead, as the last audit found them; one it has not seen comes last."""
    return sorted(symbols, key=lambda symbol: (-(audit.get(symbol) or {}).get("harm", 0.0), symbol))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--market", default="NSE", choices=("NSE",), help="the prompt is written for Indian filings")
    parser.add_argument("--limit", type=int, default=20, help="documents to read this run")
    parser.add_argument("--symbols", nargs="*", help="only these companies")
    parser.add_argument("--workers", type=int, default=DEFAULT_WORKERS, help="parts of a document read at once")
    parser.add_argument("--max-cost", type=float, default=0.0, help="US$ the paid model may spend this run")
    parser.add_argument("--minutes", type=float, default=RUN_MINUTES, help="start no document after this many minutes")
    parser.add_argument("--dry-run", action="store_true", help="list what a run would read; read nothing")
    parser.add_argument("--publish-all", action="store_true", help="rebuild every company's file; read nothing")
    parser.add_argument("--recheck", action="store_true", help="check stored decks' figures again, then rebuild; asks no model")
    parser.add_argument("--place", action="store_true", help="put stored figures on their companies' own lines, then rebuild")
    parser.add_argument("--unplace", action="store_true", help="take back the placing of --symbols' figures, then rebuild")
    parser.add_argument("--place-max-cost", type=float, default=0.0, help="US$ the paid model may spend placing figures this run")
    parser.add_argument("--names", action="store_true", help="sort stored names into charts, then rebuild; read no document")
    args = parser.parse_args(argv)
    if args.unplace and not args.symbols:
        parser.error("--unplace takes back only the companies named by --symbols")
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    import requests

    from storage.dashboard_repository import DashboardRepository
    from storage.supabase_repository import SupabaseRepository

    started = time.monotonic()
    dashboard = DashboardRepository.from_environment(args.market)
    transcripts = SupabaseRepository.from_environment(args.market)
    industries = {row["symbol"]: business_name(row["symbol"], row.get("basic")) for row in (dashboard.nse_sectors_object() or {}).get("rows") or []}
    session = requests.Session()
    paid = None if args.publish_all or args.dry_run or args.recheck or args.unplace else resolve_provider(OPENROUTER)
    symbols = {s for s in (args.symbols or industries) if group_of(industries.get(s))}

    def sort_names(companies) -> None:
        free, second = replace(paid, model=FREE_MODEL), replace(paid, model=SECOND_FREE_MODEL)
        names = Reader(session, free, paid, 0.0, second=second, request=request_names, busy_pause=BUSY_PAUSE_SECONDS)
        logger.info("Names: %s", settle_names(dashboard, names, companies, industries,
                                              free_left=free_requests_left(session, free), deadline=time.monotonic() + NAMES_MINUTES * 60))

    #: Each company's lists, once a document of it has been opened: what it shows it is, beside its industry.
    lists: dict[str, str] = {}

    def lists_of(symbol: str, text: str) -> str:
        lists[symbol] = with_its_businesses(lists.get(symbol) or group_of(industries[symbol]), said_in(text), TELLING_WORDS)
        return lists[symbol]

    def slides_of(symbol: str, url: str) -> tuple[str, list[Slide]]:
        text, slides = deck(url)
        return charted_slides(text, lists_of(symbol, text)), slides

    if args.publish_all or args.names or args.recheck or args.place or args.unplace:
        symbols &= dashboard.fact_companies()  # most of the exchange has nothing stored
    if args.names:
        sort_names(symbols)
    if args.recheck:
        logger.info("Checked again: %s", recheck(dashboard, symbols, slides_of, workers=args.workers))
    if args.place:
        stored = {call["id"]: call for call in filed_calls(transcripts)}

        def said_in_full(_symbol: str, reading) -> str:
            if reading["source"] == "presentation":
                return deck(reading["source_id"])[0]
            if not (text := transcripts.restore_transcript_text(stored[reading["source_id"]])):
                raise ValueError("transcript text is not in storage")
            return text

        placers = Placers(session, [replace(paid, model=model) for model in PLACERS], replace(paid, model=PAID_PLACER), args.place_max_cost)
        # Where a wrong figure would mislead most is looked at first (workers.figure_audit); a day's requests never reach all.
        ordered = worst_first(symbols, dashboard.live_rows(AUDIT) or {})
        logger.info("Placed: %s", place(dashboard, placers, ordered, industries, said_in_full, workers=args.workers,
                                        free_left=free_requests_left(session, paid), deadline=started + PLACE_MINUTES * 60))
        logger.info("Placing cost $%.4f", placers.spent)
    if args.unplace:
        logger.info("Took back the placing of %d documents' figures", unplace(dashboard, symbols))
    if args.publish_all or args.names or args.recheck or args.place or args.unplace:
        logger.info("Published %d companies' files", publish(dashboard, symbols, industries))
        return 0
    since = (datetime.now(UTC).date() - timedelta(days=SINCE_DAYS)).isoformat()
    calls = {call["id"]: call for call in filed_calls(transcripts) if call["call_date"] >= since}
    documents = due_documents(dashboard.dated_documents("presentation", since), calls.values(), industries,
                              dashboard.read_fact_documents(), set(args.symbols or []))
    logger.info("%d documents to read of %d companies", len(documents), len({d["symbol"] for d in documents}))
    if args.dry_run:
        for document in documents[: args.limit]:
            logger.info("  %s %s %s", document["filed_on"], document["symbol"], document["source"])
        return 0

    def text_of(document) -> tuple[str, list[Slide] | None]:
        if document["source"] == "presentation":
            return slides_of(document["symbol"], document["source_id"])
        text = transcripts.restore_transcript_text(calls[document["source_id"]])
        if not text:
            raise ValueError("transcript text is not in storage")
        lists_of(document["symbol"], text)
        return text, None

    free = replace(paid, model=FREE_MODEL)
    second = replace(paid, model=SECOND_FREE_MODEL)
    # ":floor" lets in the providers' slow lanes, 41% cheaper for the same reading, and falls back to the cheapest other.
    paid = replace(paid, model=f"{paid.model}:floor")
    last = paid if args.max_cost > 0 else second
    reader = Reader(session, free, paid, args.max_cost, second=second, busy_pause=BUSY_PAUSE_SECONDS,
                    request=lambda session, provider, *rest: read_part(session, provider, *rest, last=provider is last,
                                                                                group=lists[rest[0]]),
                    cost=lambda result: sum(float((usage or {}).get("cost") or 0.0) for usage in result[1]),
                    pay_when_busy=args.max_cost > 0)
    counts, read = run(documents, dashboard, reader, text_of, limit=args.limit, workers=args.workers,
                       free_left=free_requests_left(session, free), deadline=started + args.minutes * 60)
    if read:
        try:
            sort_names(read)
        except Exception as exc:  # the figures are stored and paid for: they are shown without it (TITAN, 23 Dec 2026)
            logger.error("Names not sorted: %s", str(exc)[:300])
    logger.info("Published %d companies' files", publish(dashboard, read, industries))
    logger.info("Done in %.0f s: %s", time.monotonic() - started, counts)
    # Red in the workflow log only when the run read documents and every one failed.
    return 1 if counts["failed"] and not counts["read"] else 0


if __name__ == "__main__":
    raise SystemExit(main())
