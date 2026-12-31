"""The Concalls page's rows, derived from the stored calls.

The rules worth pinning: one row per call however many transcripts it has; the
filed transcript wins over the recording's; a call keeps the day it was held;
and a call with no score has no standing rather than the lowest one.
"""

import unittest
from datetime import date

from sentiment.outlook import OUTLOOK_VERSION
from workers.concall_feed import build_feed, call_kind, days_after_results, highlights, management_stance, run

COMPANIES = {"ALPHA": "Alpha Ltd", "BETA": "Beta Ltd"}

EXTRACTION = {
    "guidance": {"direction": "raised", "scope": "company", "metric": "revenue", "growth_pct": 18, "quote": "We now expect eighteen percent growth."},
    "order_book": {"value_inr_crore": None, "revenue_cover_years": None, "trend": "unknown", "quote": None},
    "capacity": {"state": "none", "commissioning": None, "quote": None},
    "demand": {"tone": "weak", "quote": "Demand in the rural market remains weak."},
    "margin": {"trend": "up", "quote": "Margins should improve from here."},
    "tailwinds": [],
    "headwinds": [{"what": "freight costs", "quote": "Freight costs are a headwind."}],
    "points": [],
    "stance": {"view": "optimistic", "quote": "We now expect eighteen percent growth."},
}


CATEGORY = "Analysts/Institutional Investor Meet/Con. Call Updates "


def call(
    symbol, call_date, *, speech=False, tone=None, outlook=None, quarter="2026-09-30", verified=4,
    extraction=EXTRACTION, described="Transcript",
):
    return {
        "id": f"{symbol}-{call_date}-{speech}",
        "symbol": symbol,
        "quarter": quarter,
        "call_date": call_date,
        "transcript_documents": {
            "extraction_method": "speech:large-v3-turbo" if speech else "text",
            "transcript_filing_documents": [{"transcript_filings": {"description": CATEGORY + described}}],
        },
        "transcript_sentiments": []
        if tone is None
        else [{"overall_score": tone, "guidance_direction": "raised", "created_at": "2026-10-12T15:00:00"}],
        "transcript_outlooks": []
        if outlook is None
        else [{
            "outlook_score": outlook,
            "verified_fields": verified,
            "extraction": extraction,
            "analysis_version": OUTLOOK_VERSION,
            "created_at": "2026-10-12T15:05:00",
        }],
    }


class HighlightTests(unittest.TestCase):
    def test_the_three_statements_that_moved_the_outlook_most_one_per_quote(self):
        chosen = highlights(EXTRACTION)
        # Guidance raised (+15) and the growth it guided (+6) share a quote.
        self.assertEqual(
            [(item["text"], item["tone"]) for item in chosen],
            [
                ("guidance raised", "positive"),
                ("demand outlook weak", "negative"),
                ("margin outlook improving, no figure given", "positive"),
            ],
        )
        self.assertEqual(chosen[0]["quote"], "We now expect eighteen percent growth.")

    def test_an_extraction_of_another_shape_has_no_highlights(self):
        self.assertEqual(highlights({"guidance": None}), [])
        self.assertEqual(highlights(None), [])


class StanceTests(unittest.TestCase):
    """Management's sentiment is the band of the call's outlook score."""

    def outlook(self, score, verified=4):
        return {"outlook_score": score, "verified_fields": verified, "extraction": EXTRACTION}

    def test_the_band_of_the_score_with_the_statement_that_moved_it_that_way(self):
        # Guidance raised (+15) is the largest gain; weak demand (-10) the largest loss.
        self.assertEqual(management_stance(self.outlook(82)), ("bullish", "We now expect eighteen percent growth."))
        self.assertEqual(management_stance(self.outlook(70)), ("optimistic", "We now expect eighteen percent growth."))
        self.assertEqual(management_stance(self.outlook(57)), ("neutral", None))
        self.assertEqual(management_stance(self.outlook(52)), ("cautious", "Demand in the rural market remains weak."))
        self.assertEqual(management_stance(self.outlook(40)), ("bearish", "Demand in the rural market remains weak."))

    def test_a_stance_stored_by_an_earlier_reading_is_not_what_the_page_shows(self):
        # EXTRACTION carries {"view": "optimistic"} from when the model was asked.
        self.assertEqual(management_stance(self.outlook(40))[0], "bearish")

    def test_a_call_whose_outlook_verified_nothing_has_no_stance(self):
        for outlook in (self.outlook(50, verified=0), self.outlook(None), {}, None):
            self.assertEqual(management_stance(outlook), (None, None))


class OutlookDetailTests(unittest.TestCase):
    """The stock page's panel reads these fields, from a run or from here."""

    def detail(self, *stored):
        rows = build_feed(list(stored), COMPANIES)
        return {(row["symbol"], row["quarter"]): row["outlook_detail"] for row in rows}

    def test_a_call_carries_its_score_and_every_scored_item_under_the_runs_names(self):
        detail = self.detail(call("ALPHA", "2026-10-12", speech=True, tone=60, outlook=67))[("ALPHA", "2026-09-30")]
        self.assertEqual(detail["Transcript_Call_Date"], "2026-10-12")
        self.assertEqual(detail["Transcript_Outlook_Score"], 67.0)
        self.assertIn(
            {"reason": "guidance raised", "points": 15.0, "quote": "We now expect eighteen percent growth."},
            detail["Transcript_Outlook_Points"],
        )
        self.assertNotIn("Transcript_Outlook_Previous_Score", detail)

    def test_the_quarter_before_is_compared_as_a_run_would(self):
        details = self.detail(
            call("ALPHA", "2026-10-12", tone=60, outlook=67),
            call("ALPHA", "2026-07-15", tone=55, outlook=53, quarter="2026-06-30"),
            call("BETA", "2026-07-20", tone=55, outlook=80, quarter="2026-06-30"),
        )
        detail = details[("ALPHA", "2026-09-30")]
        self.assertEqual(
            (detail["Transcript_Outlook_Previous_Call_Date"], detail["Transcript_Outlook_Previous_Score"]),
            ("2026-07-15", 53.0),
        )
        self.assertEqual(detail["Transcript_Outlook_QoQ_Delta"], 14.0)
        self.assertTrue(all("change" in item for item in detail["Transcript_Outlook_QoQ_Items"]))
        # The earlier call has nothing before it, and another company's call is not it.
        self.assertNotIn("Transcript_Outlook_Previous_Score", details[("ALPHA", "2026-06-30")])

    def test_a_second_document_from_the_same_season_is_not_the_quarter_before(self):
        details = self.detail(
            call("ALPHA", "2026-10-12", tone=60, outlook=67),
            call("ALPHA", "2026-09-20", tone=55, outlook=53, quarter="2026-06-30"),
        )
        self.assertNotIn("Transcript_Outlook_Previous_Score", details[("ALPHA", "2026-09-30")])

    def test_an_outlook_with_nothing_verified_has_no_detail(self):
        details = self.detail(
            call("ALPHA", "2026-10-12", tone=60, outlook=50, verified=0),
            call("BETA", "2026-10-11", tone=60),
        )
        self.assertIsNone(details[("ALPHA", "2026-09-30")])
        self.assertIsNone(details[("BETA", "2026-09-30")])


class FeedTests(unittest.TestCase):
    def test_a_call_read_from_its_recording_says_so(self):
        (row,) = build_feed([call("ALPHA", "2026-10-12", speech=True, tone=61.5, outlook=68)], COMPANIES)
        self.assertEqual(
            (row["symbol"], row["company"], row["call_date"], row["source"]),
            ("ALPHA", "Alpha Ltd", "2026-10-12", "recording"),
        )
        self.assertEqual((row["tone_score"], row["outlook_score"], row["guidance_direction"]), (61.5, 68.0, "raised"))
        self.assertEqual(len(row["highlights"]), 3)
        self.assertEqual(row["management_stance"], "optimistic")

    def test_the_filed_transcript_wins_and_the_call_keeps_the_day_it_was_held(self):
        rows = build_feed(
            [
                call("ALPHA", "2026-10-12", speech=True, tone=61.5),
                call("ALPHA", "2026-10-16", tone=58.0),
            ],
            COMPANIES,
        )
        self.assertEqual(len(rows), 1)
        self.assertEqual((rows[0]["source"], rows[0]["call_date"], rows[0]["tone_score"]), ("transcript", "2026-10-12", 58.0))

    def test_a_row_is_stored_when_the_transcript_it_shows_was_stored(self):
        recording = call("ALPHA", "2026-10-12", speech=True) | {"created_at": "2026-10-12T16:00:00+00:00"}
        filed = call("ALPHA", "2026-10-16") | {"created_at": "2026-10-16T09:00:00+00:00"}
        self.assertEqual(build_feed([recording], COMPANIES)[0]["stored_at"], "2026-10-12T16:00:00+00:00")
        self.assertEqual(build_feed([recording, filed], COMPANIES)[0]["stored_at"], "2026-10-16T09:00:00+00:00")

    def test_the_day_held_survives_the_recording_transcript_being_removed(self):
        (row,) = build_feed(
            [call("ALPHA", "2026-10-16", tone=58.0)], COMPANIES, {("ALPHA", "2026-09-30", "earnings"): "2026-10-12"}
        )
        self.assertEqual((row["source"], row["call_date"]), ("transcript", "2026-10-12"))

    def test_a_held_date_that_is_another_calls_day_is_not_this_calls(self):
        # VIVIANA, Jun 2026 quarter: an investor call on 3 Jul and the results
        # call on 13 Aug. Keyed before calls had a kind, the quarter's one row
        # carried 3 Jul, and the migration kept it on the earnings key; so the
        # results call showed on the investor call's day, beside it.
        rows = build_feed(
            [
                call("ALPHA", "2026-07-03", tone=55, outlook=58, described="Transcript of the analyst and investor call"),
                call("ALPHA", "2026-08-13", tone=60, outlook=64),
            ],
            COMPANIES,
            {("ALPHA", "2026-09-30", "earnings"): "2026-07-03"},
            results={"ALPHA": ["2026-05-25", "2026-08-04"]},
        )
        self.assertEqual(
            [(row["kind"], row["call_date"]) for row in rows],
            [("earnings", "2026-08-13"), ("investor", "2026-07-03")],
        )

    def test_a_recording_heard_before_another_kinds_call_keeps_its_day(self):
        # The recording's day (10 Aug) is after the investor call (3 Jul): it is this call's.
        rows = build_feed(
            [
                call("ALPHA", "2026-07-03", tone=55, described="Transcript of the analyst and investor call"),
                call("ALPHA", "2026-08-13", tone=60),
            ],
            COMPANIES,
            {("ALPHA", "2026-09-30", "earnings"): "2026-08-10"},
            results={"ALPHA": ["2026-05-25", "2026-08-04"]},
        )
        self.assertEqual({row["kind"]: row["call_date"] for row in rows}, {"earnings": "2026-08-10", "investor": "2026-07-03"})

    def test_an_unscored_call_has_no_standing(self):
        rows = build_feed(
            [
                call("ALPHA", "2026-10-12", tone=70),
                call("BETA", "2026-10-11", tone=50),
                call("GAMMA", "2026-10-10"),
            ],
            COMPANIES,
        )
        by_symbol = {row["symbol"]: row for row in rows}
        self.assertEqual(by_symbol["ALPHA"]["tone_percentile"], 75.0)
        self.assertEqual(by_symbol["BETA"]["tone_percentile"], 25.0)
        self.assertIsNone(by_symbol["GAMMA"]["tone_percentile"])
        self.assertIsNone(by_symbol["GAMMA"]["tone_score"])
        self.assertIsNone(by_symbol["GAMMA"]["company"])
        # No outlook read, so no stance -- not a neutral one.
        self.assertIsNone(by_symbol["GAMMA"]["management_stance"])

    def test_newest_call_first_and_calls_without_a_date_are_left_out(self):
        rows = build_feed(
            [
                call("BETA", "2026-10-11", tone=50),
                call("ALPHA", "2026-10-12", tone=70),
                call("ALPHA", None, tone=40),
            ],
            COMPANIES,
        )
        self.assertEqual([row["symbol"] for row in rows], ["ALPHA", "BETA"])

    def test_a_quarter_stored_as_a_label_or_not_at_all_is_dated_from_the_call(self):
        # Early rows carry "2026-Q3"; the feed's quarter is a date column.
        rows = build_feed(
            [
                call("ALPHA", "2026-07-20", tone=40, quarter="2026-Q3"),
                call("BETA", "2026-07-22", tone=45, quarter=None),
                # The same call stored twice, once under each form, is one row.
                call("ALPHA", "2026-07-24", tone=42, quarter="2026-06-30"),
            ],
            COMPANIES,
        )
        self.assertEqual(
            sorted((row["symbol"], row["quarter"]) for row in rows),
            [("ALPHA", "2026-06-30"), ("BETA", "2026-06-30")],
        )

    def test_an_outlook_from_another_version_is_not_shown(self):
        stored = call("ALPHA", "2026-10-12", tone=60, outlook=70)
        stored["transcript_outlooks"][0]["analysis_version"] = "outlook-v0"
        (row,) = build_feed([stored], COMPANIES)
        self.assertIsNone(row["outlook_score"])
        self.assertEqual(row["highlights"], [])


class CallKindTests(unittest.TestCase):
    """Investor calls are told apart for the page; nothing scores the kind."""

    def test_a_call_near_the_results_is_the_earnings_call_whatever_it_is_called(self):
        # Wipro files its results call as an "analyst / institutional investor meeting".
        said = CATEGORY + "Transcript of the analyst / institutional investor meeting held on July 16, 2026."
        self.assertEqual(call_kind(said, 1), "earnings")
        self.assertEqual(call_kind(said, 14), "earnings")

    def test_a_call_far_from_the_results_is_an_investor_call_when_its_filing_says_so(self):
        for said in (
            "Transcript of the analyst & investor call held on September 24, 2026.",
            "transcript of investors / analysts meet held on Friday, September 4, 2026, on the recent developments",
            "Transcript of investor meet.",
            "Transcript of analyst / fund managers meeting held on 22nd May, 2026",
        ):
            with self.subTest(said=said):
                self.assertEqual(call_kind(CATEGORY + said, 35), "investor")

    def test_the_category_every_call_is_filed_under_names_no_investor_call(self):
        self.assertEqual(call_kind(CATEGORY + "Transcript", 40), "earnings")

    def test_a_late_or_refiled_results_call_stays_an_earnings_call(self):
        for said in (
            "Transcript of Q2 FY27 earnings call.",
            "Revised transcript of the conference call with analysts/investors",
            "Transcript of the conference call with analysts/investors in respect of the unaudited financial results",
        ):
            with self.subTest(said=said):
                self.assertEqual(call_kind(CATEGORY + said, 30, quarter_has_earnings_call=True), "earnings")

    def test_a_second_call_far_from_the_results_of_a_quarter_that_had_one_is_an_investor_call(self):
        self.assertEqual(call_kind(CATEGORY + "Transcript", 31, quarter_has_earnings_call=True), "investor")

    def test_with_no_results_known_every_call_is_an_earnings_call(self):
        self.assertEqual(call_kind(CATEGORY + "Transcript of investor meet.", None), "earnings")
        self.assertEqual(call_kind("", None, quarter_has_earnings_call=True), "earnings")

    def test_days_are_counted_from_the_last_results_on_or_before_the_call(self):
        results = ["2026-05-20", "2026-08-10", "2026-11-12"]
        self.assertEqual(days_after_results("2026-09-10", results), 31)
        self.assertEqual(days_after_results("2026-08-10", results), 0)
        self.assertIsNone(days_after_results("2026-05-01", results))

    def test_an_investor_call_is_its_own_row_beside_the_quarters_earnings_call(self):
        results = {"ALPHA": ["2026-10-20"]}
        rows = build_feed(
            [
                call("ALPHA", "2026-10-22", tone=60, outlook=64),
                call("ALPHA", "2026-12-10", tone=55, outlook=58, described="Transcript of the analyst and investor call"),
            ],
            COMPANIES,
            results=results,
        )
        self.assertEqual(
            [(row["kind"], row["quarter"], row["call_date"]) for row in rows],
            [("investor", "2026-09-30", "2026-12-10"), ("earnings", "2026-09-30", "2026-10-22")],
        )
        # The investor call is compared with the earnings call it follows; the
        # earnings call is not given the investor call as its quarter before.
        investor, earnings = rows
        self.assertEqual(
            (
                investor["outlook_detail"]["Transcript_Outlook_Previous_Call_Date"],
                investor["outlook_detail"]["Transcript_Outlook_Previous_Score"],
            ),
            ("2026-10-22", 64.0),
        )
        self.assertNotIn("Transcript_Outlook_Previous_Score", earnings["outlook_detail"])

    def test_an_investor_call_before_any_earnings_call_is_compared_with_nothing(self):
        rows = build_feed(
            [call("ALPHA", "2026-12-10", tone=55, outlook=58, described="Transcript of the analyst and investor call")],
            COMPANIES,
            results={"ALPHA": ["2026-10-20"]},
        )
        self.assertEqual([row["kind"] for row in rows], ["investor"])
        self.assertNotIn("Transcript_Outlook_Previous_Score", rows[0]["outlook_detail"])

    def test_without_results_the_feed_is_one_earnings_call_a_quarter_as_before(self):
        rows = build_feed(
            [call("ALPHA", "2026-10-22", tone=60), call("ALPHA", "2026-12-10", tone=55, described="Transcript of investor meet")],
            COMPANIES,
        )
        self.assertEqual([(row["kind"], row["call_date"]) for row in rows], [("earnings", "2026-10-22")])

    def test_the_run_reads_results_from_a_season_before_the_window(self):
        repository = FakeRepository(
            [call("ALPHA", "2026-12-10", tone=55, described="Transcript of investor meet")],
            results=[{"symbol": "ALPHA", "broadcast_at": "2026-10-20T19:00:00+05:30"}, {"symbol": "BETA", "broadcast_at": None}],
        )
        counts = run(repository, today=date(2026, 12, 12))
        self.assertEqual(counts["investor"], 1)
        self.assertEqual(repository.results_since, "2026-01-26")
        self.assertEqual(repository.written[0][0]["kind"], "investor")


class FakeRepository:
    market = "NSE"

    def __init__(self, calls, readable=True, reject_stance=False, results=(), held=None, notices=()):
        self.notices = notices
        self.calls = calls
        self.held = dict(held or {})
        self.deleted = []
        self.results = list(results)
        self.readable = readable
        self.reject_stance = reject_stance
        self.written = None

    def concall_call_dates(self):
        if not self.readable:
            raise RuntimeError("relation concall_feed does not exist")
        return self.held

    def calls_since(self, since):
        self.since = since
        return self.calls

    def snapshot_companies(self):
        return COMPANIES

    def dated_documents(self, kind, since):
        self.notices_asked = (kind, since)
        if self.notices is None:
            raise RuntimeError("relation company_documents does not exist")
        return [{"symbol": symbol, "url": at, "announced_at": at} for symbol, at in self.notices]

    def result_broadcasts_since(self, since):
        self.results_since = since
        return self.results

    def replace_concall_feed(self, rows, since):
        if self.reject_stance and any("management_stance" in row or "outlook_detail" in row for row in rows):
            raise RuntimeError("Could not find the 'management_stance' column")
        self.written = (rows, since)
        return len(rows)

    def delete_concall_calls(self, keys):
        self.deleted.extend(keys)


class RunTests(unittest.TestCase):
    def test_the_window_is_written(self):
        repository = FakeRepository([call("ALPHA", "2026-10-12", speech=True, tone=60)])
        counts = run(repository, today=date(2026, 10, 12))
        self.assertEqual(counts, {"calls": 1, "from_recording": 1, "investor": 0, "written": 1})
        self.assertEqual(repository.since, "2026-03-26")
        self.assertEqual(repository.written[1], "2026-03-26")

    def test_a_table_without_the_stance_columns_still_gets_its_calls(self):
        repository = FakeRepository(
            [
                call("ALPHA", "2026-10-12", tone=60, outlook=64),
                call("ALPHA", "2026-11-20", tone=55, described="Transcript of investor meet"),
            ],
            reject_stance=True,
            results=[{"symbol": "ALPHA", "broadcast_at": "2026-10-10T18:00:00+05:30"}],
        )
        self.assertEqual(run(repository, today=date(2026, 11, 20))["written"], 1)
        # Keyed without a kind, a quarter holds its earnings call alone.
        (row,) = repository.written[0]
        self.assertNotIn("kind", row)
        self.assertNotIn("management_stance", row)
        self.assertNotIn("outlook_detail", row)
        self.assertNotIn("stored_at", row)
        self.assertEqual(row["outlook_score"], 64.0)

    def test_a_dry_run_writes_nothing(self):
        repository = FakeRepository([call("ALPHA", "2026-10-12", tone=60)])
        self.assertEqual(run(repository, today=date(2026, 10, 12), dry_run=True)["written"], 0)
        self.assertIsNone(repository.written)

    def test_a_stored_row_the_run_no_longer_derives_is_dropped(self):
        # The migration kept the investor call's row as an earnings row; the run writes it as investor.
        repository = FakeRepository(
            [call("ALPHA", "2026-12-10", tone=55, described="Transcript of investor meet")],
            results=[{"symbol": "ALPHA", "broadcast_at": "2026-10-20T19:00:00+05:30"}],
            held={
                ("ALPHA", "2026-09-30", "earnings"): "2026-12-10",
                ("OLD", "2025-09-30", "earnings"): "2025-10-01",  # before the window: the date prune's
            },
        )
        run(repository, today=date(2026, 12, 12))
        self.assertEqual(repository.deleted, [("ALPHA", "2026-09-30", "earnings")])

    def test_a_run_deriving_far_fewer_calls_drops_nothing(self):
        held = {(f"S{i}", "2026-09-30", "earnings"): "2026-11-01" for i in range(30)}
        repository = FakeRepository([call("ALPHA", "2026-10-12", tone=60)], held=held)
        run(repository, today=date(2026, 10, 12))
        self.assertEqual(repository.deleted, [])

    def test_a_write_without_the_kind_column_drops_nothing(self):
        repository = FakeRepository(
            [call("ALPHA", "2026-11-20", tone=55, described="Transcript of investor meet")],
            reject_stance=True,
            results=[{"symbol": "ALPHA", "broadcast_at": "2026-10-10T18:00:00+05:30"}],
            held={("ALPHA", "2026-09-30", "earnings"): "2026-11-20"},
        )
        run(repository, today=date(2026, 11, 20))
        self.assertEqual(repository.deleted, [])

    def test_a_missing_table_is_a_warning_not_a_failure(self):
        repository = FakeRepository([call("ALPHA", "2026-10-12", tone=60)], readable=False)
        self.assertEqual(
            run(repository, today=date(2026, 10, 12)), {"calls": 0, "from_recording": 0, "investor": 0, "written": 0}
        )


class HeldDayTests(unittest.TestCase):
    """A call whose recording was not transcribed is dated by the company's notice of the recording."""

    def dates(self, calls, notices, **kwargs):
        rows = build_feed(calls, COMPANIES, notices={"ALPHA": notices}, **kwargs)
        return {row["kind"]: row["call_date"] for row in rows}

    def test_the_notice_gives_the_day_and_the_filing_day_is_kept_for_the_page(self):
        # KIMS, 5 Nov 2026: the recording that evening, the transcript on the 11th.
        rows = build_feed([call("ALPHA", "2026-11-11", tone=60, outlook=64)], COMPANIES, notices={"ALPHA": ["2026-08-04", "2026-11-05"]})
        self.assertEqual(rows[0]["call_date"], "2026-11-05")
        self.assertEqual(rows[0]["outlook_detail"]["Transcript_Call_Date"], "2026-11-05")
        self.assertEqual(rows[0]["outlook_detail"]["Transcript_Read_Date"], "2026-11-11")

    def test_the_same_notice_twice_is_one_day_and_two_days_are_no_answer(self):
        calls = [call("ALPHA", "2026-11-11", tone=60)]
        self.assertEqual(self.dates(calls, ["2026-11-05", "2026-11-05"])["earnings"], "2026-11-05")
        self.assertEqual(self.dates(calls, ["2026-11-05", "2026-11-10"])["earnings"], "2026-11-11")

    def test_a_notice_too_old_or_after_the_filing_is_another_calls(self):
        calls = [call("ALPHA", "2026-11-20", tone=60)]
        self.assertEqual(self.dates(calls, ["2026-11-05"])["earnings"], "2026-11-20")
        self.assertEqual(self.dates(calls, ["2026-11-06"])["earnings"], "2026-11-06")
        self.assertEqual(self.dates(calls, ["2026-11-21"])["earnings"], "2026-11-20")

    def test_a_results_calls_notice_does_not_date_the_investor_call_after_it(self):
        calls = [call("ALPHA", "2026-11-11", tone=60), call("ALPHA", "2026-11-19", tone=55, described="Transcript of investor meet")]
        results = {"ALPHA": ["2026-11-04"]}
        self.assertEqual(self.dates(calls, ["2026-11-05"], results=results), {"earnings": "2026-11-05", "investor": "2026-11-19"})

    def test_a_stored_earlier_day_stands(self):
        held = {("ALPHA", "2026-09-30", "earnings"): "2026-11-05"}
        calls = [call("ALPHA", "2026-11-11", tone=60)]
        self.assertEqual(self.dates(calls, ["2026-11-06"], held=held)["earnings"], "2026-11-05")
        self.assertEqual(self.dates(calls, [], held=held)["earnings"], "2026-11-05")

    def test_the_run_reads_notices_by_their_india_day(self):
        # 20:16 in India is the same day; 01:00 in India is the next day, not UTC's.
        repository = FakeRepository(
            [call("ALPHA", "2026-10-12", tone=60), call("BETA", "2026-10-12", tone=60)],
            notices=[("ALPHA", "2026-10-06T14:46:44+00:00"), ("BETA", "2026-10-06T19:30:00+00:00")],
        )
        run(repository, today=date(2026, 10, 12))
        self.assertEqual({row["symbol"]: row["call_date"] for row in repository.written[0]}, {"ALPHA": "2026-10-06", "BETA": "2026-10-07"})
        self.assertEqual(repository.notices_asked, ("recording", "2026-03-12"))

    def test_unreadable_notices_leave_the_filing_day(self):
        repository = FakeRepository([call("ALPHA", "2026-10-12", tone=60)], notices=None)
        run(repository, today=date(2026, 10, 12))
        self.assertEqual(repository.written[0][0]["call_date"], "2026-10-12")


if __name__ == "__main__":
    unittest.main()


class PromiseReadingTests(unittest.TestCase):
    """The two readings stay off unless filings are handed in, and never touch the score."""

    guided = {**EXTRACTION, "guidance": {**EXTRACTION["guidance"], "period": "FY26", "growth_metric": "revenue", "growth_pct": 18}}

    def filings(self, now):
        ends = ["2025-06-30", "2025-09-30", "2025-12-31", "2026-03-31"]
        rows = [{"period_end": e, "is_consolidated": True, "filed_at": "2026-05-20T10:00:00", "lines": {"revenue": now}} for e in ends]
        rows += [{"period_end": e.replace("2025", "2024").replace("2026", "2025"), "is_consolidated": True,
                  "filed_at": "2025-05-20T10:00:00", "lines": {"revenue": 100}} for e in ends]
        return {"ALPHA": rows}

    def detail(self, filings, extraction=None):
        stored = call("ALPHA", "2025-10-12", tone=60, outlook=67, extraction=extraction or self.guided)
        return build_feed([stored], COMPANIES, filings=filings, today=date(2026, 6, 1))[0]["outlook_detail"]

    def test_nothing_is_added_without_filings(self):
        detail = self.detail(None)
        self.assertNotIn("Transcript_Said_Vs_Did", detail)
        self.assertNotIn("Transcript_Guidance_Dropped", detail)

    def test_guided_growth_is_checked_against_the_filed_year(self):
        kept = self.detail(self.filings(120))
        self.assertEqual((kept["Transcript_Said_Vs_Did"]["outcome"], kept["Transcript_Said_Vs_Did"]["actual_pct"]), ("kept", 20.0))
        self.assertEqual(kept["Transcript_Said_Vs_Did_Record"], {"kept": 1, "missed": 0})
        missed = self.detail(self.filings(105))
        self.assertEqual(missed["Transcript_Said_Vs_Did"]["outcome"], "missed")
        self.assertFalse(missed["Transcript_Guidance_Dropped"])

    def test_a_year_not_yet_filed_is_not_due_and_a_vague_period_is_not_checked(self):
        self.assertEqual(self.detail({"ALPHA": []})["Transcript_Said_Vs_Did"]["outcome"], "not_yet_due")
        vague = {**self.guided, "guidance": {**self.guided["guidance"], "period": "next year"}}
        self.assertIsNone(self.detail(self.filings(120), vague)["Transcript_Said_Vs_Did"])

    def test_guidance_not_restated_is_marked_dropped(self):
        silent = {**EXTRACTION, "guidance": {**EXTRACTION["guidance"], "direction": "none", "growth_pct": None}}
        stored = [
            call("ALPHA", "2026-10-12", tone=60, outlook=67, extraction=silent),
            call("ALPHA", "2026-07-15", tone=55, outlook=53, quarter="2026-06-30"),
        ]
        rows = build_feed(stored, COMPANIES, filings={}, today=date(2026, 11, 1))
        latest = next(row for row in rows if row["quarter"] == "2026-09-30")
        self.assertTrue(latest["outlook_detail"]["Transcript_Guidance_Dropped"])

    def test_the_record_counts_only_calls_up_to_the_row(self):
        rows = build_feed(
            [
                call("ALPHA", "2025-10-12", tone=60, outlook=67, quarter="2025-09-30", extraction=self.guided),
                call("ALPHA", "2026-10-12", tone=60, outlook=67, quarter="2026-09-30", extraction=self.guided),
            ],
            COMPANIES, filings=self.filings(105), today=date(2026, 6, 1),
        )
        records = {row["call_date"]: row["outlook_detail"]["Transcript_Said_Vs_Did_Record"] for row in rows}
        self.assertEqual(records["2025-10-12"], {"kept": 0, "missed": 1})
        # The same period guided again is the same promise.
        self.assertEqual(records["2026-10-12"], {"kept": 0, "missed": 1})


class D1OnlyTests(unittest.TestCase):
    """concall_feed lives in D1 alone (19 Nov 2026); Supabase's copy is frozen."""

    def test_the_backfill_never_copies_supabase_over_it(self):
        from tools import d1_tables

        self.assertEqual(d1_tables.TABLES["concall_feed"], "core")
        self.assertNotIn("concall_feed", d1_tables.ORDER)
        with self.assertRaises(SystemExit):
            d1_tables.main(["backfill", "concall_feed"])

    def test_the_dashboard_reads_every_d1_only_table_from_d1(self):
        import re
        from pathlib import Path

        from tools import d1_tables

        source = Path("dashboard/lib/db/table-backend.mjs").read_text()
        listed = set(re.findall(r'"(\w+)"', re.search(r"D1_ONLY = new Set\(\[(.*?)\]\)", source).group(1)))
        frozen_twins = set(d1_tables.TABLES) - set(d1_tables.ORDER) - set(d1_tables.HAND_LAID)
        # Every frozen twin, and otherwise only a D1-only table the dashboard reads through /api/d1.
        self.assertLessEqual(frozen_twins, listed)
        self.assertLessEqual(listed - frozen_twins, set(d1_tables.HAND_LAID))

    def test_every_step_that_publishes_the_feed_writes_d1_alone(self):
        from pathlib import Path

        import yaml

        steps = [
            (path.name, step)
            for path in sorted(Path(".github/workflows").glob("*.yml"))
            for job in (yaml.safe_load(path.read_text()).get("jobs") or {}).values()
            for step in job.get("steps") or []
            if "workers.concall_feed" in str(step.get("run", ""))
        ]
        self.assertGreaterEqual(len(steps), 4)
        for name, step in steps:
            env = step.get("env") or {}
            with self.subTest(workflow=name, step=step.get("name")):
                self.assertIn("concall_feed", str(env.get("TABLE_BACKEND_D1", "")).split(","))
                for key in ("D1_ACCOUNT_ID", "D1_API_TOKEN", "D1_DATABASE_ID"):
                    self.assertIn(key, env)
