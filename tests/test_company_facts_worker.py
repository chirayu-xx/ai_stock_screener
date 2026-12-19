"""The company figures worker: what is due, one row a document, the free allowance, and the file it publishes."""

import json
import unittest

from sentiment.llm_provider import Provider
from storage.d1_layout import SCHEMA_DIR
from tests.test_d1_backend import repository, sqlite_session
from workers import company_facts as worker
from workers.commitments import Reader

FREE = Provider("openrouter", "url", "key", "z-ai/glm-5.3:free")
DECK = "Investor Presentation\fOccupancy   54.3%   50.2%\nARPOB (Rs.)   48,277   47,200"
INDUSTRIES = {"KIMS": "Hospital", "PLY": "Plywood Boards/ Laminates"}


def fact(metric, figure, unit, quote, period="Q2 FY27"):
    return {"scope": "company", "basis": None, "metric": metric, "kind": "actual", "figure": figure, "unit": unit,
            "negative": False, "period": period, "quote": quote}


FOUND = [fact("occupancy", "54.3%", "%", "Occupancy 54.3%"), fact("ARPOB", "48,277", "Rs", "ARPOB (Rs.) 48,277"),
         fact("occupancy", "99%", "%", "Occupancy 99%")]


def document(symbol="KIMS", source_id="deck", filed_on="2026-11-04", source="presentation"):
    return {"symbol": symbol, "source": source, "source_id": source_id, "filed_on": filed_on}


class Objects(dict):
    def put(self, path, body, content_type):
        self[path] = json.loads(body)


class DueTests(unittest.TestCase):
    def test_unread_documents_of_companies_with_drivers_newest_first(self):
        decks = [{"symbol": s, "url": u, "announced_at": f"{d}T20:02:00+05:30"} for s, u, d in (
            ("KIMS", "old", "2026-08-04"), ("KIMS", "new", "2026-11-04"), ("KIMS", "read", "2026-11-05"),
            ("PLY", "ply", "2026-11-04"), ("NEW", "unclassified", "2026-11-04"))]
        calls = [{"symbol": "KIMS", "id": "call", "call_date": "2026-11-10"}]
        due = worker.due_documents(decks, calls, INDUSTRIES, {"read"})
        self.assertEqual([d["source_id"] for d in due], ["call", "new", "old"])
        self.assertEqual(worker.due_documents(decks, calls, INDUSTRIES, set(), {"PLY"}), [])

    def test_the_quarter_a_document_reports(self):
        for day, name in (("2026-11-04", "Q2 FY27"), ("2026-10-01", "Q2 FY27"), ("2026-05-20", "Q4 FY26"),
                          ("2027-01-15", "Q3 FY27"), ("2026-07-25", "Q1 FY27")):
            self.assertTrue(worker.reported_quarter(day).startswith(name + " ("), day)


class SlideTests(unittest.TestCase):
    def test_skipped_slides_are_blank_so_pages_keep_their_numbers(self):
        deck = "Board 2026\fOccupancy 54.3%\fPolicies 2026\fARPOB 48,277"
        self.assertEqual(worker.charted_slides(deck, "hospitals").split("\f"), ["", "Occupancy 54.3%", "", "ARPOB 48,277"])


class RunTests(unittest.TestCase):
    def setUp(self):
        self.session, self.db = sqlite_session((SCHEMA_DIR / "fact_readings.sql").read_text())
        self.repo = repository(self.session)
        self.objects = Objects()
        self.repo._cloudflare = lambda: self.objects
        self.asked = []

    def reader(self, fail=()):
        def request(session, provider, symbol, *rest):
            self.asked.append(symbol)
            if symbol in fail:
                raise ValueError("no reply")
            return [dict(f) for f in FOUND], [{"completion_tokens": 10, "cost": 0.0}]
        return Reader(None, FREE, FREE, 0.0, request=request)

    def run_worker(self, documents, reader=None, text=DECK, **options):
        return worker.run(documents, self.repo, reader or self.reader(), lambda d: text, limit=10, workers=1, **options)

    def test_a_reading_is_stored_once_with_its_held_figures_and_published(self):
        counts, read = self.run_worker([document()])
        self.assertEqual((counts["read"], counts["figures"], counts["held"], read), (1, 3, 1, {"KIMS"}))
        self.assertEqual(self.repo.read_fact_documents(), {"deck"})
        self.assertEqual(worker.publish(self.repo, read, INDUSTRIES), 1)
        body = self.objects["business/NSE/KIMS.json"]
        self.assertEqual([d["key"] for d in body["drivers"]], ["occupancy", "arpob"])
        self.assertEqual(body["drivers"][0]["parts"][0]["points"][0] | {"quote": ""},
                         {"period": "Q2 FY27", "low": 54.3, "high": 54.3, "figure": "54.3%", "source": 0, "page": 2, "quote": ""})

    def test_a_document_is_stored_only_when_every_part_was_read(self):
        def request(session, provider, symbol, source, filed_on, quarter, part):
            if "second" in part:
                raise ValueError("no reply")
            return [], [{}]

        deck = "\f".join(f"{name} slide " + "figure " * 800 for name in ("first", "second"))
        counts, _ = self.run_worker([document()], Reader(None, FREE, FREE, 0.0, request=request), text=deck)
        self.assertEqual((counts["read"], counts["failed"]), (0, 1))
        self.assertEqual(self.repo.read_fact_documents(), set())

    def test_a_second_reading_of_a_document_replaces_the_first(self):
        for _ in range(2):
            self.run_worker([document()])
        self.assertEqual(self.db.execute("select count(*) from fact_readings").fetchone()[0], 1)

    def test_a_document_that_fails_is_left_for_the_next_run(self):
        counts, read = self.run_worker([document("KIMS"), document("MAX", "other")], self.reader(fail=("KIMS",)))
        self.assertEqual((counts["failed"], counts["read"], read), (1, 1, {"MAX"}))
        self.assertEqual(self.repo.read_fact_documents(), {"other"})

    def test_a_deck_with_no_text_is_read_once_and_asks_nothing(self):
        counts, _ = self.run_worker([document()], text="")
        self.assertEqual((counts["read"], counts["figures"], self.asked), (1, 0, []))
        self.assertEqual(self.repo.read_fact_documents(), {"deck"})
        self.assertEqual(worker.publish(self.repo, {"KIMS"}, INDUSTRIES), 0)

    def test_it_stops_at_the_free_days_reserve(self):
        documents = [document("KIMS", str(n)) for n in range(5)]
        counts, _ = self.run_worker(documents, free_left=worker.FREE_RESERVE + 2)
        self.assertEqual((counts["read"], counts["deferred"]), (2, 3))

    def test_the_paid_model_is_never_asked_without_a_budget(self):
        paid = Provider("openrouter", "url", "key", "paid")
        providers = []

        def request(session, provider, *rest):
            providers.append(provider.model)
            raise ValueError("no reply")

        self.run_worker([document()], Reader(None, FREE, paid, 0.0, request=request))
        self.assertEqual(providers, [FREE.model])

    def test_a_companys_readings_are_found_by_its_key(self):
        self.run_worker([document()])
        self.session.selects.clear()
        self.repo.fact_readings("KIMS")
        sql, args = self.session.selects[0]
        plan = " ".join(row[-1] for row in self.db.execute("explain query plan " + sql, args))
        self.assertIn("SEARCH", plan)
        self.assertIn("symbol=?", plan)


if __name__ == "__main__":
    unittest.main()
