"""Banks' NPAs, margin and capital from their results filings, and the step that stores them."""

import unittest

from screener.bank_quality import parse, series
from storage.d1_layout import HAND_LAID
from tests.test_d1_backend import repository, sqlite_session
from workers import bank_quality

CRORE = 1e7


def document(balance=True, **changed):
    """Tamilnad Mercantile Bank's September 2026 quarter, as filed."""
    quarter = {
        "PercentageOfGrossNpa": 0.0061, "PercentageOfNpa": 0.0014, "GrossNonPerformingAssets": 3716700000,
        "NonPerformingAssets": 835900000, "ReturnOnAssets": 0.0218, "CET1Ratio": 0.3136,
        "InterestEarned": 18201600000, "InterestExpended": 10129900000, "OtherIncome": 2322400000,
        "OperatingProfitBeforeProvisionAndContingencies": 6415500000,
        "ProvisionsOtherThanTaxAndContingencies": 334200000, "ProfitLossForThePeriod": 4511400000,
    }
    sheet = {
        "Advances": 604290400000, "Assets": 859514200000, "Investments": 188000500000, "Deposits": 695458300000,
        "CashAndBalancesWithReserveBankOfIndia": 25315200000,
        "BalancesWithBanksAndMoneyAtCallAndShortNotice": 10000000000,
    } if balance else {}
    facts = [("OneD", quarter), ("OneI", sheet)]
    return "".join(
        f'<in-capmkt:{tag} contextRef="{context}" unitRef="INR">{changed.get(tag, value)}</in-capmkt:{tag}>'
        for context, tags in facts for tag, value in tags.items()
    )


def quarter(period_end="2026-09-30", **kwargs):
    return {"symbol": "TMB", "is_consolidated": False, "period_end": period_end,
            "document_url": f"https://x/{period_end}.xml", **parse(document(**kwargs))}


class SeriesTests(unittest.TestCase):
    def test_a_filing_gives_its_ratios_and_rates(self):
        row = series([quarter()])[0]
        self.assertEqual((row["gnpa"], row["nnpa"], row["roa"], row["cet1"]), (0.0061, 0.0014, 0.0218, 0.3136))
        self.assertAlmostEqual(row["nim_calc"], (18201.6 - 10129.9) * 4 / (604290.4 + 188000.5 + 35315.2), 5)
        self.assertAlmostEqual(row["credit_cost"], 334.2 * 4 / 604290.4, 5)

    def test_a_ratio_filed_in_another_unit_is_put_right(self):
        # Jana's March 2025 gross NPA was filed as 0.0003 against 2.76% of its loans.
        for filed in (0.61, 0.000061):
            with self.subTest(filed=filed):
                self.assertAlmostEqual(series([quarter(PercentageOfGrossNpa=filed)])[0]["gnpa"], 0.0061)

    def test_a_quarters_return_becomes_a_years(self):
        self.assertAlmostEqual(series([quarter(ReturnOnAssets=0.0054)])[0]["roa"], 0.0216)

    def test_a_ratio_its_own_amounts_contradict_is_not_kept(self):
        # Canara's consolidated June 2025 return: 1.17% filed, 0.72% by its profit and assets.
        row = series([quarter(ReturnOnAssets=0.0285)])[0]
        self.assertIsNone(row["roa"])
        self.assertAlmostEqual(row["roa_calc"], 0.021, 3)

    def test_a_blank_filed_as_zero_is_not_a_bank_without_bad_loans(self):
        row = series([quarter(PercentageOfGrossNpa=0, GrossNonPerformingAssets=0)])[0]
        self.assertIsNone(row["gnpa"])
        self.assertIsNone(row["gnpa_amount"])

    def test_a_quarter_with_no_balance_sheet_is_read_against_the_ones_beside_it(self):
        rows = [
            quarter("2026-09-30", Advances=600 * CRORE, GrossNonPerformingAssets=6 * CRORE, PercentageOfGrossNpa=0.01),
            quarter("2026-12-31", balance=False, ProvisionsOtherThanTaxAndContingencies=7 * CRORE),
        ]
        self.assertAlmostEqual(series(rows)[1]["credit_cost"], 28 / 600, 5)
        rows.append(quarter("2027-03-31", Advances=800 * CRORE))
        self.assertAlmostEqual(series(rows)[1]["credit_cost"], 28 / 700, 5)  # midway, once the next is filed

    def test_stored_rows_come_back_unchanged(self):
        once = series([quarter("2026-06-30", balance=False), quarter(ReturnOnAssets=0.0054, PercentageOfNpa=0.14)])
        self.assertEqual(series(once), once)

    def test_no_balance_sheet_at_all_leaves_the_ratios_unknown(self):
        row = series([quarter(balance=False)])[0]
        self.assertEqual([row[name] for name in ("gnpa", "roa", "nim_calc", "credit_cost")], [None] * 4)


class Fetcher:
    def __init__(self, documents):
        self.documents, self.asked = documents, []

    def fetch_many(self, urls):
        self.asked += urls
        return [self.documents.get(url) for url in urls]


class WorkerTests(unittest.TestCase):
    def setUp(self):
        session, self.db = sqlite_session(HAND_LAID["bank_quality"].read_text())
        self.repo = repository(session)
        self.filings = [self.filing("2026-06-30"), self.filing("2026-09-30"), self.filing("2026-09-30", "INFY", "INDAS")]
        self.repo.stored_filing_documents = lambda: self.filings
        self.documents = {"TMB-2026-06-30": document(balance=False), "TMB-2026-09-30": document()}

    @staticmethod
    def filing(period_end, symbol="TMB", taxonomy="BANKING", url=None):
        return {"symbol": symbol, "period_end": period_end, "is_consolidated": False, "taxonomy": taxonomy,
                "document_url": url or f"{symbol}-{period_end}"}

    def run_worker(self, **kwargs):
        fetcher = Fetcher(self.documents)
        return bank_quality.run(self.repo, fetcher=fetcher, **kwargs), fetcher.asked

    def test_only_banks_are_read_and_each_filing_once(self):
        counts, asked = self.run_worker()
        self.assertEqual(asked, ["TMB-2026-06-30", "TMB-2026-09-30"])
        self.assertEqual(counts, {"due": 2, "stored": 2, "failed": 0})
        self.assertEqual([row["gnpa"] for row in self.repo.bank_quality()], [0.0061, 0.0061])
        self.assertEqual(self.run_worker(), ({"due": 0, "stored": 0, "failed": 0}, []))

    def test_a_revision_replaces_its_quarter(self):
        self.run_worker()
        self.filings[1] = self.filing("2026-09-30", url="revised")
        self.documents["revised"] = document(PercentageOfGrossNpa=0.0071, GrossNonPerformingAssets=4300000000)
        self.assertEqual(self.run_worker()[1], ["revised"])
        self.assertEqual({row["period_end"]: row["gnpa"] for row in self.repo.bank_quality()}["2026-09-30"], 0.0071)

    def test_a_refused_document_is_asked_for_again(self):
        del self.documents["TMB-2026-09-30"]
        self.assertEqual(self.run_worker()[0], {"due": 2, "stored": 1, "failed": 1})
        self.assertEqual(self.run_worker()[1], ["TMB-2026-09-30"])

    def test_a_dry_run_writes_nothing(self):
        self.run_worker(dry_run=True)
        self.assertEqual(self.repo.bank_quality(), [])


if __name__ == "__main__":
    unittest.main()
