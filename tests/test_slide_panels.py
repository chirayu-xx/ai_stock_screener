"""Whose a number on a chart is, by where it stands: the title over it, the period under it, the row and columns it is in.

The slides here are drawn letter by letter from plain text, so a test shows what it checks. Each is a way charts are
laid out, not one company's: several charts side by side, one chart under another, tiles, grouped columns.
"""

import itertools
import unittest

from sentiment.company_facts import _measured_from, verified_facts
from sentiment.slide_panels import COLUMNS, Slide, months_period


def slide(text: str) -> Slide:
    """A slide whose words stand where the letters of ``text`` do, 150 to its width."""
    words = []
    for row, line in enumerate(text.strip("\n").splitlines()):
        at = 0
        for word in line.split():
            at = line.index(word, at)
            words.append((float(at), row * 10.0, float(at + len(word)), row * 10.0 + 8, word))
            at += len(word)
    return Slide(words, COLUMNS)


TWO_BY_TWO = """
          Sugar Sales (lac quintals)                    Average Realisation (Rs/kg)

                      32.85                                             46.40
          30.34                                           40.53
          Q2FY26      Q2FY27                             Q2FY26        Q2FY27

                                    100.56                                          40.73
          55.80       57.35                              40.57         44.33
          H1FY26      H1FY27        FY26                 H1FY26        H1FY27       FY26
"""
BARS = {"Sugar Sales": {"30.34": "Q2 FY26", "32.85": "Q2 FY27", "55.80": "H1 FY26", "57.35": "H1 FY27", "100.56": "FY26"},
        "Average Realisation": {"40.53": "Q2 FY26", "46.40": "Q2 FY27", "40.57": "H1 FY26", "44.33": "H1 FY27", "40.73": "FY26"}}


class ChartTests(unittest.TestCase):
    def test_every_bar_goes_with_its_own_title_and_period_and_no_other(self):
        """All 100 ways to pair ten bars with two titles and five periods: ten are true."""
        drawn, periods = slide(TWO_BY_TWO), ("Q2 FY26", "Q2 FY27", "H1 FY26", "H1 FY27", "FY26")
        numbers = [(title, figure) for title, bars in BARS.items() for figure in bars]
        for (owner, figure), title, period in itertools.product(numbers, BARS, periods):
            with self.subTest(figure=figure, title=title, period=period):
                self.assertEqual(drawn.bears_out(figure, [title], period) is True, owner == title and BARS[owner][figure] == period)

    def test_another_period_is_told_from_a_title_it_does_not_stand_under(self):
        drawn = slide(TWO_BY_TWO)
        self.assertIs(drawn.bears_out("30.34", ["sugar sales"], "Q2 FY27"), False)
        self.assertIsNone(drawn.bears_out("30.34", ["average realisation"], "Q2 FY26"))
        self.assertIsNone(drawn.bears_out("99.99", ["sugar sales"], "Q2 FY26"))

    def test_the_title_that_fits_best_is_the_numbers(self):
        drawn = slide("""
              Net Sugar Recovery                  Sugar Recovery Pre-Sacrifice
              11.38      10.86                    11.57      11.75
              H1FY26     H1FY27                   H1FY26     H1FY27
""")
        self.assertIs(drawn.bears_out("10.86", ["net sugar recovery", "sugar recovery"], "H1 FY27"), True)
        self.assertIsNot(drawn.bears_out("11.75", ["net sugar recovery", "sugar recovery"], "H1 FY27"), True)

    def test_a_slide_of_one_chart_is_named_by_its_title(self):
        drawn = slide("""
Systematic Transactions
                                          48.03        51.04       48.72       46.72
                                          Sep-25       Mar-26      Jun-26      Sep-26
""")
        for figure, period in (("48.03", "Q2 FY26"), ("51.04", "Q4 FY26"), ("51.04", "FY26"), ("48.72", "Q1 FY27"), ("46.72", "H1 FY27")):
            self.assertIs(drawn.bears_out(figure, ["systematic transactions"], period), True, (figure, period))
        self.assertIs(drawn.bears_out("46.72", ["systematic transactions"], "Q1 FY27"), False)

    def test_a_tile_is_named_under_its_number(self):
        drawn = slide("""
          Q2FY26                Q2FY27
          75%                   82%
          Occupancy             Occupancy
""")
        self.assertIs(drawn.bears_out("75%", ["occupancy"], "Q2 FY26"), True)
        self.assertIs(drawn.bears_out("82%", ["occupancy"], "Q2 FY27"), True)
        self.assertIsNot(drawn.bears_out("82%", ["occupancy"], "Q2 FY26"), True)

    def test_a_slide_with_no_date_is_of_the_quarter_reported_and_no_other(self):
        drawn = slide("""
          12,000                     9,144
          Installed capacity         Order book
""")
        self.assertIs(drawn.bears_out("12,000", ["installed capacity"], "Q2 FY27", quarter="Q2 FY27"), True)
        for period in ("Q1 FY27", "FY26"):
            self.assertIsNot(drawn.bears_out("12,000", ["installed capacity"], period, quarter="Q2 FY27"), True)
        self.assertIsNot(drawn.bears_out("9,144", ["installed capacity"], "Q2 FY27", quarter="Q2 FY27"), True)


    def test_a_slice_of_a_stacked_bar_is_not_the_companys(self):
        """The top number is what the slices add to: 21.3 is 20.1 of its own and 1.2 bought in."""
        drawn = slide("""
              Milk Procurement
              19.5               21.3
              0.7                1.2
              18.8               20.1
              Q2FY26             Q2FY27
""")
        for figure, period, part, right in (("19.5", "Q2 FY26", "", True), ("21.3", "Q2 FY27", "", True), ("18.8", "Q2 FY26", "", False),
                                            ("20.1", "Q2 FY27", "", False), ("20.1", "Q2 FY27", "own farms", False)):
            with self.subTest(figure=figure, part=part):
                self.assertIs(drawn.bears_out(figure, ["milk procurement"], period, part) is True, right)

    def test_the_axis_under_a_bar_settles_its_quarter(self):
        drawn = slide(TWO_BY_TWO)
        for title, bars in BARS.items():
            for figure, period in bars.items():
                self.assertEqual(drawn.period_of(figure, [title])[:1], (period,), figure)
        self.assertEqual(drawn.period_of("30.34", ["average realisation"]), ())

    def test_a_thin_slices_number_beside_its_bar_still_makes_a_stack(self):
        drawn = slide("""
       Average Milk Procurement
       19.5          18.3
           0.7           0.9
       18.8          17.4
       Q2FY26        Q3FY26
""")
        for figure, total in (("19.5", True), ("18.3", True), ("18.8", False), ("17.4", False)):
            with self.subTest(figure=figure):
                self.assertIs(drawn.bears_out(figure, ["milk procurement"], "Q2 FY26" if figure in ("19.5", "18.8") else "Q3 FY26") is True, total)

    def test_a_footnote_that_holds_the_name_is_no_other_title(self):
        drawn = slide("""
            Capacity (mtpa) & Utilisation (%)
            177           183
            FY25          FY26
Note: cargo handling capacity is as on the last day of the year and includes assets under lease
""")
        self.assertTrue(drawn.bears_out("177", ["cargo handling capacity", "capacity"], "FY25"))

    def test_a_number_over_no_period_is_given_none(self):
        drawn = slide("""
       Milk Procurement
       19.5                                                                             42.0
       Q2FY26        Q3FY26
""")
        self.assertEqual(drawn.period_of("42.0", ["milk procurement"]), ())

    def test_a_line_of_another_measure_over_the_bars_is_no_stack(self):
        """70% cover over net bad loans of 1.41% and, beside it, 69%: 70 is not their sum, it is printed to other places."""
        drawn = slide("""
       NNPA Ratio
       69%        70%
       1.34%      1.41%
       Q1FY26     Q2FY26
""")
        self.assertTrue(drawn.bears_out("1.41%", ["nnpa ratio"], "Q2 FY26"))

    def test_a_number_among_words_is_no_bar(self):
        drawn = slide("""
   Operational Numbers (1 of 2)
       Net Sugar Recovery
       11.38      10.86
       H1FY26     H1FY27
""")
        self.assertEqual(drawn.period_of("10.86", ["net sugar recovery"])[:1], ("H1 FY27",))

    def test_a_number_alike_in_three_quarters_is_each_ones(self):
        drawn = slide("""
Group Operating Performance
Particulars        FY26       H1FY27     Q1FY27     Q2FY27
Bed Capacity       6,464      7,459      7,459      7,459
""")
        for period in ("H1 FY27", "Q1 FY27", "Q2 FY27"):
            self.assertIsNot(drawn.bears_out("7,459", ["bed capacity"], period, "", "Q2 FY27"), False, period)

    def test_the_year_to_date_is_the_half_year(self):
        text = """
Sales of key segments{}
Segments                    Q2FY27      FY27        FY26
Exports                     1,715       3,165       3,259
"""
        for over, held in ((", YTD", False), ("", True)):
            with self.subTest(over=over):
                self.assertIs(slide(text.format(over)).bears_out("3,259", ["sales of key segments"], "H1 FY26") is False, held)
        self.assertIs(slide(text.format(", YTD")).bears_out("3,259", ["sales of key segments"], "H1 FY27"), False)

    def test_a_part_told_by_colour_alone_is_not_taken(self):
        """Debt funds and passives over each other: which is whose is in the legend, unless the slide is one part's."""
        text = """
  {}
       QAAUM Split
       2.01          1.93
       1.81          1.86
       Q2FY27        Q1FY27
"""
        self.assertIsNot(slide(text.format("")).bears_out("1.93", ["qaaum"], "Q1 FY27", "debt"), True)
        self.assertTrue(slide(text.format("Debt funds")).bears_out("1.93", ["qaaum"], "Q1 FY27", "debt"))

    def test_a_footnotes_mark_and_a_serial_number_do_not_hide_a_row(self):
        drawn = slide("""
     Particulars                        H1FY27        H1FY26
     Individual assets (domestic)2      7,412.62      6,610.32
  1  Parkwood Tower                     0.04          0.07
""")
        for figure, right, wrong in (("6,610.32", "H1 FY26", "Q4 FY26"), ("0.04", "H1 FY27", "H1 FY26")):
            with self.subTest(figure=figure):
                self.assertTrue(drawn.in_a_table(figure))
                self.assertTrue(drawn.contradicts(figure, wrong))
                self.assertFalse(drawn.contradicts(figure, right))

    def test_two_bars_for_one_year_leave_the_year_as_read(self):
        """Gross and net bad loans side by side: 2.97 stands over FY23, but whose it is only its colour says."""
        drawn = slide("""
              GNPA, NNPA Ratio
              7.39%   3.22%       2.97%   1.21%
                  FY21                FY23
""")
        self.assertEqual(drawn.period_of("2.97%", ["nnpa ratio"]), ())

    def test_a_measure_over_rows_of_parts_names_them(self):
        drawn = slide(SECTIONS)
        rows = {("production", "Shrimp Feed"): ("1,52,743", "1,52,926"), ("production", "Shrimp Processing"): ("3,637", "4,082"),
                ("sales volume", "Shrimp Feed"): ("1,54,644", "1,52,888"), ("sales volume", "Shrimp Processing"): ("4,862", "3,874")}
        for (label, part), printed in rows.items():
            for said, named in itertools.product(("production", "sales volume"), ("Shrimp Feed", "Shrimp Processing")):
                for figure, period, at in itertools.product(printed, ("Q2 FY26", "Q2 FY27"), (0, 1)):
                    if figure != printed[at]:
                        continue
                    right = (said, named, period) == (label, part, ("Q2 FY26", "Q2 FY27")[at])
                    with self.subTest(figure=figure, said=said, named=named, period=period):
                        self.assertIs(drawn.bears_out(figure, [said], period, named) is True, right)

    def test_a_tables_heading_is_no_axis_of_the_tiles_over_it(self):
        drawn = slide("""
          1,155                                  1,872
          wagons dispatched                      wagons a year before
Segment            Q2 FY27        Q1 FY27        FY26
Freight            472            505            2,604
""")
        self.assertEqual(drawn.period_of("1,872", ["wagons dispatched", "wagons"]), ())

    def test_a_figure_read_under_the_wrong_bar_takes_its_axiss_period_and_says_so(self):
        said = {"scope": "company", "metric": "sugar sales", "kind": "actual", "figure": "32.85", "unit": "lac quintals", "negative": False,
                "period": "Q2 FY26", "quote": "Sugar Sales 32.85 Q2FY26"}
        found = verified_facts([said], TWO_BY_TWO, "presentation", [slide(TWO_BY_TWO)], "Q2 FY27")[0]
        self.assertEqual((found["held"], found["period"], found["period_read"], found["page"]), (None, "Q2 FY27", "Q2 FY26", 1))

    def test_a_growths_arrow_starts_over_the_bar_it_is_measured_from(self):
        """JSW Cement's "+4.6% YoY" stands over H1 FY26 and is H1 FY27's: 109 growths were given the year before's name."""
        drawn = "GGBS Volume Sold\n+4.6%\n2.68          2.80\nH1 FY26       H1 FY27"
        said = {"scope": "GGBS", "metric": "GGBS volume sold growth yoy", "kind": "actual", "figure": "+4.6%", "unit": "%", "negative": False,
                "quote": "GGBS Volume Sold +4.6% YoY"}
        for read, held in (("H1 FY27", False), ("Q2 FY24", True)):
            found = verified_facts([said | {"period": read}], drawn, "presentation", [slide(drawn)], "Q2 FY27")[0]
            self.assertEqual((found["period"], bool(found["held"])), (read, held), read)

    def test_what_a_growth_is_measured_from(self):
        for period, since in (("H1 FY27", ("H1 FY26",)), ("Q2 FY27", ("Q2 FY26", "Q1 FY27")), ("Q1 FY27", ("Q1 FY26", "Q4 FY26")), ("FY27", ("FY26",))):
            self.assertEqual(_measured_from(period), since)

    def test_a_small_number_needs_its_whole_row_on_the_slide(self):
        drawn = slide("Hotels   18\nManaged   419")
        self.assertTrue(drawn.prints("18 419"))
        self.assertFalse(drawn.prints("18 420"))


SECTIONS = """
Particulars                Q2FY26        Q2FY27
Production (MT)
Shrimp Feed                1,52,743      1,52,926
Shrimp Processing          3,637         4,082
Sales (MT)
Shrimp Feed                1,54,644      1,52,888
Shrimp Processing          4,862         3,874
"""


class DocumentTests(unittest.TestCase):
    def test_a_figure_on_a_slide_titled_for_a_part_is_not_the_companys(self):
        text = "Product Portfolio:    Motor\nMarket share of 10.3% maintained in H1 FY27\n\fLoss Ratio\nParticulars  H1 FY26  H1 FY27\nMotor  66.6%  65.4%\n"
        share = {"scope": "company", "metric": "market share", "kind": "actual", "figure": "10.3%", "unit": "%", "negative": False,
                 "period": "H1 FY27", "quote": "Market share of 10.3% maintained in H1 FY27"}
        motor = {**share, "scope": "Motor", "metric": "loss ratio", "figure": "65.4%", "quote": "Motor 65.4%"}
        self.assertEqual([found["held"] for found in verified_facts([share, motor], text, "presentation")], ["another part's slide", None])
        self.assertIsNone(verified_facts([{**share, "scope": "Motor"}, motor], text, "presentation")[0]["held"])
        # "Summary" is no part any figure is given for.
        self.assertIsNone(verified_facts([share, motor], text.replace(":    Motor", ": Summary"), "presentation")[0]["held"])


GROUPED = """
                            Owned                       Managed                     Total Operational
By Brand               Hotels       Keys           Hotels        Keys            Hotels         Keys
Taj                    30           5,124          52            7,540           95             13,849
Ginger                 67           5,954          95            4,412           162            10,366
Total                  136          13,399         234           19,091          390            34,213
"""


class TableTests(unittest.TestCase):
    def held(self, figure, scope, metric="rooms", period="Q2 FY27", drawn=GROUPED, **more):
        said = {"scope": scope, "metric": metric, "kind": "actual", "figure": figure, "unit": "rooms", "negative": False,
                "period": period, "quote": f"{scope} {figure}", **more}
        text = "\n".join(line for line in drawn.splitlines())
        return verified_facts([said], text, "presentation", [slide(drawn)], "Q2 FY27")[0]["held"]

    def test_a_group_of_columns_must_be_named_unless_it_is_the_total(self):
        for figure, scope, held in (("13,849", "Taj", None), ("5,124", "Taj", "another column's part"), ("5,124", "Taj, owned", None),
                                    ("7,540", "Taj managed", None), ("7,540", "Taj owned", "another column's part"),
                                    ("10,366", "Ginger", None), ("34,213", "company", None)):
            with self.subTest(figure=figure, scope=scope):
                self.assertEqual(self.held(figure, scope, chart="rooms"), held)

    def test_one_parts_row_is_not_anothers(self):
        self.assertIsNotNone(self.held("10,366", "Taj", chart="rooms"))

    def test_two_tables_side_by_side_keep_their_own(self):
        """KIMS's states stand side by side under the same six periods; Telangana's figures were given to Andhra Pradesh."""
        drawn = """
                          Telangana                                Andhra Pradesh
Particulars          FY26         Q1 FY27        Q2 FY27         FY26          Q1 FY27        Q2 FY27
ARPOB                69,450       77,009         75,731          25,595        25,448         26,113
"""
        for figure, scope, period, held in (("77,009", "Telangana", "Q1 FY27", None), ("25,448", "Andhra Pradesh", "Q1 FY27", None),
                                            ("77,009", "Andhra Pradesh", "Q1 FY27", "another column's part"),
                                            ("69,450", "Telangana", "Q2 FY27", "another column's period")):
            with self.subTest(figure=figure, scope=scope, period=period):
                self.assertEqual(self.held(figure, scope, "ARPOB", period, drawn, quote=f"ARPOB {figure}"), held)


class PeriodTests(unittest.TestCase):
    def test_a_month_end_is_the_period_it_closes(self):
        for text, names in (("Sep-26", ("Q2 FY27", "H1 FY27")), ("Jun-26", ("Q1 FY27",)), ("Mar-26", ("Q4 FY26", "FY26")),
                            ("Dec'25", ("Q3 FY26", "9M FY26")), ("Q2FY27", ("Q2 FY27",)), ("2021-22", ("FY22",)), ("FY 26", ("FY26",))):
            self.assertEqual(months_period(text), names, text)

    def test_an_empty_slide_says_nothing(self):
        self.assertIsNone(Slide([], 960.0).bears_out("12", ["capacity"], "FY26"))


if __name__ == "__main__":
    unittest.main()
