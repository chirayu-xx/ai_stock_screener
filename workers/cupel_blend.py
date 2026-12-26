"""Rank every rated NSE company by Cupel's stricter Blend and put the list on R2.

    python -m workers.cupel_blend --dry-run
    python -m workers.cupel_blend

The last step of the NSE screener, on the run it has just published; the industries are the ones the Market
breadth workflow wrote earlier that evening. Every input is already stored by another job; no company site, exchange or model is asked anything. It writes ``live/NSE/cupel-blend.json``
(admin only, ``dashboard/lib/object-gate.mjs``), ``live/NSE/cupel-blend-viewers.json`` (the same ranking without our estimates) and ``live/NSE/guidance-checks.json``: which guided figures a call
really prints, so a call's text is read once and not every night. Rules: `screener.cupel_blend`.
"""

from __future__ import annotations

import argparse
import json
import logging
from collections import defaultdict
from collections.abc import Callable, Iterable, Mapping
from concurrent.futures import ThreadPoolExecutor
from datetime import UTC, date, datetime, timedelta
from threading import Lock
from typing import Any

from screener import cupel_blend, forecast, guidance, planned_figures
from screener.cupel_blend import Company, Industry
from screener.guidance import CRORE, Guidance, Target
from screener.numeric import round_half_up
from sentiment.promise_measures import key_of
from workers.result_objects import HALF_YEAR_MIN_DAYS, _quarter_before, _quarter_end

logger = logging.getLogger(__name__)

OBJECT = "cupel-blend"
CHECKS = "guidance-checks"
MEASURES = "promise-measures"
SNAPSHOT_FIELDS = (
    "company", "sector", "market_cap", "pe_ratio", "roe", "final_score", "unrated_reason", "transcript_scoring_eligible",
    "quality_score", "growth_score", "momentum_score", "value_score", "risk_score",
    "price_to_ma200_pct", "ma200_slope_pct", "stage",
)
#: A quarter's results are due 45 days after it ends (SEBI LODR regulation 33).
RESULTS_DUE_DAYS = 45
#: The vendor carries a filed year weeks after its due day: until then the year before still serves.
YEAR_DUE_DAYS = 120
#: A target nobody has repeated for this long is taken as gone quiet.
STANDING_DAYS = 270
TONE_SHARE = 0.15  # dashboard/lib/custom-score.mjs callSignals
TEXT_READERS = 8
#: Sales up this much this year do not go with a forecast of no growth.
RISING = 0.15
#: A planned figure for this year may need the rest of it to sell this many times as fast as it has.
MOST_PACE = 3.0

Quarters = Mapping[bool, Mapping[str, float]]


def results_due(today: date) -> tuple[date, int]:
    """The last quarter every company has had to file, and the oldest financial year accounts may end in (two digits)."""
    end = _quarter_end(today - timedelta(days=RESULTS_DUE_DAYS))
    if end > today - timedelta(days=RESULTS_DUE_DAYS):
        end = _quarter_before(end)
    filed = today - timedelta(days=YEAR_DUE_DAYS)
    return end, (filed.year if filed >= date(filed.year, 3, 31) else filed.year - 1) % 100


def financial_year(day: date) -> int:
    """The two digits of the financial year a day falls in."""
    return (day.year + (day.month > 3)) % 100


def standing_since(today: date) -> str:
    return (today - timedelta(days=STANDING_DAYS)).isoformat()


def _ends_of(year: int) -> list[date]:
    """The four quarter ends of a financial year (two digits)."""
    return [date(1999 + year, 6, 30), date(1999 + year, 9, 30), date(1999 + year, 12, 31), date(2000 + year, 3, 31)]


def quarters_after(year: int, last: date) -> list[str]:
    """The quarter ends of the financial year after ``year``, up to ``last``."""
    return [end.isoformat() for end in _ends_of(year + 1) if end <= last]


def year_before(end: str) -> str:
    return f"{int(end[:4]) - 1}{end[4:]}"


def second_half(quarters: Quarters, year: int) -> float | None:
    """Sales of October to March of a financial year, consolidated where filed so."""
    for consolidated in (True, False):
        found = [quarters.get(consolidated, {}).get(end) for end in (f"20{year - 1}-12-31", f"20{year}-03-31")]
        if all(found):
            return sum(found)
    return None


def sales_so_far(quarters: Quarters, books: forecast.Accounts, last: date) -> float | None:
    """This year's sales so far against the same quarters last year, on one basis.

    A company newly listed has no quarters from last year's start: they are the year less the quarters it filed.
    """
    now = quarters_after(books.year, last)
    if not now:
        return None
    then = [year_before(end) for end in now]
    rest = [year_before(end.isoformat()) for end in _ends_of(books.year + 1)][len(now):]
    for consolidated in (True, False):
        filed = quarters.get(consolidated, {})
        if not all(filed.get(end) for end in now):
            continue
        sold = sum(filed[end] for end in now)
        if all(filed.get(end) for end in then):
            return sold / sum(filed[end] for end in then) - 1
        if rest and all(filed.get(end) for end in rest) and (consolidated or not quarters.get(True)):
            before = books.revenue - sum(filed[end] for end in rest)
            if before > 0.075 * len(now) * books.revenue:
                return sold / before - 1
    return None


def year_limits(quarters: Quarters, year: int, last: date) -> tuple[float, float] | None:
    """What a financial year's sales can still come to: what is sold, and with the rest of it at the fastest pace likely.

    Of 375 targets in the ledger 98% needed under 2.7 times the first half's pace in the second (26 Dec 2026), bar
    companies that sell late every year, which are held to their own last year.
    """
    now = quarters_after(year - 1, last)
    rest = [end.isoformat() for end in _ends_of(year)][len(now):]
    if not now or not rest:
        return None
    for filed in (quarters.get(True, {}), quarters.get(False, {})):
        if all(filed.get(end) for end in now):
            pace = sum(filed[end] for end in now) / len(now)
            early, late = ([filed.get(year_before(end)) for end in ends] for ends in (now, rest))
            usual = (sum(late) / len(late)) / (sum(early) / len(early)) if all(early) and all(late) else 0.0
            return pace * len(now), pace * (len(now) + len(rest) * max(MOST_PACE, 1.5 * usual))
    return None


def within_reach(planned: Guidance, books: forecast.Accounts | None, quarters: Quarters, last: date) -> Guidance:
    """The planned figures less a sales target this year's quarters rule out: bookings, or a parent's sales, read as its own."""
    limits = year_limits(quarters, books.year + 1, last) if books else None
    if limits is None:
        return planned
    year, (least, most) = books.year + 1, limits
    return planned._replace(
        sales={due: held for due, held in planned.sales.items() if due != year or least <= held.value <= most},
        growth={due: held for due, held in planned.growth.items()
                if due != year or least <= books.revenue * (1 + held.value) <= most})


def with_outlook(guided: Guidance, said: Mapping[str, Any], call_date: str | None) -> Guidance:
    """Add the growth the latest call's outlook states, for a year the ledger holds no sales target for.

    One with no year ("20-25% going forward") is for this year and the next, where the ledger holds nothing past this
    one (Sakar's "35%, this year and the coming year" was dropped, 26 Dec 2026).
    """
    if said.get("growth_pct") is None or said.get("scope") != "company" or said.get("growth_metric") != "revenue":
        return guided
    held, year = {*guided.growth, *guided.sales}, guidance.due_year(str(said.get("period") or "").replace(" ", ""))
    years = [year] if year else []
    if year is None:
        this_year = financial_year(date.fromisoformat(str(call_date)))
        if not any(due is None or due > this_year for due in held):
            years = [this_year, this_year + 1]
    target = Target(said["growth_pct"] / 100, str(call_date), f"outlook {said.get('metric') or ''}")
    if not (new := {due: target for due in years if due not in held}):
        return guided
    return guided._replace(growth={**guided.growth, **new})


def loan_growth(said: Mapping[str, Any]) -> float | None:
    """The growth in loans or profit a lender guides for itself."""
    if said.get("scope") != "company" or said.get("growth_metric") not in ("volume", "profit") or not said.get("growth_pct"):
        return None
    return said["growth_pct"] / 100


def _entry_key(entry: Mapping[str, Any]) -> str:
    """A target and the calls it was read from: a new call that repeats it is looked at again."""
    return "|".join(str(part) for part in (entry["id"], entry["value_low"], entry["value_high"], len(entry["checks"])))


class Printed:
    """Whether a target's figure is printed in a call, remembering the answer.

    A stored sentence settles most. For the rest the call's text is read, once: ``wanted`` collects them on a
    first pass over every company, ``settle`` reads their calls, and the second pass has every answer.
    """

    def __init__(self, held: Mapping[str, bool]) -> None:
        self.answers = dict(held)
        self.wanted: dict[str, dict[str, Any]] = {}

    def __call__(self, entry: dict[str, Any]) -> bool:
        if guidance.in_quotes(entry):
            return True
        key = _entry_key(entry)
        if key not in self.answers:
            self.wanted[key] = entry
        return self.answers.get(key, False)

    def settle(self, text_of: Callable[[str, str], str | None]) -> None:
        """Answer what is wanted. ``text_of(symbol, call date)``: a call that cannot be read leaves it open."""
        calls = {(_symbol(entry), check["call_date"]) for entry in self.wanted.values() for check in entry["checks"]}
        with ThreadPoolExecutor(TEXT_READERS) as pool:
            texts = dict(zip(calls, pool.map(lambda call: text_of(*call), calls)))
        for key, entry in self.wanted.items():
            read = [(check.get("quote"), texts[_symbol(entry), check["call_date"]]) for check in entry["checks"]]
            found = any(guidance.near_quote(entry, quote, text) for quote, text in read)
            if found or all(text for _, text in read):
                self.answers[key] = found
        logger.info("Guided figures looked up in %d calls: %d targets, %d printed", len(calls), len(self.wanted),
                    sum(self.answers.get(key, False) for key in self.wanted))
        self.wanted = {}


def _symbol(entry: Mapping[str, Any]) -> str:
    return str(entry["id"]).rsplit("-", 1)[0]


def _newest(rows: Iterable[dict[str, Any]], day: str) -> dict[str, dict[str, Any]]:
    found: dict[str, dict[str, Any]] = {}
    for row in rows:
        if row["symbol"] not in found or str(row[day]) > str(found[row["symbol"]][day]):
            found[row["symbol"]] = row
    return found


def outlooks_said(calls: Iterable[dict[str, Any]]) -> dict[str, tuple[str, dict[str, Any]]]:
    """The newest call in which each company guided a growth rate: its date and what it said (``sentiment.outlook``).

    A later investor meeting that gave none does not take back what the results call said.
    """
    read = []
    for call in calls:
        outlook = max((row for row in call.get("transcript_outlooks") or [] if row.get("extraction")),
                      key=lambda row: str(row.get("created_at")), default=None)
        said = (outlook["extraction"].get("guidance") or {}) if outlook else {}
        if said.get("growth_pct") is not None:
            read.append({"symbol": call["symbol"], "call_date": str(call["call_date"])[:10], "guidance": said})
    return {symbol: (row["call_date"], row["guidance"]) for symbol, row in _newest(read, "call_date").items()}


def quarter_sales(repo, last: date) -> dict[str, dict[bool, dict[str, float]]]:
    """``{symbol: {consolidated: {quarter end: sales}}}`` for eight quarters, from the results objects."""
    found: dict[str, dict[bool, dict[str, float]]] = defaultdict(lambda: {True: {}, False: {}})
    end = last
    for _ in range(8):
        for row in repo.result_lines(end.isoformat()):
            if row["revenue"] and (row["period_days"] or 0) < HALF_YEAR_MIN_DAYS:
                found[row["symbol"]][bool(row["is_consolidated"])][row["period_end"]] = row["revenue"]
        end = _quarter_before(end)
    return found


def industries_of(directory: Mapping[str, Any]) -> tuple[dict[str, Industry], dict[str, Industry]]:
    """Each symbol's basic industry and its Cupel sub-industry."""
    basic: dict[str, Industry] = {}
    sub: dict[str, Industry] = {}
    for row in directory["industries"]:
        industry = Industry(row["slug"], row["name"], row["rs"], (row.get("rotation") or {}).get("quadrant"))
        (sub if row.get("parent") else basic).update(dict.fromkeys(row["m"], industry))
    return basic, sub


def bank_quarters(repo) -> dict[str, list[dict[str, Any]]]:
    """Each bank's own (not consolidated) quarters, oldest first; none where the table is not laid yet."""
    try:
        rows = [row for row in repo.bank_quality() if not row["is_consolidated"]]
    except Exception as exc:  # noqa: BLE001 -- a bank is then judged on price to book, the rest unknown
        logger.warning("Bank quality not read: %s", exc)
        return {}
    found: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for row in sorted(rows, key=lambda row: str(row["period_end"])):
        found[row["symbol"]].append(row)
    return found


def gather(repo, text_of: Callable[[str, str], str | None], today: date) -> tuple[str, list[Company], Printed]:
    """Every rated company with what is stored about it, the run they were rated in, and the figures checked."""
    run_date, snapshot = repo.latest_snapshot_fields(SNAPSHOT_FIELDS)
    rated = {row["symbol"]: row for row in snapshot if not row["unrated_reason"] and row["final_score"] is not None}
    directory = repo.industry_directory()
    if not run_date or not rated or not directory:
        raise RuntimeError(f"no rated run or no industry table to rank by (run {run_date}, {len(rated)} rated)")
    last, year = results_due(today)
    basic, sub = industries_of(directory)
    nse = {row["symbol"]: row for row in (repo.nse_sectors_object() or {}).get("rows", ())}
    bases = {row["symbol"]: row for row in repo.valuation_bases()}
    annual = repo.annual_statements()
    sales, banks = quarter_sales(repo, last), bank_quarters(repo)
    ledgers = {row["symbol"]: row["ledger"] for row in repo.commitment_timelines(None)}
    said = outlooks_said(repo.calls_since(last.isoformat()))
    heard = _newest(repo.scored_calls((today - timedelta(days=cupel_blend.CALL_MAX_AGE_DAYS)).isoformat()), "call_date")
    needed = {"NSE industries": nse, "valuation bases": bases, "annual statements": annual, "quarterly sales": sales,
              "promises ledgers": ledgers, "call outlooks": said, "scored calls": heard}
    if missing := [name for name, rows in needed.items() if not rows]:
        # Each would read as "unknown" on every company: a wrong ranking that looks like a right one.
        raise RuntimeError(f"nothing read for {', '.join(missing)}: the last ranking stays")
    research = repo.live_rows("research-spend") or {}
    # Absent until `workers.promise_measures` has run: the plain targets are read without it.
    measured, planned = repo.live_rows(MEASURES) or {}, repo.live_rows(planned_figures.OBJECT) or {}
    printed = Printed((repo.live_rows(CHECKS) or {}).get("NSE", {}).get("printed") or {})

    accounts = {symbol: forecast.accounts(annual.get(symbol) or {}, bases.get(symbol) or {}, row["market_cap"], since_year=year,
                                          quarter_end=last, second_half=second_half(sales[symbol], year))
                for symbol, row in rated.items()}

    def guided(symbol: str) -> Guidance:
        years = ((annual.get(symbol) or {}).get("income") or {}).get("rows", {}).get("revenue") or []
        filed = [value for value in years if value]
        said_here = measured.get(symbol) or {"parts": {}, "read": {}}
        targets = guidance.read(
            ledgers.get(symbol, ()), since=standing_since(today), sales=filed[-1] if filed else None,
            names=guidance.name_words(rated[symbol]["company"], symbol), printed=printed,
            meant=lambda entry: said_here["read"].get(key_of(entry), ()), shares=said_here["parts"])
        figures = guidance.read(
            planned.get(symbol, {}).get("figures", ()), since=standing_since(today), sales=filed[-1] if filed else None,
            names=set(), printed=printed, meant=lambda entry: said_here["read"].get(key_of(entry), ()), shares=said_here["parts"])
        figures = within_reach(figures, accounts[symbol], sales[symbol], last)
        targets = guidance.filled(targets, figures, financial_year(today))
        day, words = said.get(symbol, (None, {}))
        return with_outlook(targets, words, day)

    for symbol in rated:
        guided(symbol)
    printed.settle(text_of)

    companies = []
    for symbol, row in rated.items():
        base, books = bases.get(symbol) or {}, accounts[symbol]
        call = heard.get(symbol) if row["transcript_scoring_eligible"] else None
        spend = research.get(symbol) or {}
        companies.append(Company(
            symbol=symbol, row=row, basic=basic.get(symbol), sub=sub.get(symbol),
            sector=nse.get(symbol, {}).get("sector"), kind=nse.get(symbol, {}).get("basic"),
            books=books, guided=guided(symbol),
            call=None if call is None else (
                round_half_up(TONE_SHARE * call["tone_score"] + (1 - TONE_SHARE) * call["outlook_score"], 2),
                date.fromisoformat(str(call["call_date"])[:10])),
            loan_growth=loan_growth(said.get(symbol, (None, {}))[1]),
            so_far=sales_so_far(sales[symbol], books, last) if books else None,
            research=spend["running"] * CRORE if spend.get("state") == "amount" and spend.get("running") else None,
            trailing_profit=base.get("net_profit_ttm"), book_equity=base.get("book_equity"),
            bank=tuple(banks.get(symbol, ())),
        ))
    return run_date, companies, printed


def summary(rows: list[dict[str, Any]]) -> str:
    known = {name: sum(row["marks"].get(name) is not None for row in rows) for name in cupel_blend.WEIGHTS}
    top = ", ".join(f"{row['rank']} {row['symbol']} {row['score']}" for row in rows[:50])
    return f"{len(rows)} ranked. Known: {json.dumps(known)}. Top 50: {top}"


def doubtful(rows: Iterable[Mapping[str, Any]], companies: Iterable[Company]) -> list[str]:
    """Companies put down as not growing while their sales this year are well up: where guidance may have been missed."""
    flat = {row["symbol"] for row in rows if row["growth"] is not None and row["peg"] is not None and row["peg"] >= 99}
    return sorted(c.symbol for c in companies
                  if c.symbol in flat and not c.guided.guides_most_sales and (c.so_far or 0) > RISING)


def call_texts() -> Callable[[str, str], str | None]:
    """A reader of filed calls' text by symbol and date. The list of calls is read only once one is asked for."""
    from storage.dashboard_repository import DashboardRepository
    from storage.supabase_repository import SupabaseRepository
    from workers.commitments import filed_calls

    transcripts, lock = SupabaseRepository.from_environment("NSE"), Lock()
    calls: dict[tuple[str, str], dict[str, Any]] = {}

    def text_of(symbol: str, call_date: str) -> str | None:
        with lock:
            if not calls:
                calls.update({(call["symbol"], call["call_date"]): call
                              for call in filed_calls(DashboardRepository.from_environment("NSE"))})
        call = calls.get((symbol, call_date))
        try:
            return transcripts.restore_transcript_text(call) if call else None
        except Exception as exc:  # noqa: BLE001 -- asked again tomorrow
            logger.warning("Call text of %s, %s not read: %s", symbol, call_date, exc)
            return None

    return text_of


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    parser.add_argument("--dry-run", action="store_true", help="rank and print; write nothing")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(name)s %(message)s")

    from storage.dashboard_repository import DashboardRepository

    repo = DashboardRepository.from_environment("NSE")
    today = datetime.now(UTC).date()
    run_date, companies, printed = gather(repo, call_texts(), today)
    rows = cupel_blend.rank(companies, today)
    logger.info("Run %s: %s", run_date, summary(rows))
    if unsure := doubtful(rows, companies):
        logger.warning("%d forecast not to grow with sales up over %d%% this year: %s", len(unsure), RISING * 100, ", ".join(unsure))
    if args.dry_run:
        return 0
    repo.put_live_rows(CHECKS, {"NSE": {"symbol": "NSE", "printed": printed.answers}})
    return 0 if repo.put_cupel_blend(run_date, cupel_blend.WEIGHTS, rows, cupel_blend.for_viewers(rows)) else 1


if __name__ == "__main__":
    raise SystemExit(main())
