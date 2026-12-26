"""What a company plans, from the figures read in its calls and decks."""

import unittest

from screener import guidance
from screener.guidance import CRORE, Part, Target, none_given
from screener.planned_figures import planned


def figure(metric, low, quote, *, high=None, period="FY27", unit="%", **more):
    return {"metric": metric, "scope": "company", "part": None, "period": period, "value_low": low, "value_high": high,
            "base_unit": unit, "basis": None, "kind": "guidance", "held": None, "quote": quote, **more}


def read(*facts, filed_on="2026-11-04", source="transcript"):
    return planned("AARTIPHARM", [{"filed_on": filed_on, "source": source, "facts": list(facts)}])


class PlannedTests(unittest.TestCase):
    def test_a_part_keeps_its_name_and_a_base_year_is_no_older_guidance(self):
        [found] = read(figure("revenue growth yoy", 40, "our target of 40% to 50% revenue growth over last year on this segment",
                              high=50, scope="CDMO/CMO"))
        self.assertEqual((found["part"], found["value_low"], found["value_high"], found["due"]), ("CDMO/CMO", 40, 50, "FY27"))
        self.assertEqual(found["title"], "CDMO/CMO revenue growth yoy of 40-50 %")

    def test_rupees_are_put_in_crore(self):
        [found] = read(figure("revenue", 1065 * CRORE, "Rs 10,650 Mn revenue in FY27", unit="INR"))
        self.assertEqual((found["value_low"], found["unit"]), (1065, "Rs crore"))

    def test_an_undated_rupee_target_takes_the_year_its_sentence_gives(self):
        for said, due in (("Rs 250 Cr revenue in ~3 years", "FY30"), ("INR10,000 crores plus by 2031", "FY31"),
                          ("INR5,000 crores in the next 2 to 3 years", "FY30")):
            with self.subTest(said):
                self.assertEqual(read(figure("revenue target", 250 * CRORE, said, unit="INR", period=None))[0]["due"], due)
        xanthine = "Yes, if the prices remain high, we expect this to go up to INR1,400 crores to INR1,500 crores."
        self.assertEqual(read(figure("revenue", 1400 * CRORE, xanthine, unit="INR", period=None)), [])
        self.assertIsNone(read(figure("revenue growth", 20, "we grow at 20%", period=None))[0]["due"])

    def test_what_is_no_plan_for_a_year_of_the_whole_accounts_is_left_out(self):
        said = "EBITDA margin of 8% in FY27"
        for reason, more in (("happened", {"kind": "actual"}), ("held", {"held": "a date"}), ("half a year", {"period": "H2 FY27"}),
                             ("other accounts", {"basis": "pre-Ind AS"}), ("one entity", {"basis": "standalone"}),
                             ("replaced", {"quote": "you had guided for 8%"}), ("a ratio", {"metric": "net debt to EBITDA"}),
                             ("with other income", {"metric": "EBITDA margin including other income"}),
                             ("a share", {"metric": "export share of revenue"})):
            with self.subTest(reason):
                self.assertEqual(read(figure("EBITDA margin", 8, said) | more), [])
        self.assertEqual(len(read(figure("EBITDA margin", 8, said), figure("EBITDA margin", 8, said))), 1)

    def test_a_slides_bare_number_is_not_taken(self):
        """Welspun Enterprises' deck, 23 Nov 2026: "~11,000 FY27E" was read as the revenue of a company of Rs 3,600 crore."""
        bare = figure("revenue", 11000 * CRORE, "~11,000 FY27E", unit="INR")
        self.assertEqual(read(bare, source="presentation"), [])
        self.assertEqual(len(read(bare | {"quote": "Revenue ~11,000 FY27E"}, source="presentation")), 1)
        self.assertEqual(len(read(bare | {"quote": "we should be at 11,000 this year"})), 1, "on a call the question named it")
        self.assertEqual(read(figure("revenue CAGR", 15, "15% CAGR", period=None), source="presentation"), [])

    def test_a_sales_target_whose_sentence_names_no_time_is_not_dated(self):
        """Jindal Steel, FY27 by the reader: "almost INR 1 lakh crores of the revenue, which ... is going to be achieved"."""
        said = "almost INR 1 lakh crores of the revenue, which is going to be achieved"
        self.assertEqual(read(figure("revenue", 100000 * CRORE, said, unit="INR")), [])
        self.assertEqual(len(read(figure("revenue growth", 20, "we expect 20% growth"))), 1)

    def test_a_planned_figure_counts_only_as_the_models_read_it(self):
        entries = read(figure("EBITDA margin", 15, "if it was not there, my EBITDA margin would have been 15%"))
        rules = {"since": "2026-04-01", "sales": 100 * CRORE, "names": set(), "printed": guidance.in_quotes}
        self.assertEqual(guidance.read(entries, **rules), none_given())
        found = guidance.read(entries, meant=lambda entry: [["", "ebitda_margin", 15, 15]], **rules)
        self.assertAlmostEqual(found.margin[27].value, 0.15)


def target(value, said="2026-11-05"):
    return Target(value, said, "")


class FilledTests(unittest.TestCase):
    def test_the_ledger_wins_unless_the_figure_is_a_later_quarters(self):
        own = none_given()._replace(margin={27: target(0.12, "2026-08-07")}, growth={27: target(0.30)})
        planned = none_given()._replace(margin={27: target(0.105, "2026-11-07")}, growth={27: target(0.25), 28: target(0.20)})
        found = guidance.filled(own, planned, 27)
        self.assertEqual({due: held.value for due, held in found.margin.items()}, {27: 0.105})
        self.assertEqual({due: held.value for due, held in found.growth.items()}, {27: 0.30, 28: 0.20})

    def test_undated_growth_does_not_displace_a_later_target(self):
        undated = none_given()._replace(growth={None: target(0.25)})
        self.assertIn(None, guidance.filled(none_given()._replace(sales={27: target(350.0)}), undated, 27).growth)
        self.assertEqual(guidance.filled(none_given()._replace(sales={30: target(500.0)}), undated, 27).growth, {})

    def test_a_part_takes_the_years_the_ledger_lacks(self):
        own = none_given()._replace(parts={"CDMO": Part(0.13, {}, {27: target(0.40)})})
        planned = none_given()._replace(parts={"CDMO": Part(0.13, {}, {27: target(0.45), 28: target(0.40)}),
                                               "API": Part(0.30, {}, {None: target(0.10)})})
        parts = guidance.filled(own, planned, 27).parts
        self.assertEqual({due: held.value for due, held in parts["CDMO"].growth.items()}, {27: 0.40, 28: 0.40})
        self.assertIn("API", parts)


if __name__ == "__main__":
    unittest.main()
