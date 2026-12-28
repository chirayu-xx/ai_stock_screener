"""Announcement categories and impact, and the worker that stores them."""

import json
import unittest
from pathlib import Path

import pandas as pd

from screener.announcements import (
    CATEGORY_IDS,
    EVENTS,
    HEADING_EVENTS,
    MODEL_LABELS,
    Reading,
    classify,
    decided,
    rating_move,
    read_when_neutral,
)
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

    def test_a_rating_moves_by_its_grade_then_its_outlook(self):
        self.assertEqual(rating_move("CRISIL AA-/Stable", "CRISIL AA/Stable"), (1, "rating_upgrade"))
        self.assertEqual(rating_move("CARE BBB", "CARE BB+"), (-1, "rating_downgrade"), "BBB to BB+ is down a notch")
        self.assertEqual(rating_move("[ICRA]A1+", "[ICRA]A1"), (-1, "rating_downgrade"), "short-term scale")
        self.assertEqual(rating_move("Baa3", "Baa2"), (1, "rating_upgrade"), "Moody's scale")
        self.assertEqual(rating_move("IND AA(CE)/Stable", "IND AA(CE)/Positive"), (1, "outlook_raised"))
        self.assertEqual(rating_move("AA/Stable", "AA/Negative"), (-1, "outlook_lowered"))
        self.assertIsNone(rating_move("BBB+ / Stable", "BBB+ / Stable"), "Sun Pharma's preliminary rating confirmed, 15 Dec 2026")
        self.assertIsNone(rating_move("", "CARE AA"), "a first rating has nothing to move from")
        self.assertIsNone(rating_move("CRISIL AA", "CRISIL A1+"), "long-term against short-term is no move")

    def test_ratings_dividends_and_buybacks_are_read_though_neutral(self):
        self.assertTrue(read_when_neutral("rating", None, "Credit Rating", "update on international credit ratings"))
        self.assertTrue(read_when_neutral("payouts", "dividend", "Dividend", "declared an interim dividend"))
        self.assertTrue(read_when_neutral("payouts", None, "Buyback", "Closure of Buy Back"))
        self.assertFalse(read_when_neutral("payouts", None, "Record Date", "record date for bonus"))
        self.assertFalse(read_when_neutral("results", None, "Financial Results", ""))
        form = "Alteration Of Capital and Fund Raising-XBRL"
        self.assertTrue(read_when_neutral("fund_raise", None, form, "Issuance of securities"))
        self.assertFalse(read_when_neutral("fund_raise", None, form, "Allotment of Securities"), "ESOP and debenture allotments")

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

    def test_an_authoritys_order_is_not_a_customers(self):
        for text in ("the order received from Deputy Commissioner of State Tax, Pune, Maharashtra.",  # ETERNAL, 25 Dec 2026
                     "The Company has received Order from Office of the Commissioner (Appeals), Customs, Central Excise, Service tax and CGST, Jaipur",
                     "receipt of order from Additional Commissioner CGST, Pune-II Commissionerate (Authority).",
                     "Receipt of order from Asst Commissioner of Income tax",
                     "Commercial Tax Department Order"):
            with self.subTest(text=text):
                self.check(read("General Updates", text), "legal", 0)
                self.assertTrue(read_when_neutral("legal", None, "General Updates", text), "its filing says whether it is a demand")
        demand = read("General Updates", "received order of revised demand from Deputy Commissioner (Appeals), Hosur")
        self.assertEqual((demand.category, demand.event), ("legal", "penalty"))
        self.check(read("General Updates", "received a certified true copy of the Order of the NCLT approving the Scheme of Amalgamation"), "deals", 0)
        for text in ("receipt of order worth Rs. 24.48 Crores (incl. taxes) from Hindalco", "Purchase Order Worth 3.39 Crore (Inclusive of GST) from Webfil",
                     "received a work order worth Rs. 5 crore from the Municipal Commissioner, Nashik"):
            self.assertEqual(read("General Updates", text).event, "order_win", text)

    def test_an_attached_document_is_not_an_attachment_of_assets(self):
        subject = "Action(s) taken or orders passed"
        self.check(read(subject, "Please find attached disclosure under Regulation 30"), "legal", 0)
        self.check(read(subject, "Please see attachment for more details"), "legal", 0)
        for text in ("attachment of bank accounts by the Income Tax Department", "Provisional attachment order by the ED", "SEBI has restrained the company"):
            self.assertEqual(read(subject, text).event, "regulatory_restraint", text)

    def test_the_filing_as_the_model_read_it_overrules_its_heading(self):
        win, none = Reading("orders", 1, "order_win"), Reading("orders")
        for rules, named, label in (
            (win, "penalty", Reading("legal", -1, "penalty")),  # MARINE filed NSE's penalty under "Awarding of order(s)"
            (win, "order_placed", Reading("orders", 0, "order_placed")),
            (Reading("governance", -1, "fraud"), "launch", Reading("approvals", 1, "launch")),  # KFINTECH's anti-fraud product
            (Reading("disruption", -1, "operations_disrupted"), "none", Reading("disruption")),  # a subsidiary's closure approved
            (Reading("legal"), "penalty", Reading("legal", -1, "penalty")),  # "Action(s) taken or orders passed"
            (win, "great_news", none),
            (win, None, win),  # a reply without the field, or a scan
            (Reading("payouts"), "buyback", Reading("payouts")),  # a follow-up of a buyback already counted
            (Reading("rating", 1, "outlook_raised"), "none", Reading("rating", 1, "outlook_raised")),  # its grades decide
        ):
            with self.subTest(rules=rules, named=named):
                self.assertEqual(decided(rules, named), label)

    def test_an_order_the_company_placed_is_not_an_order_win(self):
        # GLOBAL, 26 Dec 2026: SEBI's "Awarding" subject says neither, so nothing is claimed until the filing is read.
        subject = "Awarding of order(s)/contract(s)"
        for text in (subject, "Awarding of order(s)/contract(s) worth 2 Crores", "the Company has received a Letter of Termination from SAIL"):
            reading = read(subject, text)
            self.assertEqual((reading.category, reading.direction, reading.event), ("orders", 0, None), text)
        self.assertTrue(read_when_neutral("orders", None, subject, subject))
        self.assertEqual(read(subject, "Subex secured a contract with a leading African mobile operator").event, "order_win")
        self.assertEqual(read("General Updates", "the Company has placed a purchase order worth Rs. 5 crore on Acer").event, "order_placed")

        placed = 'Global Education Limited (“Company”) has placed a Purchase Order on Candour India Services, Pune, for 140 units'
        customer = "IVC Logistics Limited has issued Purchase Order of Rs. 77.76 crores for Supply of 3 rakes of ACT1 wagons"  # TEXRAIL
        form = "NameOfTheEntityToWhichOrdersOrContractsIsAwarded: Bondada Engineering Limited"  # GIPCL's supplier
        for line, filing, event in (
            ("Won order for 140 Interactive Flat Panels from Candour India", placed, "order_placed"),
            ("Won order for 3 rakes from IVC Logistics", customer, "order_win"),
            ("MSEDCL ordered 1710 Solar Photovoltaic Water Pumping Systems", "The customer has awarded the contract to the Company.", "order_win"),
            ("Office of Jute Commissioner revised prices of B-Twill Sacking Jute bags", "", None),  # CHEVIOT, 22 Oct 2026
            ("NHAI terminated the contract it had ordered", "", None),
            ("Won order for a 20MW BESS at Vadodara", form, None),
        ):
            with self.subTest(line=line):
                self.assertEqual(decided(Reading("orders"), "order_win", line=line, filing=filing).event, event)
        self.assertEqual(decided(Reading("orders", 1, "order_win"), "order_win", line="JSW chose it for a ZLD plant").event, "order_win", "its heading says so too")

    def test_a_penalty_or_insolvency_stayed_or_dropped_is_relief(self):
        for subject, text in (
            ("General Updates", "Bombay High Court stays proceedings relating to proposed penalty."),  # IIFL, 23 Dec 2026
            ("General Updates", "Stay on GST demand order received by First Games Technology"),
            ("Pendency of Litigation(s)/dispute(s) or the outcome impacting the Company", "Droping the demand of Rs. 5,90,00,108 by the GST authority"),
            ("General Updates", "Conclusion of GST proceedings with NIL demand, regarding the Show Cause Notice"),
            ("Updates", "Stay Order granted by the Supreme Court on Corporate Insolvency Resolution Process (CIRP) proceedings"),
            ("Corporate Insolvency Resolution Process", "the order passed by NCLAT setting aside the order of NCLT Ahmedabad"),
        ):
            with self.subTest(text=text):
                reading = read(subject, text)
                self.assertEqual((reading.category, reading.direction, reading.event), ("legal", 1, "ruling_for_company"))
        for text in ("High Court rejected the plea for stay of the GST demand", "Company sought stay on the penalty order", "levy of penalty; appeal for waiver of fine"):
            self.assertEqual(read("General Updates", text).direction, -1, text)

    def test_a_tax_demand_or_a_fraud_is_not_a_payment_default(self):
        subject = "Delay/default in the payment of fines/penalties/dues etc. to authority"
        self.assertEqual(read(subject, subject), Reading("legal", -1, "penalty"))  # ENDURANCE, 21 Dec 2026
        either = "Fraud/Default/Arrest"
        self.assertEqual(read(either, either).event, "governance_flag", "the subject names three things")
        self.assertEqual(read(either, "Fraud of BOSS SCAM").event, "fraud")
        self.assertEqual(read(either + "-XBRL", "Disclosure in relation to Default").event, "payment_default")
        reading = read("Updates", "status regarding default in payment of interest for the quarter ended 30 June 2026 with no default")
        self.assertEqual((reading.direction, reading.event), (0, None))

    def test_each_rule_names_its_event(self):
        cases = (
            (("Bagging/Receiving of orders/contracts", "an order worth Rs. 120 crore"), "order_win"),
            (("Updates", "Intimation of Further Delay In Commissioning Of The 9.9 MW Hybrid Power Project"), "project_delayed"),
            (("Updates", "Resumption of commercial production at the Hosur plant"), "operations_resumed"),
            (("Capacity addition", "setting up of new manufacturing unit at Bakrol"), "capacity_expansion"),
            (("Capacity addition", "Capacity addition"), "capacity_expansion"),  # Sambhv, 23 Dec 2026: due March 2029
            (("Commencement of commercial production/operations", ""), "capacity_added"),
            (("General Updates", "Commissioning of the expanded unit at Gorakhpur"), "capacity_added"),
            (("Updates", "receipt of final approval from USFDA for the ANDA"), "approval_granted"),
            (("Updates", "Launch of new product in the US market"), "launch"),
            (("Updates", "Fire incident at the plant"), "operations_disrupted"),
            (("Strikes/Lockouts/Disturbances", "Strike at the Pune plant"), "strike"),
            (("General Updates", "Resignation Of Statutory Auditor"), "auditor_resigned"),
            (("Defaults on Payment of Interest/Principal", "default in payment of interest on NCDs"), "payment_default"),
            (("Updates", "Board approved buyback of equity shares"), "buyback"),
            (("Bonus", "Recommendation of bonus issue"), "bonus"),
            (("Dividend", "Declaration of interim dividend"), "dividend"),
            (("Credit Rating", "CRISIL has upgraded the rating"), "rating_upgrade"),
            (("Credit Rating", "ICRA has downgraded the long term rating"), "rating_downgrade"),
            (("Credit Rating", "outlook revised to Negative"), "outlook_lowered"),
            (("Updates", "invocation of pledge on promoter shares"), "pledge_invoked"),
            (("Updates", "creation of Pledge of shares by the promoter"), "shares_pledged"),
            (("Updates", "USFDA issued a warning letter for the Halol facility"), "regulator_warning"),
            (("Updates", "Demand Notice received from Dy. Commissioner, State Tax"), "penalty"),
            (("Updates", "USFDA inspection concluded with zero observations"), "clean_inspection"),
            (("Resignation", "Resignation of Mr. X as Chief Financial Officer"), "cfo_resigned"),
            (("Resignation", "Resignation of Mr. Y as Managing Director"), "md_resigned"),
        )
        for (subject, summary), event in cases:
            with self.subTest(event):
                self.assertEqual(read(subject, summary).event, event)
                self.assertIn(event, EVENTS)

    def test_a_category_that_says_it_all_names_no_event(self):
        self.assertIsNone(read("Financial Result Updates", "Financial results for the quarter").event)
        self.assertIsNone(read("Analysts/Institutional Investor Meet/Con. Call Updates", "Schedule of analyst meet").event)

    def test_dashboard_names_every_event(self):
        source = (Path(__file__).resolve().parents[1] / "dashboard/lib/announcements.mjs").read_text()
        for event in EVENTS:
            self.assertTrue(f'{event}: "' in source, event)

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

    def __init__(self, universe=("AAA", "BBB"), stored=True):
        self.universe = dict.fromkeys(universe)
        self.written, self.pruned = [], []
        self.stored = stored

    def has_rows(self, table):
        assert table == "company_announcements"
        return self.stored

    def snapshot_companies(self):
        return self.universe

    def upsert_company_announcements(self, rows):
        self.written.extend(rows)
        return len(rows)

    def prune_company_announcements(self, before):
        self.pruned.append(before)

    def announcements_object(self, name="announcements"):
        return self.__dict__.setdefault("objects", {}).get(name)

    def recent_announcements(self, since, every=False):
        """The rows written, as the table returns them."""
        start = worker._instant(since)
        return [row for row in self.written if worker._instant(row["announced_at"]) >= start and (every or row["direction"])]

    def put_announcements_object(self, rows, name="announcements"):
        self.__dict__.setdefault("objects", {})[name] = rows
        return True

    def remove_live_objects(self, names):
        self.__dict__.setdefault("removed", []).extend(names)

    @property
    def object(self):
        return self.announcements_object()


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
        self.assertEqual((row["symbol"], row["category"], row["direction"], row["event"]), ("AAA", "orders", 1, "order_win"))
        self.assertEqual(row["summary"], "an order worth Rs. 120 crore")
        self.assertTrue(row["url"].startswith("https://"))
        self.assertEqual(len(repo.pruned), 1)

    def test_a_live_rating_or_dividend_waits_for_its_filing_to_be_read(self):
        records = [feed("AAA", "Credit Rating- Others", "Update on International Credit Ratings"),
                   feed("BBB", "Dividend", "Board declared an interim dividend")]
        rows = {row["symbol"]: row for row in worker.announcement_rows(records, since=self.NOW - pd.Timedelta(days=1), universe={"AAA", "BBB"})}
        self.assertEqual({symbol: (row["direction"], row["detail"]) for symbol, row in rows.items()}, {"AAA": (0, None), "BBB": (0, None)})
        backfilled = worker.announcement_rows(records, since=self.NOW - pd.Timedelta(days=1), universe={"AAA", "BBB"}, read_neutral=False)
        self.assertEqual([row["detail"] for row in backfilled], ["", ""], "the backfill's are not read")

    def test_an_empty_table_is_seeded_with_the_feeds_window_and_a_stored_one_takes_the_fresh_days(self):
        records = [
            feed("AAA", "Bagging/Receiving of orders/contracts", "an order worth Rs. 50 crore", at="11-Dec-2026 10:00:00"),
            feed("BBB", "Bagging/Receiving of orders/contracts", "an order worth Rs. 60 crore", at="01-Dec-2026 10:00:00"),
            feed("AAA", "Bagging/Receiving of orders/contracts", "an order worth Rs. 70 crore", at="20-Nov-2026 10:00:00"),
        ]
        empty = FakeRepo(stored=False)
        self.assertEqual(worker.record(empty, records, now=self.NOW), 2, "14 days: the 11 Dec and 1 Dec orders")
        self.assertEqual(sorted(row["symbol"] for row in empty.written), ["AAA", "BBB"])
        stored = FakeRepo(stored=True)
        self.assertEqual(worker.record(stored, records, now=self.NOW), 1, "2 days: the 11 Dec order alone")
        self.assertEqual(worker.FEED_DAYS, 14)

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


    def test_the_object_keeps_ninety_days_of_positive_and_negative_rows_newest_first(self):
        since = self.NOW - pd.Timedelta(days=worker.OBJECT_DAYS)
        kept = [
            {"symbol": "OLD", "seq_id": "o", "announced_at": "2026-09-01T00:00:00+00:00", "category": "orders", "direction": 1, "title": "x"},
            {"symbol": "BBB", "seq_id": "b", "announced_at": "2026-12-01T00:00:00+00:00", "category": "pledge", "direction": -1, "title": "y"},
        ]
        fresh = [
            {"symbol": "AAA", "seq_id": "a", "announced_at": "2026-12-12T10:00:00+05:30", "category": "orders", "direction": 1,
             "subject": "Bagging", "summary": "an order " * 40, "url": "https://nsearchives.nseindia.com/a.pdf"},
            {"symbol": "CCC", "seq_id": "c", "announced_at": "2026-12-12T09:00:00+05:30", "category": "results", "direction": 0,
             "subject": "Results", "summary": ""},
        ]
        rows = worker.merged_object(kept, fresh, since=since)
        self.assertEqual([row["symbol"] for row in rows], ["AAA", "BBB"])
        self.assertEqual(len(rows[0]["title"]), worker.TITLE_CHARS)
        self.assertEqual(rows[0]["url"], "https://nsearchives.nseindia.com/a.pdf")
        self.assertNotIn("summary", rows[0])

    def test_the_object_drops_an_id_that_is_its_link_and_still_counts_a_filing_once(self):
        link = "https://nsearchives.nseindia.com/a.pdf"
        kept = [{"symbol": "AAA", "seq_id": link, "announced_at": "2026-12-11T10:00:00+05:30", "category": "orders", "direction": 1, "url": link}]
        fresh = [{"symbol": "AAA", "seq_id": link, "announced_at": "2026-12-11T10:00:00+05:30", "category": "orders", "direction": 1,
                  "summary": "an order", "url": link}]
        (row,) = worker.merged_object(kept, fresh, since=self.NOW - pd.Timedelta(days=worker.OBJECT_DAYS))
        self.assertNotIn("seq_id", row)
        self.assertEqual(row["url"], link)

    def test_the_last_days_are_written_apart_for_home(self):
        rows = [{"symbol": symbol, "seq_id": symbol, "announced_at": (self.NOW - worker.timedelta(days=days)).isoformat(),
                 "category": "orders", "direction": 1, "event": "order_win", "summary": "x", "url": None}
                for symbol, days in (("NEW", 1), ("EDGE", 7), ("OLD", 9))]
        repo = FakeRepo()
        repo.announcements_object = lambda: rows
        self.assertEqual(worker.publish_object(repo, [], now=self.NOW), 3)
        self.assertEqual([row["symbol"] for row in repo.objects["announcements-week"]], ["NEW", "EDGE"])
        self.assertEqual(len(repo.objects["announcements"]), 3)

    def test_an_absent_object_is_rebuilt_from_the_table(self):
        class Stored(FakeRepo):
            def recent_announcements(self, since, every=False):
                rows = [{"symbol": "BBB", "seq_id": "b", "announced_at": "2026-12-01T00:00:00+00:00",
                         "category": "pledge", "direction": -1, "summary": "pledge created", "url": None}]
                neutral = [{"symbol": "CCC", "seq_id": "c", "announced_at": "2026-12-02T00:00:00+00:00",
                            "category": "results", "direction": 0, "summary": "results", "url": None}]
                return super().recent_announcements(since, every) + (rows + neutral if every else rows)

        repo = Stored()
        worker.record(repo, [feed("AAA", "Buyback", "Buyback of shares")], now=self.NOW)
        self.assertEqual([row["symbol"] for row in repo.object], ["AAA", "BBB"])
        self.assertEqual([row["symbol"] for row in repo.objects["announcements-day/2026-12-02"]], ["CCC"], "neutral rows in the day objects")

    def test_a_row_is_filed_on_its_india_date_and_drops_an_id_that_is_its_link(self):
        self.assertEqual(worker.day_of({"announced_at": "2026-12-11T20:00:00+00:00"}), "2026-12-12", "01:30 IST")
        stored = {"symbol": "AAA", "seq_id": "https://x/a.pdf", "announced_at": "2026-12-12T10:00:00+05:30", "category": "results",
                  "direction": 0, "summary": "s", "url": "https://x/a.pdf"}
        self.assertNotIn("seq_id", worker.day_row(stored))
        self.assertEqual(worker.day_row({**stored, "seq_id": "if:1"})["seq_id"], "if:1")

    def test_day_objects_fill_the_window_once_then_rebuild_only_the_days_a_run_touches(self):
        table = [
            {"symbol": "AAA", "seq_id": "a", "announced_at": "2026-12-12T10:00:00+05:30", "category": "orders", "direction": 1, "summary": "a", "url": None},
            {"symbol": "BBB", "seq_id": "b", "announced_at": "2026-12-12T09:00:00+05:30", "category": "results", "direction": 0, "summary": "b", "url": None},
            {"symbol": "CCC", "seq_id": "c", "announced_at": "2026-12-01T09:00:00+05:30", "category": "calls", "direction": 0, "summary": "c", "url": None},
        ]

        class Table(FakeRepo):
            asked = []

            def recent_announcements(self, since, every=False):
                self.asked.append((since, every))
                return [row for row in table if row["announced_at"] >= since]

        repo = Table()
        self.assertEqual(worker.publish_days(repo, [], now=self.NOW), 31, "an empty index: every day of the window")
        self.assertEqual(repo.asked, [("2026-11-12T00:00:00+05:30", True)])
        self.assertEqual([row["symbol"] for row in repo.objects["announcements-day/2026-12-12"]], ["AAA", "BBB"])
        self.assertEqual(repo.objects["announcements-day/2026-12-11"], [], "a quiet day is written empty, not left missing")
        self.assertEqual(len(repo.objects[worker.DAYS_INDEX]), 31)
        self.assertEqual(repo.objects[worker.DAYS_INDEX][0], {"day": "2026-12-12"})
        self.assertIn("announcements-all", repo.removed)

        repo.asked.clear()
        repo.objects[worker.DAYS_INDEX].append({"day": "2026-11-01"})  # past the window
        self.assertEqual(worker.publish_days(repo, table[:1], now=self.NOW), 1, "only the day the run's rows fall on")
        self.assertEqual(repo.asked, [("2026-12-12T00:00:00+05:30", True)])
        self.assertIn("announcements-day/2026-11-01", repo.removed)
        self.assertNotIn({"day": "2026-11-01"}, repo.objects[worker.DAYS_INDEX])

    def test_a_day_r2_refused_is_left_out_of_the_index_so_the_next_run_writes_it(self):
        class Refusing(FakeRepo):
            def put_announcements_object(self, rows, name="announcements"):
                return False if name == "announcements-day/2026-12-12" else super().put_announcements_object(rows, name)

        repo = Refusing()
        worker.publish_days(repo, [], now=self.NOW)
        self.assertNotIn({"day": "2026-12-12"}, repo.objects[worker.DAYS_INDEX])
        self.assertIn({"day": "2026-12-11"}, repo.objects[worker.DAYS_INDEX])


class BackfillTests(unittest.TestCase):
    NOW = pd.Timestamp("2026-12-12 12:00:00Z").to_pydatetime()

    def test_the_span_is_four_weeks_before_the_oldest_row_and_stops_at_retention(self):
        oldest = pd.Timestamp("2026-12-03 00:12:43+05:30").to_pydatetime()
        start, end = worker.backfill_span(oldest, now=self.NOW)
        self.assertEqual((start, end), (oldest - pd.Timedelta(weeks=4), oldest))
        floor = self.NOW - pd.Timedelta(days=worker.RETENTION_DAYS)
        self.assertEqual(worker.backfill_span(floor + pd.Timedelta(days=10), now=self.NOW)[0], floor, "never past retention")
        self.assertIsNone(worker.backfill_span(floor + pd.Timedelta(days=3), now=self.NOW), "within a long weekend of it: done")
        self.assertIsNone(worker.backfill_span(None, now=self.NOW), "an empty table is the run's own to seed")

    def test_rows_are_dated_by_their_broadcast_keyed_by_their_link_and_stop_at_the_oldest_stored(self):
        class Exchange:
            asked = []

            def announcements(self, index, from_date, to_date):
                self.asked.append((index, from_date.date().isoformat(), to_date.date().isoformat()))
                if index != "equities":
                    return []
                api = [
                    feed("AAA", "Bagging/Receiving of orders/contracts", "an order worth Rs. 80 crore", at="20-Nov-2026 10:00:00"),
                    feed("BBB", "Bagging/Receiving of orders/contracts", "an order worth Rs. 90 crore", at="03-Dec-2026 09:00:00"),  # after the oldest
                    feed("AAA", "Press Release", "a press release titled \"receipt of large customer order\"", at="21-Nov-2026 10:00:00"),
                ]
                return [{**record, "seq_id": "106852956"} for record in api]  # the API's own number, not the link

        class Stored(FakeRepo):
            def oldest_announcement(self):
                return "2026-12-03T00:12:43+05:30"

        repo, exchange = Stored(), Exchange()
        self.assertEqual(worker.backfill(repo, exchange, now=self.NOW, pause=0), 2)
        row, other = sorted(repo.written, key=lambda r: r["announced_at"])
        self.assertEqual((other["category"], other["detail"]), ("other", ""), "a backfilled 'other' row is not read again by a model")
        self.assertEqual(row["announced_at"], "2026-11-20T10:00:00+05:30", "the filing's time, not the run's")
        self.assertEqual(row["seq_id"], row["url"])
        self.assertEqual(exchange.asked[:2], [("equities", "2026-11-05", "2026-11-12"), ("sme", "2026-11-05", "2026-11-12")])
        self.assertEqual(exchange.asked[-2][2], "2026-12-03")
        self.assertIn("announcements-day/2026-11-20", repo.objects, "the backfilled day is redrawn")
        self.assertEqual([r["symbol"] for r in repo.objects["announcements"]], ["AAA"])

    def test_a_table_back_to_retention_reads_nothing(self):
        class Done(FakeRepo):
            def oldest_announcement(self):
                return "2026-06-16T09:00:00+05:30"

        self.assertEqual(worker.backfill(Done(), None, now=self.NOW, pause=0), 0)


class D1Tests(unittest.TestCase):
    """The worker against the hand-laid D1 table, through the repository's D1 session."""

    NOW = WorkerTests.NOW

    def repo(self):
        import json
        import sqlite3

        from storage.d1_backend import D1Session
        from storage.dashboard_repository import DashboardRepository

        db = sqlite3.connect(":memory:")
        db.executescript((Path(__file__).resolve().parents[1] / "storage/d1/company_announcements.sql").read_text())

        def execute(table, sql, args):
            before = db.total_changes
            cursor = db.execute(sql, args)
            columns = [c[0] for c in cursor.description or ()]
            rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
            db.commit()
            return rows, db.total_changes - before

        class Store:
            objects = {}

            def put(self, path, body, content_type):
                self.objects[path] = body

            def get(self, path):
                return self.objects.get(path)

            def remove(self, paths):
                for path in paths:
                    self.objects.pop(path, None)

        repo = DashboardRepository("https://example.supabase.co", "key", market="NSE")
        repo.session = D1Session(execute)
        repo._r2 = Store()
        repo.snapshot_companies = lambda: {"AAA": None, "BBB": None}
        return repo, db, json

    def test_rows_are_written_once_pruned_and_published(self):
        repo, db, json = self.repo()
        db.execute("insert into company_announcements (market, symbol, seq_id, announced_at, category, direction, event, subject, summary, url, classifier_version) "
                   "values ('NSE','BBB','old','2026-01-01T00:00:00+05:30','orders',1,null,'s','t',null,1)")
        records = [
            feed("AAA", "Bagging/Receiving of orders/contracts", "an order worth Rs. 120 crore"),
            feed("BBB", "Updates", "Resignation of statutory auditor"),
            feed("AAA", "Financial Result Updates", "Financial results for the quarter"),
        ]
        self.assertEqual(worker.record(repo, records, now=self.NOW), 3)
        self.assertEqual(worker.record(repo, records, now=self.NOW), 3)  # sent again, written once
        stored = db.execute("select symbol, category, direction from company_announcements order by symbol, category").fetchall()
        self.assertEqual(stored, [("AAA", "orders", 1), ("AAA", "results", 0), ("BBB", "governance", -1)])
        rows = json.loads(repo._r2.objects["live/NSE/announcements.json"])["rows"]
        self.assertEqual(sorted((row["symbol"], row["direction"]) for row in rows), [("AAA", 1), ("BBB", -1)])
        today = json.loads(repo._r2.objects["live/NSE/announcements-day/2026-12-12.json"])["rows"]
        self.assertEqual(sorted((row["symbol"], row["direction"]) for row in today), [("AAA", 0), ("AAA", 1), ("BBB", -1)])
        self.assertNotIn("live/NSE/announcements-all.json", repo._r2.objects, "the 30-day object is removed")
        self.assertEqual(repo.oldest_announcement(), "2026-12-12T10:00:00+05:30", "where the backfill resumes, after the prune")

    def test_the_feed_read_again_does_not_replace_a_line_in_the_object(self):
        repo, db, json = self.repo()
        filing = feed("AAA", "Bagging/Receiving of orders/contracts", "an order")
        worker.record(repo, [filing], now=self.NOW)
        (pending,) = repo.announcements_to_describe(12)
        described = {**pending, "detail": "₹2.58 cr · drill pipe connectors", "value_cr": 2.58}
        repo.describe_company_announcements([described])
        worker.publish_object(repo, [described], now=self.NOW)
        worker.record(repo, [filing], now=self.NOW)  # the next run reads the same feed
        (row,) = json.loads(repo._r2.objects["live/NSE/announcements.json"])["rows"]
        self.assertEqual((row["title"], row["value"]), ("₹2.58 cr · drill pipe connectors", 2.58))

    def test_a_line_is_stored_once_on_a_stored_row_and_carried_into_the_objects(self):
        repo, db, json = self.repo()
        worker.record(repo, [feed("AAA", "Bagging/Receiving of orders/contracts", "an order")], now=self.NOW)
        worker.record(repo, [feed("AAA", "Financial Result Updates", "Financial results"),
                             feed("BBB", "Press Release", "a press release titled \"receipt of large customer order\"")], now=self.NOW)
        waiting = repo.announcements_to_describe(12)
        self.assertEqual(sorted(row["symbol"] for row in waiting), ["AAA", "BBB"], "a results filing is not asked; an 'other' one is read again")
        pending = next(row for row in waiting if row["symbol"] == "AAA")
        repo.describe_company_announcements([{**next(row for row in waiting if row["symbol"] == "BBB"), "detail": ""}])
        self.assertEqual(repo.announcements_to_describe(12, since="2026-12-12T09:00:00+05:30"), [pending], "a recent row")
        self.assertEqual(repo.announcements_to_describe(12, since="2026-12-13T00:00:00+05:30"), [], "none since")
        repo.describe_company_announcements([{**pending, "detail": "₹2.58 cr · drill pipe connectors", "value_cr": 2.58}])
        self.assertEqual(repo.announcements_to_describe(12), [], "described once")
        plan = db.execute("EXPLAIN QUERY PLAN SELECT seq_id FROM company_announcements WHERE detail IS NULL AND market = 'NSE' "
                          "ORDER BY announced_at DESC LIMIT 12").fetchall()
        self.assertIn("company_announcements_undescribed_idx", str(plan), "a run reads only the rows waiting")
        self.assertEqual(db.execute("select count(*), max(detail) from company_announcements").fetchone(), (3, "₹2.58 cr · drill pipe connectors"))
        worker.publish_days(repo, [pending], now=self.NOW)
        today = json.loads(repo._r2.objects["live/NSE/announcements-day/2026-12-12.json"])["rows"]
        self.assertIn("₹2.58 cr · drill pipe connectors", [r["title"] for r in today if r["symbol"] == "AAA"])

    def test_the_bell_reads_the_week_of_positive_and_negative_rows(self):
        repo, db, _ = self.repo()
        worker.record(repo, [feed("AAA", "Bagging/Receiving of orders/contracts", "an order"),
                             feed("BBB", "Financial Result Updates", "Financial results")], now=self.NOW)
        rows = repo.recent_announcements("2026-12-05T00:00:00+00:00")
        self.assertEqual([(row["symbol"], row["direction"]) for row in rows], [("AAA", 1)])


class WorkflowTests(unittest.TestCase):
    def test_every_step_that_touches_the_table_routes_it_to_d1(self):
        import yaml

        from storage.d1_layout import HAND_LAID, TABLES

        self.assertEqual(TABLES["company_announcements"], "evidence")
        self.assertIn("company_announcements", HAND_LAID)
        root = Path(__file__).resolve().parents[1]
        steps = [
            (path.name, step)
            for path in sorted((root / ".github/workflows").glob("*.yml"))
            for job in (yaml.safe_load(path.read_text()).get("jobs") or {}).values()
            for step in job.get("steps") or []
            if any(f"workers.{name}" in str(step.get("run", "")) for name in ("upcoming_events", "market_events", "announcements", "announcement_details"))
        ]
        self.assertGreaterEqual(len(steps), 4)
        for name, step in steps:
            with self.subTest(workflow=name, step=step.get("name")):
                env = step.get("env") or {}
                self.assertIn("company_announcements", str(env.get("TABLE_BACKEND_D1", "")).split(","))


if __name__ == "__main__":
    unittest.main()


class MergedObjectTests(unittest.TestCase):
    def test_a_row_read_again_as_neutral_leaves_the_object(self):
        since = pd.Timestamp("2026-12-01T00:00:00Z").to_pydatetime()
        kept = {"symbol": "AAA", "seq_id": "https://x/a.pdf", "url": "https://x/a.pdf", "announced_at": "2026-12-14T10:00:00+05:30",
                "category": "approvals", "direction": 1, "event": "approval_granted", "title": "Security cover certificate"}
        self.assertEqual(len(worker.merged_object([kept], [], since=since)), 1)
        self.assertEqual(worker.merged_object([kept], [{**kept, "category": "other", "direction": 0, "event": None}], since=since), [])


class ModelLabelTests(unittest.TestCase):
    def test_a_model_names_only_known_events_each_with_a_category_an_impact_and_a_meaning(self):
        for event, (category, direction, meaning) in MODEL_LABELS.items():
            with self.subTest(event=event):
                self.assertIn(event, EVENTS)
                self.assertIn(category, CATEGORY_IDS)
                self.assertIn(direction, (1, 0, -1))
                self.assertTrue(meaning)
        self.assertLessEqual(HEADING_EVENTS, set(MODEL_LABELS))

    def test_the_rules_and_the_model_give_an_event_one_category_and_impact(self):
        for subject, summary in (("Bagging/Receiving of orders/contracts", ""), ("Capacity addition", "a new plant"), ("Updates", "Fire incident at the plant"),
                                 ("General Updates", "Resignation Of Statutory Auditor"), ("Updates", "Demand Notice received from State Tax"),
                                 ("Resignation", "Resignation of Mr. X as Chief Financial Officer"), ("Updates", "receipt of final approval from USFDA for the ANDA")):
            reading = read(subject, summary)
            self.assertEqual((reading.category, reading.direction), MODEL_LABELS[reading.event][:2], reading.event)

    def test_the_known_labels_name_real_events(self):
        for filing in json.loads((Path(__file__).parent / "fixtures/announcements/known_labels.json").read_text()):
            self.assertLessEqual(set(filing["truth"]), {*MODEL_LABELS, "none"}, filing["url"])


class OnceEachTests(unittest.TestCase):
    """A filing NSE received twice is one row; kept equal to onceEach in dashboard/lib/announcements.test.mjs."""

    def row(self, url, at, *, event="order_win", value=None, symbol="UNIDT"):
        return {"symbol": symbol, "url": url, "announced_at": at, "event": event, "direction": 1, "title": url,
                **({"value": value} if value is not None else {})}

    def test_one_company_event_and_day_is_one_filing_unless_the_figures_differ(self):
        rows = [
            self.row("a", "2026-12-12T17:05:00+05:30"),  # the plain filing, no figure read
            self.row("b", "2026-12-12T17:06:00+05:30", value=2.58),  # its Sub-para 4-Para B twin
            self.row("c", "2026-12-12T18:00:00+05:30", value=40.0),  # another order that day
            self.row("d", "2026-12-07T10:00:00+05:30"),
            self.row("e", "2026-12-07T10:01:00+05:30"),
            self.row("f", "2026-12-12T17:05:00+05:30", event=None),  # no event: never merged
            self.row("g", "2026-12-12T17:07:00+05:30", event="cfo_resigned"),
            self.row("h", "2026-12-12T17:05:00+05:30", symbol="BHEL"),
        ]
        kept = [row["url"] for row in worker.once_each(rows)]
        self.assertEqual(sorted(kept), ["b", "c", "d", "f", "g", "h"])
        self.assertEqual(kept[0], "c", "newest first")

    def test_an_india_date_not_a_utc_one(self):
        rows = [self.row("a", "2026-12-12T23:30:00+05:30"), self.row("b", "2026-12-12T18:30:00+00:00")]  # 13 Dec in India
        self.assertEqual(len(worker.once_each(rows)), 2)

    def test_figures_within_one_percent_are_one_filings(self):
        patel = [self.row("a", "2026-12-11T09:26:00+05:30", value=4534.0), self.row("b", "2026-12-11T17:52:00+05:30", value=4534.08)]
        self.assertEqual([row["url"] for row in worker.once_each(patel)], ["a"], "the first filed")
        two = [self.row("a", "2026-12-11T09:26:00+05:30", value=100.0), self.row("b", "2026-12-11T17:52:00+05:30", value=102.0)]
        self.assertEqual(len(worker.once_each(two)), 2)

    def test_first_filed_keeps_the_first_whatever_it_states(self):
        rows = [self.row("a", "2026-12-12T17:05:00+05:30"), self.row("b", "2026-12-12T17:06:00+05:30", value=2.58)]
        self.assertEqual([row["url"] for row in worker.once_each(rows, first_filed=True)], ["a"])

    def test_a_form_opens_the_one_pdf_filed_with_it(self):
        form, pdf = "https://x/xbrl/f.xml", "https://x/f.pdf"
        rows = [self.row(pdf, "2026-12-12T17:05:00+05:30"), self.row(form, "2026-12-12T17:06:00+05:30", value=2.58)]
        (kept,) = worker.once_each(rows)
        self.assertEqual((kept["url"], kept["seq_id"]), (pdf, form), "the PDF's link; still the form's row")
        self.assertEqual(worker.once_each([kept, rows[0]])[0]["url"], pdf, "the object merged again")
        meet = [{**self.row(url, "2026-12-12T17:05:00+05:30", event=None), "category": "calls"} for url in (pdf, form)]
        self.assertEqual([row["url"] for row in worker.once_each(meet)], [pdf, pdf], "two rows with no event, one document")

    def test_a_form_keeps_its_link_when_its_pdf_cannot_be_told(self):
        form, at = "https://x/xbrl/f.xml", "2026-12-12T17:06:00+05:30"
        for others in ([self.row("https://x/a.pdf", at, value=207.0)],  # another figure: another order
                       [self.row("https://x/a.pdf", at, value=5.0), self.row("https://x/b.pdf", at, value=9.0)],
                       [self.row("https://x/a.pdf", "2026-12-11T17:06:00+05:30")]):
            kept = worker.once_each([self.row(form, at, value=23.0), *others])
            self.assertIn(form, [row["url"] for row in kept])
        rest = [{**self.row(url, at, event=None), "category": "other"} for url in ("https://x/a.pdf", form)]
        self.assertIn(form, [row["url"] for row in worker.once_each(rest)], '"other" is any subject')

    def test_a_debt_segment_copy_of_an_equity_filing_is_shown_once(self):
        debt = "https://nsearchives.nseindia.in/content/debt/WDM/CANBK_16122026125323_crisilratings.pdf"
        equity = "https://nsearchives.nseindia.in/corporate/CANBK_16122026125526_crisilratings.pdf"
        rows = [self.row(debt, "2026-12-16T12:53:31+05:30", symbol="CANBK", event=None),
                self.row(equity, "2026-12-16T12:55:44+05:30", symbol="CANBK", event=None)]
        self.assertEqual([row["url"] for row in worker.once_each(rows)], [equity])
        other = "https://nsearchives.nseindia.in/content/debt/WDM/CANBK_16122026130000_interestpayment.pdf"
        self.assertEqual(len(worker.once_each([*rows, self.row(other, "2026-12-16T13:00:00+05:30", symbol="CANBK", event=None)])), 2,
                         "a debt filing of its own stays")
