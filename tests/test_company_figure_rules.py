"""Rules on company figures, tested by the kind of mistake and not by the company it was first seen in.

Each class is one way a figure goes wrong in production: the wrong owner, the wrong size, an impossible value,
a figure that is no amount, a reply that is not what was asked for. `InvariantTests` folds made-up companies of
every industry group and asserts what must hold whatever is read. The real figures are in
tests/fixtures/company_facts/checked_figures.json: 291, each checked by hand against its deck or call.
"""

import json
import random
import unittest
from pathlib import Path

from screener.business_figures import (
    disagrees_with_filings,
    fold,
    groups,
    period_key,
    said_by,
    said_in,
    uncharted,
    with_its_businesses,
)
from sentiment.company_facts import amount, verified_facts

CHECKED = json.loads((Path(__file__).parent / "fixtures/company_facts/checked_figures.json").read_text())
#: One rupee amount, Rs 1,234 crore, as companies head their tables.
SCALES = (("1,234", "Rs crore"), ("1,234", "Rs. Crs."), ("1,234", "₹ in Cr"), ("1,23,400", "Rs. in Lakhs"),
          ("1,23,400", "₹ Lacs"), ("1,23,400", "INR Lac"), ("12,340", "Rs. mn"), ("12,340", "₹ Mln"),
          ("12,340", "INR Million"), ("12.34", "₹ bn"), ("12.34", "Rs billion"), ("12.34", "INR bln"),
          ("1,23,40,000", "Rs. '000"), ("1.234", "₹ '000 Cr"), ("₹1,234 crore", ""), ("Rs. 12.34 bn", "Rs crore"))


def fact(metric="EBITDA margin", value=18.0, unit="%", scope="company", period="Q2 FY27", **more):
    return {"scope": scope, "basis": None, "metric": metric, "kind": "actual", "figure": f"{value}", "unit": unit,
            "negative": False, "period": period, "quote": f"{scope} {metric} {value}", "value_low": value,
            "value_high": value, "base_unit": unit, "held": None, "page": 3, **more}


def reading(*facts, source="presentation", source_id="deck", filed_on="2026-11-04"):
    return {"source": source, "source_id": source_id, "filed_on": filed_on, "facts": list(facts)}


def charted(out):
    """Every charted value, whatever it was quoted from."""
    return {(d["key"], p["scope"], p["basis"], q["period"], q["low"], q["high"])
            for d in (out or {"drivers": []})["drivers"] for p in d["parts"] for q in p["points"]}


def scopes(*written, symbol="ABC"):
    """The parts shown for one margin said once under each scope, each in its own quarter."""
    periods = [f"Q{q} FY{y}" for y in (26, 27) for q in (1, 2, 3, 4)]
    out = fold(symbol, "Personal Care", [reading(*(
        fact(scope=scope, value=10 + n, period=periods[n]) for n, scope in enumerate(written)))])
    return [part["scope"] for part in out["drivers"][0]["parts"]]


class OwnerTests(unittest.TestCase):
    def test_one_part_spelt_several_ways_is_one_series(self):
        for written in (("Gold Loan", "Gold Loans", "gold loan business", "Gold Loans"),
                        ("Insurance vertical", "Insurance", "Insurance"), ("EVs", "EV business", "EV"),
                        ("USA - Ohio operations", "USA – Ohio Operations"), ("Domestic", "India business", "India Operations"),
                        ("Value-Added Hair Oil", "Value Added Hair Oils"), ("high tech", "high-tech vertical"),
                        ("the paints business", "Paint segment", "paint division")):
            with self.subTest(written):
                self.assertEqual(len(scopes(*written)), 1)

    def test_the_name_shown_is_the_one_used_most(self):
        self.assertEqual(scopes("gold loan business", "Gold Loans", "Gold Loans"), ["Gold Loans"])

    def test_different_parts_stay_apart(self):
        for written in (("Home Loans", "Home Loans (Managed)"), ("Gold Loans", "Home Loans"), ("company", "company (excl BPS)"),
                        ("Vijayanagar BF-3", "Vijayanagar BF-4"), ("Europe", "Rest of the world"), ("2W", "3W"),
                        ("India business", "International business"), ("Financial services", "company"), ("Gas", "Oil & Gas")):
            with self.subTest(written):
                self.assertEqual(len(scopes(*written)), 2)

    def test_the_whole_company_goes_by_many_names(self):
        for written in ("company", "Consolidated", "Group", "Overall", "Total company", "the Company", "Consolidated Group",
                        "Asset quality", "Balance Sheet Stability", "Profitability", "Key financial highlights",
                        "JSWSTEEL", "JSW Steel Consolidated Operations"):
            with self.subTest(written):
                self.assertEqual(scopes(written, symbol="JSWSTEEL"), [""])

    def test_a_figure_both_the_groups_and_the_banks_shows_neither(self):
        # Kotak, Q2 FY27: return on assets of 2.1% for the group and 1.92% for the bank, neither said so.
        out = fold("KOTAKBANK", "Private Sector Bank", [reading(
            fact("ROA", 2.1), fact("ROA", 1.92, scope="Profitability"))])
        self.assertIsNone(out)


class UndatedTests(unittest.TestCase):
    """A figure with no date: today's where it is a level on a slide, else nobody can say whose quarter it is."""

    def shown(self, *facts, **more):
        return {(row[0], row[1], row[3], row[4]) for row in charted(fold("X", "Railway Wagons", [reading(*facts, **more)]))}

    def test_a_level_on_a_slide_is_the_quarters_reported(self):
        book = fact("order book", 15369.0, "INR", period=None)
        self.assertEqual(self.shown(book), {("order_book", "", "Q2 FY27", 15369.0)})
        self.assertEqual(self.shown(book, filed_on="2026-05-20"), {("order_book", "", "Q4 FY26", 15369.0)})

    def test_it_gives_way_to_a_dated_one(self):
        self.assertEqual(self.shown(fact("order book", 15369.0, "INR", period=None), fact("order book", 14920.0, "INR")),
                         {("order_book", "", "Q2 FY27", 14920.0)})

    def test_a_flow_a_part_and_a_call_are_not_dated_for_it(self):
        self.assertEqual(self.shown(fact("wagons delivered", 2100.0, "wagons", period=None)), set())
        self.assertEqual(self.shown(fact("order book", 7000.0, "INR", "Maintenance JV", period=None)), set())
        # "We were at 17,000 at the starting point five years ago" (M&M's call).
        self.assertEqual(self.shown(fact("order book", 17000.0, "INR", period=None), source="transcript"), set())


class VersionTests(unittest.TestCase):
    """A figure said without its version, where a document gives standalone and consolidated ones."""

    def shown(self, *facts):
        return {(row[2], row[4]) for row in charted(fold("X", "Pharmaceuticals", [reading(*facts)]))}

    def test_an_unlabelled_figure_that_is_the_standalone_one_is_not_the_companys(self):
        self.assertEqual(self.shown(fact(value=22.7), fact(value=22.7, basis="standalone, pre-ESOP"),
                                    fact(value=19.3, basis="consolidated, pre-ESOP")), {("consolidated, pre-esop", 19.3)})

    def test_it_stays_where_no_version_contradicts_it(self):
        self.assertEqual(self.shown(fact(value=22.7), fact(value=22.7, basis="standalone")), {(None, 22.7)})
        self.assertEqual(self.shown(fact(value=19.3), fact(value=22.7, basis="standalone")), {(None, 19.3)})


class LinesOwnNameTests(unittest.TestCase):
    """A part that only repeats the line's name is the company, and gives way to what is surely the company's."""

    def advances(self, *facts):
        return {(row[1], row[3], row[4]) for row in charted(fold("X", "Private Sector Bank", [reading(*facts)]))}

    def test_it_fills_the_companys_line(self):
        self.assertEqual(self.advances(fact("advances", 1005.0, "INR", "advances", "Q2 FY26"),
                                       fact("net advances", 1423.0, "INR")),
                         {("", "Q2 FY26", 1005.0), ("", "Q2 FY27", 1423.0)})

    def test_it_never_argues_with_the_companys_figure(self):
        self.assertEqual(self.advances(fact("advances", 5828.0, "INR", "Advances"), fact("net advances", 5772.0, "INR")),
                         {("", "Q2 FY27", 5772.0)})


class AnothersSlideTests(unittest.TestCase):
    """A joint venture's, subsidiary's or division's accounts in a deck, read as the company's own."""

    FILED = [{"period_end": end, "is_consolidated": whole, "lines": {"revenue": revenue, "other_income": 10.0}}
             for end, revenue in (("2025-06-30", 90.0), ("2025-09-30", 100.0), ("2025-12-31", 110.0),
                                  ("2026-03-31", 100.0), ("2026-06-30", 120.0), ("2026-09-30", 130.0))
             for whole in (True, False)]

    def shown(self, *facts, filed=None, **more):
        """The pages whose EBITDA margin is charted."""
        out = fold("X", "Personal Care", [reading(*facts, **more)], self.FILED if filed is None else filed)
        return {q["page"] for d in (out or {"drivers": []})["drivers"] for p in d["parts"] for q in p["points"]}

    def slide(self, *sales, page=3, metric="Revenue from operations", **more):
        return [fact(page=page, scope=more.get("scope", "company")),
                *(fact(metric, value, "INR", period=period, page=page, **more) for period, value in sales)]

    def test_accounts_that_are_not_the_companys_are_left_out_with_their_slide(self):
        own = [fact(value=19.0, period="Q1 FY27", page=9)]
        # A quarter, a half, nine months and a year; one match is chance where the other figure is off.
        for sales in ([("Q2 FY27", 45.0)], [("H1 FY27", 290.0)], [("9M FY26", 200.0)], [("FY26", 464.0)],
                      [("FY26", 464.0), ("H1 FY27", 250.0)]):
            with self.subTest(sales):
                self.assertEqual(self.shown(*self.slide(*sales), *own), {9})

    def test_a_margin_is_checked_against_its_filing_by_the_quarter_alone(self):
        filed = [{"period_end": end, "is_consolidated": True, "lines": {"revenue": 100.0, "operating_profit": 40.0, "other_income": 14.0}}
                 for end in ("2026-06-30", "2026-09-30")]
        for period in ("Q2 FY27", "H1 FY27"):
            # 40% with other income, 26% without: a company may count some of it.
            for value, shown in ((46.6, set()), (-40.0, set()), (44.0, {3}), (33.0, {3}), (22.0, {3}), (20.0, set())):
                with self.subTest(period=period, value=value):
                    # Over a half year the filed profit has one-off gains in it: Themis's own -26.5% is right.
                    shown = shown if period.startswith("Q") else {3}
                    self.assertEqual(self.shown(fact(value=value, period=period, figure=str(value)), filed=filed), shown)

    def test_the_first_consolidated_quarter_has_no_half_year_to_match(self):
        filed = [{"period_end": end, "is_consolidated": whole, "lines": {"revenue": revenue}} for end, whole, revenue in (
            ("2026-06-30", False, 82.0), ("2026-09-30", False, 81.0), ("2026-09-30", True, 96.0))]
        sales = [("Q2 FY27", 96.0), ("H1 FY27", 179.0)]
        self.assertEqual(self.shown(*self.slide(*sales), filed=filed), {3})

    def test_the_companys_own_accounts_stay(self):
        for sales in ([("Q2 FY27", 130.0)], [("H1 FY27", 250.0)], [("9M FY26", 300.0)], [("FY26", 400.0)],
                      [("Q2 FY27", 134.0)], [("Q2 FY27", 130.0), ("H1 FY27", 250.0), ("FY26", 999.0)]):
            with self.subTest(sales):
                self.assertEqual(self.shown(*self.slide(*sales)), {3})
        # "Total income" holds other income, and some print it as their revenue.
        for metric in ("Total income", "Total revenue"):
            self.assertEqual(self.shown(*self.slide(("Q2 FY27", 140.0), ("H1 FY27", 270.0), metric=metric)), {3})

    def test_standalone_accounts_are_the_companys_too(self):
        filed = [row if row["is_consolidated"] else {**row, "lines": {"revenue": 60.0}} for row in self.FILED]
        for sales in (130.0, 60.0):
            self.assertEqual(self.shown(*self.slide(("Q2 FY27", sales)), filed=filed), {3})

    def test_what_cannot_be_checked_is_not_held_against_a_slide(self):
        off = ("Q2 FY27", 45.0)
        for more in ({"base_unit": "USD"}, {"kind": "target"}, {"held": "no scope"}):
            self.assertEqual(self.shown(*self.slide(off, **more)), {3}, more)
        self.assertEqual(self.shown(*self.slide(("FY24", 45.0), ("FY27", 45.0), (None, 45.0))), {3})  # not filed, or not whole
        self.assertEqual(self.shown(*self.slide(off), filed=[]), {3})
        self.assertEqual(self.shown(*self.slide(off, page=None), source="transcript"), {None})  # a call is one page
        self.assertEqual(self.shown(fact(), fact("EBITDA", 45.0, "INR")), {3})  # each company's EBITDA is its own

    def test_a_named_part_on_anothers_slide_keeps_its_name_and_stays(self):
        self.assertEqual(self.shown(*self.slide(("Q2 FY27", 45.0)), fact(scope="Exports", value=30.0)), {3})
        self.assertEqual(self.shown(*self.slide(("Q2 FY27", 45.0), scope="Exports")), {3})

    def test_the_figures_left_out_are_counted_and_the_readings_untouched(self):
        readings = [reading(*self.slide(("Q2 FY27", 45.0)), fact(value=19.0, period="Q1 FY27", page=9))]
        before = json.dumps(readings)
        self.assertEqual(fold("X", "Personal Care", readings, self.FILED)["held"]["another's slide"], 2)
        self.assertEqual(json.dumps(readings), before)


class LevelTests(unittest.TestCase):
    """A level (beds, a loan book, a debt) stands at one height on one day, and none is as large as its parts."""

    def beds(self, *facts, **more):
        out = fold("ABC", "Hospital", [reading(*facts, **more)])
        self.held = out["held"] if out else {}
        return {(scope, period): low for key, scope, _, period, low, _ in charted(out) if key == "operational_beds"}

    def bed(self, value, period="Q2 FY27", metric="operational beds", **more):
        return fact(metric, value, "beds", period=period, **more)

    def test_a_half_years_level_is_its_last_quarters(self):
        for said, shown in (("H1 FY27", "Q2 FY27"), ("9M FY26", "Q3 FY26"), ("H2 FY26", "Q4 FY26"), ("FY26", "FY26")):
            self.assertEqual(self.beds(self.bed(400, said)), {("", shown): 400}, said)

    def test_it_gives_way_to_the_quarters_own(self):
        # "56 centres in H1" are those opened in it, beside the 303 there are.
        self.assertEqual(self.beds(self.bed(303), self.bed(56, "H1 FY27")), {("", "Q2 FY27"): 303})

    def test_a_flows_half_year_stays_a_half_year(self):
        out = fold("ABC", "Hospital", [reading(fact("occupancy", 61.0, period="H1 FY27"))])
        self.assertEqual({row[3] for row in charted(out)}, {"H1 FY27"})

    def test_a_part_larger_than_its_whole_shows_neither(self):
        self.assertEqual(self.beds(self.bed(400), self.bed(900, scope="Delhi"), self.bed(120, scope="Agra")),
                         {("Agra", "Q2 FY27"): 120})
        self.assertEqual(self.held["part over whole"], 2)
        self.assertEqual(len(self.beds(self.bed(400), self.bed(400, scope="Delhi"))), 2)

    def test_no_whole_from_that_document_is_believed_while_it_is_smaller_than_the_part(self):
        # The year before from another slide of it goes too; a whole the part fits in stays, and so does another document's.
        facts = (self.bed(400), self.bed(900, scope="Delhi"), self.bed(350, "Q2 FY26", page=7), self.bed(1500, "Q4 FY26"))
        self.assertEqual(self.beds(*facts), {("", "Q4 FY26"): 1500})
        out = fold("ABC", "Hospital", [reading(*facts), reading(self.bed(380, "Q1 FY26"), source_id="older", filed_on="2025-08-04")])
        self.assertEqual({row[3] for row in charted(out) if not row[1]}, {"Q1 FY26", "Q4 FY26"})

    def test_a_year_that_ends_at_two_heights_shows_neither(self):
        self.assertEqual(self.beds(self.bed(400, "Q4 FY26"), self.bed(520, "FY26"), self.bed(530)), {("", "Q2 FY27"): 530})
        self.assertEqual(len(self.beds(self.bed(400, "Q4 FY26"), self.bed(400, "FY26"))), 2)

    def test_how_far_it_moved_is_not_where_it_stands(self):
        for name in ("beds added", "addition to operational beds", "increase in beds", "beds opened", "incremental beds"):
            with self.subTest(name):
                self.assertEqual(self.beds(self.bed(400), self.bed(60, "Q1 FY27", name, chart="operational_beds")),
                                 {("", "Q2 FY27"): 400})
        self.assertEqual(self.beds(self.bed(400), self.bed(60, "Q1 FY27", figure="+60")), {("", "Q2 FY27"): 400})
        self.assertEqual(self.held["another measure"], 1)

    def test_a_series_that_stopped_years_ago_is_not_shown(self):
        self.assertEqual(self.beds(self.bed(100, "FY19"), self.bed(120, "FY20")), {})
        self.assertEqual(self.beds(self.bed(100, "FY19"), self.bed(400)), {("", "FY19"): 100, ("", "Q2 FY27"): 400})


class NotOverTests(unittest.TestCase):
    """An actual figure of a period that had not ended when its document was filed is not that period's."""

    def shown(self, driver_fact, filed_on):
        return {row[3] for row in charted(fold("ABC", "Hospital", [reading(driver_fact, filed_on=filed_on)]))}

    def test_a_flow_waits_for_its_period_to_end(self):
        for period, filed_on, shown in (("Q3 FY27", "2026-11-04", False), ("Q3 FY27", "2026-12-31", True),
                                        ("FY27", "2027-03-30", False), ("FY27", "2027-03-31", True),
                                        ("H1 FY27", "2026-09-29", False), ("9M FY27", "2027-01-20", True),
                                        ("H2 FY27", "2027-02-01", False), ("Q4 FY26", "2026-05-20", True)):
            with self.subTest(period=period, filed_on=filed_on):
                self.assertEqual(self.shown(fact("occupancy", 61.0, period=period), filed_on), {period} if shown else set())

    def test_a_level_may_be_the_running_quarters_and_no_later_ones(self):
        for period, shown in (("Q3 FY27", True), ("Q4 FY27", False), ("FY27", False)):
            with self.subTest(period):
                self.assertEqual(self.shown(fact("operational beds", 400, "beds", period=period), "2026-11-04"),
                                 {period} if shown else set())

    def test_a_plan_needs_no_period_to_be_over(self):
        out = fold("ABC", "Hospital", [reading(fact("operational beds", 900, "beds", period="FY28", kind="target"))])
        self.assertEqual([plan["period"] for plan in out["planned"]], ["FY28"])


class ContradictionTests(unittest.TestCase):
    """Two documents of one quarter that say two things show neither; a later quarter's restates."""

    def occupancy(self, *said):
        readings = [reading(fact("occupancy", value, figure=figure, period=period), source=source, source_id=str(n), filed_on=filed_on)
                    for n, (value, figure, period, source, filed_on) in enumerate(said)]
        return {row[3]: row[4] for row in charted(fold("ABC", "Hospital", readings))}

    def test_neither_is_shown(self):
        deck, call = (68.0, "68%", "H1 FY27", "presentation", "2026-11-12"), (56.0, "56%", "H1 FY27", "transcript", "2026-11-18")
        self.assertEqual(self.occupancy(deck, call), {})
        self.assertEqual(self.occupancy(call, deck), {})

    def test_two_roundings_are_one_value(self):
        for exact, round_, words in ((36.2, 37.0, "about 37%"), (55.7, 56.0, "56%"), (2.4, 3.0, "3%"), (36.2, 37.5, "37.5%")):
            with self.subTest(words):
                self.assertEqual(self.occupancy((exact, f"{exact}%", "Q2 FY27", "presentation", "2026-11-12"),
                                                (round_, words, "Q2 FY27", "transcript", "2026-11-18")), {"Q2 FY27": exact})

    def test_a_later_quarters_document_restates(self):
        self.assertEqual(self.occupancy((61.0, "61%", "Q1 FY27", "presentation", "2026-08-04"),
                                        (54.0, "54%", "Q1 FY27", "presentation", "2026-11-04")), {"Q1 FY27": 54.0})


class OnePartTwiceTests(unittest.TestCase):
    def parts(self, first, second, *values):
        said = [fact(scope=scope, value=value, period=period) for scope, column in ((first, 0), (second, 1))
                for period, *both in values for value in [both[column]] if value is not None]
        return {(row[1], row[3]): row[4] for row in charted(fold("ABC", "Personal Care", [reading(*said)]))}

    def test_a_longer_name_with_the_same_figures_is_the_same_part(self):
        self.assertEqual(self.parts("Warora", "Warora Power Project", ("Q1 FY27", 11.0, 11.0), ("Q2 FY27", 12.0, 12.0), ("FY26", None, 9.0)),
                         {("Warora Power Project", "FY26"): 9.0, ("Warora Power Project", "Q1 FY27"): 11.0, ("Warora Power Project", "Q2 FY27"): 12.0})

    def test_one_period_alike_is_chance_and_one_apart_is_another_part(self):
        for values in ([("Q2 FY27", 12.0, 12.0)], [("Q1 FY27", 11.0, 11.0), ("Q2 FY27", 12.0, 12.0), ("FY26", 9.0, 7.0)]):
            shown = self.parts("civil power", "civil non power", *values)
            self.assertEqual(len({scope for scope, _ in shown}), 2, values)

    def test_names_that_share_no_words_stay_apart(self):
        shown = self.parts("Europe", "Asia", ("Q1 FY27", 11.0, 11.0), ("Q2 FY27", 12.0, 12.0))
        self.assertEqual(len({scope for scope, _ in shown}), 2)


class SizeTests(unittest.TestCase):
    def test_one_amount_is_one_number_under_every_heading(self):
        for figure, unit in SCALES:
            with self.subTest(figure=figure, unit=unit):
                self.assertEqual(amount(figure, unit), (1.234e10, 1.234e10, "INR"))

    def test_a_heading_that_names_no_currency_leaves_the_unit_to_the_driver(self):
        self.assertEqual(amount("45", "in Cr"), (4.5e8, 4.5e8, ""))
        self.assertEqual(amount("45", "(in lakhs)"), (4.5e6, 4.5e6, ""))

    def test_an_amount_in_brackets_is_below_zero_once(self):
        for figure, negative in (("(45)", False), ("(45)", True), ("45", True), ("(45.0)", False)):
            self.assertEqual(amount(figure, "Rs Cr", negative)[0], -4.5e8)
        self.assertEqual(amount("(4.5)%", "%"), (-4.5, -4.5, "%"))
        self.assertEqual(amount("45 (provisional)", "Rs Cr")[0], 4.5e8)

    def test_a_document_of_another_size_than_the_filings_is_left_out_whole(self):
        filed = [{"period_end": "2026-09-30", "lines": {"revenue": 1.2e9, "net_profit": 9e7, "operating_profit": 2e8}}]

        def company(times):
            return [reading(fact("Revenue", 1.2e9 * times, "INR"), fact("PAT", 9e7 * times, "INR"),
                            fact("Order book", 5e9 * times, "INR", page=9))]

        for times, shown in ((1, 1), (0.8, 1), (1.25, 1), (2, 1), (100, 0), (0.01, 0), (10, 0), (0.1, 0), (1e5, 0)):
            with self.subTest(times=times):
                out = fold("SMALLCO", "Civil Construction", company(times), filed)
                self.assertEqual(len(charted(out)), shown)
        # With no filing to ask, or one for another quarter, nothing is said against it.
        self.assertEqual(len(charted(fold("SMALLCO", "Civil Construction", company(100)))), 1)
        other = [{**filed[0], "period_end": "2026-06-30"}]
        self.assertEqual(len(charted(fold("SMALLCO", "Civil Construction", company(100), other))), 1)

    def test_a_word_before_the_lines_name_does_not_hide_its_size(self):
        filed = [{"period_end": end, "lines": {"revenue": 1e11, "operating_profit": 1e10}} for end in ("2026-06-30", "2026-09-30")]
        for name, off in (("Adjusted EBITDA", True), ("Normalised EBITDA", True), ("Net sales", True), ("Total income", True),
                          ("EBITDA per tonne", False), ("Adjusted working capital", False)):
            with self.subTest(name):
                said = [fact(name, 5e8, "INR", period=period) for period in ("Q1 FY27", "Q2 FY27")]
                self.assertEqual(charted(fold("ABC", "Personal Care", [reading(*said, fact(value=10.0))], filed)) == set(), off)

    def test_one_stray_profit_does_not_condemn_a_document(self):
        # Bajaj Finance, Q2 FY27: a subsidiary's profit beside the company's own.
        filed = {"Q2 FY27": [{"revenue": 2e11, "net_profit": 6.3e10}]}
        facts = [fact("PAT", 6.3e10, "INR"), fact("Revenue", 2e11, "INR"), fact("PAT", 1e9, "INR")]
        self.assertFalse(disagrees_with_filings(facts, "X", filed))
        self.assertFalse(disagrees_with_filings(facts[2:], "X", filed))  # nor does one figure alone
        self.assertTrue(disagrees_with_filings([facts[2], fact("Revenue", 2e9, "INR")], "X", filed))

    def test_a_part_a_plan_and_a_held_figure_are_no_evidence_of_size(self):
        filed = {"Q2 FY27": [{"revenue": 2e11, "net_profit": 6.3e10}]}
        for more in ({"scope": "Exports"}, {"kind": "target"}, {"held": "no scope"}, {"base_unit": "USD"}, {"period": None}):
            small = [fact("PAT", 1e8, "INR", **more), fact("Revenue", 1e8, "INR", **more)]
            self.assertFalse(disagrees_with_filings(small, "X", filed), more)

    def test_the_companys_margin_is_the_filed_one_or_is_not_shown(self):
        lines = {"revenue": 100.0, "operating_profit": 20.0, "other_income": 4.0}
        filed = [{"period_end": "2026-09-30", "lines": lines}]
        for stated, shown in ((20, 1), (16, 1), (24.9, 1), (11.1, 1), (30, 0), (9, 0)):
            out = fold("X", "Personal Care", [reading(fact(value=stated))], filed)
            self.assertEqual(len(charted(out)), shown, stated)
        # A part's margin is its own, and a quarter not filed has nothing to be held to.
        self.assertTrue(charted(fold("X", "Personal Care", [reading(fact(value=40, scope="Foods"))], filed)))
        self.assertTrue(charted(fold("X", "Personal Care", [reading(fact(value=40, period="Q1 FY27"))], filed)))

    def test_filings_without_the_lines_are_no_filings(self):
        # A half-yearly SME's quarter lines are empty, a loss can be nil, and a bank files no EBITDA.
        for lines in ({}, None, {"revenue": None}, {"revenue": 0, "operating_profit": 0}, {"net_profit": 5.0}):
            out = fold("X", "Personal Care", [reading(fact(), fact("PAT", 1e9, "INR"))], [{"period_end": "2026-09-30", "lines": lines}])
            self.assertEqual(len(charted(out)), 1, lines)


class PossibleTests(unittest.TestCase):
    def test_every_driver_of_every_industry_refuses_what_it_cannot_be(self):
        units = {"%": "%", "INR": "INR", "any money": "INR", "sq ft": "sq ft", "tonnes": "tonnes", "watts": "gw",
                 "tonnes/annum": "tonnes/annum", "x": "x", "count": "count"}
        tried = 0
        for group in groups().values():
            for driver in group["drivers"]:
                unit = units.get(driver["unit"], driver["unit"])
                part = {"scope": "CDMO"} if driver.get("parts_only") else {}

                def shown(value, driver=driver, unit=unit, group=group, part=part):
                    out = fold("X", group["industries"][0], [reading(fact(driver["names"][0], value, unit, **part))])
                    return driver["key"] in {key for key, *_ in charted(out)}

                with self.subTest(driver=driver["key"], industry=group["industries"][0]):
                    self.assertTrue(shown(50))
                    self.assertEqual(shown(-5), bool(driver.get("signed")))
                    if driver["unit"] == "%":
                        self.assertEqual(shown(540), bool(driver.get("signed")) or driver.get("most", 130) >= 540)
                    tried += 1
        self.assertEqual(tried, sum(len(group["drivers"]) for group in groups().values()))

    def test_a_steel_mill_may_run_above_its_capacity(self):
        self.assertTrue(charted(fold("X", "Iron & Steel", [reading(fact("capacity utilisation", 104))])))


    def test_a_fall_is_not_a_loss(self):
        for figure, quote, shown in (("34%", "gross margin has declined from 40% to 34%", False), ("12.66", "Margin 8.6%; YoY ▼12.66 pts", False),
                                     ("(34%)", "Gross margin (34%)", True), ("-34%", "Gross margin -34%", True),
                                     ("34%", "a loss at the gross margin of 34%", True), ("34%", "gross margin was negative at 34%", True)):
            with self.subTest(quote):
                out = fold("ABC", "Personal Care", [reading(fact("gross margin", -34.0, figure=figure, quote=quote))])
                self.assertEqual(bool(charted(out)), shown)

    def test_a_growth_rate_that_declined_is_below_zero(self):
        out = fold("ABC", "Personal Care", [reading(fact("volume growth yoy", -3.0, figure="3%", quote="volumes declined by 3%"))])
        self.assertEqual([row[4] for row in charted(out)], [-3.0])

    def test_a_count_of_other_things_is_not_charted(self):
        for industry, chart, unit, shown in (
                ("Hotels & Resorts", "rooms", "rooms", True), ("Hotels & Resorts", "rooms", "keys", True),
                ("Hotels & Resorts", "rooms", "hotels", False), ("Hotels & Resorts", "rooms", "properties", False),
                ("Wellness", "seats", "desks", True), ("Wellness", "seats", "beds", False)):
            with self.subTest(chart=chart, unit=unit):
                out = fold("ABC", industry, [reading(fact(chart, 48, unit, chart=chart))])
                self.assertEqual(bool(charted(out)), shown)


class NotAnAmountTests(unittest.TestCase):
    def test_debt_over_equity_is_not_debt_over_ebitda(self):
        for name, shown in (("net debt to equity", False), ("borrowing to net worth", False), ("total debt to EBITDA", False), ("net debt to EBITDA ratio", True)):
            with self.subTest(name):
                out = fold("ABC", "Aluminium", [reading(fact(name, 0.4, "x", chart="net_debt_ebitda"))])
                self.assertEqual(bool(charted(out)), shown)

    def held(self, figure, unit, quote, **more):
        said = {"scope": "company", "basis": None, "metric": "stores", "kind": "actual", "figure": figure, "unit": unit,
                "negative": False, "period": "Q2 FY27", "quote": quote, **more}
        return verified_facts([said], quote, "transcript")[0]["held"]

    def test_a_figure_whose_own_name_says_another_measure_is_not_charted(self):
        """The reader put it on the chart; its name says operating, everyone's, or one route's."""
        for metric, shown in (("operating EBITDA margin", False), ("industry EBITDA margin", False), ("peers' EBITDA margin", False),
                              ("EBITDA margin from exports", False), ("EBITDA margin from operations", True), ("EBIDTA margins reported", True)):
            for driver in groups().values():
                keys = {d["key"]: d for d in driver["drivers"]}
                if "ebitda_margin" not in keys or any("operating ebitda" in n or "from" in n.split() for n in keys["ebitda_margin"]["names"]):
                    continue
                with self.subTest(metric=metric, industry=driver["industries"][0]):
                    out = fold("ABC", driver["industries"][0], [reading(fact(metric=metric, chart="ebitda_margin"))])
                    self.assertEqual(bool(charted(out)), shown)

    def test_a_place_in_a_row_is_no_count(self):
        for figure, quote in (("1000th", "During the quarter we opened the 1000th Zudio store"),
                              ("1000", "During the quarter we opened our 1,000th store in the country"),
                              ("3rd", "This is our 3rd plant in the state of Gujarat")):
            self.assertEqual(self.held(figure, "stores", quote), "a place in a row", quote)
        self.assertIsNone(self.held("1,000", "stores", "We now run 1,000 stores across the country"))

    def test_dates_phrases_and_figures_of_nothing_are_held(self):
        for figure, unit, quote in (("September 2027", "", "The plant opens in September 2027 as planned"),
                                    ("high teens", "%", "We expect growth in the high teens this year"),
                                    ("", "%", "Margins were better"), ("82", "", "We are at 82 today in our plant")):
            self.assertIsNotNone(self.held(figure, unit, quote), quote)


class ReplyTests(unittest.TestCase):
    """A model's reply is outside input: whatever it holds is checked or held, and never stops a document."""

    JUNK = (None, "", "  ", 0, -1, 54.3, float("nan"), float("inf"), True, [], ["54%"], {}, {"a": 1}, "scope", "54.3%",
            "((45)", "1,,2", "1.2.3", "9" * 400, "\x00", "₹", "'000 Cr", "Q2 FY27", "(?P<x>", "\\", "उत्पादन 54")

    def test_a_reply_of_any_shape_is_checked_and_folded(self):
        rng, names = random.Random(7), ("scope", "basis", "metric", "kind", "figure", "unit", "negative", "period", "quote")
        good = {"scope": "company", "basis": None, "metric": "occupancy", "kind": "actual", "figure": "54.3%", "unit": "%",
                "negative": False, "period": "Q2 FY27", "quote": "Occupancy 54.3%"}
        facts = [{**good, name: junk} for name in names for junk in self.JUNK]
        facts += [{name: rng.choice(self.JUNK) for name in names if rng.random() < 0.8} for _ in range(1500)]
        for source in ("presentation", "transcript"):
            checked = verified_facts([good, *facts], "Occupancy 54.3%\fARPOB 48,277", source)
            out = fold("KIMS", "Hospital", [reading(*checked, source=source)])
            self.assertEqual({(key, low) for key, *_, low, _ in charted(out)}, {("occupancy", 54.3)})
            json.dumps(out, allow_nan=False)

    def test_a_fact_neither_said_nor_planned_is_held(self):
        said = {"scope": "company", "metric": "occupancy", "kind": "estimate", "figure": "54.3%", "unit": "%",
                "quote": "Occupancy was 54.3% in the quarter"}
        self.assertEqual(verified_facts([said], said["quote"], "transcript")[0]["held"], "neither said nor planned")


class CheckedFigureTests(unittest.TestCase):
    def test_every_figure_checked_by_hand_still_converts_and_passes(self):
        self.assertGreaterEqual(len({row["symbol"] for row in CHECKED}), 26)
        for row in CHECKED:
            with self.subTest(symbol=row["symbol"], figure=row["figure"], unit=row["unit"]):
                said = {**row, "scope": "company", "basis": None, "kind": "actual", "period": "Q2 FY27"}
                found = verified_facts([said], row["quote"], "transcript")[0]
                self.assertEqual((found["value_low"], found["value_high"], found["base_unit"]),
                                 (row["low"], row["high"], row["base_unit"]))
                self.assertNotIn(found["held"], ("not one number", "a date", "a place in a row", "no unit",
                                                 "figure not in its quote"))


class InvariantTests(unittest.TestCase):
    """What holds for any company: made-up ones, every industry group, the same on every run."""

    UNITS = {"%": "%", "INR": "INR", "any money": "INR", "sq ft": "sq ft", "tonnes": "tonnes", "watts": "gw",
             "tonnes/annum": "tonnes/annum", "x": "x", "count": "units"}
    SPELT = (("company", "Group", "Consolidated"), ("India", "Domestic business"), ("Exports", "Export segment"), ("Unit 2",))

    def companies(self, each=12):
        for group in groups().values():
            for seed in range(each):
                yield group, random.Random(f"{group['industries'][0]} {seed}")

    def made(self, group, rng):
        """Readings of one company: drivers, parts and quarters at random, some repeated, held or at odds."""
        readings = []
        for number in range(rng.randint(1, 4)):
            facts = []
            for _ in range(rng.randint(3, 25)):
                driver = rng.choice(group["drivers"])
                facts.append(fact(
                    rng.choice(driver["names"]), rng.choice((12.0, 12.1, 40.0, 41.5, 90.0)),
                    self.UNITS.get(driver["unit"], driver["unit"]), rng.choice(rng.choice(self.SPELT)),
                    rng.choice(("Q1 FY27", "Q2FY27", "Q2 FY26", "H1 FY27", "FY26", None)),
                    kind=rng.choice(("actual", "actual", "actual", "guidance")), basis=rng.choice((None, None, "standalone")),
                    held=rng.choice((None, None, None, "not one number"))))
            readings.append(reading(*facts, source=rng.choice(("presentation", "transcript")), source_id=f"doc {number}",
                                    filed_on=f"2026-1{rng.randint(0, 2)}-04"))
        return readings

    def same(self, change):
        """``change`` a company's readings and nothing charted changes."""
        total = 0
        for group, rng in self.companies():
            readings = self.made(group, rng)
            before = charted(fold("ABC", group["industries"][0], readings))
            total += len(before)
            self.assertEqual(before, charted(change(group["industries"][0], readings, rng)))
        self.assertGreater(total, 500)  # the companies are not empty ones

    def test_the_order_things_were_read_in_changes_nothing(self):
        def shuffled(industry, readings, rng):
            mixed = [{**r, "facts": rng.sample(r["facts"], len(r["facts"]))} for r in readings]
            return fold("ABC", industry, rng.sample(mixed, len(mixed)))
        self.same(shuffled)

    def test_a_figure_said_twice_changes_nothing(self):
        self.same(lambda industry, readings, rng: fold("ABC", industry, [{**r, "facts": r["facts"] * 2} for r in readings]))

    def test_no_rule_is_about_one_company(self):
        self.same(lambda industry, readings, rng: fold("QQQZZ", industry, readings))

    def test_a_held_figure_changes_nothing(self):
        self.same(lambda industry, readings, rng: fold("ABC", industry, [
            {**r, "facts": r["facts"] + [f | {"held": "a date", "value_low": 77.0, "value_high": 77.0} for f in r["facts"]]}
            for r in readings]))

    def test_every_point_was_read_is_possible_and_stands_once(self):
        for group, rng in self.companies():
            readings = self.made(group, rng)
            out = fold("ABC", group["industries"][0], readings)
            if out is None:
                continue
            json.dumps(out, allow_nan=False)
            drivers = {driver["key"]: driver for driver in group["drivers"]}
            for driver in out["drivers"]:
                names = [part["scope"] for part in driver["parts"]]
                self.assertEqual(len(names), len({name.lower() for name in names}))
                for part in driver["parts"]:
                    periods = [point["period"] for point in part["points"]]
                    self.assertEqual(periods, sorted(set(periods), key=period_key))
                    for point in part["points"]:
                        source = out["sources"][point["source"]]
                        facts = next(r["facts"] for r in readings if r["source_id"] == source["id"])
                        self.assertTrue(any(
                            f["figure"] == point["figure"] and not f["held"] and f["kind"] == "actual"
                            and f["metric"] in drivers[driver["key"]]["names"] for f in facts))


class AnotherBusinessTests(unittest.TestCase):
    """A company has the list of every business its own figures show, whatever NSE files it under (22 Dec 2026)."""

    BEDS = fact("operational beds", 2424.0, "beds")
    ARPOB = fact("ARPOB", 7500.0, "INR")

    def test_a_hospital_filed_under_wellness_is_charted_as_one(self):
        out = fold("JSLL", "Wellness", [reading(self.BEDS, self.ARPOB, fact())])
        self.assertEqual({row[0] for row in charted(out)}, {"operational_beds", "arpob", "ebitda_margin"})
        self.assertEqual(out["group"], "business_services+hospitals")

    def test_one_such_figure_is_not_a_business(self):
        self.assertEqual(charted(fold("X", "Wellness", [reading(self.BEDS)])), set())

    def test_what_every_company_prints_says_nothing(self):
        common = [fact("ROCE", 21.0), fact("customers", 40.0, "count"), fact("working capital days", 60.0, "days")]
        self.assertEqual(with_its_businesses("steel", said_by([reading(*common)])), "steel")

    def test_a_figure_that_failed_its_check_says_nothing(self):
        held = [{**f, "held": "figure not in its quote"} for f in (self.BEDS, self.ARPOB)]
        self.assertEqual(said_by([reading(*held)]), set())

    def test_a_company_of_several_businesses_has_all_their_lists(self):
        found = [fact("VNB", 1e9, "INR"), fact("embedded value", 1e11, "INR"), fact("credit cost", 0.9), fact("gross stage 3", 1.1)]
        lists = with_its_businesses("holding_companies", said_by([reading(*found)])).split("+")
        self.assertEqual(set(lists), {"holding_companies", "life_insurance", "lenders"})

    def test_a_documents_words_count_only_beside_a_number(self):
        self.assertEqual({name for name, _ in said_in("Credit cost and ARPOB\fEmbedded value 172")}, {"embedded value"})

    def test_what_no_list_of_its_own_charts_is_reported(self):
        self.assertEqual(uncharted("cables", [reading(fact("receivable days", 80.0, "days"), fact(), fact("a thing of its own", 3.0))]),
                         {("receivable days", "days")})


class SlipTests(unittest.TestCase):
    """Three ways a right-looking figure is wrong, met while the lists were checked (22 Dec 2026)."""

    def volumes(self, *quotes, metric="sales volume"):
        return charted(fold("PATANJALI", "Edible Oil", [reading(*(
            fact(metric, value, "tonnes", period=period, figure=figure, quote=quote) for value, figure, period, quote in quotes))]))

    def test_a_figure_the_transcript_corrects_is_not_shown(self):
        out = self.volumes(
            (1039000.0, "10.39 lakh tons", "H1 FY27", "we have done 10.39 lakh tons (error: actual number is 11.07 lakh tons)"),
            (939000.0, "9.39", "H1 FY26", "last year 9.39 lakh tons [Errata: to be read as 9.99 lakh tons]"),
            (49874.0, "49,874", "Q1 FY27", "from 49,000 (to be read as 49,874) tons"),
            (56122.0, "56,122", "Q2 FY27", "from 49,000 (to be read as 49,874) tons to 56,122 tons"))
        self.assertEqual({row[4] for row in out}, {49874.0, 56122.0})

    def test_twelve_months_are_not_a_half_year(self):
        out = self.volumes((1896.0, "1,896", "H1 FY27", "1,896 (rolling 12M - Oct'25 to Sep'26)"), (900.0, "900", "Q2 FY27", "TTM volume 900"),
                           (1627.0, "1,627", "FY26", "1,627 in the last twelve months"), (450.0, "450", "Q1 FY27", "sold 450"))
        self.assertEqual({row[4] for row in out}, {1627.0, 450.0})

    def cells(self, *read):
        return {(row[1], row[3], row[4] / 1e6) for row in charted(fold("EMMVEE", "Other Electrical Equipment", [reading(*(
            fact("installed capacity", value, "mw", scope=scope, period=period) for scope, period, value in read))]))}

    def test_one_number_two_parts_were_given_is_neither_ones(self):
        out = self.cells(("Solar modules", "Q2 FY27", 10308.0), ("Solar cells", "Q2 FY27", 10308.0), ("Solar PV modules", "Q1 FY27", 10308.0),
                         ("Solar cells", "Q1 FY27", 2943.0))
        self.assertEqual({row[1:] for row in out}, {("Q1 FY27", 10308.0), ("Q1 FY27", 2943.0)})

    def test_a_slide_of_one_business_is_not_the_companys(self):
        """L&T Finance's rural slide has its own loans and branches, unlabelled; its first slides have the company's."""
        def slide(page, *facts):
            return [{**f, "page": page} for f in facts]
        loans = [slide(page, fact("AUM", 134600.0, "INR", period=period)) for page, period in ((10, "H1 FY27"), (12, "Q2 FY27"))]
        rural = slide(109, fact("AUM", 31326.0, "INR"), fact("branches", 1950.0, "count", period="Q2 FY26"))
        out = charted(fold("LTF", "Housing Finance Company", [reading(*loans[0], *loans[1], *rural, *slide(38, fact("branches", 1800.0, "count")))]))
        self.assertEqual({(row[0], row[4]) for row in out}, {("aum", 134600.0), ("branches", 1800.0)})

    def test_two_names_that_always_agree_are_one_part(self):
        out = self.cells(("Pune modules", "Q2 FY27", 1188.0), ("Pune plant", "Q2 FY27", 1188.0))
        self.assertIn(1188.0, {row[2] for row in out})


class SecondChartTests(unittest.TestCase):
    """One printed number on two charts: 11 cases in 548 companies, each opened on its slide (22 Dec 2026)."""

    def shown(self, industry, *facts):
        return {(row[0], row[3], row[4]) for row in charted(fold("X", industry, [reading(*facts)]))}

    def test_a_row_of_one_margin_is_not_another_ones(self):
        """Ddev's gross margins are 20%, 18% and 18%; it was given its EBITDA margins, one of which had no twin."""
        years = (("FY25", 12.0), ("FY26", 11.0), ("H1 FY27", 13.0))
        gross = [fact("gross margin", value, period=year, quote="12% 11% 13%") for year, value in years]
        ebitda = [fact("EBITDA margin", value, period=year, quote=f"EBITDA Margin % {value}") for year, value in years[:2]]
        self.assertEqual(self.shown("Specialty Chemicals", *gross, *ebitda), {("ebitda_margin", "FY25", 12.0), ("ebitda_margin", "FY26", 11.0)})

    def test_beds_are_not_seats(self):
        beds = [fact("operational beds", 2424.0, unit, chart="seats", quote=quote) for unit, quote in
                (("beds", "2,424 Q2 FY27"), ("count", "with 2,424 operational beds"))]
        self.assertEqual(self.shown("Wellness", *beds, fact("ARPOB", 7500.0, "INR")),
                         {("operational_beds", "Q2 FY27", 2424.0), ("arpob", "Q2 FY27", 7500.0)})

    def test_a_shorter_name_for_the_same_number_is_the_longer_ones(self):
        deck = reading(fact("adjusted EBITDA margin", 5.8))
        call = reading(fact("EBITDA margin", 5.8, page=None, quote="you see 5.8% EBITDA margin"), source="transcript", source_id="call")
        self.assertEqual({row[0] for row in charted(fold("X", "E-Retail/ E-Commerce", [deck, call]))}, {"adjusted_ebitda"})

    def test_two_measures_that_are_equal_and_both_named_stay(self):
        """Marico's sales and volumes both grew 10%."""
        facts = (fact("revenue growth yoy", 10.0, quote="revenue up 10% YoY, driven by 10% underlying volume growth"),
                 fact("underlying volume growth yoy", 10.0, quote="10% underlying volume growth"))
        self.assertEqual({row[0] for row in self.shown("Personal Care", *facts)}, {"sales_growth", "volume_growth"})

    def test_equal_numbers_of_two_slides_stay(self):
        facts = (fact("gross margin", 53.8, page=30, quote="Gross profit 53.8%"), fact("ROCE", 53.8, page=31))
        self.assertEqual({row[0] for row in self.shown("Trading & Distributors", *facts)}, {"gross_margin", "roce"})

    def test_a_single_digit_says_nothing(self):
        facts = (fact("AUM", 6.0, "INR", figure="6", quote="6 Jun-26"), fact("disbursements", 6.0, "INR", figure="6"))
        self.assertEqual({row[0] for row in self.shown("Housing Finance Company", *facts)}, {"aum", "disbursements"})


class NameOnItsChartTests(unittest.TestCase):
    """The reader names a figure as printed and puts it on the nearest chart; the name decides (23 Dec 2026).

    Of 23 random figures from calls 3 were on a chart that was not theirs, each under a name that said so."""

    def drawn(self, industry, metric, value, unit, chart, **more):
        return {row[0] for row in charted(fold("X", industry, [reading(fact(metric, value, unit, chart=chart, **more))]))}

    def test_a_nearby_measure_is_not_the_chart(self):
        for industry, metric, unit, chart in (
                ("General Insurance", "insurance revenue", "INR", "premium"), ("General Insurance", "long-term advanced premium", "INR", "investments"),
                ("Civil Construction", "gross debt", "INR", "net_debt"), ("Housing Finance Company", "return on equity", "%", "roa"),
                ("Housing Finance Company", "90-plus PAR", "%", "stage3"), ("Packaged Foods", "price impact on margin", "%", "ebitda_margin"), ("Packaged Foods", "adjusted EBITDA margin", "%", "ebitda_margin"),
                ("Pesticides & Agrochemicals", "inventory days", "days", "working_capital_days"), ("Hospital", "ARPP", "INR", "arpob")):
            with self.subTest(metric):
                self.assertEqual(self.drawn(industry, metric, 40.0, unit, chart), set())

    def test_what_was_added_signed_or_left_out_is_not_the_level(self):
        for industry, metric, unit, chart in (
                ("Power Generation", "capacity commissioned", "mw", "capacity"), ("Civil Construction", "order book excluding mining", "INR", "order_book"),
                ("Diversified Commercial Services", "seats a year ago", "seats", "seats"), ("Civil Construction", "new orders lifetime value", "INR", "order_inflow")):
            with self.subTest(metric):
                self.assertEqual(self.drawn(industry, metric, 40.0, unit, chart), set())

    def test_a_longer_name_that_holds_the_charts_is_its(self):
        for industry, metric, unit, chart, more in (
                ("Civil Construction", "domestic order inflow", "INR", "order_inflow", {}), ("Civil Construction", "total order backlog", "INR", "order_book", {}),
                ("Hospital", "average bed occupancy", "%", "occupancy", {}), ("Pharmaceuticals", "sales", "INR", "india_sales", {"scope": "India business"}),
                ("Packaged Foods", "margin", "%", "ebitda_margin", {"quote": "EBITDA of Rs 40 crore, a margin of 14%"})):
            with self.subTest(metric):
                self.assertEqual(self.drawn(industry, metric, 14.0, unit, chart, **more), {chart})

    def test_a_growth_over_the_last_quarter_is_not_a_years(self):
        foods, software = "Packaged Foods", "Computers - Software & Consulting"
        self.assertEqual(self.drawn(foods, "volume growth qoq", 74.0, "%", "volume_growth"), set())
        self.assertEqual(self.drawn(foods, "volume growth", 74.0, "%", "volume_growth", quote="volumes grew 74% sequentially"), set())
        self.assertEqual(self.drawn(foods, "volume growth yoy", 7.0, "%", "volume_growth", quote="up 7% YoY and 2% sequentially"), {"volume_growth"})
        # A software company's chart is of the quarter's.
        self.assertEqual(self.drawn(software, "constant currency revenue growth qoq", 1.7, "%", "cc_growth"), {"cc_growth"})

    def test_a_month_or_one_order_is_not_the_quarters(self):
        loans, works = "Housing Finance Company", "Civil Construction"
        for industry, metric, chart, quote, shown in (
                (loans, "monthly disbursements", "disbursements", "monthly disbursements of 40", False),
                (loans, "disbursements", "disbursements", "last month, it was 40", False),
                (loans, "disbursements", "disbursements", "we disbursed 40 in the quarter", True),
                (works, "orders received", "order_inflow", "secured orders aggregating 40 from a domestic customer", False),
                (works, "order inflow", "order_inflow", "an order worth 40 was booked", False),
                (works, "orders received", "order_inflow", "received orders worth 40 during Q2, including an order from a city gas company", True)):
            with self.subTest(quote):
                self.assertEqual(self.drawn(industry, metric, 40.0, "INR", chart, quote=quote), {chart} if shown else set())

    def test_a_level_does_not_fall_by_two_thirds_and_come_back(self):
        """Power Mech's order book without its mining orders, which it said sentences away."""
        def book(*values):
            years = ("FY24", "FY25", "Q1 FY26", "FY26")
            return [row[4] for row in sorted(charted(fold("X", "Civil Construction", [reading(*(
                fact("order book", value, "INR", period=year) for year, value in zip(years, values)))])), key=lambda row: row[4])]
        self.assertEqual(book(57053.0, 53994.0, 15900.0, 55151.0), [53994.0, 55151.0, 57053.0])
        self.assertEqual(len(book(20000.0, 53994.0, 60000.0, 95151.0)), 4)


if __name__ == "__main__":
    unittest.main()
