"""Growth filings: a form read by code, a model's answer checked against the page, and the worker that keeps both."""

import unittest
from datetime import UTC, datetime
from unittest import mock

from sentiment import growth_filings as question
from sentiment.growth_items import STAGES, checked, confirmed, money, months, percent, printed, read_form, size, when
from sentiment.llm_provider import Provider
from sentiment.outlook import ExtractionError
from storage.d1_layout import SCHEMA_DIR
from storage.dashboard_repository import DashboardRepository
from tests.test_d1_transcripts import sqlite_session
from workers import growth_filings as worker

FILED = "2026-12-18T10:00:00+05:30"


def form(*fields):
    """NSE's structured form with these fields, in this order."""
    return "<xbrli:xbrl>" + "".join(f'<in-capmkt:{name} contextRef="OneD">{value}</in-capmkt:{name}>' for name, value in fields) + "</xbrli:xbrl>"


def figure(item, field):
    return item[field]["low"], item[field]["high"], item[field]["unit"]


class FigureTests(unittest.TestCase):
    def test_a_size_is_its_first_quantity_and_its_unit(self):
        for text, expected in (
            ("30 mtpa – by way of 4 greenfield locations with an aggregate capacity of 12.6 mtpa", (30e6, 30e6, "tonnes/annum")),
            ("70,419 sq. ft.", (70419, 70419, "sq ft")), ("10,000-pallet facility", (10000, 10000, "pallet facility")),
            ("340 to 350 lakhs tyres per annum (Approx)", (34e6, 35e6, "tyres/annum")), ("145280 desks", (145280, 145280, "desks")),
            ("5% - 6% (approx.)", (5, 6, "%")), ("5,25,000 MTPA", (525_000, 525_000, "tonnes/annum")), ("7.5 MT", (7.5e6, 7.5e6, "tonnes")), ("INR 150 Crore Manufacturing capacity", (1.5e9, 1.5e9, "INR")), ("Approximately INR 50 crore of additional output", (5e8, 5e8, "INR")), ("72,000 metric tons boards per annum", (72_000, 72_000, "tonnes/annum")), ("5,300 Square Feet approximately", (5300, 5300, "sq ft")), ("208000 MTPA", (208_000, 208_000, "tonnes/annum")),
        ):
            with self.subTest(text=text):
                found = size(text)
                self.assertEqual((found["low"], found["high"], found["unit"]), expected)
        for nothing in ("Not Applicable", "NA", "-", "0", "Nil", "a new plant", ""):
            self.assertIsNone(size(nothing), nothing)

    def test_money_keeps_its_own_currency(self):
        for text, expected in (
            ("INR 3400 Crores", (34e9, "INR")), ("Rs. 111,52,18,251 (Rupees One Hundred ...)", (1115218251, "INR")), ("12.53 Crore", (125.3e6, "INR")),
            ("Expected Annual Revenue: ~INR 47.00 crore", (470e6, "INR")), ("€ 1.25 billion", (1.25e9, "EUR")), ("USD 7,500, in cash", (7500, "USD")),
            ("AED 2.5 million", (2.5e6, "AED")), ("AUD 16,94,000, the last tranche", (1694000, "AUD")), ("£1.2 million", (1.2e6, "GBP")), ("USD 145+ Million", (145e6, "USD")), ("₹100+ Crores", (1e9, "INR")), ("Euro 31,273,000 (as per Audited ...)", (31273000, "EUR")),
        ):
            with self.subTest(text=text):
                found = money(text)
                self.assertEqual((found["low"], found["unit"]), expected)
        self.assertIsNone(money("Not ascertainable as depends on the future cargo"))

    def test_a_length_and_a_day(self):
        self.assertEqual([months(text) for text in ("5 years", "18 (eighteen) months", "2 years and 6 months", "Two Years", "within a year", "March 2027")],
                         [60, 18, 30, 24, 12, None])
        for text, expected in (
            ("The new capacity will be commissioned in phases between FY29 and FY31", {"by": "2031-03-31"}),
            ("The start of production is envisaged in Q1 of financial year 2027-28.", {"by": "2027-06-30"}),
            ("BY DECEMBER 2026 END", {"by": "2026-12-31"}), ("by 30th June, 2027", {"by": "2027-06-30"}), ("June 2026 to August 2026", {"by": "2026-08-31"}), ("31.03.2027", {"by": "2027-03-31"}),
            ("January 31, 2027 or such later date as agreed", {"by": "2027-01-31"}), ("second half of FY28", {"by": "2028-03-31"}),
            ("3 years, up to 31 March 2029", {"by": "2029-03-31"}), ("in CY27", {"by": "2027-12-31"}), ("Delivery to be completed by July 18,2027", {"by": "2027-07-18"}), ("18th July,2027", {"by": "2027-07-18"}), ("during 2027", {"by": "2027-03-31"}), ("Not Applicable", {}), ("in due course", {}),
        ):
            with self.subTest(text=text):
                self.assertEqual(when(text, FILED), expected)

    def test_a_length_alone_runs_from_the_filing_and_from_a_day_where_one_is_given(self):
        self.assertEqual(when("within 12 months of the PPA", FILED), {"by": "2027-12-18"})
        self.assertEqual(when("within 12 months of the PPA"), {})
        # RPP Infra: "30 months ... the scheduled date of commencement is 02.04.2027" ended the day it began.
        self.assertEqual(when("30 months from commencement. The scheduled date of commencement is 02.04.2027", FILED),
                         {"from": "2027-04-02", "by": "2029-10-01"})


class FormTests(unittest.TestCase):
    def test_a_capacity_form_gives_today_and_what_is_added(self):
        [item] = read_form(form(("ExistingCapacityOfProjectOrPlant", "210.1 mtpa"), ("ExistingCapacityUtilizationByProjectOrPlant", "75.7% during H1FY27"),
                                ("ProposedCapacityAdditionInProjectOrPlant", "30 mtpa – by way of 4 greenfield locations"),
                                ("PeriodWithinWhichCapacityIsToBeAdded", "in phases between FY29 and FY31"),
                                ("InvestmentRequiredForProposedCapacityAddition", "137790000000")), FILED)
        self.assertEqual((item["kind"], item["stage"], item["due"]["by"]), ("capacity", "planned", "2031-03-31"))
        self.assertEqual([figure(item, field)[0] for field in ("today", "adds", "used", "amount")], [210.1e6, 30e6, 75.7, 137.79e9])

    def test_capacity_still_being_built_is_not_todays_and_a_share_more_is_a_share_of_it(self):
        planned = ("ProposedCapacityAdditionInProjectOrPlant", "10 Beds")
        [item] = read_form(form(("ExistingCapacityOfProjectOrPlant", "two upcoming hospitals, one of 30 beds, are yet to commence"), planned), FILED)
        self.assertNotIn("today", item)
        self.assertEqual(item["held"], {"today": "not running yet"})
        [item] = read_form(form(("ExistingCapacityOfProjectOrPlant", "340 to 350 lakhs tyres per annum"), ("ProposedCapacityAdditionInProjectOrPlant", "5% - 6%")), FILED)
        self.assertEqual(figure(item, "adds"), (1.7e6, 2.1e6, "tyres/annum"))

    def order(self, amount, words, **more):
        fields = {"NameOfTheEntityAwardingTheOrdersOrContracts": "A Customer", "NatureOfOrdersOrContracts": "Supply", "AmountOfTheOrdersOrContracts": amount,
                  "BroadConsiderationForTheOrdersOrContracts": words, **more}
        [item] = read_form(form(*fields.items()), FILED)
        return item

    def test_an_orders_sum_is_what_its_words_say_the_field_only_fills_a_gap(self):
        self.assertEqual(figure(self.order("34400900000", "INR 3400 Crores"), "amount")[0], 34e9)
        self.assertEqual(figure(self.order("12.53", "12.53 Crore"), "amount")[0], 125.3e6)
        self.assertEqual(figure(self.order("950000000", "Not disclosed"), "amount")[0], 950e6)
        fifteen_times = self.order("14250000000", "Rs. 95 crore")
        self.assertEqual(figure(fifteen_times, "amount")[0], 950e6)
        self.assertIn("field", fifteen_times["held"])
        typed_in_crore = self.order("12.53", "As per the contract")
        self.assertNotIn("amount", typed_in_crore)
        self.assertIn("amount", typed_in_crore["held"])

    def test_a_years_revenue_is_not_the_contracts(self):
        item = self.order("11750000000", "Expected Annual Revenue: ~INR 47.00 crore", TimePeriodByWhichTheOrdersOrContractsIsToBeExecuted="25 years")
        self.assertEqual([figure(item, field)[0] for field in ("amount", "yearly")], [11.75e9, 470e6])
        self.assertEqual(item["lasts"]["months"], 300)
        both = self.order("470000000", "Annual fixed charge of Rs. 47 crore")
        self.assertNotIn("amount", both)
        self.assertEqual(figure(both, "yearly")[0], 470e6)

    def test_the_lowest_bidder_has_no_order_yet(self):
        remarks = "RemarksForWebsiteDisseminationForAwarding"
        self.assertEqual(self.order("316609905", "Rs. 31.66 Crores", **{remarks: "The Company is the lowest bidder"})["stage"], "lowest_bidder")
        self.assertEqual(self.order("316609905", "Rs. 31.66 Crores", **{remarks: "Letter of Award received"})["stage"], "awarded")
        self.assertEqual(self.order("316609905", "Rs. 31.66 Crores")["stage"], "signed")

    def acquisition(self, before, after, **more):
        fields = [("NameOfTheTargetEntity", "Target Ltd"), ("ExistingPercentageOfShareholdingHeldByAcquirer", before), ("PercentageOfControlAcquired", after),
                  ("CostOfAcquisitionOrThePriceAtWhichTheSharesAreAcquired", "121100000"), ("DescriptionOfFinancialYear", "2024-2025"), ("Turnover", "161000000"),
                  ("DescriptionOfFinancialYear", "2025-2026"), ("Turnover", "318000000"), *more.items()]
        [item] = read_form(form(*fields), FILED)
        return item

    def test_a_business_bought_brings_its_latest_years_sales(self):
        item = self.acquisition("0.49", "0.99", IndicativeTimePeriodForCompletionOfTheAcquisition="January 31, 2027 or such later date")
        self.assertEqual((figure(item, "sales")[0], item["sales"]["year"], item["owned"], item["stage"]), (318e6, "2025-2026", [49, 99], "agreed"))
        self.assertNotIn("inside", item)
        done = self.acquisition("0", "0.5", IndicativeTimePeriodForCompletionOfTheAcquisition="10-12-2026")
        self.assertEqual(done["stage"], "completed")

    def test_money_put_into_its_own_subsidiary_buys_no_business(self):
        self.assertTrue(self.acquisition("1", "1")["inside"])

    def test_an_update_says_the_deal_closed_or_slipped_and_which_filing_it_is_of(self):
        update = (("UpdateForTheEvent", "Acquisition (including agreement to acquire)"), ("DateOfInitialAnnouncement", "2026-06-30"))
        [late] = read_form(form(*update, ("RevisedDate", "2027-06-30")), FILED)
        self.assertEqual((late["stage"], late["due"]["by"], late["earlier"]), ("delayed", "2027-06-30", "2026-06-30"))
        [closed] = read_form(form(*update, ("TransactionCompleted", "Yes"), ("DateOfTransactionCompleted", "2026-12-24")), FILED)
        self.assertEqual((closed["stage"], closed["due"]["by"]), ("completed", "2026-12-24"))

    def test_a_form_that_does_not_say_who_ordered_from_whom_is_left_to_the_reader(self):
        self.assertIsNone(read_form(form(("NameOfTheEntityToWhichOrdersOrContractsIsAwarded", "ONGC"), ("AmountOfTheOrdersOrContracts", "76309876")), FILED))
        self.assertIsNone(read_form(form(("TypeOfAgreement", "Others")), FILED))

    def test_a_pdf_repeats_its_form_only_where_it_prints_the_same_sums(self):
        items = [self.order("34400900000", "INR 3400 Crores")]
        self.assertTrue(confirmed(items, "an export order of Rs. 3,400 crore to be executed over 5 years"))
        self.assertFalse(confirmed(items, "an export order of Rs. 340 crore"))
        self.assertFalse(confirmed([self.order("", "Confidential")], "an order"), "nothing to compare is nothing confirmed")
        self.assertFalse(confirmed([self.order("14250000000", "Rs. 95 crore")], "Rs. 95 crore"), "a form at odds with itself is no proof")


class AnswerTests(unittest.TestCase):
    TEXT = ("The Company received a Letter of Award from SECI for storage service from a 324 MW plant for 40 Years. Supply shall commence within 36 months. "
            "Total Annual Fixed Charge for 324 MW Capacity – ₹351.3 crore. A 250-bed hospital. 15% stake.")

    def answer(self, **fields):
        return {**dict.fromkeys(question._COPIED, ""), "kind": "order", "stage": "awarded", "what": "Storage service", "who": "SECI", "own_group": False,
                "purpose": "new_sales", **fields}

    def test_what_the_filing_prints_is_kept_and_converted(self):
        [item] = checked([self.answer(yearly="₹351.3 crore", lasts="40 Years", due="within 36 months", adds="324 MW")], self.TEXT, "2026-07-18")
        self.assertEqual((figure(item, "yearly")[0], item["lasts"]["months"], item["due"]["by"], figure(item, "adds")), (3.513e9, 480, "2029-07-17", (324, 324, "mw")))
        self.assertEqual((item["stage"], item["purpose"]), ("awarded", "new_sales"))
        self.assertNotIn("held", item)

    def test_what_it_does_not_print_is_held(self):
        [item] = checked([self.answer(amount="₹14,052 crore", adds="3,240 MW")], self.TEXT, "2026-07-18")
        self.assertEqual(item["held"], {"amount": "not in the filing", "adds": "not in the filing"})
        self.assertFalse({"amount", "adds"} & set(item))

    def test_a_figure_is_found_whole_with_the_word_it_counts(self):
        self.assertTrue(printed("250 beds", self.TEXT))
        for wrong in ("50 beds", "5% stake", "51.3 crore", "250 rooms", "35 crore", "4 years", ""):
            self.assertFalse(printed(wrong, self.TEXT), wrong)

    def test_the_words_around_a_figure_may_differ_the_figure_may_not(self):
        text = ("an order valued at Rs. 100.53 Crores (lncl. GST); award of Rs. 10,27,28,092/- (Ten Crore ...) excluding GST; a new seven-year agreement; "
                "Clinkerisation Capacity of 3.3 MTPA and Cement Grinding Capacity of 1.1 MTPA")
        for right in ("Rs. 100.53 Crores (Incl. GST)", "Rs. 10,27,28,092 excluding GST", "seven years", "3.3 MTPA clinker, 1.1 MTPA cement"):
            self.assertTrue(printed(right, text), right)
        for wrong in ("Rs. 100.5 Crores", "Rs. 0.53 Crores", "Rs. 27,28,092", "Rs. 10,27,28,093", "six years", "3.3 MTPA clinker, 2.1 MTPA cement", "excluding GST of some kind"):
            self.assertFalse(printed(wrong, text), wrong)

    def test_a_year_of_it_given_as_the_whole_too_is_the_years(self):
        [item] = checked([self.answer(amount="₹351.3 crore", yearly="₹351.3 crore")], self.TEXT, "2026-07-18")
        self.assertNotIn("amount", item)

    def test_a_subsidiarys_plant_is_growth_a_deal_with_it_is_not(self):
        items = checked([self.answer(kind=kind, own_group=True) for kind in ("capacity", "acquisition")], self.TEXT, "2026-07-18")
        self.assertEqual([item.get("inside") for item in items], [None, True])

    def test_a_size_before_and_after_gives_what_is_added(self):
        text = "enhanced the capacity of the melting shop from 5,25,000 MTPA to 5,75,000 MTPA"
        [item] = checked([self.answer(kind="capacity", stage="started", today="5,25,000 MTPA", becomes="5,75,000 MTPA")], text, "2026-10-28")
        self.assertEqual([figure(item, field)[0] for field in ("today", "adds", "becomes")], [525_000, 50_000, 575_000])

    def test_a_kind_or_stage_not_known_is_never_kept(self):
        self.assertEqual(checked([self.answer(kind="merger"), "nonsense", None], self.TEXT, "2026-07-18"), [])
        self.assertNotIn("stage", checked([self.answer(stage="started")], self.TEXT, "2026-07-18")[0])
        self.assertEqual(checked(None, self.TEXT, "2026-07-18"), [])

    def test_a_share_is_read_with_its_range(self):
        self.assertEqual([(found["low"], found["high"]) for found in map(percent, ("75.7% during H1FY27", "90% to 95% approximately"))], [(75.7, 75.7), (90, 95)])


class QuestionTests(unittest.TestCase):
    PROVIDER = Provider("openrouter", "url", "key", "model:free")

    def ask(self, request, asked, reply):
        with mock.patch.object(question, "_post", return_value=(reply, {})) as post:
            answer, _ = request(None, self.PROVIDER, asked)
        self.assertEqual(post.call_args.kwargs["retries"], 0, "a full pool is passed over, not waited for")
        return answer

    def test_headings_are_counted_so_a_reply_that_stopped_early_is_no_answer(self):
        asked = question.Headings(("ABC: New plant", "DEF: Loss of share certificate"))
        self.assertEqual(self.ask(question.request_headings, asked, {"open": [1, 9, "x"], "seen": 2}), {0})
        with self.assertRaises(ExtractionError):
            self.ask(question.request_headings, asked, {"open": [], "seen": 1})

    def test_a_reply_with_no_list_is_a_failure_not_an_empty_filing(self):
        filing = question.Filing("ABC", FILED, "Order", "text")
        self.assertEqual(self.ask(question.request_items, filing, {"items": []}), [])
        with self.assertRaises(ExtractionError):
            self.ask(question.request_items, filing, {})

    def test_the_question_names_every_kind_and_stage(self):
        for kind, stages in STAGES.items():
            for word in (f"- {kind}:", *stages):
                self.assertIn(word, question.PROMPT)


class Models:
    """The free models: what they say to a filing or to headings, or None while every pool is full."""

    def __init__(self, items=(), worth=(), busy=False):
        self.items, self.worth, self.busy, self.heard, self.asked = list(items), set(worth), busy, [], 0

    def answer(self, asked, but, pay):
        assert pay is False, "nothing is ever paid for"
        self.heard.append(asked)
        self.asked += 1
        return None if self.busy else ("free", self.worth if isinstance(asked, question.Headings) else self.items)


class WorkerTests(unittest.TestCase):
    NOW = datetime(2026, 12, 30, 6, tzinfo=UTC)
    ORDER = {"kind": "order", "what": "An order"}

    def setUp(self):
        schema = "".join((SCHEMA_DIR / f"{table}.sql").read_text() for table in ("growth_filings", "company_announcements"))
        session, self.db = sqlite_session(schema)
        self.repo = DashboardRepository("https://example.test", "key", market="NSE")
        self.repo.session = session

    def announced(self, *rows):
        self.repo.upsert_company_announcements([{
            "symbol": symbol, "seq_id": url, "announced_at": at, "category": category, "direction": 0, "event": None, "subject": "s", "summary": heading,
            "url": url, "classifier_version": 6, "detail": ""} for symbol, url, at, category, heading in rows])

    def run_once(self, models, texts=None, **options):
        def fetch(url):
            text = (texts or {}).get(url, "A long enough filing about something. " * 5)
            if isinstance(text, Exception):
                raise text
            return text
        run = worker.Run(self.repo, models, fetch=fetch, **options)
        run.sort()
        run.read()
        return run

    def stored(self):
        return {row["seq_id"]: row for symbol in ("A", "B") for row in self.repo.growth_filings(symbol)}

    def test_what_may_say_something_of_growth_is_taken_in_once(self):
        self.announced(("A", "https://x/o.pdf", "2026-07-10T10:00:00+05:30", "orders", "Order"), ("A", "https://x/n.pdf", "2026-12-29T10:00:00+05:30", "other", "Press Release"),
                       ("A", "https://x/old.pdf", "2026-07-10T10:00:00+05:30", "other", "Press Release"), ("A", "https://x/r.pdf", "2026-12-29T10:00:00+05:30", "results", "Results"))
        worker.take(self.repo, self.NOW)
        self.assertEqual({key: row["queue"] for key, row in self.stored().items()}, {"https://x/o.pdf": "read", "https://x/n.pdf": "sort"})
        self.repo.store_growth_filings([worker._done(row, [self.ORDER], "free") for row in self.repo.waiting_growth_filings("read", 5)])
        worker.take(self.repo, self.NOW)
        self.assertEqual(self.stored()["https://x/o.pdf"]["items"], [self.ORDER], "a filing already read is left as it is")

    def test_a_filing_outlives_the_feed_and_one_that_says_nothing_does_not(self):
        self.announced(("A", "https://x/1.pdf", "2026-07-10T10:00:00+05:30", "orders", "Order"), ("A", "https://x/2.pdf", "2026-07-11T10:00:00+05:30", "deals", "Merger"))
        worker.take(self.repo, self.NOW)
        rows = {row["seq_id"]: row for row in self.repo.waiting_growth_filings("read", 5)}
        self.repo.store_growth_filings([worker._done(rows["https://x/1.pdf"], [self.ORDER], "free"), worker._done(rows["https://x/2.pdf"], [], "free")])
        self.repo.prune_company_announcements("2027-01-10T00:00:00+05:30")
        self.repo.prune_growth_filings("2026-07-01", "2026-08-01")
        self.assertEqual(list(self.stored()), ["https://x/1.pdf"])

    def test_headings_worth_opening_are_read_and_the_rest_are_done(self):
        day = "2026-12-29T10:00:00+05:30"
        self.announced(("A", "https://x/plant.pdf", day, "other", "press release titled New plant"), ("B", "https://x/bare.pdf", day, "other", "General Updates"))
        worker.take(self.repo, self.NOW)
        order = [row["seq_id"] for row in self.repo.waiting_growth_filings("sort", 5)]
        models = Models([self.ORDER], worth={order.index("https://x/plant.pdf")})
        self.run_once(models, {"https://x/bare.pdf": "To NSE. Sub: Loss of share certificate. Dear Sir"})
        self.assertIn("B: General Updates | Loss of share certificate", " ".join(models.heard[0].lines))
        stored = self.stored()
        self.assertEqual((stored["https://x/plant.pdf"]["items"], stored["https://x/bare.pdf"]["items"]), ([self.ORDER], []))
        self.assertTrue(all(row["queue"] is None for row in stored.values()))

    def test_a_heading_that_says_nothing_is_followed_by_what_the_letter_says(self):
        bare = ("General Updates", "Press Release", "Updates.", 'a press release dated December 03, 2026, titled "Press Release".', "a press release dated October 10, 2026.",
                "Disclosure under Regulation 30 of the SEBI (Listing Obligations) Regulations, 2015", ".")
        for heading in bare:
            self.assertTrue(worker._BARE.fullmatch(heading), heading)
        for heading in ("Opening of new store", 'a press release dated July 15, 2026, titled "New 10,000-pallet facility"', "General Updates - new plant at Pune"):
            self.assertFalse(worker._BARE.fullmatch(heading), heading)
        letter = ("To NSE. Sub: Press Release. Dear Sir, Pursuant to Regulation 30 of the SEBI (Listing Obligations and Disclosure Requirements) Regulations, 2015 "
                  "(\"Listing Regulations\"), we enclose a press release: Joint platform to invest Rs. 3,750 crore in the IREO land.")
        line = worker.heading_line({"symbol": "DLF", "heading": "Press Release"}, letter)
        self.assertTrue(line.startswith("DLF: Press Release | "))
        self.assertIn("invest Rs. 3,750 crore in the IREO land", line)
        self.assertNotIn("Listing Obligations", line)

    def test_a_form_is_read_by_code_and_its_pdf_by_nobody(self):
        day = "2026-12-29T10:00:00+05:30"
        self.announced(("A", "https://x/f.xml", day, "orders", "Order"), ("A", "https://x/f.pdf", day, "orders", "Order"), ("A", "https://x/other.pdf", day, "orders", "Order"))
        worker.take(self.repo, self.NOW)
        xml = form(("NameOfTheEntityAwardingTheOrdersOrContracts", "ONGC"), ("BroadConsiderationForTheOrdersOrContracts", "Rs. 95 crore"))
        models = Models([self.ORDER])
        self.run_once(models, {"https://x/f.xml": xml, "https://x/f.pdf": "Order from ONGC of Rs. 95 crore. " * 5, "https://x/other.pdf": "Order from BPCL of Rs. 12 crore. " * 5})
        stored = self.stored()
        self.assertEqual({key: row["read_by"] for key, row in stored.items()},
                         {"https://x/f.xml": "form", "https://x/f.pdf": "same as https://x/f.xml", "https://x/other.pdf": "free"})
        self.assertEqual(models.asked, 1)

    def test_a_form_filed_twice_is_kept_once(self):
        day = "2026-12-29T10:00:00+05:30"
        self.announced(*(("A", f"https://x/{n}.xml", day, "orders", "Order") for n in range(3)))
        worker.take(self.repo, self.NOW)
        forms = [form(("NameOfTheEntityAwardingTheOrdersOrContracts", "ONGC"), ("BroadConsiderationForTheOrdersOrContracts", f"Rs. {crore} crore")) for crore in (95, 95, 12)]
        self.run_once(Models(), {f"https://x/{n}.xml": xml for n, xml in enumerate(forms)})
        self.assertEqual(sorted(len(row["items"]) for row in self.stored().values()), [0, 1, 1], "two orders of one day are two")

    def test_one_pdf_filed_under_two_headings_is_read_once(self):
        day = "2026-12-29T10:00:00+05:30"
        self.announced(("A", "https://x/1.pdf", day, "deals", "Acquisition"), ("A", "https://x/2.pdf", day, "tie_ups", "Agreement"), ("B", "https://x/3.pdf", day, "deals", "Acquisition"))
        worker.take(self.repo, self.NOW)
        models = Models([self.ORDER])
        self.run_once(models)
        self.assertEqual(models.asked, 2, "another company's words may be the same, and are its own")

    def test_a_filing_that_cannot_be_read_waits_behind_the_others_and_is_let_be_in_the_end(self):
        self.announced(("A", "https://x/bad.pdf", "2026-12-29T10:00:00+05:30", "orders", "Order"), ("A", "https://x/good.pdf", "2026-12-01T10:00:00+05:30", "orders", "Order"))
        worker.take(self.repo, self.NOW)
        refused = {"https://x/bad.pdf": OSError("403 Forbidden")}
        self.run_once(Models(busy=True), refused)
        self.assertEqual([row["tries"] for row in self.stored().values()], [1, 1])
        self.run_once(Models([self.ORDER]), refused)
        self.assertEqual(self.stored()["https://x/good.pdf"]["items"], [self.ORDER])
        for _ in range(worker.MOST_TRIES):
            self.run_once(Models(), refused)
        bad = self.stored()["https://x/bad.pdf"]
        self.assertEqual((bad["queue"], bad["tries"], bad["items"]), (None, worker.MOST_TRIES, None))

    def test_a_scan_is_not_sent_to_a_model(self):
        self.announced(("A", "https://x/scan.pdf", "2026-12-29T10:00:00+05:30", "orders", "Order"))
        worker.take(self.repo, self.NOW)
        models = Models()
        self.run_once(models, {"https://x/scan.pdf": ""})
        self.assertEqual((models.asked, self.stored()["https://x/scan.pdf"]["read_by"]), (0, "no text"))

    def test_the_free_requests_of_the_calls_and_decks_are_left_alone(self):
        self.announced(*(("A", f"https://x/{n}.pdf", "2026-12-29T10:00:00+05:30", "orders", "Order") for n in range(5)))
        worker.take(self.repo, self.NOW)
        texts = {f"https://x/{n}.pdf": f"Order number {n} of the day. " * 10 for n in range(5)}
        for free_left, asked in ((worker.RESERVE + 2, 2), (worker.RESERVE - 1, 0)):
            models = Models([self.ORDER])
            self.run_once(models, texts, free_left=free_left)
            self.assertEqual(models.asked, asked)

    def test_a_run_past_its_time_asks_nothing_more(self):
        self.announced(("A", "https://x/1.pdf", "2026-12-29T10:00:00+05:30", "orders", "Order"))
        worker.take(self.repo, self.NOW)
        models = Models([self.ORDER])
        self.run_once(models, deadline=0.0)
        self.assertEqual((models.asked, self.stored()["https://x/1.pdf"]["queue"]), (0, "read"))

    def test_the_lines_are_read_by_their_index(self):
        """The queries the worker sends every hour, as sent: none may read the whole table."""
        sent = []
        execute = self.repo.session.execute
        self.repo.session.execute = lambda table, sql, args: sent.append((sql, args)) or execute(table, sql, args)
        self.repo.waiting_growth_filings("read", 5)
        self.repo.newest_growth_filing()
        self.repo.prune_growth_filings("2026-07-01", "2026-07-15")
        plans = [str(self.db.execute(f"EXPLAIN QUERY PLAN {sql}", args).fetchall()) for sql, args in sent]
        for plan, index in zip(plans, ("queue", "time", "time"), strict=True):
            self.assertIn(f"growth_filings_{index}_idx", plan)


if __name__ == "__main__":
    unittest.main()
