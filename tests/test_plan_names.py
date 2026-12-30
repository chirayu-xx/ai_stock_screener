"""The Growth plans card's names: what is asked, what of an answer is kept, and who is asked when a pool is full."""

import unittest
from unittest import mock

from sentiment.outlook import ExtractionError
from sentiment.plan_names import Plans, answers, ask_cloudflare, borne_out
from workers import plan_names as worker

TITLE = "Tirupati washing machine capacity addition of 0.3 million units and front-loader launch"


def entry(id_, title=TITLE, **more):
    return {"id": id_, "type": "capacity", "status": "on_track", "title": title, "value_high": 0.3, "unit": "million units", "due": "Q3 FY27", "last_call": "2026-11-05", **more}


class NameTests(unittest.TestCase):
    ASKED = Plans((("A", "Appliances", TITLE, "0.3 million units", "Q3 FY27"), ("B", "", "GenAI rollout", "", "")))

    def test_a_name_says_only_what_its_plan_does(self):
        for name in ("Washing machines, Tirupati", "Tirupati washing machine"):
            self.assertTrue(borne_out(name, TITLE), name)
        for name in ("Refrigerators, Tirupati", "Washing machines 5 lakh", "", "Tirupati washing machine capacity addition"):
            self.assertFalse(borne_out(name, TITLE), name)

    def test_a_plan_is_shown_with_its_company_and_what_the_ledger_has(self):
        self.assertEqual(self.ASKED.text().splitlines(), ["Company A (Appliances):", f"1. {TITLE} | 0.3 million units | due Q3 FY27",
                                                          "Company B (industry not known):", "2. GenAI rollout | no size | due not said"])

    def test_a_bad_name_is_dropped_its_judgement_kept(self):
        said = answers({"plans": [{"id": 1, "name": "Dishwashers", "growth": True, "weight": 9}, {"id": 2, "name": "GenAI", "growth": False, "weight": 1}, {"id": 7}]}, self.ASKED)
        self.assertEqual(said, {0: {"name": None, "growth": True, "weight": 5}, 1: {"name": "GenAI", "growth": False, "weight": 1}})
        with self.assertRaises(ExtractionError):
            answers({"plans": [{"id": 1, "name": "x", "growth": True, "weight": 1}]}, self.ASKED)

    def test_the_backup_is_read_with_words_around_its_json(self):
        session = mock.Mock()
        session.post.return_value.json.return_value = {"result": {"response": 'Here: {"plans": [{"id": 1, "name": "Tirupati", "growth": true, "weight": 3}, {"id": 2, "name": "GenAI", "growth": false, "weight": 1}]}'}}
        self.assertEqual(ask_cloudflare(session, "acct", "tok", self.ASKED)[0]["name"], "Tirupati")


class WorkerTests(unittest.TestCase):
    GIVEN = {"name": "Tirupati", "growth": True, "weight": 3}

    def models(self, *said):
        return mock.Mock(answer=mock.Mock(side_effect=[one and ("free", one) for one in said]))

    def test_a_plan_is_asked_once_and_again_when_its_words_change(self):
        held = {}
        ledgers = {"A": [entry("A-1"), entry("A-2", status="done"), entry("A-3", type="guidance")]}
        self.assertEqual([one["id"] for _, one in worker.waiting(ledgers, held)], ["A-1"])
        self.assertEqual(worker.run(ledgers, held, {}, self.models({0: self.GIVEN})), {"A"})
        self.assertEqual(worker.waiting(ledgers, held), [])
        self.assertEqual(worker.with_names(ledgers["A"], held["A"])[0]["name"], "Tirupati")
        changed = [entry("A-1", title="Tirupati washing machine plant of 0.5 million units")]
        self.assertEqual(len(worker.waiting({"A": changed}, held)), 1)
        self.assertNotIn("name", worker.with_names(changed, held["A"])[0], "a name is of the words it was given for")

    def test_the_backup_is_asked_only_while_every_free_pool_is_full(self):
        backup = mock.Mock(return_value={0: self.GIVEN})
        self.assertEqual(worker.run({"A": [entry("A-1")]}, {}, {}, self.models({0: self.GIVEN}), backup), {"A"})
        backup.assert_not_called()
        self.assertEqual(worker.run({"A": [entry("A-1")]}, {}, {}, self.models(None), backup), {"A"})
        backup.assert_called_once()

    def test_both_busy_changes_nothing(self):
        held = {"A": {"symbol": "A", "plans": {"A-0": {"title": "Old", **self.GIVEN}}}}
        with self.assertLogs(worker.logger):
            named = worker.run({"A": [entry("A-1")]}, held, {}, self.models(None), mock.Mock(side_effect=OSError("429")))
        self.assertEqual((named, list(held["A"]["plans"])), (set(), ["A-0"]))

    def test_the_backup_is_spared_for_the_announcements(self):
        ledgers = {f"S{n}": [entry(f"S{n}-1")] for n in range(worker.A_REQUEST * 4)}
        backup = mock.Mock(return_value=dict.fromkeys(range(worker.A_REQUEST), self.GIVEN))
        worker.run(ledgers, {}, {}, self.models(*[None] * 4), backup)
        self.assertEqual(backup.call_count, worker.BACKUP_REQUESTS)


if __name__ == "__main__":
    unittest.main()
