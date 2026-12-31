"""The dashboard's list of earnings and investor calls, derived from the transcript tables.

The transcript tables hold the full text of every call and are private to the
service role. The Concalls page needs none of the text: a row per call with
its date, where its text came from, how it scored and the three things most
worth knowing about it. This writes those rows to ``concall_feed``.

One row is one call -- a company's earnings call for a quarter, or its
investor call in that quarter (`call_kind`). While only the
recording has been transcribed (`workers/call_recordings.py`) the row reads
from that and says so; once the company files its transcript, the same row
reads from the filed text and keeps the day the call was held. A call whose
recording was never transcribed takes that day from the company's own notice
of the recording (`noticed_on`).

Display evidence only. Nothing scores from this table: the screener reads the
tone score and the outlook from the transcript tables themselves. The kind is
the feed's alone: the screener does not read it.

Usage::

    python -m workers.concall_feed            # the market in $MARKET
    python -m workers.concall_feed --dry-run
"""

from __future__ import annotations

import argparse
import logging
import os
import re
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from scoring.transcript_enricher import _outlook_breakdown
from screener.numeric import round_half_up, safe_float
from sentiment.outlook import OUTLOOK_VERSION, compare_outlooks, outlook_items, stance_from_score
from sentiment.promises import ENV_FLAG, flag_on, guidance_dropped, guidance_outcome, promise_record
from storage.supabase_repository import PREVIOUS_CALL_MIN_GAP_DAYS
from transcripts.periods import FILED_WITHIN_DAYS, reporting_period_end_for_call
from transcripts.recordings import SPEECH_METHOD_PREFIX

logger = logging.getLogger(__name__)
IST = ZoneInfo("Asia/Kolkata")

#: How far back the page goes: the season in progress and the one before it.
FEED_DAYS = 200
HIGHLIGHTS = 3
SOURCE_RECORDING = "recording"
SOURCE_TRANSCRIPT = "transcript"
KIND_EARNINGS = "earnings"
KIND_INVESTOR = "investor"
#: A results call is held within days of the results, and its transcript is
#: filed within five working days of the call (SEBI LODR 46(2)(oa)). A call
#: stored later than this after the company's last results is about something else.
EARNINGS_CALL_DAYS = 14
# NSE files every call under one category, which names investor meets; only
# what follows it says what this call was.
_CATEGORY = re.compile(r"analysts?\s*/\s*institutional investor meet\s*/\s*con\.?\s*call updates", re.IGNORECASE)
_INVESTOR_WORDS = re.compile(r"\b(?:investors?|analysts?|institutional|fund managers?)\b", re.IGNORECASE)
# A results call, or a re-filed copy of one, says so.
_EARNINGS_WORDS = re.compile(
    r"earning|result|quarter|\bq[1-4]|\bh[12]\b|\bh[12] ?fy|financial|\bfy ?\d|revised|updated|corrigendum",
    re.IGNORECASE,
)

_ISO_DATE = re.compile(r"\d{4}-\d{2}-\d{2}")


def _quarter(transcript: dict[str, Any]) -> str | None:
    """The quarter end a stored call explains, as a date.

    Transcripts stored by an early version of the worker carry a label
    ("2026-Q3") where later ones carry the quarter end. The label does not say
    whose third quarter, so those are dated from the call by the worker's own
    rule -- the one that produced every later row's quarter.
    """
    stored = str(transcript.get("quarter") or "")[:10]
    if _ISO_DATE.fullmatch(stored):
        return stored
    try:
        return reporting_period_end_for_call(date.fromisoformat(str(transcript.get("call_date"))[:10])).isoformat()
    except ValueError:
        return None


def _one(value: Any) -> dict[str, Any]:
    """PostgREST embeds a to-one relation as an object, or a one-item list."""
    if isinstance(value, list):
        value = value[0] if value else None
    return value if isinstance(value, dict) else {}


def _newest(rows: Any) -> dict[str, Any]:
    rows = [row for row in rows or [] if isinstance(row, dict)]
    return max(rows, key=lambda row: str(row.get("created_at") or ""), default={})


def _description(transcript: dict[str, Any]) -> str:
    """What the exchange's filings of a transcript's document said it was."""
    links = _one(transcript.get("transcript_documents")).get("transcript_filing_documents") or []
    if isinstance(links, dict):
        links = [links]
    return " ".join(
        str(_one(link.get("transcript_filings")).get("description") or "") for link in links if isinstance(link, dict)
    )


def days_after_results(stored_on: str, results: list[str]) -> int | None:
    """Days from the company's last results at or before ``stored_on``; None with none known."""
    earlier = [day for day in results if day <= stored_on[:10]]
    return _days_apart(max(earlier), stored_on) if earlier else None


def call_kind(description: str, days_after: int | None, quarter_has_earnings_call: bool = False) -> str:
    """``earnings`` or ``investor``: what a stored call was.

    Wording alone cannot tell: most transcripts are filed as "Transcript", and
    many results calls are worded "conference call with analysts/investors"
    (Wipro, Nestle, DMart). So a call near the company's results is its
    earnings call whatever it is called, and one far from them is an investor
    call when its filing says so -- an investor or analyst meet, day or call --
    or when the quarter already has a call near the results. Anything else,
    and every call of a company with no stored results (the US), stays an
    earnings call, as it was before calls had a kind.
    """
    if days_after is None or days_after <= EARNINGS_CALL_DAYS:
        return KIND_EARNINGS
    said = _CATEGORY.sub(" ", description or "")
    if _EARNINGS_WORDS.search(said):
        return KIND_EARNINGS
    return KIND_INVESTOR if _INVESTOR_WORDS.search(said) or quarter_has_earnings_call else KIND_EARNINGS


def _from_recording(transcript: dict[str, Any]) -> bool:
    method = str(_one(transcript.get("transcript_documents")).get("extraction_method") or "")
    return method.startswith(SPEECH_METHOD_PREFIX)


def highlights(
    extraction: dict[str, Any] | None, call_date: str | None = None, limit: int = HIGHLIGHTS
) -> list[dict[str, str]]:
    """The scored statements of a call that moved its outlook most, one per quote.

    Each is something the call said, with the sentence it was read from --
    the outlook keeps no item whose sentence was not found in the text.
    """
    if not isinstance(extraction, dict):
        return []
    try:
        items = outlook_items(extraction, call_date)
    except (KeyError, TypeError, AttributeError):
        # A stored extraction from a shape this version does not read.
        return []
    chosen: list[dict[str, str]] = []
    quotes: set[str] = set()
    for reason, points, quote in sorted(items, key=lambda item: -abs(item[1])):
        quote = str(quote or "").strip()
        if not points or (quote and quote in quotes):
            continue
        quotes.add(quote)
        chosen.append({
            "text": str(reason),
            "tone": "positive" if points > 0 else "negative",
            "quote": quote,
        })
        if len(chosen) == limit:
            break
    return chosen


def management_stance(
    outlook: dict[str, Any] | None, call_date: str | None = None
) -> tuple[str | None, str | None]:
    """``(view, quote)`` for a call: the band of its outlook score, and the sentence behind it.

    The view is the outlook score read as a label (`stance_from_score`), so
    the page says in a word what the ranking reads in a number. The quote is
    the scored statement that moved the score most in the label's direction:
    the largest gain for an optimistic or bullish call, the largest loss for a
    cautious or bearish one; a neutral call has none. ``(None, None)`` for a
    call whose outlook verified nothing: no outlook is not a neutral one.
    """
    if not isinstance(outlook, dict) or not _verified_outlook(outlook):
        return None, None
    view = stance_from_score(outlook.get("outlook_score"))
    if view == "unknown":
        return None, None
    sign = {"bullish": 1, "optimistic": 1, "cautious": -1, "bearish": -1}.get(view, 0)
    quote = None
    if sign:
        try:
            items = outlook_items(outlook.get("extraction") or {}, call_date)
        except (KeyError, TypeError, AttributeError):
            items = []
        moved = [(points, str(said or "").strip()) for _, points, said in items if points * sign > 0 and said]
        if moved:
            quote = max(moved, key=lambda item: abs(item[0]))[1] or None
    return view, quote


def _verified_outlook(outlook: dict[str, Any]) -> bool:
    """Whether a stored outlook is one the screener would score: something verified."""
    return safe_float(outlook.get("outlook_score")) is not None and int(
        safe_float(outlook.get("verified_fields")) or 0
    ) > 0


def outlook_detail(
    call_date: str, outlook: dict[str, Any], previous: tuple[str, dict[str, Any]] | None
) -> dict[str, Any] | None:
    """A call's outlook in the fields the stock page's panel reads from a run.

    The screener writes these into every snapshot row
    (`TranscriptEnricher._attach_outlooks`), which is why the panel shows a
    call only after a run has scored it. Built here by the same rules and
    under the same names, the panel can show a call the evening it is read and
    hand over to the run's own row without changing what it says.

    None where the screener would attach nothing: an outlook with no verified
    item says nothing, which is not a neutral 50.
    """
    if not _verified_outlook(outlook):
        return None
    score = safe_float(outlook["outlook_score"])
    extraction = outlook.get("extraction") or {}
    detail: dict[str, Any] = {
        "Transcript_Call_Date": call_date,
        "Transcript_Outlook_Score": round_half_up(score, 2),
        "Transcript_Outlook_Points": _outlook_breakdown(extraction, call_date),
    }
    if previous and _verified_outlook(previous[1]):
        previous_date, earlier = previous
        previous_score = safe_float(earlier["outlook_score"])
        detail |= {
            "Transcript_Outlook_Previous_Call_Date": previous_date,
            "Transcript_Outlook_Previous_Score": round_half_up(previous_score, 2),
            "Transcript_Outlook_QoQ_Delta": round_half_up(score - previous_score, 2),
            "Transcript_Outlook_QoQ_Items": compare_outlooks(earlier.get("extraction") or {}, extraction),
        }
    return detail


def _days_apart(earlier: str, later: str) -> int:
    try:
        return (date.fromisoformat(later[:10]) - date.fromisoformat(earlier[:10])).days
    except ValueError:
        return -1


def noticed_on(first: str, notices: list[str]) -> str | None:
    """The day the company told the exchange of the call's recording: the call's own day, or the next.

    None unless exactly one day in the time a transcript takes to be filed has such a notice: with two,
    either could be another call's. Of 66 calls checked against the date printed in the filed transcript,
    61 had the notice the same day and 5 the day after (31 Dec 2026).
    """
    since = (date.fromisoformat(first) - timedelta(days=FILED_WITHIN_DAYS)).isoformat()
    days = {day for day in notices if since <= day <= first}
    return days.pop() if len(days) == 1 else None


def first_heard(own: list[str], held: str | None, others: list[str], notices: Iterable[str] = ()) -> str:
    """The day a call was held: the earliest it was heard of.

    That is its earliest transcript, or the date its row already carries where
    that is earlier -- the recording's, whose transcript the filed one replaced --
    or the day of its recording's notice (``notices``: the company's, any call's).
    Not when another of the company's calls (``others``) was held from that date
    up to this call's first transcript: the date is that call's. A row keyed
    before calls had a kind carries the earliest of both its quarter's calls,
    which put a results call on an investor call's day (ASTRAL, DRREDDY and
    eight more, 12 Dec 2026).
    """
    first = min(own)
    heard = [day for day in (held, noticed_on(first, list(notices))) if day and day < first]
    return min((day for day in heard if not any(day <= other < first for other in others)), default=first)


def build_feed(
    transcripts: Iterable[dict[str, Any]],
    companies: dict[str, str | None],
    held: dict[tuple[str, str, str], str] | None = None,
    filings: dict[str, list[dict[str, Any]]] | None = None,
    today: date | None = None,
    results: dict[str, list[str]] | None = None,
    notices: dict[str, list[str]] | None = None,
) -> list[dict[str, Any]]:
    """One row per (symbol, quarter, kind) from the stored transcripts of a window.

    ``held`` is the call date each row already carries. A filed transcript is
    dated by its filing and replaces the recording's, so without it a call
    would move to the day its transcript was filed.

    ``filings`` (symbol -> stored quarterly filings) switches on the two
    promise readings beside each call's outlook: whether the growth it guided
    came true, and whether it dropped guidance (`sentiment.promises`). Nothing
    scores them.

    ``results`` (symbol -> the days its results were filed) tells an investor
    call from an earnings call (`call_kind`); without it every call is an
    earnings call. An investor call is compared with the earnings call it
    follows, not the quarter before: what it adds is whether management held
    to what it said at results.

    ``notices`` (symbol -> the days it filed a call's recording) dates a call
    whose recording was not transcribed (`noticed_on`).
    """
    held = held or {}
    notices = notices or {}
    results = results or {}
    dated: list[tuple[str, str, dict[str, Any], int | None]] = []
    for transcript in transcripts:
        symbol = str(transcript.get("symbol") or "").strip().upper()
        quarter = _quarter(transcript)
        if symbol and quarter and transcript.get("call_date"):
            days = days_after_results(str(transcript["call_date"]), results.get(symbol, []))
            dated.append((symbol, quarter, transcript, days))
    near = {
        (symbol, quarter) for symbol, quarter, _, days in dated if days is not None and days <= EARNINGS_CALL_DAYS
    }
    calls: dict[tuple[str, str, str], list[dict[str, Any]]] = {}
    for symbol, quarter, transcript, days in dated:
        kind = call_kind(_description(transcript), days, (symbol, quarter) in near)
        calls.setdefault((symbol, quarter, kind), []).append(transcript)

    # Every stored call's date by company and kind, so a row's held date can be
    # told from the date of another of the company's calls (`first_heard`).
    days_by_kind: dict[str, list[tuple[str, str]]] = {}
    for (symbol, _, kind), stored in calls.items():
        days_by_kind.setdefault(symbol, []).extend((kind, str(t.get("call_date"))[:10]) for t in stored)

    rows = []
    # Each row's outlook and the date of the transcript it was read from, in
    # row order and again by company for finding the quarter before.
    read: list[tuple[str, dict[str, Any]]] = []
    outlooks: dict[str, list[tuple[str, dict[str, Any]]]] = {}
    for (symbol, quarter, kind), stored in calls.items():
        filed = [transcript for transcript in stored if not _from_recording(transcript)]
        # The filed transcript wins; among several of one kind, the latest.
        chosen = max(filed or stored, key=lambda transcript: str(transcript.get("call_date")))
        sentiment = _newest(chosen.get("transcript_sentiments"))
        outlook = _newest(
            row for row in chosen.get("transcript_outlooks") or []
            if isinstance(row, dict) and row.get("analysis_version") == OUTLOOK_VERSION
        )
        tone = safe_float(sentiment.get("overall_score"))
        outlook_score = safe_float(outlook.get("outlook_score"))
        read_on = str(chosen.get("call_date"))[:10]
        stance, stance_quote = management_stance(outlook, read_on)
        rows.append({
            "symbol": symbol,
            "quarter": quarter,
            "kind": kind,
            "company": companies.get(symbol),
            "call_date": first_heard(
                [str(transcript.get("call_date"))[:10] for transcript in stored],
                held.get((symbol, quarter, kind)),
                [day for other, day in days_by_kind[symbol] if other != kind],
                notices.get(symbol, []),
            ),
            "source": SOURCE_TRANSCRIPT if filed else SOURCE_RECORDING,
            "tone_score": None if tone is None else round_half_up(tone, 2),
            "tone_percentile": None,
            "guidance_direction": sentiment.get("guidance_direction"),
            "management_stance": stance,
            "management_stance_quote": stance_quote,
            "outlook_score": None if outlook_score is None else round_half_up(outlook_score, 2),
            "highlights": highlights(outlook.get("extraction"), read_on),
            "outlook_detail": None,
            "stored_at": chosen.get("created_at"),
        })
        # Dated as the screener dates it -- by the transcript read -- so "the
        # quarter before" is the same call here as in a run.
        read.append((read_on, outlook))
        if kind == KIND_EARNINGS:
            outlooks.setdefault(symbol, []).append(read[-1])
    for row, (call_date, outlook) in zip(rows, read):
        earnings = outlooks.get(row["symbol"], [])
        previous = (
            _previous_call(earnings, call_date) if row["kind"] == KIND_EARNINGS else _earnings_call_before(earnings, call_date)
        )
        row["outlook_detail"] = outlook_detail(row["call_date"], outlook, previous)
        if row["outlook_detail"]:
            # The date a run knows this call by, so the stock page can tell the two are one call.
            row["outlook_detail"]["Transcript_Read_Date"] = call_date
    if filings is not None:
        _attach_promises(rows, read, filings, today or datetime.now(UTC).date())
    _rank_tone(rows)
    return sorted(rows, key=lambda row: (row["call_date"], row["symbol"], row["kind"]), reverse=True)


def _attach_promises(
    rows: list[dict[str, Any]],
    read: list[tuple[str, dict[str, Any]]],
    filings: dict[str, list[dict[str, Any]]],
    today: date,
) -> None:
    """Add each call's said-vs-did outcome, the company's record so far, and dropped guidance."""
    outcomes = {
        index: guidance_outcome(outlook.get("extraction"), filings.get(row["symbol"], []), today)
        for index, (row, (_, outlook)) in enumerate(zip(rows, read))
        if row["outlook_detail"]
    }
    by_symbol: dict[str, list[int]] = {}
    # Oldest first, so where a period is guided on twice the later guidance is the one counted.
    for index in sorted(outcomes, key=lambda index: rows[index]["call_date"]):
        by_symbol.setdefault(rows[index]["symbol"], []).append(index)
    for index, outcome in outcomes.items():
        detail = rows[index]["outlook_detail"]
        detail["Transcript_Said_Vs_Did"] = outcome
        # Up to this call: a later call's miss is not known when this one is read.
        detail["Transcript_Said_Vs_Did_Record"] = promise_record(
            outcomes[other] for other in by_symbol[rows[index]["symbol"]]
            if rows[other]["call_date"] <= rows[index]["call_date"]
        )
        detail["Transcript_Guidance_Dropped"] = guidance_dropped(detail.get("Transcript_Outlook_QoQ_Items"))


def _previous_call(
    calls: list[tuple[str, dict[str, Any]]], call_date: str
) -> tuple[str, dict[str, Any]] | None:
    """The company's latest call at least a results season before ``call_date``.

    The gap is `latest_outlooks`' own: a second document from one season is
    not a previous quarter.
    """
    earlier = [
        call for call in calls if _days_apart(call[0], call_date) >= PREVIOUS_CALL_MIN_GAP_DAYS
    ]
    return max(earlier, key=lambda call: call[0], default=None)


def _earnings_call_before(
    calls: list[tuple[str, dict[str, Any]]], call_date: str
) -> tuple[str, dict[str, Any]] | None:
    """The earnings call an investor call follows: the company's latest held on or before it."""
    return max((call for call in calls if call[0] <= call_date), key=lambda call: call[0], default=None)


def _rank_tone(rows: list[dict[str, Any]]) -> None:
    """Where each call's tone stands among the window's scored calls, 0-100.

    The tone score has no natural scale -- most calls sit within a few points
    of each other -- so the page labels a call by its standing, not its score.
    A call with no score has no standing; it is not the lowest.
    """
    scored = sorted(row["tone_score"] for row in rows if row["tone_score"] is not None)
    if len(scored) < 2:
        return
    for row in rows:
        if row["tone_score"] is None:
            continue
        below = sum(1 for score in scored if score < row["tone_score"])
        equal = sum(1 for score in scored if score == row["tone_score"])
        row["tone_percentile"] = round_half_up(100.0 * (below + 0.5 * equal) / len(scored), 2)


def run(repo, *, today: date | None = None, dry_run: bool = False) -> dict[str, int]:
    today = today or datetime.now(UTC).date()
    since = (today - timedelta(days=FEED_DAYS)).isoformat()
    counts = {"calls": 0, "from_recording": 0, "investor": 0, "written": 0}
    try:
        held = repo.concall_call_dates()
    except Exception as exc:  # noqa: BLE001 - nothing to write to either
        logger.warning("%s concall feed unreadable (%s). Apply storage/concalls_schema.sql.", repo.market, exc)
        return counts
    calls = repo.calls_since(since)
    filings = None
    if flag_on(os.getenv(ENV_FLAG)):
        try:
            filings = repo.quarterly_filings({str(call.get("symbol") or "").strip().upper() for call in calls})
        except Exception as exc:  # noqa: BLE001 - the feed is written without the promise readings
            logger.warning("%s promise tracking skipped, filings unreadable (%s)", repo.market, exc)
    rows = build_feed(calls, repo.snapshot_companies(), held, filings, today, _results(repo, since), _notices(repo, since))
    counts["calls"] = len(rows)
    counts["from_recording"] = sum(1 for row in rows if row["source"] == SOURCE_RECORDING)
    counts["investor"] = sum(1 for row in rows if row["kind"] == KIND_INVESTOR)
    if not dry_run:
        counts["written"] = _write(repo, rows, since)
        if counts["written"] == len(rows):
            _drop_stale(repo, stale_keys(held, rows, since), len(rows))
    logger.info("%s concall feed: %s%s", repo.market, counts, " (dry run, nothing written)" if dry_run else "")
    return counts


def stale_keys(
    held: dict[tuple[str, str, str], str], rows: list[dict[str, Any]], since: str
) -> list[tuple[str, str, str]]:
    """Stored calls in the window that this run did not write.

    The feed is rebuilt whole each run, so such a row is one the run no longer
    derives: an earnings row the 12 Dec 2026 migration kept for a call now read
    as an investor call, or a call whose company left the snapshot.
    """
    written = {(row["symbol"], row["quarter"], row["kind"]) for row in rows}
    return sorted(key for key, held_on in held.items() if held_on >= since and key not in written)


def _drop_stale(repo, keys: list[tuple[str, str, str]], written: int) -> None:
    # A run that suddenly derives far fewer calls is more likely a bad read than
    # a pruned feed: keep the rows rather than empty the page.
    if not keys:
        return
    if len(keys) > max(25, written // 10):
        logger.warning("%s concall feed: %d stale rows not dropped (over the limit)", repo.market, len(keys))
        return
    try:
        repo.delete_concall_calls(keys)
        logger.info("%s concall feed: dropped %d stale rows", repo.market, len(keys))
    except Exception as exc:  # noqa: BLE001 - the page keeps a duplicate, not an error
        logger.warning("%s concall feed: stale rows not dropped (%s)", repo.market, exc)


def _results(repo, since: str) -> dict[str, list[str]] | None:
    """Symbol -> the days its results were filed, from a season before ``since``; None if unreadable."""
    start = (date.fromisoformat(since) - timedelta(days=120)).isoformat()
    try:
        filed = repo.result_broadcasts_since(start)
    except Exception as exc:  # noqa: BLE001 - every call is then an earnings call, as before kinds
        logger.warning("%s results dates unreadable (%s); every call is an earnings call", repo.market, exc)
        return None
    results: dict[str, list[str]] = {}
    for row in filed:
        if row.get("broadcast_at"):
            results.setdefault(str(row["symbol"]).strip().upper(), []).append(str(row["broadcast_at"])[:10])
    return results


def _notices(repo, since: str) -> dict[str, list[str]]:
    """Symbol -> the India days it filed a call's recording; none where unreadable (NSE alone has them)."""
    start = (date.fromisoformat(since) - timedelta(days=FILED_WITHIN_DAYS)).isoformat()
    try:
        filed = repo.dated_documents("recording", start)
    except Exception as exc:  # noqa: BLE001 - a call then keeps the day its transcript was filed, as before
        logger.warning("%s recording notices unreadable (%s); calls keep their filing dates", repo.market, exc)
        return {}
    notices: dict[str, list[str]] = {}
    for row in filed:
        day = datetime.fromisoformat(str(row["announced_at"])).astimezone(IST).date().isoformat()
        notices.setdefault(str(row["symbol"]).strip().upper(), []).append(day)
    return notices


# Columns added after the table first shipped, newest first.
STANCE_COLUMNS = ("kind", "stored_at", "outlook_detail", "management_stance", "management_stance_quote")


def _write(repo, rows: list[dict[str, Any]], since: str) -> int:
    """Write the feed; without its newer columns where the table lacks them.

    Some columns arrived after the table. A deployment that has not re-applied
    the schema keeps its page -- every call, minus what those columns hold --
    instead of losing the feed to an unknown column.
    """
    try:
        return repo.replace_concall_feed(rows, since)
    except Exception as exc:  # noqa: BLE001 - try once more without the newer columns
        logger.warning(
            "%s concall feed rejected (%s); writing without the newer columns. "
            "Re-apply storage/concalls_schema.sql.",
            repo.market,
            exc,
        )
    try:
        # Keyed without its kind, a quarter holds one call: its earnings call.
        older = [
            {key: value for key, value in row.items() if key not in STANCE_COLUMNS}
            for row in rows
            if row["kind"] == KIND_EARNINGS
        ]
        return repo.replace_concall_feed(older, since)
    except Exception as exc:  # noqa: BLE001 - the page keeps its previous rows
        logger.warning("%s concall feed not written (%s). Apply storage/concalls_schema.sql.", repo.market, exc)
        return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=(__doc__ or "").split("\n\n")[0])
    parser.add_argument("--market", default=None, help="NSE or US (default: $MARKET)")
    parser.add_argument("--dry-run", action="store_true")
    args = parser.parse_args(argv)

    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    from storage.dashboard_repository import DashboardRepository

    run(DashboardRepository.from_environment(args.market), dry_run=args.dry_run)
    return 0


if __name__ == "__main__":  # pragma: no cover
    raise SystemExit(main())
