"""NSE announcements with their category and impact, into D1 and one R2 object.

Fed by the announcements feed ``workers.upcoming_events`` already reads each run
(``workers.nse_feeds``), so it costs no exchange call. Each record is read once by
``screener.announcements.classify``; routine notices are not stored. Nothing scores it.

* ``company_announcements``, a D1-only table (``storage/d1/company_announcements.sql``;
  the step sets ``TABLE_BACKEND_D1``): every kept row for 180 days, read one company at a
  time by the stock page's tab and a week at a time by the bell (``workers.market_events``).
  Rows are written once: a rule change applies to rows stored after it, and
  ``classifier_version`` says which rule read a row.
* ``live/NSE/announcements.json``: the positive and negative ones of the last
  ``OBJECT_DAYS``, for the Home card, the screener's filter and the Market page, so none reads D1.
  Each run merges its fresh rows into it; an absent one is rebuilt from the table.
* ``live/NSE/announcements-day/{YYYY-MM-DD}.json``: every kept one filed that India day, for the
  Market page's "All", which reads only the days its window covers (some 350 rows, ~16 KB, a day).
  Each run rebuilds the days its fresh rows fall on from the table, and any day of the last
  ``DAY_OBJECT_DAYS`` not yet written; ``announcements-days.json`` lists the days written, and
  a day past the window is removed.

A run that finds the table empty for its market (the first after it is laid) stores the
feed's whole window, ``nse_feeds.KEEP_DAYS``, so the pages open on two weeks, not two days.

``python -m workers.announcements --backfill`` (the daily full run of the Quarterly filings
workflow) reaches back to ``RETENTION_DAYS`` a run at a time: the ``BACKFILL_WEEKS`` before
the oldest stored row, from the exchange's dated index, each row dated by its broadcast time
(``an_dt``) and keyed by its link, as the feed's are. It stops once the table reaches retention.
"""

from __future__ import annotations

import argparse
import logging
import re
import time
from collections.abc import Iterable
from datetime import UTC, datetime, timedelta
from tempfile import TemporaryDirectory
from typing import Any
from zoneinfo import ZoneInfo

from screener.announcements import CLASSIFIER_VERSION, NOT_STORED, classify, read_when_neutral, summary_text
from screener.numeric import round_half_up
from screener.quarterly_results import INDEX_MAINBOARD, read_boards
from workers.company_documents import SWEEP_PAUSE_SECONDS, _announced_at
from workers.nse_feeds import KEEP_DAYS as FEED_DAYS

logger = logging.getLogger(__name__)

#: The tab shows six months; the screener's filter looks back at most 90 days.
RETENTION_DAYS = 180
#: Records newer than this are written each run; one already stored is left as it is.
FRESH_DAYS = 2
SUMMARY_CHARS = 500
#: The R2 object's window: the screener filter's longest.
OBJECT_DAYS = 90
#: Days in ``announcements-week.json``: the seven Home and the header menu draw, and one for the clock.
WEEK_DAYS = 8
#: The day objects' window (owner, 12 Dec 2026): "All" offers 1D, 7D and 30D.
DAY_OBJECT_DAYS = 30
DAYS_INDEX = "announcements-days"
IST = ZoneInfo("Asia/Kolkata")
TITLE_CHARS = 160
#: The backfill's reach a run (owner, 12 Dec 2026: six months, filled daily): ~9,500 rows, under
#: 30,000 D1 rows written with the two indexes, beside the account's 100,000 a day.
BACKFILL_WEEKS = 4
#: The exchange's dated index, read a week at a time.
BACKFILL_CHUNK_DAYS = 7
#: Done once the oldest row is this close to retention: a long weekend files nothing.
BACKFILL_SLACK_DAYS = 5


def announcement_rows(records: Iterable[dict[str, Any]], *, since: datetime, universe: set[str], read_neutral: bool = True) -> list[dict[str, Any]]:
    """Classified rows for the records filed since ``since`` by companies in ``universe``, once each."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for record in records:
        symbol = str(record.get("symbol") or "").strip().upper()
        filed = _announced_at(record.get("an_dt"))
        url = str(record.get("attchmntFile") or "").strip()
        key = str(record.get("seq_id") or url).strip()
        if not (symbol and filed and key) or filed < since or symbol not in universe:
            continue
        reading = classify(record)
        if reading.category in NOT_STORED:
            continue
        rows.setdefault((symbol, key), {
            "symbol": symbol,
            "seq_id": key,
            "announced_at": filed.isoformat(),
            "category": reading.category,
            "direction": reading.direction,
            "event": reading.event,
            "subject": str(record.get("desc") or "").strip()[:200],
            "summary": summary_text(record)[:SUMMARY_CHARS],
            "url": url if url.startswith("http") else None,
            "classifier_version": CLASSIFIER_VERSION,
            # A positive or negative row with a filing is described; a live one the rules leave in "other" is
            # read again by a model, and a live rating, dividend or buyback is read for its grades or price a share
            # (workers.announcement_details; the backfill's are not, owner 14 Dec 2026): null marks it as waiting,
            # so the table's partial index holds just those.
            "detail": None if (reading.direction or (read_neutral and (reading.category == "other" or read_when_neutral(
                reading.category, reading.event, str(record.get("desc") or ""), summary_text(record))))) and url.startswith("http") else "",
        })
    return list(rows.values())


def object_row(row: dict[str, Any]) -> dict[str, Any]:
    """A stored row as the R2 object carries it: the filing's link, its title cut short."""
    return {
        "symbol": row["symbol"],
        "seq_id": row["seq_id"],
        "announced_at": row["announced_at"],
        "category": row["category"],
        "direction": int(row["direction"]),
        "event": row.get("event"),
        # The filing's own fact (workers.announcement_details), else the exchange's summary: the subject alone is often "Updates".
        "title": str(row.get("detail") or row.get("summary") or row.get("subject") or "")[:TITLE_CHARS],
        # The Market page's digest opens a stock's filings without a D1 read.
        "url": row.get("url"),
        # The figure the filing states, in crore: what tells two filings of one day apart (``once_each``).
        **({"value": row["value_cr"]} if row.get("value_cr") is not None else {}),
    }


def _instant(text: str) -> datetime:
    moment = datetime.fromisoformat(str(text).replace("Z", "+00:00"))
    return moment if moment.tzinfo else moment.replace(tzinfo=UTC)


def _newest_first(rows: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    return sorted(rows, key=lambda row: (_instant(row["announced_at"]), row["symbol"]), reverse=True)


def compact(row: dict[str, Any]) -> dict[str, Any]:
    """An object row whose id is its link (every archive filing) carries the link alone: a quarter of the bytes."""
    return {key: value for key, value in row.items() if key != "seq_id"} if row.get("seq_id") == row.get("url") else row


def _value(row: dict[str, Any]) -> float | None:
    value = row.get("value", row.get("value_cr"))
    return None if value is None else round_half_up(float(value), 2)


#: Two figures this close are one filing's, rounded differently.
SAME_FIGURE = 0.01


def same_figure(one: float | None, other: float | None) -> bool:
    """Whether two filings of one event may be one: a figure is missing, or the two are within ``SAME_FIGURE``."""
    return one is None or other is None or abs(one - other) <= SAME_FIGURE * max(one, other)


def is_form(row: dict[str, Any]) -> bool:
    """NSE's structured form (XBRL), which a browser shows as raw XML."""
    return str(row.get("url") or "").lower().split("?", 1)[0].endswith(".xml")


def _with_pdf(rows: list[dict[str, Any]], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """``kept`` with each form's link replaced by its PDF's: the one PDF the company filed under the same event
    (or category) that India date, unless the two state different figures. The row keeps its id, its own link."""
    pdfs: dict[tuple[str, str, str], dict[str, float | None]] = {}
    for row in rows:
        if str(row.get("url") or "").lower().endswith(".pdf"):
            pdfs.setdefault(_event_day(row), {})[row["url"]] = _value(row)
    linked = []
    for row in kept:
        found = pdfs.get(_event_day(row), {}) if is_form(row) and row.get("category") != "other" else {}
        url = next(iter(found)) if len(found) == 1 else None
        if url and same_figure(_value(row), found[url]):
            row = {**row, "seq_id": row.get("seq_id") or row["url"], "url": url}
        linked.append(row)
    return linked


def _event_day(row: dict[str, Any]) -> tuple[str, str, str]:
    return row["symbol"], str(row.get("event") or row.get("category")), day_of(row)


def _filing_name(row: dict[str, Any]) -> tuple[str, str, str]:
    """A filing's company, India date and file name without its upload time: ``CANBK_16122026125526_crisilratings.pdf`` is ``crisilratings.pdf``."""
    name = re.sub(r"^.*?_\d{14}_", "", str(row.get("url") or "").rsplit("/", 1)[-1]).lower()
    return row["symbol"], day_of(row), name


def once_each(rows: Iterable[dict[str, Any]], *, first_filed: bool = False) -> list[dict[str, Any]]:
    """The rows with a filing NSE received twice shown once: newest first.

    A company often files one disclosure twice, under two subjects ("Bagging/Receiving of orders"
    and its "(Sub-para 4-Para B)" twin, UNIDT on 3, 7 and 12 Dec 2026). Rows of one company, one
    event and one India date are one filing unless both state a figure and the figures differ by
    more than ``SAME_FIGURE`` (Patel Engineering's twin filings, ₹4,534 and ₹4,534.08 cr, 11 Dec 2026);
    the one kept is the one with a figure, else the first filed. A row with no event is never merged,
    except a debt-segment copy (``/content/debt/``) of a filing the company made to the equity segment
    the same India date under the same file name (CANBK's ratings, 4, 15 and 16 Dec 2026): it goes.
    A row that is NSE's structured form opens its PDF where there is one (``_with_pdf``).
    ``first_filed`` keeps the first filed whatever it states, so a twin stored later never replaces it:
    the bell's rule, whose events are written once.
    Kept equal to ``onceEach`` in dashboard/lib/announcements.mjs by both modules' tests."""
    rows = list(rows)
    equity = {_filing_name(row) for row in rows if "/content/debt/" not in str(row.get("url"))}
    rows = [row for row in rows if "/content/debt/" not in str(row.get("url")) or _filing_name(row) not in equity]
    kept: list[dict[str, Any]] = []
    seen: dict[tuple[str, str, str], list[float | None]] = {}
    for row in sorted(rows, key=lambda row: (not first_filed and _value(row) is None, _instant(row["announced_at"]), str(row.get("url")))):
        if row.get("event"):
            values = seen.setdefault((row["symbol"], row["event"], day_of(row)), [])
            if any(same_figure(value, _value(row)) for value in values):
                continue
            values.append(_value(row))
        kept.append(row)
    return _newest_first(_with_pdf(rows, kept))


def merged_object(kept: Iterable[dict[str, Any]], fresh: Iterable[dict[str, Any]], *, since: datetime) -> list[dict[str, Any]]:
    """The object's rows: kept and fresh directional rows since ``since``, once each, newest first.

    A fresh row replaces its kept copy, so one read again as neutral leaves the object."""
    rows: dict[tuple[str, str], dict[str, Any]] = {}
    for row in [*map(compact, kept), *map(day_row, fresh)]:
        rows[(row["symbol"], row.get("seq_id") or row["url"])] = row
    return once_each(row for row in rows.values() if int(row.get("direction") or 0) != 0 and _instant(row["announced_at"]) >= since)


def publish_object(repo, fresh: list[dict[str, Any]], *, now: datetime) -> int:
    """Merge the run's rows into the R2 object; an absent object is rebuilt from the table's last ``OBJECT_DAYS``."""
    since = now - timedelta(days=OBJECT_DAYS)
    kept = repo.announcements_object()
    if kept is None:
        kept = [day_row(row) for row in repo.recent_announcements(since.isoformat(timespec="seconds"))]
    rows = merged_object(kept, fresh, since=since)
    repo.put_announcements_object(rows)
    # Apart, for the two that draw a week: the 90 days are 122 KB, 3 s of a first load from India (28 Dec 2026).
    week = now - timedelta(days=WEEK_DAYS)
    repo.put_announcements_object([row for row in rows if _instant(row["announced_at"]) >= week], "announcements-week")
    return len(rows)


def day_of(row: dict[str, Any]) -> str:
    """The India date a row was filed on: its day object's name."""
    return _instant(row["announced_at"]).astimezone(IST).date().isoformat()


def day_row(row: dict[str, Any]) -> dict[str, Any]:
    """A stored row as a day object carries it; its id is left out where it is the link (every archive filing)."""
    return compact(object_row(row))


def publish_days(repo, fresh: list[dict[str, Any]], *, now: datetime) -> int:
    """Rebuild from the table the day objects ``fresh`` falls on and those of the window not written; drop older ones."""
    today = now.astimezone(IST).date()
    # One day more than the window: 30 days back from now starts on the 31st date.
    window = [(today - timedelta(days=back)).isoformat() for back in range(DAY_OBJECT_DAYS + 1)]
    held = {row["day"] for row in repo.announcements_object(DAYS_INDEX) or []}
    wanted = ({day for day in window if day not in held} | {day_of(row) for row in fresh}) & set(window)
    written = held & set(window)
    if wanted:
        since = datetime.fromisoformat(min(wanted)).replace(tzinfo=IST)
        by_day: dict[str, list[dict[str, Any]]] = {day: [] for day in wanted}
        for row in repo.recent_announcements(since.isoformat(timespec="seconds"), every=True):
            if day_of(row) in by_day:
                by_day[day_of(row)].append(day_row(row))
        for day, rows in by_day.items():
            if repo.put_announcements_object(once_each(rows), f"announcements-day/{day}"):
                written.add(day)
    repo.put_announcements_object([{"day": day} for day in sorted(written, reverse=True)], DAYS_INDEX)
    gone = [f"announcements-day/{day}" for day in sorted(held - set(window))]
    # The 30-day object the day objects replaced (13 Dec 2026), removed by the run that first builds them.
    repo.remove_live_objects(gone if held else [*gone, "announcements-all"])
    return len(wanted)


def as_stored(repo, rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """The positive and negative rows among ``rows`` as the table holds them.

    The feed is read again every run, and its copy of a filing has no line: merged into the object over
    the stored row, it replaced the line workers.announcement_details wrote (13 Dec 2026)."""
    if not rows:
        return []
    keys = {(row["symbol"], row["seq_id"]) for row in rows}
    since = min(_instant(row["announced_at"]) for row in rows).isoformat(timespec="seconds")
    return [row for row in repo.recent_announcements(since) if (row["symbol"], row["seq_id"]) in keys]


def store(repo, rows: list[dict[str, Any]], *, now: datetime) -> None:
    """Write classified rows, drop those past retention, and redraw the objects their days fall in."""
    if rows:
        repo.upsert_company_announcements(rows)
    repo.prune_company_announcements((now - timedelta(days=RETENTION_DAYS)).isoformat())
    shown = publish_object(repo, as_stored(repo, rows), now=now)
    days = publish_days(repo, rows, now=now)
    logger.info("Announcements: %d rows written, %d in the R2 object, %d day objects rebuilt", len(rows), shown, days)


def record(repo, announcements: list[dict[str, Any]], *, now: datetime, dry_run: bool = False) -> int:
    """Store the fresh announcements and drop those past retention; a failure warns and writes nothing."""
    if repo.market != "NSE":
        return 0
    try:
        universe = set(repo.snapshot_companies())
        if not universe:  # no list to keep to: write nothing rather than every symbol the exchange names
            logger.warning("Announcements not recorded: the universe is empty")
            return 0
        # An empty table is seeded with the feed's whole window; after that, the fresh days only.
        days = FRESH_DAYS if repo.has_rows("company_announcements") else FEED_DAYS
        rows = announcement_rows(announcements, since=now - timedelta(days=days), universe=universe)
        if dry_run:
            return 0
        store(repo, rows, now=now)
        return len(rows)
    except Exception as exc:  # noqa: BLE001 -- display evidence: never fail the step that fetched the announcements
        logger.warning("Announcements not recorded (%s). The D1 table is laid by `python -m tools.d1_tables apply`.", exc)
        return 0


def backfill_span(oldest: datetime | None, *, now: datetime) -> tuple[datetime, datetime] | None:
    """What the next backfill reads: the ``BACKFILL_WEEKS`` before the oldest row, never past retention; None when done."""
    floor = now - timedelta(days=RETENTION_DAYS)
    if oldest is None or oldest - floor <= timedelta(days=BACKFILL_SLACK_DAYS):
        return None  # an empty table is seeded by the run's own feed, not here
    return max(oldest - timedelta(weeks=BACKFILL_WEEKS), floor), oldest


def backfill(repo, nse, *, now: datetime, dry_run: bool = False, pause: float = SWEEP_PAUSE_SECONDS) -> int:
    """Store the span ``backfill_span`` names from the exchange's dated index, both boards; the rows stored."""
    oldest = repo.oldest_announcement()
    span = backfill_span(_instant(oldest) if oldest else None, now=now)
    if span is None:
        logger.info("Announcements backfill: nothing to read (oldest stored %s)", oldest)
        return 0
    universe = set(repo.snapshot_companies())
    if not universe:
        logger.warning("Announcements backfill not run: the universe is empty")
        return 0
    start, end = span
    records: list[dict[str, Any]] = []
    first = start
    while first < end:
        last = min(first + timedelta(days=BACKFILL_CHUNK_DAYS), end)
        records += read_boards(
            lambda a, b, index=INDEX_MAINBOARD: nse.announcements(index=index, from_date=a, to_date=b),
            first.astimezone(IST).replace(tzinfo=None),
            last.astimezone(IST).replace(tzinfo=None),
        )
        first = last
        time.sleep(pause)
    # Keyed by the link, as the feed's rows are, so a filing read both ways is one row.
    linked = [{**record, "seq_id": None} for record in records]
    rows = [row for row in announcement_rows(linked, since=start, universe=universe, read_neutral=False) if _instant(row["announced_at"]) < end]
    logger.info("Announcements backfill %s..%s: %d records, %d kept%s", start.date(), end.date(), len(records), len(rows), " (dry run)" if dry_run else "")
    if rows and not dry_run:
        store(repo, rows, now=now)
    return len(rows)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Backfill NSE announcements toward retention, a few weeks a run.")
    parser.add_argument("--market", default="NSE")
    parser.add_argument("--backfill", action="store_true", help="read the weeks before the oldest stored row")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository
    from workers.upcoming_events import open_session

    repo = DashboardRepository.from_environment(args.market)
    if repo.market != "NSE" or not args.backfill:
        logger.warning("Nothing to do: pass --backfill on the NSE")
        return 0
    with TemporaryDirectory(prefix="announcements_") as folder:
        try:
            with open_session(folder) as nse:
                backfill(repo, nse, now=datetime.now(UTC), dry_run=args.dry_run)
        except Exception as exc:  # noqa: BLE001 -- display evidence: a refused exchange or D1 warns, never fails the run
            logger.warning("Announcements backfill not run (%s)", exc)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
