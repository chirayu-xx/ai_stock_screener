import unittest
from datetime import UTC, datetime
from unittest import mock

from screener.announcement_detail import amount_text, detail_line, stated_amount
from workers import announcement_details as worker


class AmountTests(unittest.TestCase):
    """Read from filings of 7-12 Dec 2026, where both Llama models misread the figure."""

    def test_indian_grouping_and_units(self):
        cases = {
            "Size of order: Value – INR 2,58,06,235/-(Rupees Two Crore Fifty Eight Lakh)": 2.5806235,  # UNIDT; models said 258 and 26
            "an accepted tender value of ₹1,38,40,56,471.29/- on December 11": 138.4056,  # SHALPAINTS
            "Order passed by RBI levying penalty of Rs. 4.50 Lakhs c. Date of receipt": 0.045,  # SRGHFL
            "GST liability of ₹471,461,513 /- (Rupees Forty-Seven Crores)": 47.1461513,  # J&KBANK, Western grouping
            "The Size of Order as per Work Order is Rs. 5,25,31,24,000/- (Including Tax)": 525.3124,  # RAILTEL
            "order worth USD 3 million, about Rs 25 crore": 25.0,
            "5. Investment required Rs. 43 crore. 6. Mode of financing Internal": 43.0,  # ENDURANCE
        }
        for text, crore in cases.items():
            with self.subTest(text=text):
                low, high = stated_amount(text)
                self.assertAlmostEqual(low, crore, places=3)
                self.assertEqual(low, high)

    def test_the_parts_of_one_order_are_added_and_a_repeat_counts_once(self):
        patel = ("7. Broad consideration or size of the order(s)/contract(s); 1.Package I (DCP-I) Nu/INR 1,861 Crore (excluding taxes) "
                 "2.Package II (DCP-II) Nu/INR 1,475 Crore (excluding taxes) 3. Package III (DCP-III) Nu/INR 1198.08 Crore (excluding taxes) "
                 "8. Whether the promoter/ promoter group have any interest? No. Paid-up capital Rs. 90 crore")
        self.assertAlmostEqual(stated_amount(patel)[0], 4534.08, places=2)
        niit = ("at a price of Rs. 220/- per Equity Share payable in cash for an aggregate consideration not exceeding "
                "Rs. 1,81,50,00,000 (Rupees One Hundred Eighty One Crore) i.e. Rs. 181.5 crore")
        self.assertEqual(stated_amount(niit), (181.5, 181.5))
        # Later figures that are not labelled parts are not added (12 Dec 2026 filings).
        fiem = ("whether any amount has been claimed and realized by the listed entity for the loss/damage; Yesterday, we have received "
                "first interim payment of Rs. 18.00 Crore from insurer against estimated claim of Rs. 82.30 Crores filed on 30/01/2026")
        self.assertEqual(stated_amount(fiem), (18.0, 18.0))
        mayur = ("The Company has claimed an insurance amount of Rs.5.48 Crores against the loss/damage arising from the fire incident. "
                 "Out of the claimed amount, the Company has received Rs. 1 Crores from the insurance company")
        self.assertEqual(stated_amount(mayur), (5.48, 5.48))
        prestige = ("with Phase 1 having an estimated Gross Development Value (GDV) of over ₹2,500 crore. Phase 1 will comprise "
                    "1,229 premium residences, with a launch price of ₹1.62 crore onwards")
        self.assertEqual(stated_amount(prestige), (2500.0, 2500.0))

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
        self.assertEqual(stated_amount("Broad consideration or size of the order(s) INR 2000 - 2500 Crores (h) Whether"), (2000.0, 2500.0))
        self.assertEqual(amount_text(2000, 2500), "₹2,000–2,500 cr")

    def test_a_face_value_or_two_unrelated_figures_name_nothing(self):
        self.assertIsNone(stated_amount("buyback at Rs. 250 per share, face value of Rs. 2 each, paid-up capital Rs. 10 crore"))
        self.assertIsNone(stated_amount("no figure here"))

    def test_the_line_shows_the_figure_and_its_share_of_the_company(self):
        self.assertEqual(amount_text(2.5806, 2.5806), "₹2.58 cr")
        self.assertEqual(amount_text(0.045, 0.045), "₹4.5 lakh")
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
        self.assertEqual(worker.clean_words("Buyback of 82,50,000 shares at ₹220 each"), "Buyback of 82,50,000 shares at ₹220 each",
                         "a price per share stays")
        self.assertEqual(worker.clean_words("splits 1 share of Rs 2 into 2 shares of Re 1 each"), "splits 1 share of Rs 2 into 2 shares of Re 1 each")
        self.assertIsNone(worker.clean_words("NONE"))
        self.assertIsNone(worker.clean_words(""))

    def test_the_d1_token_serves_when_no_workers_ai_token_is_set(self):
        self.assertEqual(worker.credentials({"D1_ACCOUNT_ID": "a", "D1_API_TOKEN": "t"}), ("a", "t"))
        self.assertEqual(worker.credentials({"D1_ACCOUNT_ID": "a", "D1_API_TOKEN": "t", "WORKERS_AI_API_TOKEN": "w"}), ("a", "w"))
        self.assertIsNone(worker.credentials({}))

    def test_a_scan_is_stored_empty_without_asking(self):
        ask = mock.Mock()
        row = worker.describe({"symbol": "A", "event": "order_win", "category": "orders"}, "", ask, market_cap_crore=None)
        self.assertEqual((row["detail"], row["value_cr"]), ("", None))
        ask.assert_not_called()


class Response:
    def __init__(self, status, payload=None):
        self.status_code, self.payload, self.text = status, payload, str(payload)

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
        repo.market_caps_crore.return_value = {"UNIDT": 516.0}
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
        session.post.return_value = Response(200, {"result": {"response": '{"line": "Leopard connectors for Titan Tubulars Nigeria"}'}})
        with mock.patch.object(worker, "filing_text", return_value=text):
            self.assertEqual(worker.run(repo, now=self.NOW, session=session, environ=self.ENV), 1)
        (stored,) = repo.describe_company_announcements.call_args.args[0]
        self.assertEqual(stored["detail"], "₹2.58 cr (0.5% of market cap) · Leopard connectors for Titan Tubulars Nigeria")
        self.assertEqual(stored["value_cr"], 2.5806, "stored to 4 places, no float noise")
        self.assertIn("/ai/run/@cf/meta/llama-3.1-8b", session.post.call_args.args[0])
        repo.put_announcements_object.assert_called()

    def test_a_refusal_stops_the_run_and_leaves_the_rest_unmarked(self):
        repo = self.repo([self.row("A", "https://x/a.pdf"), self.row("B", "https://x/b.pdf")])
        session = mock.Mock()
        session.post.return_value = Response(429, {"errors": ["daily free allocation"]})
        with mock.patch.object(worker, "filing_text", return_value="x" * 300), self.assertLogs("workers.announcement_details", "WARNING"):
            self.assertEqual(worker.run(repo, now=self.NOW, session=session, environ=self.ENV), 0)
        repo.describe_company_announcements.assert_not_called()
        self.assertEqual(session.post.call_count, 1)

    def test_no_token_reads_nothing(self):
        repo = self.repo([])
        with self.assertLogs("workers.announcement_details", "WARNING"):
            self.assertEqual(worker.run(repo, now=self.NOW, environ={}), 0)
        repo.announcements_to_describe.assert_not_called()


if __name__ == "__main__":
    unittest.main()
