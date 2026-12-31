"""Which plans' figures moved, what a model is asked of them, and what of its answer is kept."""

import unittest
from unittest import mock

from sentiment.outlook import ExtractionError
from sentiment.plan_changes import Changes, moved
from workers import plan_names as worker


def check(low, high=None, unit="MW", **more):
    return {"value_low": low, "value_high": low if high is None else high, "unit": unit, "due": "FY27", "quote": "q", **more}


def plan(*checks, **more):
    return {"id": "NTPC-1", "type": "capacity", "status": "delayed", "title": "FY27 capacity addition", "last_call": "2026-11-05", "checks": list(checks), **more}


class MovedTests(unittest.TestCase):
    def test_a_figure_moved_when_it_is_another_in_the_same_unit(self):
        self.assertTrue(moved(plan(check(9557), check(8000))))
        self.assertTrue(moved(plan(check(12, 15), check(15, 18))))
        for name, checks in {"rounded": (check(318100), check(318000)), "one range in the other": (check(35, 40), check(40)), "another unit": (check(9.5, unit="GW"), check(8000)),
                             "no figure": (check(9557), check(None)), "said once": (check(9557),), "two parts, no range": (check(2.3, 1.6), check(4))}.items():
            self.assertIsNone(moved(plan(*checks)), name)


class ChangesTests(unittest.TestCase):
    ASKED = Changes((("NTPC", "FY27 capacity addition", check(9557, quote="Our target remains."), check(8000, quote="We are scaling it down.")),
                     ("A", "Stores", check(9, 10, "stores"), check(12, unit="stores"))))

    def test_both_calls_are_shown_with_their_sentences(self):
        text = self.ASKED.text()
        for said in ('1. NTPC: FY27 capacity addition', 'call before: 9557 MW, due FY27: "Our target remains."', 'last call: 8000 MW, due FY27: "We are scaling it down."', "9 to 10 stores"):
            self.assertIn(said, text)

    def test_a_plan_changed_only_where_both_figures_are_its_whole_goal(self):
        def said(**first):
            return {"plans": [{"id": 1, "before": "goal", "last": "goal", "same": True} | first, {"id": 2, "before": "goal", "last": "goal", "same": True}]}

        self.assertEqual(self.ASKED.answers(said()), {0: "smaller", 1: "bigger"})
        for other in ({"last": "part"}, {"last": "done"}, {"before": "rest"}, {"same": False}):
            self.assertEqual(self.ASKED.answers(said(**other))[0], "neither", other)
        with self.assertRaises(ExtractionError):
            self.ASKED.answers({"plans": said()["plans"][:1]})


class WorkerTests(unittest.TestCase):
    ENTRY = plan(check(9557), check(8000))
    HELD = {"NTPC": {"symbol": "NTPC", "plans": {"NTPC-1": {"title": ENTRY["title"], "name": "Capacity addition", "growth": True}}}}

    def test_a_plan_that_moved_is_asked_about_once_a_call(self):
        held = {"NTPC": {**self.HELD["NTPC"]}}
        ledgers = {"NTPC": [self.ENTRY, plan(check(9557), check(8000), id="done", status="done"), plan(check(9557), check(8000), id="old", last_call="2026-08-01")]}
        self.assertEqual([entry["id"] for _, entry in worker.changed(ledgers, held)], ["NTPC-1"])
        models = mock.Mock(answer=mock.Mock(side_effect=lambda asked: {0: "smaller"} if isinstance(asked, Changes) else None))
        ledgers = {"NTPC": [self.ENTRY]}
        self.assertEqual(worker.run(ledgers, held, {}, models), {"NTPC"})
        self.assertEqual(worker.changed(ledgers, held), [])
        self.assertEqual(worker.with_names([self.ENTRY], held["NTPC"])[0]["resized"], "smaller")
        later = [{**self.ENTRY, "last_call": "2027-02-05"}]
        self.assertEqual(len(worker.changed({"NTPC": later}, held)), 1)
        self.assertNotIn("resized", worker.with_names(later, held["NTPC"])[0], "what one call changed is not said of the next")

    def test_a_plan_that_did_not_change_says_nothing(self):
        row = {**self.HELD["NTPC"], "sizes": {"NTPC-1": {"call": "2026-11-05", "says": "neither"}}}
        self.assertNotIn("resized", worker.with_names([self.ENTRY], row)[0])

    def test_a_plant_told_by_its_cost_is_judged_too(self):
        self.assertEqual(len(worker.waiting({"A": [plan(id="A-1", type="capex", title="Saudi plant, Rs 15 crore")]}, {})), 1)


if __name__ == "__main__":
    unittest.main()
