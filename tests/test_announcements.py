"""Announcement categories, a stock's signal, the Events block and the backtest's point in time."""

import gzip
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

import numpy as np
import pandas as pd

from backtest.announcements import load_events, signal_moment
from screener.announcements import (
    CATEGORY_IDS,
    AnnouncementEvidence,
    amount_crore,
    announcement_signal,
    classify,
    events_frame,
)
from screener.factors import FactorModel
from tests.test_factors import CONTEXT, Config, universe
from workers import announcements as worker


def read(subject, summary=""):
    return classify({"desc": subject, "attchmntText": summary})


class ClassifierTests(unittest.TestCase):
    """Subjects and summaries as NSE served them (2025-26), names shortened."""

    def check(self, reading, category, direction):
        self.assertEqual((reading.category, reading.direction), (category, direction))

    def test_orders_from_the_sebi_subject_and_from_a_press_release(self):
        self.check(read("Bagging/Receiving of orders/contracts", "Bagging/Receiving of orders/contracts"), "orders", 1)
        reading = read(
            "Press Release",
            'Adroit Infotech Limited has informed the Exchange about a press release dated January 21, 2026, titled '
            '"VERSO ALTIMA INDIA PVT LIMITED has received an order valued at INR 46.0 Million"',
        )
        self.check(reading, "orders", 1)
        self.assertAlmostEqual(reading.amount_cr, 4.6)

    def test_approval_direction_comes_from_the_summary_not_sebis_subject(self):
        subject = "Granting/withdrawal/surrender/cancellation/suspension of key licenses/ regulatory approvals"
        self.check(read(subject, 'receipt of approval from the Competition Commission of India ("CCI")'), "approvals", 1)
        self.check(read(subject, "surrender of the NBFC licence to the Reserve Bank of India"), "approvals", -1)
        self.check(read(subject, subject), "approvals", 0)

    def test_capacity_commissioned_counts_and_a_delay_does_not(self):
        self.check(read("Capacity addition", "Intimation in respect of setting up of new manufacturing unit at Bakrol, Gujarat"), "capacity", 1)
        self.check(read("Updates", "Intimation of Further Delay In Commissioning Of The 9.9 MW Hybrid Power Project'."), "capacity", 0)

    def test_disruption_and_governance_are_adverse(self):
        self.check(read("Updates", "Voluntary Intimation Fire Incident at Panihati Distribution Sub-station'."), "disruption", -1)
        self.check(read("Corporate Insolvency Resolution Process", "intimation of 2nd COC Meeting"), "governance", -1)
        self.check(read("General Updates", "Subject: Resignation Of Statutory Auditor And Appointment Of New Statutory Auditor."), "governance", -1)

    def test_legal_orders_read_both_ways(self):
        self.check(read("Updates", "Demand Notice received from Dy. Commissioner, State Tax, Udaipur, Rajasthan'."), "legal", -1)
        self.check(
            read("Pendency of Litigation(s)/dispute(s) or the outcome impacting the company",
                 "order received from Hon'ble High Court of Delhi quashing the Income Tax demand"),
            "legal", 1,
        )
        self.check(read("Updates", "The Company has received an arbitral award; the Company wins the award of Rs. 120 crore"), "legal", 1)

    def test_pledge_created_released_and_invoked(self):
        self.check(read("Updates", "creation of Pledge of shares by Mrs. Kamala Murugesh Nirani"), "pledge", -1)
        self.check(
            read("Disclosure under SEBI Takeover Regulations",
                 "a copy of Disclosure for release of encumbrance of shares in terms of Regulations 31(1) and 31(2)"),
            "pledge", 1,
        )
        self.check(read("Updates", "invocation of pledged shares of the promoter by the lender"), "pledge", -1)

    def test_payouts_count_at_the_decision_not_the_follow_ups(self):
        self.check(read("Bonus", "the Board of Directors has considered and approved bonus at the ratio of 1 : 1"), "payouts", 1)
        self.check(read("Buyback", "Buyback"), "payouts", 1)
        self.check(read("Buyback", "Post buyback public announcement"), "payouts", 0)
        self.check(read("Dividend", "Board recommended final dividend of Rs. 5 per share"), "payouts", 0)

    def test_open_offer_counts_once_and_its_notices_do_not(self):
        self.check(read("Updates", "Disclosure in respect of Open Offer in terms of SEBI (SAST) Regulations"), "deals", 1)
        self.check(read("Open Offer", "Manager to the Open Offer has submitted a copy of Letter of Offer"), "deals", 0)

    def test_ratings(self):
        self.check(read("Credit Rating- Revision", "CARE Ratings upgrades credit rating by two notches to AA+/Stable"), "rating", 1)
        self.check(read("Credit Rating- Revision", "Credit Rating- Revision (Rating downgraded)"), "rating", -1)
        self.check(read("Credit Rating- Others", "Rating is Reaffirmed with Outlook revised to Positive."), "rating", 1)
        self.check(read("Credit Rating- Others", "Rating reaffirmed"), "rating", 0)

    def test_senior_exit_is_adverse_and_other_changes_are_not(self):
        self.check(read("Resignation", "Resignation of Mr Gautam Malhotra as Chief Executive Officer of the company"), "management", -1)
        self.check(read("Appointment", "Appointment of Ms. A as Company Secretary"), "management", 0)

    def test_routine_and_undirected_kinds(self):
        self.check(read("Trading Window-XBRL", "Closure of trading window"), "routine", 0)
        self.check(read("Financial Result Updates", "Financial results for the quarter ended September 30, 2026"), "results", 0)
        self.check(read("Analysts/Institutional Investor Meet/Con. Call Updates", "Schedule of analyst meet"), "calls", 0)

    def test_every_category_is_a_declared_one(self):
        for subject in ("Updates", "Press Release", "General Updates", "Outcome of Board Meeting", ""):
            self.assertIn(read(subject, "").category, CATEGORY_IDS)

    def test_amounts(self):
        self.assertAlmostEqual(amount_crore("an order worth Rs. 1,250 crore and Rs 3 lakh"), 1250.0)
        self.assertAlmostEqual(amount_crore("INR 46.0 Million"), 4.6)
        self.assertAlmostEqual(amount_crore("Rs. 25,00,00,000"), 25.0)
        self.assertIsNone(amount_crore("Rs. 4.66 per share"))
        self.assertIsNone(amount_crore("USD 10 million"))

    def test_dashboard_tabs_name_the_same_categories(self):
        source = (Path(__file__).resolve().parents[1] / "dashboard/lib/announcements.mjs").read_text()
        for category in CATEGORY_IDS:
            if category != "routine":  # never stored, so never a tab
                self.assertIn(f'id: "{category}"', source, category)


def events(*rows):
    return events_frame(
        {"symbol": s, "announced_at": at, "category": c, "direction": d, "weight": w, "amount_cr": a}
        for s, at, c, d, w, a in rows
    )


class SignalTests(unittest.TestCase):
    AS_OF = pd.Timestamp("2026-06-30 10:00:00Z")

    def test_no_event_reads_zero_and_one_order_half_way(self):
        frame = events(("AAA", "2026-06-29T10:00:00Z", "orders", 1, 1.0, None))
        signal = announcement_signal(frame, ["AAA", "BBB"], self.AS_OF)
        self.assertEqual(signal["BBB"], 0.0)
        self.assertTrue(0.45 < signal["AAA"] < 0.5)  # shrunk by the prior, faded by a day

    def test_an_event_after_the_moment_is_not_known(self):
        frame = events(("AAA", "2026-06-30T10:00:01Z", "orders", 1, 1.0, None))
        self.assertEqual(announcement_signal(frame, ["AAA"], self.AS_OF)["AAA"], 0.0)

    def test_old_events_leave_the_window(self):
        frame = events(("AAA", "2026-03-01T10:00:00Z", "governance", -1, 1.0, None))
        self.assertEqual(announcement_signal(frame, ["AAA"], self.AS_OF)["AAA"], 0.0)

    def test_a_repeat_counts_once(self):
        once = events(("AAA", "2026-06-20T10:00:00Z", "orders", 1, 1.0, None))
        twice = events(("AAA", "2026-06-20T10:00:00Z", "orders", 1, 1.0, None), ("AAA", "2026-06-22T10:00:00Z", "orders", 1, 1.0, None))
        self.assertAlmostEqual(
            announcement_signal(once, ["AAA"], self.AS_OF)["AAA"], announcement_signal(twice, ["AAA"], self.AS_OF)["AAA"]
        )

    def test_mixed_news_nets_and_size_against_market_cap_weighs(self):
        frame = events(
            ("AAA", "2026-06-29T10:00:00Z", "orders", 1, 1.0, 500.0),
            ("AAA", "2026-06-29T10:00:00Z", "disruption", -1, 1.0, None),
        )
        plain = announcement_signal(frame, ["AAA"], self.AS_OF)["AAA"]
        sized = announcement_signal(frame, ["AAA"], self.AS_OF, market_cap_cr=pd.Series({"AAA": 5000.0}))["AAA"]
        self.assertAlmostEqual(plain, 0.0, places=6)
        self.assertGreater(sized, 0.2)  # a 10% order counts triple
        self.assertLess(sized, 1.0)


class EvidenceTests(unittest.TestCase):
    NOW = pd.Timestamp("2026-06-30 10:00:00Z")
    ROWS = [{"symbol": "AAA", "announced_at": "2026-06-29T10:00:00+00:00", "category": "orders",
             "direction": 1, "weight": 1.0, "amount_cr": None}]

    def frame(self):
        return pd.DataFrame({"Symbol": ["AAA", "BBB", "CCC.BO"], "Market_Cap": [1e11, 1e11, 1e11]})

    def config(self, enabled=True, market="NSE"):
        return SimpleNamespace(MARKET=market, ANNOUNCEMENT_SCORE_ENABLED=enabled)

    def test_off_leaves_the_frame_alone(self):
        evidence = AnnouncementEvidence(self.config(enabled=False), loader=lambda since: self.ROWS)
        self.assertNotIn("Announcement_Signal", evidence.enrich(self.frame()))
        self.assertEqual(evidence.diagnostics["announcement_source_status"], "disabled")

    def test_a_market_with_no_source_is_off(self):
        self.assertFalse(AnnouncementEvidence(self.config(market="US")).enabled)

    def test_signal_attached_and_a_name_outside_the_source_is_nan(self):
        evidence = AnnouncementEvidence(self.config(), loader=lambda since: self.ROWS, clock=lambda: self.NOW)
        signal = evidence.enrich(self.frame()).set_index("Symbol")["Announcement_Signal"]
        self.assertGreater(signal["AAA"], 0)
        self.assertEqual(signal["BBB"], 0.0)
        self.assertTrue(np.isnan(signal["CCC.BO"]))
        self.assertEqual(evidence.diagnostics["announcement_symbols_with_signal"], 1)

    def test_an_unreadable_store_means_no_block_not_a_failed_run(self):
        def broken(since):
            raise RuntimeError("relation company_announcements does not exist")

        evidence = AnnouncementEvidence(self.config(), loader=broken, clock=lambda: self.NOW)
        self.assertNotIn("Announcement_Signal", evidence.enrich(self.frame()))
        self.assertEqual(evidence.diagnostics["announcement_source_status"], "unavailable")


class EventsBlockTests(unittest.TestCase):
    def score(self, frame):
        return FactorModel(Config).score(frame, CONTEXT)

    def test_without_the_column_the_model_is_the_five_blocks(self):
        scored = self.score(universe())
        self.assertNotIn("Events_Score", scored)
        self.assertNotIn("Events_Weight", scored)

    def test_all_zero_signal_leaves_the_ranking_unchanged(self):
        base = self.score(universe())
        frame = universe()
        frame["Announcement_Signal"] = 0.0
        scored = self.score(frame)
        # Same order; the blend's 2-decimal rounding may tie two neighbours, never swap them.
        ordered = scored["Research_Score"].loc[base["Research_Score"].sort_values(kind="stable").index]
        self.assertTrue(ordered.is_monotonic_increasing)
        self.assertEqual(scored["Factor_Coverage"].tolist(), base["Factor_Coverage"].tolist())

    def test_absent_evidence_is_neutral_not_the_worst(self):
        frame = universe()
        frame["Announcement_Signal"] = 0.0
        frame.loc[0, "Announcement_Signal"] = np.nan
        frame.loc[1, "Announcement_Signal"] = -0.8
        scored = self.score(frame)
        self.assertEqual(scored.loc[0, "Events_Score"], 50.0)
        self.assertEqual(scored.loc[0, "Events_Coverage"], 0.0)
        self.assertAlmostEqual(scored.loc[1, "Events_Score"], 10.0)
        base = self.score(universe())
        # The unreported name keeps its rank among names with no news; the adverse one falls.
        self.assertLess(scored.loc[1, "Research_Score"], base.loc[1, "Research_Score"])

    def test_good_news_lifts_a_name(self):
        base = self.score(universe())
        frame = universe()
        frame["Announcement_Signal"] = 0.0
        low = base["Research_Score"].idxmin()
        frame.loc[low, "Announcement_Signal"] = 0.9
        self.assertGreater(self.score(frame).loc[low, "Research_Score"], base.loc[low, "Research_Score"])


class StubMaster:
    def security_id_for_isin(self, isin):
        return {"INE000A01011": "SEC_A"}.get(isin)

    def security_id_for_isin_core(self, isin):
        return None

    def resolve_symbol(self, symbol, as_of):
        return "SEC_B" if symbol == "BBB" and as_of >= "2024-01-01" else None


class BacktestLoaderTests(unittest.TestCase):
    def setUp(self):
        self.root = Path(tempfile.mkdtemp())
        folder = self.root / "announcements"
        folder.mkdir()
        rows = pd.DataFrame([
            # Before the 31 Jan close: known.
            {"symbol": "AAA", "sm_isin": "INE000A01011", "an_dt": "31-Jan-2025 15:29:00", "desc": "Bagging/Receiving of orders/contracts", "attchmntText": "", "seq_id": "1"},
            # After the close on the signal day: not known that month.
            {"symbol": "AAA", "sm_isin": "INE000A01011", "an_dt": "31-Jan-2025 15:31:00", "desc": "Updates", "attchmntText": "Fire incident at the plant", "seq_id": "2"},
            # Next month: never known at the January signal.
            {"symbol": "BBB", "sm_isin": "", "an_dt": "03-Feb-2025 10:00:00", "desc": "Bagging/Receiving of orders/contracts", "attchmntText": "", "seq_id": "3"},
            # Placed on no security: dropped.
            {"symbol": "ZZZ", "sm_isin": "", "an_dt": "10-Jan-2025 10:00:00", "desc": "Bagging/Receiving of orders/contracts", "attchmntText": "", "seq_id": "4"},
            # Not directional: dropped.
            {"symbol": "AAA", "sm_isin": "INE000A01011", "an_dt": "10-Jan-2025 10:00:00", "desc": "Trading Window", "attchmntText": "", "seq_id": "5"},
        ])
        with gzip.open(folder / "2025-01.csv.gz", "wt") as handle:
            rows.to_csv(handle, index=False)

    def test_keys_by_isin_then_symbol_and_drops_the_rest(self):
        loaded = load_events(self.root, StubMaster())
        self.assertEqual(sorted(loaded["symbol"]), ["SEC_A", "SEC_A", "SEC_B"])

    def test_a_signal_never_sees_an_announcement_after_its_day(self):
        loaded = load_events(self.root, StubMaster())
        moment = signal_moment("2025-01-31")
        signal = announcement_signal(loaded, ["SEC_A", "SEC_B"], moment)
        self.assertGreater(signal["SEC_A"], 0)  # the order, not the fire after the close
        self.assertEqual(signal["SEC_B"], 0.0)
        self.assertTrue((loaded[loaded["symbol"].eq("SEC_A")]["announced_at"] < moment.tz_convert(None)).sum() == 1)

    def test_signal_moment_is_the_india_close(self):
        self.assertEqual(signal_moment("2025-01-31"), pd.Timestamp("2025-01-31 10:00:00Z"))


def feed(symbol, subject, summary, at="12-Dec-2026 10:00:00", link=None):
    link = link or f"https://nsearchives.nseindia.com/corporate/{symbol}_{abs(hash((subject, summary, at)))}.pdf"
    return {"symbol": symbol, "desc": subject, "attchmntText": summary, "attchmntFile": link, "an_dt": at, "seq_id": link}


class FakeRepo:
    market = "NSE"

    def __init__(self, universe=("AAA", "BBB")):
        self.universe = dict.fromkeys(universe)
        self.written, self.pruned = [], []

    def snapshot_companies(self):
        return self.universe

    def upsert_company_announcements(self, rows):
        self.written.extend(rows)
        return len(rows)

    def prune_company_announcements(self, before):
        self.pruned.append(before)


class WorkerTests(unittest.TestCase):
    NOW = pd.Timestamp("2026-12-12 12:00:00Z").to_pydatetime()

    def test_stores_classified_rows_for_the_universe_once_and_skips_routine(self):
        order = feed("AAA", "Bagging/Receiving of orders/contracts", "AAA Limited has informed the Exchange about an order worth Rs. 120 crore")
        records = [
            order,
            order,  # the same item twice in the feed
            feed("AAA", "Trading Window", "Closure of trading window"),
            feed("ZZZ", "Bagging/Receiving of orders/contracts", "an order"),  # not in the universe
            feed("BBB", "Updates", "Fire incident at the plant", at="01-Dec-2026 10:00:00"),  # older than FRESH_DAYS
        ]
        repo = FakeRepo()
        self.assertEqual(worker.record(repo, records, now=self.NOW), 1)
        (row,) = repo.written
        self.assertEqual((row["symbol"], row["category"], row["direction"], row["amount_cr"]), ("AAA", "orders", 1, 120.0))
        self.assertEqual(row["summary"], "an order worth Rs. 120 crore")
        self.assertTrue(row["url"].startswith("https://"))
        self.assertEqual(len(repo.pruned), 1)

    def test_a_missing_table_warns_and_writes_nothing(self):
        class Broken(FakeRepo):
            def upsert_company_announcements(self, rows):
                raise RuntimeError("relation company_announcements does not exist")

        with self.assertLogs("workers.announcements", "WARNING"):
            self.assertEqual(worker.record(Broken(), [feed("AAA", "Buyback", "Buyback")], now=self.NOW), 0)

    def test_dry_run_and_other_markets_write_nothing(self):
        repo = FakeRepo()
        self.assertEqual(worker.record(repo, [feed("AAA", "Buyback", "Buyback")], now=self.NOW, dry_run=True), 0)
        repo.market = "US"
        self.assertEqual(worker.record(repo, [feed("AAA", "Buyback", "Buyback")], now=self.NOW), 0)
        self.assertEqual(repo.written, [])


if __name__ == "__main__":
    unittest.main()
