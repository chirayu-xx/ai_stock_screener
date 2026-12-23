"""Sorting a company's own names into its industry's charts: what two models may decide, and what code never lets them.

No model is asked here. How often the two are right is measured by `tools.figure_names_trial` on the hand-made
sheet, tests/fixtures/company_facts/figure_names.json.
"""

import json
import unittest
from pathlib import Path
from unittest import mock

from screener.business_figures import drivers_of, fold, groups, metric_name
from sentiment import figure_names
from sentiment.figure_names import question, request_names, settle, version
from sentiment.outlook import ExtractionError
from storage.d1_layout import SCHEMA_DIR
from tests.test_company_figure_rules import charted, fact, reading
from tests.test_d1_backend import repository, sqlite_session
from workers import company_facts as worker
from workers.commitments import FreePoolBusy

SHEET = json.loads((Path(__file__).parent / "fixtures/company_facts/figure_names.json").read_text())
GROUP, INDUSTRY = "restaurants", "Restaurants"


def count(metric, value, scope="KFC India", period="Q2 FY27", **more):
    return fact(metric, value, "restaurants", scope, period, **more)


def answer(asked, charts=None, same=()):
    """A model's answer: ``charts`` by name, "" for the rest; ``same`` pairs of parts."""
    return ({name["key"]: (charts or {}).get(name["key"][0], "") for name in asked["names"]},
            {frozenset(pair) for pair in same})


def sort(readings, *answers, symbol="SAPPHIRE", group=GROUP):
    asked = question(readings, symbol, group)
    return settle(readings, symbol, group, asked, [answer(asked, **said) for said in answers])


def shown(readings, symbol="SAPPHIRE", industry=INDUSTRY):
    return charted(fold(symbol, industry, readings))


STORES = {"charts": {"total restaurant count": "stores"}}
NOTHING: dict = {}


class AskedTests(unittest.TestCase):
    def test_only_names_the_list_does_not_hold_with_a_chart_their_unit_fits_are_asked(self):
        facts = [count("Total Restaurant Count", 606), count("Store count", 606),
                 fact("delivery cost", 5.0, "INR/km", "KFC India"),
                 count("restaurants closed", 3, held="label not on the figure's row")]
        asked = question([reading(*facts)], "SAPPHIRE", GROUP)
        self.assertEqual([name["key"] for name in asked["names"]], [("total restaurant count", "restaurants")])
        self.assertEqual(asked["names"][0]["charts"], {"stores"})

    def test_one_name_in_two_units_is_two_names(self):
        asked = question([reading(fact("EBITDA", 8282.0, "INR"), fact("EBITDA", 27.4, "%"))], "BEL", "defence")
        self.assertEqual({name["key"][1] for name in asked["names"]}, {"INR", "%"})

    def test_a_settled_name_is_not_asked_again_and_a_new_documents_figure_takes_its_chart(self):
        old, new = reading(count("Total Restaurant Count", 606)), reading(count("Total Restaurant Count", 640, period="Q3 FY27"),
                                                                         source_id="next")
        sort([old], STORES, STORES)
        self.assertIsNone(question([old, new], "SAPPHIRE", GROUP))
        self.assertEqual(settle([old, new], "SAPPHIRE", GROUP), [1])
        self.assertEqual({row[3] for row in shown([old, new])}, {"Q2 FY27", "Q3 FY27"})
        self.assertEqual(settle([old, new], "SAPPHIRE", GROUP), [])  # nothing left to write

    def test_a_figure_its_reader_gave_a_chart_is_not_asked(self):
        """Read since 20 Dec 2026 with the industry's charts in the question; "none" is an answer too."""
        facts = [count("restaurants open", 606, chart="stores"), count("restaurants added", 31, chart="none")]
        self.assertIsNone(question([reading(*facts)], "SAPPHIRE", GROUP))
        self.assertEqual({row[4] for row in shown([reading(*facts)])}, {606})

    def test_a_changed_meaning_is_asked_again(self):
        readings = [reading(count("Total Restaurant Count", 606))]
        sort(readings, STORES, STORES)
        with mock.patch.object(figure_names, "PROMPT", "another question"):
            self.assertIsNotNone(question(readings, "SAPPHIRE", GROUP))

    def test_a_new_name_for_a_chart_is_no_change_of_meaning(self):
        before, stores = version(GROUP), next(d for d in groups()[GROUP]["drivers"] if d["key"] == "stores")
        with mock.patch.dict(stores, names=[*stores["names"], "outlets"]):
            self.assertEqual(version(GROUP), before)

    def test_every_chart_says_what_it_means(self):
        for name, group in groups().items():
            for driver in group["drivers"]:
                self.assertTrue(driver.get("means"), (name, driver["key"]))


class AgreedTests(unittest.TestCase):
    def test_a_name_both_models_give_a_chart_is_charted(self):
        readings = [reading(count("Total Restaurant Count", 606))]
        self.assertEqual(shown(readings), set())
        sort(readings, STORES, STORES)
        self.assertEqual(shown(readings), {("stores", "KFC India", None, "Q2 FY27", 606, 606)})

    def test_a_name_they_differ_on_is_stored_and_never_charted(self):
        """31 restaurants added, on its own in a deck, has nothing beside it to look wrong against."""
        readings = [reading(count("net restaurant additions", 31))]
        sort(readings, {"charts": {"net restaurant additions": "stores"}}, NOTHING)
        self.assertEqual(shown(readings), set())
        self.assertIsNone(question(readings, "SAPPHIRE", GROUP))
        self.assertEqual(len(readings[0]["facts"]), 1)

    def test_a_sorted_name_never_argues_with_a_listed_one(self):
        """"386 added" beside a headcount of 35,887: the listed name's figure stands, whatever both models said."""
        readings = [reading(fact("total headcount", 35887, "employees"), fact("net addition", 386, "employees"))]
        sort(readings, *[{"charts": {"net addition": "headcount"}}] * 2, symbol="HEXT", group="it_services")
        self.assertEqual(shown(readings, "HEXT", "Computers - Software & Consulting"),
                         {("headcount", "", None, "Q2 FY27", 35887, 35887)})

    def test_two_sorted_names_with_two_values_show_neither(self):
        readings = [reading(count("restaurants open", 606), count("restaurants running", 700))]
        sort(readings, *[{"charts": {"restaurants open": "stores", "restaurants running": "stores"}}] * 2)
        self.assertEqual(shown(readings), set())

    def test_the_figure_itself_is_never_touched(self):
        facts = [count("Total Restaurant Count", 606), count("net restaurant additions", 31)]
        before = json.loads(json.dumps(facts))
        sort([reading(*facts)], STORES, STORES)
        for old, new in zip(before, facts):
            self.assertEqual({key: new[key] for key in old}, old)
            self.assertEqual(set(new) - set(old), {"driver", "named", "part"})

    def test_a_chart_taken_off_the_list_is_not_an_error(self):
        readings = [reading(count("Total Restaurant Count", 606, driver="gone", named="old"))]
        self.assertEqual(shown(readings), set())


class PartTests(unittest.TestCase):
    """One plant written two ways is one line, and two plants never become one."""

    def plf(self, scope, value, metric="plf", period="H1 FY27", **more):
        return fact(metric, value, "%", scope, period, **more)

    def joined(self, facts, *same):
        readings = [reading(*(dict(one) for one in facts))]
        sort(readings, *[{"same": pairs} for pairs in same], symbol="GMR", group="power")
        return {row[1] for row in shown(readings, "GMR", "Power Generation")}

    def test_two_names_of_one_plant_are_one_line(self):
        facts = [self.plf("Warora", 80.0), self.plf("Warora Power Project", 80.0, period="Q2 FY27")]
        pair = [("warora", "warora power project")]
        self.assertEqual(self.joined(facts, [], []), {"Warora", "Warora Power Project"})
        self.assertEqual(self.joined(facts, pair, pair), {"Warora"})

    def test_only_where_both_models_say_so(self):
        facts = [self.plf("Warora", 80.0), self.plf("Kamalanga", 80.0)]
        self.assertEqual(self.joined(facts, [("kamalanga", "warora")], []), {"Warora", "Kamalanga"})

    def test_parts_a_document_gives_two_values_are_two_whatever_is_said(self):
        facts = [self.plf("Warora", 80.0), self.plf("Kamalanga", 82.1)]
        pair = [("kamalanga", "warora")]
        self.assertEqual(self.joined(facts, pair, pair), {"Warora", "Kamalanga"})

    def test_a_name_in_two_groups_joins_neither(self):
        facts = [self.plf(scope, 80.0) for scope in ("Warora", "Warora Power Project", "Maharashtra")]
        pairs = [("warora", "warora power project"), ("maharashtra", "warora")]
        self.assertEqual(len(self.joined(facts, pairs, pairs)), 3)

    def test_the_companys_own_name_is_the_company(self):
        facts = [self.plf("company", 80.0), self.plf("GMR Power and Urban Infra", 80.0, period="Q2 FY27")]
        pair = [("", "gmr power and urban infra")]
        self.assertEqual(self.joined(facts, pair, pair), {""})


class ReplyTests(unittest.TestCase):
    def ask(self, reply, *facts):
        asked = question([reading(*(facts or (count("Total Restaurant Count", 606), count("restaurants added", 31))))],
                         "SAPPHIRE", GROUP)
        with (mock.patch.object(figure_names, "_post", return_value=(reply, {})) as post,
              mock.patch.object(figure_names, "request_body", side_effect=lambda provider, messages, **kw: messages)):
            result = request_names(None, None, asked)
        return result, post

    def test_a_chart_that_was_not_offered_is_no_chart(self):
        (charts, pairs), _ = self.ask({"names": [{"id": 1, "chart": "gross_margin"}, {"id": 2, "chart": "nonsense"}],
                                       "same_parts": [["P1", "P99"], "P1", None]})
        self.assertEqual(set(charts.values()), {""})
        self.assertEqual(pairs, set())

    def test_a_reply_that_stopped_early_is_not_taken_for_none(self):
        with self.assertRaises(ExtractionError):
            self.ask({"names": [{"id": 1, "chart": "stores"}], "same_parts": []})

    def test_many_names_are_asked_in_turns_and_every_one_is_answered(self):
        many = [count(f"kind {chr(97 + n // 26)}{chr(97 + n % 26)} outlets", n + 1) for n in range(70)]
        everyone = {"names": [{"id": n, "chart": "stores"} for n in range(1, 71)], "same_parts": []}
        (charts, _), post = self.ask(everyone, *many)
        self.assertEqual((len(charts), post.call_count), (70, 2))


class WorkerTests(unittest.TestCase):
    INDUSTRIES = {"SAPPHIRE": INDUSTRY, "PLY": "Basket Weaving"}

    def setUp(self):
        session, self.db = sqlite_session((SCHEMA_DIR / "fact_readings.sql").read_text())
        self.store = repository(session)
        self.store.store_fact_reading({
            "symbol": "SAPPHIRE", "source": "presentation", "source_id": "https://x/deck & co.pdf", "filed_on": "2026-10-26",
            "facts": [count("Total Restaurant Count", 606)], "model_name": "m", "prompt_version": "p",
            "completion_tokens": 5, "cost_usd": 0.0, "read_at": "2026-12-20T00:00:00+00:00"})

    def reader(self, side_effect):
        return mock.Mock(every_free=mock.Mock(side_effect=side_effect))

    def test_the_answer_is_stored_on_the_figures_and_nothing_else_of_the_row_changes(self):
        row = "select model_name, read_at, prompt_version, completion_tokens, filed_on from fact_readings"
        before = self.db.execute(row).fetchall()
        reader = self.reader(lambda asked: [answer(asked, **STORES)] * 2)
        counts = worker.settle_names(self.store, reader, {"SAPPHIRE", "PLY"}, self.INDUSTRIES)
        self.assertEqual(counts, {"settled": 1, "asked": 1, "failed": 0, "deferred": 0})
        self.assertEqual(self.db.execute(row).fetchall(), before)
        self.assertEqual(len(shown(self.store.fact_readings("SAPPHIRE"))), 1)
        worker.settle_names(self.store, reader, {"SAPPHIRE"}, self.INDUSTRIES)
        self.assertEqual(reader.every_free.call_count, 1)

    def test_a_busy_model_or_a_failure_leaves_the_names_for_the_next_run(self):
        for error, outcome in ((FreePoolBusy("busy"), "deferred"), (ValueError("bad reply"), "failed")):
            counts = worker.settle_names(self.store, self.reader(error), {"SAPPHIRE"}, self.INDUSTRIES)
            self.assertEqual(counts[outcome], 1)
            self.assertIsNotNone(question(self.store.fact_readings("SAPPHIRE"), "SAPPHIRE", GROUP))

    def test_the_free_days_reserve_is_not_spent(self):
        reader = self.reader(lambda asked: [answer(asked)] * 2)
        counts = worker.settle_names(self.store, reader, {"SAPPHIRE"}, self.INDUSTRIES, free_left=worker.FREE_RESERVE + 1)
        self.assertEqual((counts["deferred"], reader.every_free.call_count), (1, 0))


class SheetTests(unittest.TestCase):
    """The sheet stays usable: every answer names a chart that exists and a name that would be asked."""

    def test_every_answer_is_a_chart_offered_to_a_name_that_is_asked(self):
        for row in SHEET:
            asked = question([{"facts": row["facts"]}], row["symbol"], row["group"])
            charts = {}
            for name in (asked or {"names": []})["names"]:
                charts.setdefault(name["key"][0], set()).update(name["charts"])
            listed = {metric_name(said): driver["key"] for driver in drivers_of(row["group"]) for said in driver["names"]}
            for name, right in row["right"].items():
                self.assertEqual(name, metric_name(name))
                if name in listed:  # the list has learnt it since: where a person put it
                    self.assertIn(listed[name], right.rstrip("?").split("|"), (row["symbol"], name))
                    continue
                self.assertIn(name, charts, row["symbol"])
                self.assertTrue(set(right.rstrip("?").split("|")) & charts[name], (row["symbol"], name))


if __name__ == "__main__":
    unittest.main()
