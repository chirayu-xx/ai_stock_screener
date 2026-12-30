"""The company figures worker: what is due, one row a document, the free allowance, and the file it publishes."""

import json
import re
import tempfile
import unittest
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from unittest import mock

import requests
import yaml

from sentiment.company_facts import UNREAD
from sentiment.llm_provider import Provider
from storage.d1_backend import table_modes
from storage.d1_layout import SCHEMA_DIR
from tests.test_commitments_worker import Busy
from tests.test_d1_backend import repository, sqlite_session
from workers import company_facts as worker
from workers.commitments import BUSY_RETRIES, Reader

FREE = Provider("openrouter", "url", "key", "z-ai/glm-5.3:free")
DECK = "Investor Presentation\fOccupancy   54.3%   50.2%\nARPOB (Rs.)   48,277   47,200"
INDUSTRIES = {"KIMS": "Hospital", "PLY": "Basket Weaving"}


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

    def get(self, path):
        return json.dumps(self[path]) if path in self else None

    def remove(self, paths):
        return sum(self.pop(path, None) is not None for path in paths)


class DueTests(unittest.TestCase):
    def test_unread_documents_of_companies_with_drivers_newest_first(self):
        decks = [{"symbol": s, "url": u, "announced_at": f"{d}T20:02:00+05:30"} for s, u, d in (
            ("KIMS", "old", "2026-08-04"), ("KIMS", "new", "2026-11-04"), ("KIMS", "read", "2026-11-05"),
            ("PLY", "ply", "2026-11-04"), ("NEW", "unclassified", "2026-11-04"))]
        calls = [{"symbol": "KIMS", "id": "call", "call_date": "2026-11-10"}]
        due = worker.due_documents(decks, calls, INDUSTRIES, {"read"})
        self.assertEqual([d["source_id"] for d in due], ["call", "new", "old"])
        self.assertEqual(worker.due_documents(decks, calls, INDUSTRIES, set(), {"PLY"}), [])

    def test_one_file_on_two_of_the_exchanges_hosts_is_read_once(self):
        links = [f"https://{host}/corporate/KIMS_deck.pdf" for host in ("nsearchives.nseindia.com", "nsearchives.nseindia.in")]
        decks = [{"symbol": "KIMS", "url": url, "announced_at": "2026-11-04T20:02:00+05:30"} for url in links]
        self.assertEqual(len(worker.due_documents(decks, [], INDUSTRIES, set())), 1)
        self.assertEqual(worker.due_documents(decks[:1], [], INDUSTRIES, {links[1]}), [])
        other = [decks[0] | {"url": links[0].replace("KIMS_deck", "KIMS_revised")}]
        self.assertEqual(len(worker.due_documents(other, [], INDUSTRIES, {links[1]})), 1)

    def test_the_quarter_a_document_reports(self):
        for day, name in (("2026-11-04", "Q2 FY27"), ("2026-10-01", "Q2 FY27"), ("2026-05-20", "Q4 FY26"),
                          ("2027-01-15", "Q3 FY27"), ("2026-07-25", "Q1 FY27")):
            self.assertTrue(worker.reported_quarter(day).startswith(name + " ("), day)


class SlideTests(unittest.TestCase):
    def test_skipped_slides_are_blank_so_pages_keep_their_numbers(self):
        deck = "Board 2026\fOccupancy 54.3%\fPolicies 2026\fARPOB 48,277"
        self.assertEqual(worker.charted_slides(deck, "hospitals").split("\f"), ["", "Occupancy 54.3%", "", "ARPOB 48,277"])


class DeckFileTests(unittest.TestCase):
    """What the exchange's archive holds under a deck's link."""

    def text(self, body):
        with tempfile.TemporaryDirectory() as folder:
            path = Path(folder) / "deck.pdf"
            path.write_bytes(body)
            with mock.patch("screener.nse_archive.download", return_value=path):
                return worker.deck("https://example.test/deck.pdf")[0]

    def pdf(self, *slides, **options):
        import pymupdf

        with pymupdf.open() as deck:
            for slide in slides:
                page = deck.new_page(width=960, height=540)
                if slide:
                    page.insert_text((72, 72), slide)
            return deck.tobytes(**options)

    def test_slides_keep_their_numbers_when_some_are_pictures(self):
        pages = self.text(self.pdf("Occupancy 54.3%", "", "ARPOB 48,277")).split("\f")
        self.assertEqual([" ".join(page.split()) for page in pages], ["Occupancy 54.3%", "", "ARPOB 48,277"])

    def test_a_file_that_is_no_readable_pdf_has_no_text(self):
        import pymupdf

        locked = self.pdf("Occupancy 54.3%", encryption=pymupdf.PDF_ENCRYPT_AES_256, user_pw="secret", owner_pw="secret")
        for name, body in (("empty", b""), ("a zip", b"PK\x03\x04junk"),
                           ("a password", locked)):
            with self.subTest(name):
                self.assertEqual(self.text(body).strip(), "")

    def test_a_refusal_page_is_an_error_to_try_again_not_a_deck(self):
        for body in (b"<html>Access Denied</html>", b"<!DOCTYPE html>\n<HTML><BODY><H1>Access Denied</H1>"):
            with self.assertRaisesRegex(ValueError, "web page"):
                self.text(body)

    def test_a_deck_stops_at_the_most_pages(self):
        with mock.patch.object(worker, "MAX_DECK_PAGES", 2):
            self.assertEqual(len(self.text(self.pdf("a 1", "b 2", "c 3")).split("\f")), 2)


class RunTests(unittest.TestCase):
    def setUp(self):
        self.session, self.db = sqlite_session((SCHEMA_DIR / "fact_readings.sql").read_text())
        self.repo = repository(self.session)
        self.objects = Objects()
        self.repo._cloudflare = lambda: self.objects
        self.repo.quarterly_filings = lambda symbols: {}
        self.asked = []

    def reader(self, fail=()):
        def request(session, provider, symbol, *rest):
            self.asked.append(symbol)
            if symbol in fail:
                raise ValueError("no reply")
            return [dict(f) for f in FOUND], [{"completion_tokens": 10, "cost": 0.0}]
        return Reader(None, FREE, FREE, 0.0, request=request)

    def run_worker(self, documents, reader=None, text=DECK, **options):
        return worker.run(documents, self.repo, reader or self.reader(), lambda d: (text, None), limit=10, workers=1, **options)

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

    def test_a_document_with_one_section_unread_is_stored_and_one_with_none_read_is_not(self):
        missing = {**fact(UNREAD, "", "", "a section"), "value_low": None, "value_high": None, "base_unit": None,
                   "page": None, "held": UNREAD}
        for found, read in ((FOUND + [missing], 1), ([missing], 0)):
            reader = Reader(None, FREE, FREE, 0.0, request=lambda *args, found=found: ([dict(f) for f in found], [{}]))
            counts, _ = self.run_worker([document()], reader)
            self.assertEqual((counts["read"], counts["failed"]), (read, 1 - read))
        self.assertIn(UNREAD, self.db.execute("select facts from fact_readings").fetchone()[0])

    def test_a_busy_free_pool_with_nothing_to_pay_stops_the_run(self):
        # 19 Dec 2026: three documents waited ten minutes each, one after another, for the same refusal.
        def request(*args):
            self.asked.append(1)
            raise Busy()

        reader = Reader(None, FREE, FREE, 0.0, request=request, sleep=lambda _: None)
        counts, _ = self.run_worker([document("KIMS", str(n)) for n in range(5)], reader)
        self.assertEqual((counts["deferred"], counts["failed"], len(self.asked)), (5, 0, BUSY_RETRIES + 1))

    def test_a_pool_found_busy_is_not_asked_again_for_a_while(self):
        paid = Provider("openrouter", "url", "key", "paid")
        asked = []

        def request(session, provider, *rest):
            asked.append(provider.model)
            if provider is FREE:
                raise Busy()
            return [dict(f) for f in FOUND], [{"cost": 0.001}]

        reader = Reader(None, FREE, paid, 1.0, request=request, cost=lambda _: 0.001, pay_when_busy=True, busy_pause=900)
        counts, _ = self.run_worker([document("KIMS", str(n)) for n in range(3)], reader)
        self.assertEqual((counts["read"], asked), (3, [FREE.model, "paid", "paid", "paid"]))

    def test_paid_readings_do_not_use_up_the_free_days_requests(self):
        paid = Provider("openrouter", "url", "key", "paid")

        def request(session, provider, *rest):
            if provider is FREE:
                raise Busy()
            return [dict(f) for f in FOUND], [{}]

        reader = Reader(None, FREE, paid, 1.0, request=request, cost=lambda _: 0.001, pay_when_busy=True, busy_pause=900)
        counts, _ = self.run_worker([document("KIMS", str(n)) for n in range(4)], reader, free_left=worker.FREE_RESERVE + 2)
        self.assertEqual(counts["read"], 4)

    def test_requests_to_either_free_model_use_up_the_free_day(self):
        second = Provider("openrouter", "url", "key", "another:free")

        def request(session, provider, *rest):
            if provider is FREE:
                raise Busy()
            return [dict(f) for f in FOUND], [{}]

        reader = Reader(None, FREE, FREE, 0.0, second=second, request=request, busy_pause=900)
        counts, _ = self.run_worker([document("KIMS", str(n)) for n in range(5)], reader, free_left=worker.FREE_RESERVE + 3)
        self.assertEqual((counts["read"], counts["deferred"]), (2, 3))

    def test_the_paid_model_is_never_asked_without_a_budget(self):
        paid = Provider("openrouter", "url", "key", "paid")
        providers = []

        def request(session, provider, *rest):
            providers.append(provider.model)
            raise ValueError("no reply")

        self.run_worker([document()], Reader(None, FREE, paid, 0.0, request=request))
        self.assertEqual(providers, [FREE.model])

    def test_any_failure_of_one_document_leaves_the_rest_to_be_read(self):
        failures = (requests.ConnectionError("reset"), requests.Timeout("400 s"), requests.HTTPError("404"),
                    ValueError("transcript text is not in storage"), KeyError("figure"), MemoryError("a 900 MB deck"))
        for failure in failures:
            with self.subTest(failure=repr(failure)):
                def text_of(document, failure=failure):
                    if document["source_id"] == "bad":
                        raise failure
                    return DECK, None

                documents = [document("KIMS", "bad"), document("MAX", f"good {failure!r}")]
                counts, read = worker.run(documents, self.repo, self.reader(), text_of, limit=10, workers=1)
                self.assertEqual((counts["failed"], counts["read"], read), (1, 1, {"MAX"}))
                self.assertNotIn("bad", self.repo.read_fact_documents())

    def test_a_spent_balance_stops_the_run(self):
        def request(*args):
            self.asked.append(1)
            raise requests.HTTPError("402 Payment Required", response=mock.Mock(status_code=402))

        fetched = []
        with self.assertLogs("workers.company_facts", "ERROR"):
            counts, _ = worker.run([document("KIMS", str(n)) for n in range(5)], self.repo, Reader(None, FREE, FREE, 0.0, request=request),
                                   lambda d: (fetched.append(d) or DECK, None), limit=10, workers=1)
        self.assertEqual((counts["read"], counts["failed"], counts["deferred"], len(fetched)), (0, 1, 4, 1))

    def recheck(self, text, slides=None):
        return worker.recheck(self.repo, {"KIMS"}, lambda symbol, url: (text, slides), workers=1)

    def stored(self):
        return self.repo.fact_readings("KIMS")[0]["facts"]

    def test_stored_figures_are_checked_again_and_no_model_asked(self):
        self.run_worker([document()])
        before, self.asked = self.stored(), []
        self.assertEqual(self.recheck(DECK), {"checked": 1, "changed": 0, "failed": 0})
        self.assertEqual((self.stored(), self.asked), (before, []))
        self.assertEqual(self.recheck(DECK.replace("\f", "\fPeer Benchmarking: Operational\n"))["changed"], 1)
        self.assertEqual({f["held"] for f in self.stored()}, {"a slide of rivals", "label not on the figure's row"})

    def test_a_deck_that_cannot_be_fetched_keeps_its_figures(self):
        self.run_worker([document()])
        before = self.stored()
        for text in ("", None):  # a file with no text today, and a refusal
            with self.assertLogs("workers.company_facts", "ERROR"):
                self.assertEqual(self.recheck(text)["failed"], 1)
            self.assertEqual(self.stored(), before)

    def test_a_check_again_keeps_the_names_settled_and_the_period_first_read(self):
        self.run_worker([document()])
        reading = self.repo.fact_readings("KIMS")[0]
        named = [f | {"named": "v1", "driver": "arpob", "part": None, "period_read": "Q2 FY27", "period": "Q1 FY27"} for f in reading["facts"]]
        self.repo.store_settled_facts("KIMS", {**reading, "facts": named})
        self.recheck(DECK)
        self.assertEqual({(f["named"], f["driver"], f["period"]) for f in self.stored()}, {("v1", "arpob", "Q2 FY27")})

    def test_a_document_nothing_was_found_in_is_counted(self):
        counts, _ = self.run_worker([document()], text="Board of Directors\fSafe harbour")
        self.assertEqual(counts["nothing found"], 0)  # the reader was asked and found figures
        counts, _ = self.run_worker([document()], text="")
        self.assertEqual(counts["nothing found"], 1)

    def test_what_a_company_plans_is_kept_beside_its_file(self):
        guided = fact("revenue growth guidance", "20-25%", "%", "We guide revenue growth of 20-25%", "FY27") | {"kind": "guidance"}
        reader = Reader(None, FREE, FREE, 0.0, request=lambda *a: ([guided], [{}]))
        self.run_worker([document()], reader, text="We guide revenue growth of 20-25%")
        worker.publish(self.repo, {"KIMS"}, INDUSTRIES)
        [row] = self.objects["live/NSE/planned-figures.json"]["rows"]
        [figure] = row["figures"]
        self.assertEqual((row["symbol"], figure["value_low"], figure["value_high"], figure["due"]), ("KIMS", 20, 25, "FY27"))

    def test_a_document_another_size_than_its_filings_is_not_published(self):
        lakhs = [fact("revenue", "1,20,000", "Rs cr", "Revenue 1,20,000"), fact("PAT", "9,000", "Rs cr", "PAT 9,000"),
                 fact("occupancy", "54.3%", "%", "Occupancy 54.3%")]
        text = "Revenue 1,20,000\nPAT 9,000\nOccupancy 54.3%"
        self.run_worker([document()], Reader(None, FREE, FREE, 0.0, request=lambda *a: (lakhs, [{}])), text=text)
        self.assertEqual(worker.publish(self.repo, {"KIMS"}, INDUSTRIES), 1)
        self.repo.quarterly_filings = lambda symbols: {"KIMS": [
            {"period_end": "2026-09-30", "lines": {"revenue": 1.2e10, "net_profit": 9e8}}]}
        with self.assertLogs("screener.business_figures", "WARNING") as logged:
            self.assertEqual(worker.publish(self.repo, {"KIMS"}, INDUSTRIES), 0)
        self.assertIn("KIMS", logged.output[0])
        self.assertEqual(self.objects, {})  # and the file published before its filing came is taken down

    def test_a_companys_readings_are_found_by_its_key(self):
        self.run_worker([document()])
        self.session.selects.clear()
        self.repo.fact_readings("KIMS")
        sql, args = self.session.selects[0]
        plan = " ".join(row[-1] for row in self.db.execute("explain query plan " + sql, args))
        self.assertIn("SEARCH", plan)
        self.assertIn("symbol=?", plan)


class MainTests(unittest.TestCase):
    """What a paid run asks for: the latest quarter's documents, at the model's lowest price."""

    def test_it_reads_the_latest_quarter_and_pays_the_slow_lanes_price(self):
        dashboard = mock.MagicMock()
        dashboard.nse_sectors_object.return_value = {"rows": [{"symbol": "KIMS", "basic": "Hospital"}]}
        dashboard.dated_documents.return_value = []
        dashboard.read_fact_documents.return_value = set()
        ran = []
        with mock.patch("storage.dashboard_repository.DashboardRepository.from_environment", return_value=dashboard), \
                mock.patch("storage.supabase_repository.SupabaseRepository.from_environment"), \
                mock.patch.object(worker, "filed_calls", return_value=[{"id": n, "symbol": "KIMS", "call_date": day} for n, day in
                                  (("new", datetime.now(UTC).date().isoformat()), ("old", "2026-01-20"))]), \
                mock.patch.object(worker, "resolve_provider", return_value=Provider("openrouter", "url", "key", "z-ai/glm-5.3-flash")), \
                mock.patch.object(worker, "free_requests_left", return_value=900), \
                mock.patch.object(worker, "publish", return_value=0), \
                mock.patch.object(worker, "run", side_effect=lambda documents, repo, reader, *a, **k: ran.append((documents, reader))
                                  or ({"read": 0, "failed": 0}, set())):
            worker.main(["--max-cost", "0.5"])
        documents, reader = ran[0]
        self.assertEqual([d["source_id"] for d in documents], ["new"])
        self.assertEqual(reader.paid.model, "z-ai/glm-5.3-flash:floor")
        self.assertTrue(all(provider.model.endswith(":free") for provider in reader.free))
        since = date.fromisoformat(dashboard.dated_documents.call_args.args[1])
        self.assertLess(datetime.now(UTC).date() - since, timedelta(days=100))


class ListsTests(unittest.TestCase):
    """What a run asks of a company its industry's list does not describe."""

    def main(self, *argv, readings=(), deck="", settle=None):
        dashboard = mock.MagicMock()
        dashboard.nse_sectors_object.return_value = {"rows": [
            {"symbol": s, "basic": "Investment Company"} for s in ("LENDS", "HOLDS", "THIRD")]}
        today = datetime.now(UTC).date().isoformat()
        dashboard.dated_documents.return_value = [{"symbol": "LENDS", "url": "deck", "announced_at": today}]
        dashboard.read_fact_documents.return_value = set()
        dashboard.fact_companies.return_value = {"LENDS", "HOLDS", "THIRD"}
        dashboard.fact_readings.return_value = list(readings)
        dashboard.quarterly_filings.return_value = {}
        asked = []

        def read(session, provider, *args, last, group):
            asked.append((args[-1], group))
            return [], []

        with mock.patch("storage.dashboard_repository.DashboardRepository.from_environment", return_value=dashboard), \
                mock.patch("storage.supabase_repository.SupabaseRepository.from_environment"), \
                mock.patch.object(worker, "filed_calls", return_value=[]), \
                mock.patch.object(worker, "deck", return_value=(deck, [])), \
                mock.patch.object(worker, "read_part", side_effect=read), \
                mock.patch.object(worker, "settle_names", return_value={}, side_effect=settle), \
                mock.patch.object(worker, "resolve_provider", return_value=Provider("openrouter", "url", "key", "z-ai/glm-5.3-flash")), \
                mock.patch.object(worker, "free_requests_left", return_value=900):
            worker.main(list(argv))
        return asked

    def test_a_deck_that_shows_a_lender_is_read_as_one(self):
        """Its slides on bad loans were left out unread, and reading them later is paid for again."""
        slides = ("Board of directors", "Embedded value 172 and VNB 1,055", "Credit cost 0.92%, gross stage 3 1.1% and NIM 6%", "13th month persistency 83.4%")
        asked = self.main("--max-cost", "0.5", deck="\f".join(slides))
        sent = " ".join(part for part, _ in asked)
        self.assertIn("Credit cost", sent)
        self.assertIn("persistency", sent)
        self.assertNotIn("Board", sent)
        self.assertEqual({frozenset(group.split("+")) for _, group in asked}, {frozenset({"holding_companies", "lenders", "life_insurance"})})

    def test_what_was_read_is_shown_though_its_names_could_not_be_sorted(self):
        """One timeout after the reading left 20 companies' figures stored, paid for and on no page (23 Dec 2026)."""
        with mock.patch.object(worker, "publish", return_value=1) as published, \
                mock.patch.object(worker, "run", return_value=({"read": 1, "failed": 0}, {"LENDS"})), \
                self.assertLogs(worker.logger, "ERROR"):
            self.main("--max-cost", "0.5", settle=requests.ReadTimeout("D1"))
        self.assertEqual(published.call_args.args[1], {"LENDS"})

    def test_a_rebuild_says_what_an_industrys_list_lacks(self):
        printed = {"scope": "company", "basis": None, "metric": "headcount", "kind": "actual", "figure": "900", "unit": "count", "period": "Q2 FY27",
                   "quote": "headcount 900", "value_low": 900.0, "value_high": 900.0, "base_unit": "count", "held": None, "page": 1, "chart": "none"}
        row = {"symbol": "X", "source": "presentation", "source_id": "deck", "filed_on": "2026-11-04", "facts": [printed]}
        with self.assertLogs(worker.logger, "WARNING") as said:
            self.main("--publish-all", readings=[row])
        self.assertIn("No chart for what 3 holding_companies companies print: headcount [count] 3", said.output[0])


class WorkflowTests(unittest.TestCase):
    def test_every_list_the_job_reads_comes_from_d1(self):
        # The repository variables of 22 Dec 2026: the shared "dual" list, read from Supabase, names company_documents.
        shared = {"TABLE_BACKEND_DUAL": "new_listings,company_documents,screener_runs", "TABLE_BACKEND_D1": "red_flag_snapshots",
                  "TABLE_BACKEND_DUAL_D1": "quarterly_filings,transcripts,transcript_documents"}
        steps = yaml.safe_load(Path(".github/workflows/company-facts.yml").read_text())["jobs"].popitem()[1]["steps"]
        own = next(step["env"] for step in steps if step.get("name") == "Read calls and decks")
        env = {name: re.sub(r"\$\{\{ vars\.(\w+) \}\}", lambda m: shared[m[1]], own.get(name, value))
               for name, value in shared.items()}
        modes = table_modes(env)
        self.assertEqual({t: modes[t] for t in ("fact_readings", "commitment_ledgers", "company_documents", "transcripts",
                                                "transcript_documents", "quarterly_filings")},
                         {"fact_readings": "d1", "commitment_ledgers": "d1", "company_documents": "dual_d1", "transcripts": "dual_d1",
                          "transcript_documents": "dual_d1", "quarterly_filings": "dual_d1"})


if __name__ == "__main__":
    unittest.main()
