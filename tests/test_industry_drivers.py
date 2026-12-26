"""The lists of what is charted for each industry (screener/industry_drivers.json): whole, unambiguous and usable.

The first lists covered 47 of NSE's industries and nothing said so: 784 companies with a deck had none (20 Dec 2026).
`CoverageTests` fails when NSE names an industry no list has. The rest are the ways a hand-written list goes wrong:
one name on two charts, a unit code cannot read, a share that could never be shown.
"""

import json
import re
import unittest
from collections import Counter
from pathlib import Path

from screener.business_figures import (
    _MEASURES,
    _NOT_COUNTED,
    DRIVERS_FILE,
    SUB_INDUSTRIES_FILE,
    _group_by_industry,
    business_name,
    drivers_of,
    fold,
    group_of,
    groups,
    in_unit,
    metric_name,
    names_a_driver,
)
from sentiment.company_facts import amount
from tests.test_company_figure_rules import charted, fact, reading

#: Every basic industry in NSE's classification of its listed companies (live/NSE/nse-sectors.json, 20 Dec 2026).
INDUSTRIES = json.loads((Path(__file__).parent / "fixtures/company_facts/nse_industries.json").read_text())
PLAIN_UNITS = {"%", "bps", "x", "days", "count", "beds", "INR", "USD", "any money", "watts", "sq ft", "tonnes/annum", *_MEASURES}


def each_driver():
    for name, group in groups().items():
        for driver in group["drivers"]:
            yield name, driver


def read(figure, unit, **more):
    low, high, base = amount(figure, unit)
    return fact(value=low, unit=unit, **more) | {"figure": figure, "value_low": low, "value_high": high, "base_unit": base}


class CoverageTests(unittest.TestCase):
    def test_every_nse_industry_has_a_list(self):
        self.assertEqual([name for name in INDUSTRIES if group_of(name) is None], [])

    def test_an_industry_is_known_however_nse_spells_it(self):
        for name in ("Hospital", "HOSPITAL", " hospital "):
            self.assertEqual(group_of(name), "hospitals")
        self.assertEqual(group_of("Dealers\ufffd\ufffd\ufffdCommercial Vehicles Tractors Construction Vehicles"), "vehicle_dealers")
        for name in (None, "", "Plywood"):
            self.assertIsNone(group_of(name))

    def test_no_industry_is_in_two_lists(self):
        self.assertEqual(len(_group_by_industry()), sum(len({"".join(filter(str.isalnum, name.lower())) for name in group["industries"]})
                                                        for group in groups().values()))


class SubIndustryTests(unittest.TestCase):
    """NSE's industry can be another business's: L&T Finance is an "Investment Company", so no page showed its credit
    cost (22 Dec 2026). Cupel's sub-industry (screener/sub_industries.json) says what it does."""

    SUBS = json.loads(SUB_INDUSTRIES_FILE.read_text())["industries"]

    def test_a_lender_filed_as_an_investment_company_has_the_lenders_charts(self):
        for symbol in ("LTF", "JIOFIN", "ABCAPITAL"):
            group = group_of(business_name(symbol, "Investment Company"))
            self.assertEqual(group, "holding_companies+lenders")
            self.assertLessEqual({"credit_cost", "roa", "stage3", "aum", "investments_value"}, {d["key"] for d in drivers_of(group)})
        self.assertEqual(group_of(business_name("MAHSCOOTER", "Investment Company")), "holding_companies")

    def test_a_company_nse_has_moved_to_another_industry_loses_the_old_ones_sub_industry(self):
        self.assertEqual(business_name("LTF", "Hospital"), "Hospital")
        self.assertIsNone(business_name("LTF", None))

    def test_every_sub_industry_a_list_names_exists(self):
        """A renamed sub-industry would take its companies' charts away and say nothing."""
        named = [name for group in groups().values() for name in group["industries"] if " > " in name]
        self.assertTrue(named)
        for name in named:
            basic, _, sub = name.partition(" > ")
            self.assertIn(sub, self.SUBS.get(basic, {}), name)

    def test_every_company_with_a_sub_industry_has_a_whole_list(self):
        for basic, subs in self.SUBS.items():
            for sub, members in subs.items():
                drivers = drivers_of(group_of(business_name(members[0], basic)))
                keys, names = [d["key"] for d in drivers], Counter()
                for driver in drivers:
                    names.update({(metric_name(name), driver["unit"]) for name in driver["names"]})
                self.assertEqual(len(keys), len(set(keys)), sub)
                self.assertEqual([name for name, n in names.items() if n > 1], [], sub)

    def test_what_any_company_prints_is_a_chart(self):
        listed = {driver["key"] for _, driver in each_driver()}
        self.assertEqual([key for key in json.loads(DRIVERS_FILE.read_text())["common"] if key not in listed], [])


class ApiMakerTests(unittest.TestCase):
    """An API maker was asked only what a seller of medicines states: Aarti Pharmalabs showed 9 of 491 figures (26 Dec 2026)."""

    API = "Pharmaceuticals > API & Intermediates"

    def drawn(self, *facts):
        return charted(fold("AARTIPHARM", self.API, [reading(*facts)]))

    def test_it_has_its_own_charts_beside_pharmas(self):
        self.assertEqual(group_of(self.API), "pharma+api_makers")
        self.assertLessEqual({"part_sales", "part_share", "commercial_projects", "dmfs", "utilisation", "ebitda_margin", "rnd"},
                             {d["key"] for d in drivers_of(group_of(self.API))})

    def test_sales_are_a_named_businesss_and_never_the_companys_or_the_rest(self):
        self.assertTrue(self.drawn(fact("CDMO sales", 276.0, "INR", scope="CDMO")))
        for scope in ("company", "Others"):
            self.assertFalse(self.drawn(fact("revenue", 1797.0, "INR", scope=scope)), scope)

    def test_a_share_of_exports_is_not_a_share_of_sales(self):
        for quote, shown in (("accounting for 80% of revenue", True), ("Within exports, Europe contributed 43%", False)):
            self.assertEqual(bool(self.drawn(fact("share of revenue", 43.0, "%", scope="Europe", quote=quote))), shown, quote)

    def test_a_figure_of_a_named_period_is_not_anothers(self):
        said = {"figure": "85%", "quote": "Regulated markets contributed 85% of Q2FY27 revenues"}
        self.assertFalse(self.drawn(fact("regulated markets share", 85.0, "%", period="Q4 FY26", **said)))
        self.assertTrue(self.drawn(fact("regulated markets share", 85.0, "%", period="Q2 FY27", **said)))
        # A period it is compared with says nothing.
        self.assertTrue(self.drawn(fact("capacity utilisation", 70.0, "%", period="Q2 FY27", scope="Unit I", figure="70%",
                                        quote="utilization stands at 70%, compared with 69% in Q1 FY27")))


class ListTests(unittest.TestCase):
    def test_a_list_is_neither_empty_nor_a_dump(self):
        for name, group in groups().items():
            self.assertTrue(4 <= len(group["drivers"]) <= 13, (name, len(group["drivers"])))

    def test_a_chart_is_listed_once_and_its_label_says_which(self):
        for name, group in groups().items():
            for field in ("key", "label"):
                twice = [value for value, n in Counter(driver[field] for driver in group["drivers"]).items() if n > 1]
                self.assertEqual(twice, [], (name, field))

    def test_one_name_in_one_unit_is_one_chart(self):
        """Two charts may share a name only where their units tell them apart: a mill's volume in tonnes and in metres."""
        for name, group in groups().items():
            seen: dict[tuple, str] = {}
            for driver in group["drivers"]:
                for said in {metric_name(said) for said in driver["names"]}:
                    self.assertTrue(said, (name, driver["key"]))
                    other = seen.setdefault((said, driver["unit"]), driver["key"])
                    self.assertEqual(other, driver["key"], (name, said))

    def test_every_chart_is_complete(self):
        for name, driver in each_driver():
            with self.subTest(group=name, chart=driver["key"]):
                self.assertIn(driver["unit"].split("/")[0] if driver["unit"].partition("/")[2] in _MEASURES else driver["unit"], PLAIN_UNITS)
                self.assertIn(driver["better"], ("up", "down", "none"))
                self.assertTrue(driver["means"] and driver["label"] and driver["names"])
                self.assertLessEqual(len(driver["label"]), 32)

    def test_what_can_fall_below_zero_may(self):
        """A loss, a fall and net cash are real values; a chart that cannot hold them drops the quarter in silence."""
        for name, driver in each_driver():
            said = f"{driver['key']} {driver['label']}".lower()
            falls = re.search(r"growth|ebitda|\b(?:gross|ebit) margin|net.debt|\broa\b|\broce\b", said)
            if falls and driver["key"] != "leverage":
                self.assertTrue(driver.get("signed"), (name, driver["key"]))

    def test_no_list_takes_operating_ebitda_margin_for_ebitda_margin(self):
        """Indian Hotels prints both, 28.4% and 30.7% (Q2 FY27); every chart of the second says it is not the first."""
        for name, driver in each_driver():
            if driver["key"] == "ebitda_margin":
                self.assertFalse([said for said in driver["names"] if "operating" in said], name)

    def test_a_level_is_marked_and_a_flow_never_is(self):
        """An undated level on a slide is today's; undated sales could be any period's."""
        for name, driver in each_driver():
            with self.subTest(group=name, chart=driver["key"]):
                if "in the period" in driver["means"] or driver["unit"] in ("%", "bps", "x"):
                    self.assertFalse(driver.get("level"))
                elif "at the end of the period" in driver["means"]:
                    self.assertTrue(driver.get("level"))

    def test_a_share_that_passes_130_can_be_shown(self):
        for group, key, value in (("life_insurance", "solvency", 212.0), ("general_insurance", "combined_ratio", 141.0),
                                  ("software_products", "retention", 148.0)):
            driver = next(d for d in groups()[group]["drivers"] if d["key"] == key)
            out = fold("X", groups()[group]["industries"][0], [reading(fact(driver["names"][0], value))])
            self.assertEqual({row[4] for row in charted(out)}, {value}, key)

    def test_a_name_two_charts_share_goes_by_its_unit(self):
        facts = [fact("Sales volume", 5200.0, "tonnes"), fact("Sales volume", 3.1e6, "metres")]
        out = charted(fold("X", "Other Textile Products", [reading(*facts)]))
        self.assertEqual({(row[0], row[4]) for row in out}, {("volume", 5200.0), ("fabric_volume", 3.1e6)})

    def test_every_name_reaches_its_own_chart(self):
        """Each name, with a figure in its chart's unit, is drawn on that chart and no other."""
        sample = {"tonnes/annum": "tonnes/annum", "any money": "INR", "count": "units", "watts": "mw", "sq ft": "sq ft"}
        for name, group in groups().items():
            for driver in group["drivers"]:
                unit = sample.get(driver["unit"], driver["unit"])
                for said in driver["names"]:
                    facts = [fact(said, 12.0, unit, **({"scope": "CDMO"} if driver.get("parts_only") else {}))]
                    drawn = {row[0] for row in charted(fold("X", group["industries"][0], [reading(*facts)]))}
                    self.assertIn(driver["key"], drawn, (name, said, unit))


class UnitTests(unittest.TestCase):
    """The way each industry writes its measure, turned into one unit."""

    CASES = (
        # printed, its unit, the chart's unit, the value
        ("1,234", "KL", "litres", 1_234_000), ("12.5", "lakh litres", "litres", 1_250_000), ("26", "LLPD", "litres/day", 2_600_000),
        ("12.5", "lakh litres per day", "litres/day", 1_250_000), ("1,250", "KLPD", "litres/day", 1_250_000),
        ("9.8", "Mn Cases", "cases", 9_800_000), ("14.2", "lakh quintals", "tonnes", 142_000), ("19", "million kg", "tonnes", 19_000),
        ("0.90", "lac qtls", "tonnes", 9_000), ("20", "million meters p.a.", "metres", 20_000_000),
        ("3", "Lacs units per year", "count", 300_000), ("40", "million pieces per annum", "pieces", 40_000_000),
        ("900", "TMT", "tonnes", 900_000), ("6.2", "MMSCMD", "scm/day", 6_200_000), ("2,300", "MUs", "kwh", 2_300_000_000),
        ("35", "kboepd", "barrels/day", 35_000), ("3.2", "mn sq. m", "sq m", 3_200_000), ("12", "million metres", "metres", 12_000_000),
        ("6.1", "mn pieces", "pieces", 6_100_000), ("14", "Cr pairs", "pairs", 140_000_000), ("1,820", "ckm", "km", 1_820),
        ("120", "Rs/kg", "INR/kg", 120), ("1,20,000", "Rs/tonne", "INR/kg", 120), ("38", "Rs/kg", "INR/tonnes", 38_000),
        ("62", "Rs/litre", "INR/litres", 62), ("62,000", "Rs/KL", "INR/litres", 62), ("8.5", "US$/bbl", "USD/barrels", 8.5),
        ("1,450", "Rs per case", "INR/cases", 1_450), ("7.4", "Rs/scm", "INR/scm", 7.4), ("16,500", "Rs per night", "INR", 16_500),
        ("0.42", "%", "bps", 42), ("46", "bps", "bps", 46),
        # "MTPA" is million tonnes to a steel maker and metric tonnes to a plastics maker.
        ("62", "MTPA", "tonnes/annum", 62_000_000), ("60,000", "MTPA", "tonnes/annum", 60_000),
    )

    def test_each_way_of_writing_it(self):
        for figure, unit, kept, value in self.CASES:
            with self.subTest(f"{figure} {unit}"):
                low, _ = in_unit(read(figure, unit), kept)
                self.assertAlmostEqual(low, value, delta=abs(value) * 1e-6)

    def test_a_measure_is_never_another(self):
        for figure, unit, kept in (("12", "KL", "tonnes"), ("12", "million metres", "litres"), ("12", "Rs/kg", "INR/litres"),
                                   ("12", "US$/tonne", "INR/tonnes"), ("12", "Rs crore", "INR/kg"), ("12", "%", "cases"),
                                   ("12", "MMSCMD", "count"), ("12", "KL", "count"), ("12", "ckm", "count"), ("12", "MW", "count")):
            self.assertIsNone(in_unit(read(figure, unit), kept), (unit, kept))

    def test_things_counted_stay_countable(self):
        for unit in ("rooms", "million passengers", "units", "lakh TEUs", "students", "cases"):
            self.assertIsNotNone(in_unit(read("12", unit), "count"), unit)
        self.assertNotIn("units", _NOT_COUNTED)

    def test_no_way_of_writing_means_two_sizes_of_one_measure(self):
        for unit, names in _MEASURES.items():
            self.assertTrue(all(size > 0 for size in names.values()), unit)
            self.assertIn(1, names.values(), unit)


class SlideTests(unittest.TestCase):
    def test_an_operating_slide_is_read_though_no_listed_name_is_on_it(self):
        self.assertTrue(names_a_driver("Plant-wise throughput  FY26  FY27\nUnit I  1,204  1,310", "dairy"))
        self.assertTrue(names_a_driver("Exports contributed 34% in Q2", "auto_parts"))

    def test_letters_and_accounts_are_left_out(self):
        for slide in ("To, BSE Limited, Dalal Street, Mumbai 400001. Scrip Code 532461",
                      "Balance sheet\nShare capital  120  120\nTrade payables  840  790", "Operating with integrity"):
            self.assertFalse(names_a_driver(slide, "dairy"), slide)


if __name__ == "__main__":
    unittest.main()
