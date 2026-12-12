"""Announcement categories and impact, and the worker that stores them."""

import unittest
from pathlib import Path

import pandas as pd

from screener.announcements import CATEGORY_IDS, classify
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

    def test_dashboard_tabs_name_the_same_categories(self):
        source = (Path(__file__).resolve().parents[1] / "dashboard/lib/announcements.mjs").read_text()
        for category in CATEGORY_IDS:
            if category != "routine":  # never stored, so never a tab
                self.assertIn(f'id: "{category}"', source, category)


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
        self.assertEqual((row["symbol"], row["category"], row["direction"]), ("AAA", "orders", 1))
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
