import io
import unittest
import zipfile
from unittest.mock import MagicMock, patch

from screener.research_spend import read
from workers import research_spend as worker

LAW = "(B) TECHNOLOGY ABSORPTION (i) the efforts made: Nil. "
END = " (C) FOREIGN EXCHANGE EARNINGS AND OUTGO Earned 57,331.86 Outgo 1,204.10"


def legal(text, page=90):
    return (page, LAW + text + END)


class ReadTests(unittest.TestCase):
    """Wording from FY26 annual reports."""

    def amounts(self, *pages, sales=None):
        answer = read(list(pages), sales)
        self.assertEqual(answer["state"], "amount", answer)
        return answer["running"], answer["capital"], answer["total"]

    def test_the_legal_table(self):
        for text, expected in (
            ("Expenditure on R&D: (` in Lakhs) i) Capital 1,828.30 ii) Revenue 19,449.65 Total 21,277.95 Total R&D Expenditure (as a % of Gross Revenue) 0.26%",
             (194.4965, 18.283, 212.7795)),
            ("Expenditure incurred on research and development (` in crores) Particulars 2025-26 2024-25 Capital - - Recurring 92 80 Total 92 80", (92, 0, 92)),
            ("Expenditure incurred on R&D (I in million) Particulars 2025-26 2024-25 A Capital Expenditure 3,879 3,795 B Net Revenue Expenditure 2,884 2,083 Total 6,763 5,878",
             (288.4, 387.9, 676.3)),
            ("The expenditure incurred on Research and Development during 2025-26: Particulars Amount in MINR 1. Capital 22 2. Revenue 5,989 3. Total 6,011", (598.9, 2.2, 601.1)),
            ("Expenditure on R&D Total -- D822 Crore", (822, None, 822)),
        ):
            with self.subTest(text[:60]):
                self.assertEqual(self.amounts(legal(text)), expected)

    def test_a_sentence(self):
        for text, expected in (
            ("The expenditure incurred on Research and Development: The Company spent Rs. 5,691.40 crore (including Rs. 4,687.45 crore on Capital Expenditure) "
             "for Research & Development work", (1003.95, 4687.45, 5691.4)),
            ("the Company has spent ` 37 Crores for Research and Development during the year. [Last year it was ` 39 Crore].", (37, None, 37)),
            ("The expenditure incurred on Research and Development ` 69.95 million", (6.995, None, 6.995)),
            ("Total expenditure incurred on research and development during the financial year 2025-26 was ` 260 Crore, out of which Opex was ` 249 Crore and Capex was ` 11 Crore.", (249, 11, 260)),
        ):
            with self.subTest(text[:60]):
                self.assertEqual(tuple(None if v is None else round(v, 3) for v in self.amounts(legal(text))), expected)

    def test_a_row_the_table_adds_stays_running_cost(self):
        text = "Expenditure on R&D: J in crore i) Capital 17.95 ii) Revenue 137.26 Contribution to a Research Company 28.99 Total R&D Expenses 184.20"
        self.assertEqual(self.amounts(legal(text))[0], 166.25)

    def test_the_groups_figure_where_the_report_confirms_it(self):
        parent = legal("Expenditure incurred on Research and Development ` Millions 2025-26 Capital 304.6 Recurring 4,991.5 Total 5,296.1")
        group = (89, "The Company’s R&D expenditure stood at ` 1,590 crore (4.7% of revenue) in FY26 and at ` 1,622 crore in FY25.")
        self.assertEqual(self.amounts(parent, group, sales=33653)[2], 1590)
        self.assertEqual(self.amounts(parent, (89, "R&D expenditure stood at ` 1,590 crore in FY26."), sales=33653)[2], 529.61)
        guided = (47, "The Company has guided for R&D expenditure of ₹1,590 crore, 4.7% of revenue, across the nine quarters")
        self.assertEqual(self.amounts(parent, guided, sales=33653)[2], 529.61)

    def test_a_figure_outside_the_legal_section_needs_a_second(self):
        row = "(₹ in lakhs) Vehicle Expenses 293.42 287.97 Research & Development 309.00 271.44 Travelling 384.39 364.72"
        self.assertEqual(read([(161, row)])["state"], "unclear")
        self.assertEqual(self.amounts((161, row), (209, row))[2], 3.09)

    def test_why_there_is_no_amount(self):
        for text, state in (
            ("The expenditure incurred on Research and Development: NIL", "nil"),
            ("Expenditure on Research & Development : • Capital: Nil • Revenue: Nil • Total: Nil", "nil"),
            ("Your Company has not incurred any expenditure on Research and Development during the year under review.", "nil"),
            ("The expenditure incurred on Research and Development: Not Applicable.", "not applicable"),
            ("Expenditure incurred on Research and Development: the cost is absorbed under the respective functional heads and is not separately identified.", "inside"),
            ("The expenditure incurred on research and development. Rs. 1,80,00,000/- till date.", "to date"),
            ("The expenditure incurred on Research and Development", "no amount"),
        ):
            with self.subTest(text[:70]):
                self.assertEqual(read([legal(text)])["state"], state)

    def test_what_is_not_research_spend(self):
        green = "Percentage of R&D and capital expenditure (capex) investments in specific technologies R&D 33.2% 28.1% Capex 4.10 crore"
        listed = "Other expenses comprise power, R&D expenses, carriage outward and CSR expenses. Other expenses was ₹ 1,444 crore as against ₹ 1,301 crore"
        self.assertEqual(read([(210, green), (54, listed), (55, listed)])["state"], "nothing found")


def document(symbol, url, at="2026-08-01"):
    return {"symbol": symbol, "url": url, "announced_at": at}


class WorkerTests(unittest.TestCase):
    def repo(self, held, documents):
        repo = MagicMock()
        repo.live_rows.return_value = held
        repo.put_live_rows.side_effect = lambda name, rows: setattr(repo.live_rows, "return_value", rows)
        repo.dated_documents.return_value = documents
        repo.nse_sectors_object.return_value = {"rows": [{"symbol": "BANK", "sector": "Financial Services"}, {"symbol": "A", "sector": "Healthcare"}, {"symbol": "UNCLASSIFIED"}]}
        return repo

    def test_only_the_newest_unread_report_of_a_company_that_makes_things(self):
        documents = [document("A", "a25", "2025-08-01"), document("A", "a26"), document("BANK", "b26"), document("C", "c26", "2026-09-01"), document("D", "d26")]
        held = {"A": {"url": "a25", "state": "nil"}, "D": {"url": "d26", "state": "nil"}}
        self.assertEqual([row["url"] for row in worker.due_reports(documents, held, {"BANK": "Financial Services"})], ["c26", "a26"])

    def test_a_refused_report_is_tried_three_times(self):
        repo = self.repo({}, [document("A", "a26")])
        with patch.object(worker, "read", return_value={"state": "nil"}), self.assertLogs(worker.logger):
            for _ in range(5):
                worker.run(repo, limit=5, fetch=MagicMock(side_effect=ValueError("403")))
        held = repo.live_rows.return_value
        self.assertEqual((held["A"]["state"], held["A"]["tries"], repo.put_live_rows.call_count), ("unread", 3, 3))

    def test_a_run_keeps_the_answer_and_no_file(self):
        import pymupdf

        with pymupdf.open() as pdf:
            pdf.new_page().insert_textbox((50, 50, 550, 300), LAW + "The expenditure incurred on Research and Development: Rs. 24.7 crore." + END)
            body = pdf.tobytes()
        repo = self.repo({}, [document("A", "a26"), document("C", "c26")])
        self.assertEqual(worker.run(repo, limit=1, fetch=lambda url: body)["amounts"], 1)
        name, rows = repo.put_live_rows.call_args.args
        self.assertEqual((name, rows["A"]["running"], rows["A"]["page"]), ("research-spend", 24.7, 1))
        self.assertLess(len(str(rows)), 700)

    def test_named_companies_are_read_again_and_the_rest_kept(self):
        repo = self.repo({"A": {"url": "a26", "state": "nil"}, "C": {"url": "c26", "state": "nil"}}, [document("A", "a26"), document("C", "c26")])
        with patch.object(worker, "research_pages", return_value=[]):
            counts = worker.run(repo, limit=5, symbols=["A"], fetch=lambda url: b"")
        self.assertEqual((counts["read"], set(repo.put_live_rows.call_args.args[1])), (1, {"A", "C"}))

    def test_a_long_run_saves_as_it_goes_over_what_another_wrote(self):
        repo = self.repo({}, [document(f"S{n}", f"u{n}") for n in range(90)])
        repo.live_rows.side_effect = [{}, {"OTHER": {"state": "nil"}}, {"OTHER": {"state": "nil"}}, {"OTHER": {"state": "nil"}}]
        with patch.object(worker, "research_pages", return_value=[]):
            self.assertEqual(worker.run(repo, limit=82, fetch=lambda url: b"")["read"], 82)
        self.assertEqual([len(call.args[1]) for call in repo.put_live_rows.call_args_list], [41, 81, 83])

    def test_without_r2_nothing_is_fetched(self):
        repo = self.repo(None, [document("A", "a26")])
        with self.assertLogs(worker.logger):
            self.assertEqual(worker.run(repo, limit=5, fetch=MagicMock(side_effect=AssertionError)), {})

    def test_a_cut_off_download_is_refused_and_a_zip_opened(self):
        zipped = io.BytesIO()
        with zipfile.ZipFile(zipped, "w") as archive:
            archive.writestr("notice.pdf", b"x")
            archive.writestr("report.pdf", b"%PDF report")
        for body, size, expected in ((b"%PDF", 9, None), (zipped.getvalue(), len(zipped.getvalue()), b"%PDF report")):
            response = MagicMock(headers={"Content-Length": str(size)})
            response.__enter__.return_value = response
            response.iter_content.return_value = [body]
            with patch("requests.get", return_value=response):
                if expected:
                    self.assertEqual(worker.download("u"), expected)
                else:
                    self.assertRaises(ValueError, worker.download, "u")


if __name__ == "__main__":
    unittest.main()
