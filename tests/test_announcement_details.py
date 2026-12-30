import json
import unittest
from datetime import UTC, datetime
from unittest import mock

from screener.announcement_detail import (
    amount_text,
    detail_line,
    form_text,
    payout_text,
    per_share_rupees,
    quoted_amount,
)
from storage.d1_layout import SCHEMA_DIR
from storage.dashboard_repository import DashboardRepository
from tests.test_d1_transcripts import sqlite_session
from workers import announcement_details as worker


class AmountTests(unittest.TestCase):
    """Figures the model quoted from filings of 7-12 Dec 2026, converted by code: both Llama models misread them as crore."""

    def test_a_foreign_figure_takes_the_rupees_printed_beside_it(self):
        text = "secured orders with a total value of over US$500 million (~₹5,000 crore) from a hyperscaler. Adds >US$300 million of new business."
        self.assertEqual(quoted_amount("US$500 million", [], text), (5000.0, 5000.0))
        self.assertIsNone(quoted_amount("US$300 million", [], text), "no rupee figure beside it")
        self.assertIsNone(quoted_amount("US$900 million", [], text), "not in the filing")

    def test_indian_grouping_and_units(self):
        cases = {
            "INR 2,58,06,235": 2.5806235,  # UNIDT; the models said 258 and 26
            "₹1,38,40,56,471.29": 138.4056,  # SHALPAINTS
            "Rs. 4.50 Lakhs": 0.045,  # SRGHFL
            "₹471,461,513": 47.1461513,  # J&KBANK, Western grouping
            "Rs. 5,25,31,24,000": 525.3124,  # RAILTEL
            "Rs. 43 crore": 43.0,  # ENDURANCE
        }
        for quoted, crore in cases.items():
            with self.subTest(quoted=quoted):
                low, high = quoted_amount(quoted, [], f"the size of the order is {quoted}/- (including tax)")
                self.assertAlmostEqual(low, crore, places=3)
                self.assertEqual(low, high)

    def test_one_orders_parts_are_added_and_a_repeat_counts_once(self):
        patel = ("1.Package I (DCP-I) Nu/INR 1,861 Crore (excluding taxes) 2.Package II (DCP-II) Nu/INR 1,475 Crore "
                 "3. Package III (DCP-III) Nu/INR 1198.08 Crore (excluding taxes)")
        self.assertAlmostEqual(quoted_amount("", ["INR 1,861 Crore", "INR 1,475 Crore", "INR 1198.08 Crore"], patel)[0], 4534.08, places=2)
        petronet = "fine of Rs. 5,43,000 levied by BSE and fine of Rs. 5,43,000 levied by NSE"
        self.assertAlmostEqual(quoted_amount("", ["Rs. 5,43,000", "Rs. 5,43,000"], petronet)[0], 0.0543, places=6)
        self.assertEqual(quoted_amount("Rs. 43 crore", ["Rs. 9 crore"], "investment of Rs. 43 crore, Rs. 9 crore"), (43.0, 43.0),
                         "a total wins over parts")

    def test_a_figure_not_in_the_filing_is_dropped(self):
        petronet = "fine of Rs. 5,43,000 levied by BSE and fine of Rs. 5,43,000 levied by NSE"
        self.assertAlmostEqual(quoted_amount("Rs. 10,86,000", ["Rs. 5,43,000"], petronet)[0], 0.0543, places=6,
                               msg="added up by the model: its part stands")
        self.assertIsNone(quoted_amount("Rs. 258 crore", [], "Value - INR 2,58,06,235/-"))
        self.assertIsNone(quoted_amount("", [], "no figure here"))
        self.assertIsNone(quoted_amount("USD 6.7 million", [], "an order of USD 6.7 million"), "a rupee figure only")

    def test_a_filing_longer_than_three_pages_is_read(self):
        import tempfile
        from pathlib import Path

        import pymupdf

        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "outcome.pdf"
            document = pymupdf.open()
            for number in range(5):
                document.new_page().insert_text((72, 72), f"page {number + 1} of the outcome")
            document.save(path)
            text = worker.first_pages_text(path)
        self.assertIn("page 3 of the outcome", text)
        self.assertNotIn("page 4", text, "the first three pages only")

    def test_a_range_is_kept_as_one(self):
        self.assertEqual(quoted_amount("INR 2000 - 2500 Crores", [], "size of the order(s) INR 2000 - 2500 Crores (h)"), (2000.0, 2500.0))
        self.assertEqual(amount_text(2000, 2500), "₹2,000–2,500 cr")

    def test_the_line_shows_the_figure_and_its_share_of_the_company(self):
        self.assertEqual(amount_text(2.5806, 2.5806), "₹2.58 cr")
        self.assertEqual(amount_text(0.045, 0.045), "₹4.5 lakh")
        self.assertEqual(amount_text(0.252, 0.252), "₹25.2 lakh", "lakh all the way to a crore")
        self.assertEqual(amount_text(1, 1), "₹1 cr")
        self.assertEqual(detail_line((138.4, 138.4), "EPC order from Ketan Construction", market_cap_crore=3460),
                         "₹138 cr (4.0% of market cap) · EPC order from Ketan Construction")
        self.assertEqual(detail_line(None, "Ram Walase resigned as CEO"), "Ram Walase resigned as CEO")
        self.assertEqual(detail_line((0.045, 0.045), None, market_cap_crore=500000), "₹4.5 lakh", "under 0.1% says nothing")


class WordsTests(unittest.TestCase):
    def test_a_figure_the_model_wrote_anyway_is_dropped(self):
        self.assertEqual(worker.clean_words("Rs 258 cr order from Titan Tubulars Nigeria"), "order from Titan Tubulars Nigeria")
        self.assertEqual(worker.clean_words("paid Rs 10.87 m penalty to BSE and NSE"), "paid penalty to BSE and NSE")
        self.assertEqual(worker.clean_words("Rs 4,50,00,000 order from NHAI"), "order from NHAI", "a bare total too")
        self.assertEqual(worker.clean_words("Commissioner, CGST Appeals, Chandigarh ordered GST penalty of ₹47.15 crore"),
                         "Commissioner, CGST Appeals, Chandigarh ordered GST penalty", "no dangling preposition")
        self.assertEqual(worker.clean_words("Received GST penalty order of ₹5.57 lakh from Uttarakhand"),
                         "Received GST penalty order from Uttarakhand", "the preposition goes with its total")
        self.assertEqual(worker.clean_words("Won order worth up to Rs 40 crore for pipes"), "Won order for pipes")
        self.assertEqual(worker.clean_words("Buyback of 82,50,000 shares at ₹220 each"), "Buyback of 82,50,000 shares at ₹220 each",
                         "a price per share stays")
        self.assertEqual(worker.clean_words("splits 1 share of Rs 2 into 2 shares of Re 1 each"), "splits 1 share of Rs 2 into 2 shares of Re 1 each")
        self.assertIsNone(worker.clean_words("NONE"))
        self.assertIsNone(worker.clean_words(""))

    def test_the_d1_token_serves_when_no_workers_ai_token_is_set(self):
        self.assertEqual(worker.credentials({"D1_ACCOUNT_ID": "a", "D1_API_TOKEN": "t"}), ("a", "t"))
        self.assertEqual(worker.credentials({"D1_ACCOUNT_ID": "a", "D1_API_TOKEN": "t", "WORKERS_AI_API_TOKEN": "w"}), ("a", "w"))
        self.assertIsNone(worker.credentials({}))

    def test_a_bonus_or_a_resignation_shows_no_figure(self):
        ask = mock.Mock(return_value={"line": "Approved 3:1 bonus issue of Re. 1 shares", "amount": "Rs. 234 crore"})
        text = "capitalisation of Rs. 234 crore from reserves for a 3:1 bonus issue " * 4
        row = worker.describe({"symbol": "PFOCUS", "event": "bonus", "category": "corporate_action"}, text, ask, market_cap_crore=19500)
        self.assertEqual((row["detail"], row["value_cr"]), ("Approved 3:1 bonus issue of Re. 1 shares", None))
        row = worker.describe({"symbol": "X", "event": "order_win", "category": "orders"}, text, ask, market_cap_crore=None)
        self.assertEqual(row["value_cr"], 234.0, "an order keeps its figure")

    def test_a_buyback_shows_its_price_against_the_close_and_a_dividend_its_share_of_it(self):
        text = "The Board approved a buyback of 50,00,000 shares at a price of Rs. 1,450/- per share aggregating Rs. 725 crore. " * 3
        ask = mock.Mock(return_value={"line": "Tender-offer buyback of 50 lakh shares", "amount": "Rs. 725 crore", "per_share": "Rs. 1,450/-"})
        row = worker.describe({"symbol": "A", "event": "buyback", "category": "payouts", "subject": "Buyback", "summary": ""},
                              text, ask, market_cap_crore=None, price=1250.0)
        self.assertEqual(row["detail"], "₹725 cr · Buyback at ₹1,450 a share (16.0% above CMP) · Tender-offer buyback of 50 lakh shares")
        text = "The Board declared an interim dividend of Rs. 12.50 per equity share of face value Rs. 2 each. " * 3
        ask = mock.Mock(return_value={"line": "Interim dividend; record date 22 Dec 2026", "per_share": "Rs. 12.50 per share"})
        row = worker.describe({"symbol": "B", "event": "dividend", "category": "payouts", "subject": "Dividend", "summary": ""},
                              text, ask, market_cap_crore=None, price=1000.0)
        self.assertEqual(row["detail"], "Dividend ₹12.50 a share (1.25% of CMP) · Interim dividend; record date 22 Dec 2026")

    def test_a_price_a_share_must_be_printed_and_never_a_percentage(self):
        self.assertEqual(per_share_rupees("Rs. 12.50 per share", "dividend of Rs. 12.50 per share"), 12.5)
        self.assertIsNone(per_share_rupees("625%", "dividend of 625% i.e. Rs. 12.50 per share"))
        self.assertIsNone(per_share_rupees("Rs. 13", "dividend of Rs. 12.50 per share"), "worked out, not printed")
        self.assertEqual(payout_text("buyback", 900, 1000.0), "Buyback at ₹900 a share (10.0% below CMP)")
        self.assertEqual(payout_text("dividend", 5, None), "Dividend ₹5 a share", "no close, no share of it")

    def test_a_rating_takes_its_direction_from_the_grades_the_filing_prints(self):
        text = "CRISIL has revised the long-term rating of the Company from CRISIL AA-/Stable to CRISIL AA/Stable. " * 3
        ask = mock.Mock(return_value={"line": "CRISIL raised its long-term bank facilities rating", "amount": "Rs. 500 crore",
                                      "rating_from": "CRISIL AA-/Stable", "rating_to": "CRISIL AA/Stable"})
        row = worker.describe({"symbol": "A", "event": None, "direction": 0, "category": "rating"}, text, ask, market_cap_crore=None)
        self.assertEqual((row["direction"], row["event"]), (1, "rating_upgrade"))
        self.assertEqual(row["detail"], "AA-/Stable → AA/Stable · CRISIL raised its long-term bank facilities rating", "no figure: that is the debt rated")
        text = "S&P has assigned Long-Term Issuer Credit Rating BBB+ / Stable, in line with the preliminary ratings. " * 3
        ask = mock.Mock(return_value={"line": "S&P confirmed its rating after the Organon acquisition",
                                      "rating_from": "BBB+ / Stable", "rating_to": "BBB+ / Stable"})
        row = worker.describe({"symbol": "SUNPHARMA", "event": None, "direction": 0, "category": "rating"}, text, ask, market_cap_crore=None)
        self.assertEqual((row["direction"], row["event"], row["detail"]),
                         (0, None, "BBB+/Stable · S&P confirmed its rating after the Organon acquisition"))
        ask = mock.Mock(return_value={"rating_from": "A+", "rating_to": "AA"})
        row = worker.describe({"symbol": "C", "event": None, "direction": 0, "category": "rating"}, "rated A+ by CARE. " * 20, ask, market_cap_crore=None)
        self.assertEqual(row["direction"], 0, "a grade the filing does not print moves nothing")

    def test_a_line_naming_a_prompt_example_the_filing_does_not_print_is_dropped(self):
        text = "Mr. Rahul Modak, Independent Director, has resigned with effect from 17 Dec 2026. " * 4
        ask = mock.Mock(return_value={"line": "CFO Vikas Kapoor is not mentioned, but Independent Director Rahul Modak resigned"})
        row = worker.describe({"symbol": "MARKOLINES", "event": "director_resigned", "category": "management"}, text, ask, market_cap_crore=None)
        self.assertEqual(row["detail"], "")
        text = "Mr. Vikas Kapoor, Chief Financial Officer, has resigned with effect from 11 Dec 2026. " * 4
        ask = mock.Mock(return_value={"line": "CFO Vikas Kapoor resigned with effect from 11 Dec 2026"})
        row = worker.describe({"symbol": "X", "event": "cfo_resigned", "category": "management"}, text, ask, market_cap_crore=None)
        self.assertEqual(row["detail"], "CFO Vikas Kapoor resigned with effect from 11 Dec 2026", "a name the filing prints stays")

    def test_a_scan_is_stored_empty_without_asking(self):
        ask = mock.Mock()
        row = worker.describe({"symbol": "A", "event": "order_win", "category": "orders"}, "", ask, market_cap_crore=None)
        self.assertEqual((row["detail"], row["value_cr"]), ("", None))
        ask.assert_not_called()


class Response:
    def __init__(self, status, payload=None):
        self.status_code, self.payload, self.text = status, payload, str(payload)
        self.ok = status < 400

    def json(self):
        return self.payload

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(self.status_code)


class RunTests(unittest.TestCase):
    NOW = datetime(2026, 12, 13, 6, tzinfo=UTC)
    ENV = {"D1_ACCOUNT_ID": "acct", "D1_API_TOKEN": "tok"}

    def repo(self, pending):
        repo = mock.Mock()
        repo.announcements_to_describe.return_value = pending
        repo.market_caps_and_prices.return_value = {"UNIDT": (516.0, 120.0)}
        repo.announcements_object.return_value = []
        repo.recent_announcements.return_value = []
        return repo

    def row(self, symbol, url):
        return {"symbol": symbol, "seq_id": url, "announced_at": "2026-12-12T17:05:00+05:30", "category": "orders", "direction": 1,
                "event": "order_win", "subject": "Bagging/Receiving of orders/contracts", "summary": "", "url": url, "classifier_version": 3}

    def test_rows_are_described_stored_and_the_objects_redrawn(self):
        repo = self.repo([self.row("UNIDT", "https://x/u.pdf")])
        text = "Receipt of order from M/s Titan Tubulars Nigeria Ltd. " * 4 + "Value – INR 2,58,06,235/-"
        session = mock.Mock()
        session.post.return_value = Response(200, {"result": {"response":
            '{"line": "Leopard connectors for Titan Tubulars Nigeria", "amount": "INR 2,58,06,235", "parts": []}'}})
        with mock.patch.object(worker, "filing_text", return_value=text):
            self.assertEqual(worker.run(repo, now=self.NOW, session=session, environ=self.ENV), 1)
        (stored,) = repo.describe_company_announcements.call_args.args[0]
        self.assertEqual(stored["detail"], "₹2.58 cr (0.5% of market cap) · Leopard connectors for Titan Tubulars Nigeria")
        self.assertEqual(stored["value_cr"], 2.5806, "stored to 4 places, no float noise")
        self.assertIn("/ai/run/@cf/meta/llama-3.3-70b", session.post.call_args.args[0])
        repo.put_announcements_object.assert_called()

    FORM = """<?xml version="1.0"?><xbrli:xbrl>
<in-capmkt:NSESymbol contextRef="OneD">ARIS</in-capmkt:NSESymbol>
<in-capmkt:AmountOfTheOrdersOrContracts contextRef="OneD" unitRef="INR" decimals="2">{amount}</in-capmkt:AmountOfTheOrdersOrContracts>
<in-capmkt:BroadConsiderationForTheOrdersOrContracts contextRef="OneD">Supply of over ₹350 crore for Capacit&apos;e, in a
project valued at ₹1,157.77 crore for 1,504 residential quarters across 11 towers at Amaravati</in-capmkt:BroadConsiderationForTheOrdersOrContracts></xbrli:xbrl>"""

    def describe_form(self, amount, *, stored=(), pending=(), answer='{"line": "Won supply deal", "amount": "₹1,157.77 crore"}'):
        """A form run through the worker; the row stored for it, and how often the model was asked."""
        repo = self.repo([self.row("ARIS", "https://x/xbrl/a.xml"), *pending])
        repo.recent_announcements.return_value = list(stored)
        session = mock.Mock()
        session.post.return_value = Response(200, {"result": {"response": answer}})
        texts = lambda url, _: form_text(self.FORM.format(amount=amount)) if url.endswith(".xml") else "Order of over ₹350 crore. " * 10  # noqa: E731
        with mock.patch.object(worker, "filing_text", side_effect=texts):
            worker.run(repo, now=self.NOW, session=session, environ=self.ENV)
        rows = repo.describe_company_announcements.call_args.args[0]
        return next(row for row in rows if row["url"].endswith(".xml")), session.post.call_count

    def test_a_form_takes_its_pdfs_line_and_the_model_is_not_asked_again(self):
        # Aris, 22 Dec 2026: read twice, its ₹350 cr order was also shown as the ₹1,158 cr project.
        pdf = {**self.row("ARIS", "https://x/a.pdf"), "detail": "₹350 cr · Won material supply order", "value_cr": 350}
        row, asked = self.describe_form(3500000000, stored=[pdf])
        self.assertEqual((row["detail"], row["value_cr"], asked), (pdf["detail"], 350, 0))
        row, asked = self.describe_form(3500000000, pending=[self.row("ARIS", "https://x/a.pdf")],
                                        answer='{"line": "Won supply deal", "amount": "₹350 crore"}')
        self.assertEqual((row["value_cr"], asked), (350, 1), "both waiting: the PDF is read, the form takes its line")

    def test_a_form_with_another_figure_or_none_to_trust_is_read(self):
        pdf = {**self.row("ARIS", "https://x/a.pdf"), "detail": "₹20 cr · Another order", "value_cr": 20}
        self.assertEqual(self.describe_form(3500000000, stored=[pdf])[1], 1)
        self.assertEqual(self.describe_form(1867.69, stored=[pdf])[1], 1, "NBCC fills the rupee field in crore")

    def test_an_orders_form_only_fills_a_missing_figure(self):
        # Blue Cloud, 22 Dec 2026: the field says ₹95 crore, the text US$150m (₹1,425 crore).
        self.assertEqual(self.describe_form(950000000)[0]["value_cr"], 1157.77)
        self.assertEqual(self.describe_form(950000000, answer='{"line": "Won supply deal", "amount": ""}')[0]["value_cr"], 95)

    def test_a_capacity_forms_investment_is_the_figure(self):
        row = {**self.row("TVSSRICHAK", "https://x/xbrl/t.xml"), "category": "capacity", "event": "capacity_expansion"}
        text = "InvestmentRequiredForProposedCapacityAddition: 807000000\nModeOfFinancingForCapacityAddition: Others\n" + "Rs. 807 crore " * 20
        stored = worker.describe(row, text, lambda *_: {"line": "To add tyres", "amount": "Rs. 807 crore"}, market_cap_crore=None)
        self.assertEqual((stored["value_cr"], stored["detail"]), (80.7, "₹80.7 cr · To add tyres"))

    def test_a_fund_raising_form_names_its_kind_and_size_without_a_model(self):
        row = {**self.row("SAMBHV", "https://x/xbrl/s.xml"), "category": "fund_raise", "direction": 0, "event": None}
        kind = "TypeOfSecuritiesProposedToBeIssuedUnder{0}: Equity Share\nTotalAmountForWhichTheSecuritiesWillBeIssuedUnder{0}: {1}"
        for text, event, detail, value in (
            (kind.format("QualifiedInstitutionalPlacement", 5000000000), "qip", "Up to ₹500 cr (1.0% of market cap)", 500),
            (kind.format("PreferentialIssue", 990), "preferential_issue", "", None),
            (kind.format("RightIssue", 2499921132), "rights_issue", "Up to ₹250 cr (0.5% of market cap)", 249.9921),
            ("TypeOfEvent: Issuance of securities", None, "", None),  # a debt issue names no kind
        ):
            with self.subTest(event=event):
                stored = worker.share_issue(row, text, 50_000)
                self.assertEqual((stored["event"], stored["detail"], stored["value_cr"]), (event, detail, value))

    def test_a_refusal_stops_the_run_and_leaves_the_rest_unmarked(self):
        repo = self.repo([self.row("A", "https://x/a.pdf"), self.row("B", "https://x/b.pdf")])
        session = mock.Mock()
        session.post.return_value = Response(429, {"errors": ["daily free allocation"]})
        with mock.patch.object(worker, "filing_text", return_value="x" * 300), self.assertLogs("workers.announcement_details", "WARNING"):
            self.assertEqual(worker.run(repo, now=self.NOW, session=session, environ=self.ENV), 0)
        repo.describe_company_announcements.assert_not_called()
        self.assertEqual(session.post.call_count, 1)

    def test_older_rows_wait_for_the_evening_so_the_days_filings_come_first(self):
        repo = self.repo([])
        worker.run(repo, now=self.NOW, environ=self.ENV)
        self.assertEqual(repo.announcements_to_describe.call_args.kwargs["since"], "2026-12-11T06:00:00+00:00")
        worker.run(repo, now=datetime(2026, 12, 13, 19, tzinfo=UTC), environ=self.ENV)
        self.assertIsNone(repo.announcements_to_describe.call_args.kwargs["since"], "from 19:00 UTC, any age")
        worker.run(repo, now=datetime(2026, 12, 13, 21, tzinfo=UTC), environ=self.ENV)
        self.assertIsNotNone(repo.announcements_to_describe.call_args.kwargs["since"], "from 21:00 the rest of the allowance is the next day's")

    def test_a_reply_whose_id_holds_4006_is_an_answer_not_a_refusal(self):
        repo = self.repo([self.row("A", "https://x/a.pdf")])
        session = mock.Mock()
        session.post.return_value = Response(200, {"result": {"id": "chatcmpl-4006", "response": '{"line": "Won an order for pumps", "amount": "Rs. 25 crore"}'}})
        with mock.patch.object(worker, "filing_text", return_value="An order for pumps worth Rs. 25 crore. " * 10):
            self.assertEqual(worker.run(repo, now=self.NOW, session=session, environ=self.ENV), 1)

    def test_a_spent_allowance_stops_the_run_whatever_its_status(self):
        repo = self.repo([self.row("A", "https://x/a.pdf"), self.row("B", "https://x/b.pdf")])
        session = mock.Mock()
        session.post.return_value = Response(400, {"errors": [{"code": 4006, "message": "you have used up your daily free allocation"}]})
        with mock.patch.object(worker, "filing_text", return_value="x" * 300), self.assertLogs("workers.announcement_details", "WARNING"):
            worker.run(repo, now=self.NOW, session=session, environ=self.ENV)
        self.assertEqual(session.post.call_count, 1)

    def other(self, symbol, summary):
        return {**self.row(symbol, f"https://x/{symbol}.pdf"), "category": "other", "direction": 0, "event": None,
                "subject": "Press Release", "summary": summary}

    def session(self, event):
        """The small model names ``event``; the large one writes the line and quotes the figure."""
        def post(url, **kwargs):
            if kwargs["json"]["messages"][0]["content"] == worker.EVENT_SYSTEM:
                return Response(200, {"result": {"response": json.dumps({"event": event})}})
            return Response(200, {"result": {"response": '{"line": "Won a US$500M data-centre order from a global hyperscaler", "amount": "₹5,000 crore"}'}})
        session = mock.Mock()
        session.post.side_effect = post
        return session

    def test_an_other_row_the_small_model_reads_as_an_order_is_described_as_one(self):
        repo = self.repo([self.other("BBOX", 'a press release titled "Press release on receipt of large customer order".')])
        text = "Black Box secures orders with a total value of over US$500 million (~₹5,000 crore) from a hyperscaler. " * 3
        with mock.patch.object(worker, "filing_text", return_value=text):
            worker.run(repo, now=self.NOW, session=self.session("order_win"), environ=self.ENV)
        (stored,) = repo.describe_company_announcements.call_args.args[0]
        self.assertEqual((stored["category"], stored["direction"], stored["event"]), ("orders", 1, "order_win"))
        self.assertEqual(stored["detail"], "₹5,000 cr · Won a US$500M data-centre order from a global hyperscaler")

    def test_an_order_whose_filing_is_a_tax_demand_is_stored_as_one(self):
        # Eternal, 25 Dec 2026: the event model read "the order received from Deputy Commissioner of State Tax" as a win.
        repo = self.repo([self.row("ETERNAL", "https://x/e.pdf")])
        session = mock.Mock()
        session.post.return_value = Response(200, {"result": {"response": '{"line": "Received GST demand order from State Tax, Pune", "event": "penalty", "amount": "Rs. 50.5 crore"}'}})
        with mock.patch.object(worker, "filing_text", return_value="Order confirming a demand of Rs. 50.5 crore. " * 10):
            worker.run(repo, now=self.NOW, session=session, environ=self.ENV)
        (stored,) = repo.describe_company_announcements.call_args.args[0]
        self.assertEqual((stored["category"], stored["direction"], stored["event"], stored["value_cr"]), ("legal", -1, "penalty", 50.5))

    def test_an_order_the_company_placed_is_stored_as_one_and_its_form_follows(self):
        # GLOBAL and BONDADA, Dec 2026: NSE's subject for both a buyer's order and a win.
        awarding = {"direction": 0, "event": None, "subject": "Awarding of order(s)/contract(s)"}
        pdf, form = ({**self.row("BONDADA", f"https://x/b.{kind}"), **awarding} for kind in ("pdf", "xml"))
        repo = self.repo([form, pdf])
        session = mock.Mock()
        session.post.return_value = Response(200, {"result": {"response": '{"line": "Won order for EPC from Avudari", "event": "order_win", "amount": "Rs. 81.60 crore"}'}})
        texts = {"https://x/b.pdf": "The Company has awarded purchase orders to Avudari Engineering Limited for Rs. 81.60 crore. " * 4,
                 "https://x/b.xml": "AmountOfTheOrdersOrContracts: 816000000"}
        with mock.patch.object(worker, "filing_text", side_effect=lambda url, _: texts[url]):
            worker.run(repo, now=self.NOW, session=session, environ=self.ENV)
        stored = repo.describe_company_announcements.call_args.args[0]
        self.assertEqual([(row["direction"], row["event"], row["value_cr"]) for row in stored], [(0, "order_placed", 81.6)] * 2)
        self.assertEqual(session.post.call_count, 1)
        self.assertTrue(session.post.call_args.kwargs["json"]["messages"][1]["content"].startswith("Heading: Awarding of order(s)/contract(s)\n"), "never the event the rules read")
        self.assertTrue(repo.recent_announcements.call_args_list[0].kwargs["every"], "a placed order is neutral, and still its form's twin")

    def test_a_neutral_rating_is_read_from_its_filing_not_asked_for_an_event(self):
        row = {**self.row("SUNPHARMA", "https://x/s.pdf"), "category": "rating", "direction": 0, "event": None}
        repo = self.repo([row])
        session = mock.Mock()
        session.post.return_value = Response(200, {"result": {"response": '{"line": "S&P upgraded the issuer", "rating_from": "BBB", "rating_to": "BBB+"}'}})
        with mock.patch.object(worker, "filing_text", return_value="Rating revised from BBB to BBB+ by S&P. " * 10):
            worker.run(repo, now=self.NOW, session=session, environ=self.ENV)
        (stored,) = repo.describe_company_announcements.call_args.args[0]
        self.assertEqual((stored["direction"], stored["event"]), (1, "rating_upgrade"))
        self.assertEqual(session.post.call_args.kwargs["json"]["messages"][0]["content"], worker.SYSTEM, "the filing's reader, not the event model")

    def test_an_other_row_with_no_event_or_an_invented_one_is_closed_unread(self):
        for event in ("none", "great_news"):
            with self.subTest(event=event):
                repo = self.repo([self.other("ABC", "a press release about an investor meet")])
                session = self.session(event)
                with mock.patch.object(worker, "filing_text") as fetch:
                    worker.run(repo, now=self.NOW, session=session, environ=self.ENV)
                (stored,) = repo.describe_company_announcements.call_args.args[0]
                self.assertEqual((stored["detail"], stored["direction"], stored["event"]), ("", 0, None))
                fetch.assert_not_called()
                self.assertEqual(session.post.call_count, 1, "the small model only")

    def test_a_label_says_which_reader_gave_it(self):
        repo = self.repo([self.row("UNIDT", "https://x/u.pdf")])
        session = mock.Mock()
        session.post.return_value = Response(200, {"result": {"response": '{"line": "Won order from ONGC", "event": "order_win"}'}})
        with mock.patch.object(worker, "filing_text", return_value="Receipt of order from ONGC. " * 10):
            worker.run(repo, now=self.NOW, session=session, environ=self.ENV)
        (stored,) = repo.describe_company_announcements.call_args.args[0]
        self.assertEqual(stored["classifier_version"], worker.CLASSIFIER_VERSION, "stored by an older one, read by this")

    def test_an_older_readers_labels_are_read_again_and_this_ones_are_not(self):
        # Subex's order for its fraud-detection software stood as "Fraud" from 9 Oct 2026.
        session, db = sqlite_session((SCHEMA_DIR / "company_announcements.sql").read_text())
        repo = DashboardRepository("https://example.test", "key", market="NSE")
        repo.session = session
        rows = {"old": ("fraud", 2, "Won deal for fraud software"), "new": ("fraud", worker.CLASSIFIER_VERSION, "Hit by a fraud"), "win": ("order_win", 2, "Won order")}
        repo.upsert_company_announcements([{**self.row(name.upper(), f"https://x/{name}.pdf"), "event": event, "classifier_version": version, "detail": line}
                                           for name, (event, version, line) in rows.items()])
        with mock.patch.object(DashboardRepository, "from_environment", return_value=repo), mock.patch.object(worker, "run") as run:
            worker.main(["--read-again", "fraud", "--dry-run"])
            self.assertEqual(repo.announcements_to_describe(9), [], "a dry run changes nothing")
            worker.main(["--read-again", "fraud"])
        run.assert_not_called()
        self.assertEqual([row["symbol"] for row in repo.announcements_to_describe(9)], ["OLD"])

    def test_no_token_reads_nothing(self):
        repo = self.repo([])
        with self.assertLogs("workers.announcement_details", "WARNING"):
            self.assertEqual(worker.run(repo, now=self.NOW, environ={}), 0)
        repo.announcements_to_describe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
