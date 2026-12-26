"""A company's readings folded into series: names, units, periods, and the figures held back."""

import json
import unittest

from screener.business_figures import DRIVERS_FILE, fold, group_of, groups, in_unit, names_a_driver, period_name


def fact(metric, figure, value, unit, period="Q2 FY27", **more):
    return {"scope": "company", "basis": None, "metric": metric, "kind": "actual", "figure": figure, "unit": unit,
            "period": period, "quote": f"{metric} {figure}", "value_low": value, "value_high": value,
            "base_unit": unit, "held": None, "page": 20, **more}


def deck(*facts, filed_on="2026-11-04", source="presentation", source_id="deck"):
    return {"source": source, "source_id": source_id, "filed_on": filed_on, "facts": list(facts)}


def series(out, key, scope=""):
    driver = next(d for d in out["drivers"] if d["key"] == key)
    part = next(p for p in driver["parts"] if p["scope"] == scope)
    return {p["period"]: p["low"] for p in part["points"]}


class DictionaryTests(unittest.TestCase):
    def test_every_name_belongs_to_one_driver_and_every_industry_to_one_group(self):
        industries = [i for group in groups().values() for i in group["industries"]]
        self.assertEqual(len(industries), len(set(industries)))
        for name, group in groups().items():
            # A name two charts share is told apart by its unit (`ListTests` in test_industry_drivers.py).
            names = [(n, driver["unit"]) for driver in group["drivers"] for n in driver["names"]]
            self.assertEqual(len(names), len(set(names)), name)
            for driver in group["drivers"]:
                self.assertIn(driver["better"], ("up", "down", "none"))

    def test_the_file_is_one_driver_a_line(self):
        lines = [line for line in DRIVERS_FILE.read_text().splitlines() if '"key"' in line]
        self.assertEqual(len(lines), sum(len(g["drivers"]) for g in groups().values()))
        self.assertTrue(all(json.loads(line.rstrip(",")) for line in lines))

    def test_an_industry_with_no_drivers_has_no_file(self):
        self.assertIsNone(group_of("Basket Weaving"))
        self.assertIsNone(fold("X", "Basket Weaving", [deck(fact("occupancy", "54%", 54, "%"))]))


class SlideTests(unittest.TestCase):
    def test_a_slide_is_kept_for_a_driver_it_names_with_a_number(self):
        self.assertTrue(names_a_driver("Occupancy**   51.9%", "hospitals"))
        self.assertTrue(names_a_driver("EBITDA  Margins   5.0%", "construction"))
        self.assertTrue(names_a_driver("Net Debt to EBITDA2: 1.28x", "steel"))
        self.assertFalse(names_a_driver("Board of Directors   12", "hospitals"))
        self.assertFalse(names_a_driver("Occupancy", "hospitals"))
        self.assertFalse(names_a_driver("Preoccupancy 4", "hospitals"))


class ValueTests(unittest.TestCase):
    def test_periods_have_one_name(self):
        for text, name in (("Q2FY27", "Q2 FY27"), ("q2 FY2027", "Q2 FY27"), ("1H FY27", "H1 FY27"), ("FY26", "FY26"),
                           ("9M FY26", "9M FY26"), ("FY27 E", "FY27"), ("6M FY27", "H1 FY27"), ("HY27", "H1 FY27"),
                           ("2HY FY26", "H2 FY26"), ("3M FY27", "Q1 FY27"), ("12M FY26", "FY26"), ("Q2 FY’27", "Q2 FY27"),
                           ("Q2 HY27", None), ("Q22026", None), ("October 2026", None), (None, None)):
            self.assertEqual(period_name(text), name)

    def test_a_figure_under_a_bare_scale_takes_its_drivers_unit(self):
        # Idea prints "Subscriber base (EoP)  mn  194.4".
        held = fact("subscriber base", "194.4", 1.944e8, "", held="no unit")
        self.assertEqual(in_unit(held, "count"), (1.944e8, 1.944e8))
        self.assertIsNone(in_unit(held, "%"))

    def test_mt_is_million_tonnes_where_the_number_is_small(self):
        self.assertEqual(in_unit(fact("volume", "7.27", 7.27, "mt"), "tonnes"), (7.27e6, 7.27e6))
        self.assertEqual(in_unit(fact("volume", "78,000", 78000, "mt"), "tonnes"), (78000, 78000))

    def test_a_driver_takes_no_other_unit(self):
        self.assertIsNone(in_unit(fact("gross npa", "₹4,833 crore", 4.833e10, "INR"), "%"))
        self.assertIsNone(in_unit(fact("arpob", "48,277", 48277, "USD"), "INR"))


class FoldTests(unittest.TestCase):
    def fold(self, *readings, industry="Hospital", symbol="KIMS"):
        return fold(symbol, industry, list(readings))

    def test_a_series_in_time_order_with_each_points_source(self):
        out = self.fold(deck(
            fact("Occupancy", "54.3%", 54.3, "%"), fact("occupancy", "50.2%", 50.2, "%", "Q1 FY27"),
            fact("occupancy", "49.7%", 49.7, "%", scope="Telangana"), fact("ECMO machines", "18", 18, "machines")))
        self.assertEqual(list(series(out, "occupancy")), ["Q1 FY27", "Q2 FY27"])
        self.assertEqual(series(out, "occupancy", "Telangana"), {"Q2 FY27": 49.7})
        point = out["drivers"][0]["parts"][0]["points"][0]
        self.assertEqual((point["page"], out["sources"][point["source"]]["id"]), (20, "deck"))

    def test_two_values_for_one_slot_show_neither(self):
        # KEC, Q2 FY27: standalone and consolidated profit under one name.
        out = self.fold(deck(fact("arpob", "48,277", 48277, "INR"), fact("arpob", "30,000", 30000, "INR"),
                             fact("occupancy", "54%", 54, "%"), fact("occupancy", "54.3%", 54.3, "%")))
        self.assertEqual([d["key"] for d in out["drivers"]], ["occupancy"])
        self.assertEqual(out["held"]["two values"], 1)
        self.assertEqual(series(out, "occupancy"), {"Q2 FY27": 54.3})  # rounded, not different: the exact one

    def test_a_deck_beats_a_call_and_the_newest_deck_an_older_one(self):
        out = self.fold(
            deck(fact("occupancy", "54%", 54, "%"), source="transcript", source_id="call", filed_on="2026-11-10"),
            deck(fact("occupancy", "51%", 51, "%"), source_id="old", filed_on="2026-08-04"),
            deck(fact("occupancy", "54.3%", 54.3, "%")))
        self.assertEqual(series(out, "occupancy"), {"Q2 FY27": 54.3})

    def test_a_domestic_figure_in_the_companys_table_is_indias(self):
        # Marico, Q2 FY27: "Domestic Volume Growth (%) 10%" stands in the consolidated table.
        out = fold("MARICO", "Personal Care", [deck(
            fact("domestic volume growth yoy", "10%", 10, "%"),
            fact("volume growth yoy", "10%", 10, "%", scope="India business", quote="The India business delivered 10%"))])
        self.assertEqual(series(out, "volume_growth", "India"), {"Q2 FY27": 10})
        self.assertEqual(len(next(d for d in out["drivers"] if d["key"] == "volume_growth")["parts"]), 1)

    def test_a_driver_about_india_is_still_the_companys(self):
        out = fold("SUNPHARMA", "Pharmaceuticals", [deck(fact("india formulations sales", "Rs 4,500 cr", 4.5e10, "INR"))])
        self.assertEqual(series(out, "india_sales"), {"Q2 FY27": 4.5e10})

    def test_the_companys_figure_read_as_a_parts_is_left_out_unless_the_quote_names_the_part(self):
        # Marico, Q2 FY27: "EBITDA margin expanded ~200 bps to 18.2%", the group's, under the India heading.
        margin = fact("EBITDA margin", "18.2%", 18.2, "%")
        unnamed = margin | {"scope": "India business", "quote": "EBITDA margin expanded ~200 bps to 18.2%"}
        out = fold("MARICO", "Personal Care", [deck(margin, unnamed)])
        self.assertEqual([p["scope"] for p in out["drivers"][0]["parts"]], [""])
        out = fold("MARICO", "Personal Care", [deck(margin, unnamed | {"quote": "India EBITDA margin was 18.2%"})])
        self.assertEqual([p["scope"] for p in out["drivers"][0]["parts"]], ["", "India business"])
        earlier = unnamed | {"period": "Q1 FY27", "value_low": 21, "value_high": 21}
        out = fold("MARICO", "Personal Care", [deck(margin, unnamed, earlier)])
        self.assertEqual(series(out, "ebitda_margin", "India business"), {"Q1 FY27": 21, "Q2 FY27": 18.2})

    def test_a_parts_figure_also_read_as_the_companys_stays_where_the_company_has_another(self):
        # Bajaj Finance, Q2 FY27: Bajaj Housing's loan book was read as the company's too, beside the company's own.
        housing = fact("aum", "1,58,205", 1.58205e12, "INR", quote="AUM 1,58,205")
        out = fold("BAJFINANCE", "Non Banking Financial Company (NBFC)", [deck(
            housing | {"scope": "Bajaj Housing"}, housing, fact("aum", "5,12,000", 5.12e12, "INR"))])
        self.assertEqual([p["scope"] for p in out["drivers"][0]["parts"]], ["Bajaj Housing"])

    def test_quarters_that_add_up_to_a_parts_half_year_are_the_parts(self):
        # Pondy Oxides, Q2 FY27: the slide names Lead in a picture alone, so its tonnes were read as the company's.
        def sold(figure, value, period, page, **more):
            return fact("sales volume", figure, value, "tonnes", period, page=page, chart="volume", **more)
        lead = sold("31,679", 31679, "H1 FY27", 15, scope="lead")
        quarters = [sold("24,878", 24878, "Q2 FY26", 16, basis="standalone"), sold("15,930", 15930, "Q1 FY27", 16, basis="standalone"),
                    sold("15,749", 15749, "Q2 FY27", 16, basis="standalone")]
        out = fold("POCL", "Zinc", [deck(lead, *quarters)])
        self.assertEqual(series(out, "volume", "lead"), {"Q2 FY26": 24878, "Q1 FY27": 15930, "Q2 FY27": 15749, "H1 FY27": 31679})
        self.assertEqual([p["scope"] for p in out["drivers"][0]["parts"]], ["lead"])
        # The company's own half year is the same, or the sum is a tonne off: nothing is settled.
        for other in (sold("31,679", 31679, "H1 FY27", 13), sold("31,678", 31678, "H1 FY27", 15, scope="lead")):
            facts = [other, *quarters] if other["scope"] == "lead" else [lead, other, *quarters]
            self.assertIn("", [p["scope"] for p in fold("POCL", "Zinc", [deck(*facts)])["drivers"][0]["parts"]])

    def test_new_borrowers_are_not_the_active_ones(self):
        # Muthoot Microfin, Q2 FY27: 0.09 million new to it, beside 3.27 million in all.
        new = fact("new-to-model borrowers", "0.09", 90000, "borrowers", "Q2 FY26", chart="borrowers", quote="NTM Client Count 0.09")
        every = fact("active borrowers", "3.27", 3270000, "borrowers", chart="borrowers", quote="Active Clients (Mn) 3.27")
        out = fold("MUTHOOTMF", "Microfinance Institutions", [deck(new, every)])
        self.assertEqual(series(out, "borrowers"), {"Q2 FY27": 3270000})

    def test_values_whose_scale_was_lost_are_held(self):
        # M&M, Q2 FY27: 66,000 a month, then "82" and "64.5".
        lost = [fact("capacity", "66,000", 66000, "units"), fact("capacity", "64.5", 64.5, "units", "Q1 FY27"),
                fact("capacity", "82", 82, "units", "FY27", kind="guidance")]
        sold = fact("units sold", "73,000", 73000, "vehicles")
        out = self.fold(deck(*lost, sold), industry="Passenger Cars & Utility Vehicles", symbol="M&M")
        self.assertEqual([d["key"] for d in out["drivers"]], ["units"])
        self.assertEqual((out["planned"], out["held"]["out of line"]), ([], 3))

    def test_one_value_out_of_line_goes_and_a_ramp_up_stays(self):
        quarters = ("Q2 FY26", "Q3 FY26", "Q4 FY26", "Q1 FY27", "Q2 FY27")
        beds = [fact("operational beds", str(v), v, "beds", q) for v, q in zip((4560, 4.6, 4717, 5504, 5605), quarters, strict=True)]
        ramp = [fact("operational beds", str(v), v, "beds", q, scope="Karnataka") for v, q in zip((40, 60, 150, 340), quarters[:4], strict=True)]
        out = self.fold(deck(*beds, *ramp))
        self.assertNotIn("Q3 FY26", series(out, "operational_beds"))
        self.assertEqual(len(series(out, "operational_beds", "Karnataka")), 4)

    def test_the_plain_accounts_are_shown_and_another_version_named(self):
        out = self.fold(deck(
            fact("occupancy", "54%", 54, "%", basis="consolidated"), fact("occupancy", "60%", 60, "%", basis="standalone"),
            fact("arpob", "48,277", 48277, "INR", basis="standalone")))
        self.assertEqual(series(out, "occupancy"), {"Q2 FY27": 54})
        self.assertEqual([p["basis"] for d in out["drivers"] for p in d["parts"]], [None, "standalone"])

    def test_plans_are_kept_apart_and_need_no_period(self):
        out = self.fold(deck(fact("beds to be commissioned", "300", 300, "beds", None, kind="target", scope="Chennai")))
        self.assertEqual((out["drivers"], out["planned"][0]["driver"], out["planned"][0]["scope"]), ([], "planned_beds", "Chennai"))

    def test_a_held_figure_and_an_undated_actual_are_not_shown(self):
        self.assertIsNone(self.fold(deck(fact("occupancy", "54%", 54, "%", held="label not on the figure's row"),
                                         fact("occupancy", "54%", 54, "%", None))))


if __name__ == "__main__":
    unittest.main()
