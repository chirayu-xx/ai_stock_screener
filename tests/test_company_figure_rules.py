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

from screener.business_figures import disagrees_with_filings, fold, groups, period_key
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
    periods = [f"Q{q} FY{y}" for y in (25, 26, 27) for q in (1, 2, 3, 4)]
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
        filed = [{"period_end": end, "is_consolidated": True, "lines": {"revenue": 100.0, "operating_profit": 10.0}}
                 for end in ("2026-06-30", "2026-09-30")]
        for period, shown in (("Q2 FY27", set()), ("H1 FY27", {3})):
            self.assertEqual(self.shown(fact(value=46.6, period=period), filed=filed), shown, period)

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
                 "tonnes/annum": "tonnes/annum", "x": "x", "count": "stores"}
        tried = 0
        for group in groups().values():
            for driver in group["drivers"]:
                unit = units.get(driver["unit"], driver["unit"])

                def shown(value, driver=driver, unit=unit, group=group):
                    out = fold("X", group["industries"][0], [reading(fact(driver["names"][0], value, unit))])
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


class NotAnAmountTests(unittest.TestCase):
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


if __name__ == "__main__":
    unittest.main()
