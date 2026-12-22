"""The transcript tables' dual writes, run against SQLite on both sides.

Supabase generates these rows' ids, so D1 is sent the rows Supabase returns
(``RETURNED_ROW_KEYS``). The stand-in for Supabase is the same layout with ids
filled in by the database, as ``gen_random_uuid()`` does.
"""

import sqlite3
import unittest
from datetime import date
from unittest import mock

from storage.d1_backend import D1Session, DualSession
from storage.d1_layout import SCHEMA_DIR
from storage.supabase_repository import SupabaseRepository
from tools import d1_tables

TABLES = (
    "transcript_filings", "transcript_filing_documents", "transcript_documents",
    "transcripts", "transcript_sentiments", "transcript_outlooks",
)
EVIDENCE = (SCHEMA_DIR / "evidence.sql").read_text()


def sqlite_session(schema: str):
    db = sqlite3.connect(":memory:")
    db.executescript(schema)

    def execute(table, sql, args):
        before = db.total_changes
        cursor = db.execute(sql, args)
        columns = [c[0] for c in cursor.description or ()]
        rows = [dict(zip(columns, row)) for row in cursor.fetchall()]
        db.commit()
        return rows, db.total_changes - before

    return D1Session(execute), db


def supabase_and_d1():
    supabase, supabase_db = sqlite_session(
        EVIDENCE.replace('"id" TEXT NOT NULL,', "\"id\" TEXT NOT NULL DEFAULT (lower(hex(randomblob(16)))),")
    )
    d1, d1_db = sqlite_session(EVIDENCE)
    repo = SupabaseRepository("https://example.test", "service-role-key")
    repo.session = DualSession(supabase, d1)
    return repo, supabase_db, d1_db


def rows(db, table):
    return db.execute(f'SELECT * FROM "{table}" ORDER BY 1').fetchall()


SENTIMENT = {
    "overall_score": 60.0, "optimism_score": 61.0, "guidance_score": 62.0, "risk_score": 40.0,
    "confidence_score": 70.0, "analyst_pressure": 30.0, "management_confidence": 65.0,
    "answer_quality": 55.0, "guidance_direction": "up", "structured_output": {"items": [1, 2]},
    "model_name": "m", "analysis_version": "v1",
}


def store_a_call(repo):
    filing = repo.upsert_filing({"exchange": "NSE", "seq_id": "101", "symbol": "TCS"})
    repo.update_filing(filing["id"], status="stored", attempt_count=1)
    document = repo.create_document({"sha256": "abc", "size_bytes": 10, "extraction_method": "pdf"})
    repo.link_filing_document(filing["id"], document["id"])
    transcript = repo.upsert_transcript(
        {"document_id": document["id"], "symbol": "TCS", "cleaned_text": "text", "token_count": 1, "text_hash": "h"}
    )
    repo.save_sentiment({"transcript_id": transcript["id"], **SENTIMENT})
    repo.save_outlook({"transcript_id": transcript["id"], "symbol": "TCS", "model_name": "m",
                       "analysis_version": "v1", "outlook_score": 58.0, "extraction": {"guidance": []}})
    return filing, transcript


class SameCallTests(unittest.TestCase):
    """Which stored transcript is of the call a notice is about: by date, as a quarter can hold two calls."""

    def repository(self, *stored, method="pdf"):
        repo, supabase_db, _ = supabase_and_d1()
        for symbol, call_date in stored:
            document = repo.create_document({"sha256": f"{symbol}{call_date}", "size_bytes": 1, "extraction_method": method})
            repo.upsert_transcript({"document_id": document["id"], "symbol": symbol, "quarter": "2026-09-30",
                                    "call_date": call_date, "cleaned_text": "t", "token_count": 1, "text_hash": "h"})
        return repo, supabase_db

    def test_the_results_calls_transcript_is_not_a_second_calls(self):
        # HFCL: its transcript of 26 Oct refused the recording of its demerger call of 14 Dec, the same quarter.
        repo, _ = self.repository(("HFCL", "2026-10-26"))
        self.assertFalse(repo.has_transcript_of_call("HFCL", date(2026, 12, 14)))

    def test_a_transcript_filed_around_the_notice_is_the_calls_own(self):
        repo, _ = self.repository(("HFCL", "2026-10-26"))
        self.assertTrue(repo.has_transcript_of_call("HFCL", date(2026, 10, 19)))
        self.assertTrue(repo.has_transcript_of_call("HFCL", date(2026, 10, 28)))
        self.assertFalse(repo.has_transcript_of_call("TCS", date(2026, 10, 19)))

    def test_a_filed_transcript_removes_its_own_calls_recording_alone(self):
        repo, db = self.repository(
            ("HFCL", "2026-10-19"), ("HFCL", "2026-12-14"), ("HFCL", "2026-12-22"), ("TCS", "2026-12-14"),
            method="speech:large-v3-turbo")
        asked = repo._request

        def without_embedding(method, path, **kwargs):
            # The join to the document is PostgREST's; every document here is a recording's.
            params = kwargs.get("params") or {}
            if "transcript_documents!inner" in params.get("select", ""):
                self.assertEqual(params.pop("transcript_documents.extraction_method"), "like.speech:*")
                params["select"] = "id"
            return asked(method, path, **kwargs)

        with mock.patch.object(repo, "_request", without_embedding):
            self.assertEqual(repo.delete_speech_transcripts("HFCL", date(2026, 12, 21)), 1)
        left = db.execute("SELECT symbol, call_date FROM transcripts ORDER BY 1, 2").fetchall()
        self.assertEqual(left, [("HFCL", "2026-10-19"), ("HFCL", "2026-12-22"), ("TCS", "2026-12-14")])


class TranscriptDualWriteTests(unittest.TestCase):
    def setUp(self):
        self.repo, self.supabase_db, self.d1_db = supabase_and_d1()

    def test_d1_holds_every_row_as_supabase_made_it(self):
        filing, _ = store_a_call(self.repo)
        # Found again on its natural key: Supabase keeps the id, and so does D1.
        again = self.repo.upsert_filing({"exchange": "NSE", "seq_id": "101", "symbol": "TCS", "status": "stored"})
        self.assertEqual(again["id"], filing["id"])
        for table in TABLES:
            with self.subTest(table=table):
                self.assertTrue(rows(self.d1_db, table))
                self.assertEqual(rows(self.d1_db, table), rows(self.supabase_db, table))

    def test_a_writer_that_asked_for_no_rows_gets_none(self):
        filing, _ = store_a_call(self.repo)
        got = self.repo._request(
            "PATCH", f"transcript_filings?id=eq.{filing['id']}", json={"status": "failed"},
            headers={"Prefer": "return=minimal"},
        )
        self.assertIsNone(got)
        self.assertEqual(self.d1_db.execute("SELECT status FROM transcript_filings").fetchall(), [("failed",)])

    def test_deleting_a_transcript_takes_its_analyses_in_d1(self):
        _, transcript = store_a_call(self.repo)
        self.repo.delete_transcript(transcript["id"])
        for table in ("transcripts", "transcript_sentiments", "transcript_outlooks"):
            self.assertEqual(rows(self.d1_db, table), [], table)

    def test_a_row_d1_kept_after_supabase_deleted_it_is_replaced_on_the_writers_key(self):
        _, transcript = store_a_call(self.repo)
        # Scored again after a delete D1 never saw: same natural key, a new id.
        self.supabase_db.execute("DELETE FROM transcript_sentiments")
        self.supabase_db.commit()
        saved = self.repo.save_sentiment({"transcript_id": transcript["id"], **SENTIMENT, "overall_score": 70.0})
        self.assertEqual(
            self.d1_db.execute("SELECT id, overall_score FROM transcript_sentiments").fetchall(),
            [(saved["id"], 70.0)],
        )

    def test_an_unfiltered_delete_is_refused_before_any_child_goes(self):
        store_a_call(self.repo)
        reply = self.repo.session.mirror.request("DELETE", "https://example.test/rest/v1/transcripts")
        self.assertEqual(reply.status_code, 400)
        self.assertEqual(len(rows(self.d1_db, "transcript_sentiments")), 1)


class UnchangedFilingTests(unittest.TestCase):
    """The workers send every filing they see on every run; only a change is written."""

    FILING = {"exchange": "NSE", "seq_id": "7", "symbol": "TCS", "company_name": "Tata Consultancy",
              "announcement_date": "2026-11-30T18:05:00", "attachment_url": "https://x/a.pdf", "description": "call"}

    def setUp(self):
        self.repo, self.supabase_db, self.d1_db = supabase_and_d1()
        self.first = self.repo.upsert_filing(self.FILING)
        self.supabase, self.d1 = self.repo.session.primary, self.repo.session.mirror

    def written(self):
        return self.supabase.rows_written, self.d1.rows_written

    def test_an_unchanged_filing_is_returned_and_not_written(self):
        # Postgres hands the timestamp back with its zone.
        self.supabase_db.execute("UPDATE transcript_filings SET announcement_date = '2026-11-30T18:05:00+00:00', status = 'failed'")
        self.supabase_db.commit()
        before = self.written()
        again = self.repo.upsert_filing(dict(self.FILING))
        self.assertEqual(self.written(), before)
        self.assertEqual((again["id"], again["status"]), (self.first["id"], "failed"))

    def test_a_changed_filing_is_written_to_both(self):
        before = self.written()
        self.repo.upsert_filing({**self.FILING, "attachment_url": "https://x/b.pdf"})
        self.assertEqual(self.written(), (before[0] + 1, before[1] + 1))
        self.assertEqual(rows(self.d1_db, "transcript_filings"), rows(self.supabase_db, "transcript_filings"))

    def test_a_different_moment_is_a_change(self):
        before = self.written()
        self.repo.upsert_filing({**self.FILING, "announcement_date": "2026-11-30T18:06:00"})
        self.assertEqual(self.written()[0], before[0] + 1)


class ReadTests(unittest.TestCase):
    EMBEDDED = {"select": "document_id,transcript_filings(company_name)", "document_id": "in.(a)"}

    def test_dual_d1_reads_an_embedded_resource_from_supabase(self):
        d1, _ = sqlite_session(EVIDENCE)
        primary = mock.Mock()
        session = DualSession(primary, d1, read_mirror=True)
        session.request("GET", "https://x/rest/v1/transcript_filing_documents", params=self.EMBEDDED)
        primary.request.assert_called_once()
        self.assertEqual(session.request("GET", "https://x/rest/v1/transcripts", params={"id": "eq.a"}).json(), [])
        primary.request.assert_called_once()

    def test_d1_alone_refuses_it(self):
        d1, _ = sqlite_session(EVIDENCE)
        reply = d1.request("GET", "https://x/rest/v1/transcript_filing_documents", params=self.EMBEDDED)
        self.assertEqual(reply.status_code, 400)


class CascadeTests(unittest.TestCase):
    def test_deleting_a_run_deletes_that_runs_snapshot_rows_only(self):
        d1, db = sqlite_session(
            "create table screener_runs (market text, run_date text, primary key (market, run_date));"
            "create table screener_snapshot (market text, run_date text, symbol text, primary key (market, run_date, symbol));"
            "insert into screener_runs values ('NSE','2026-11-30'),('NSE','2026-12-01'),('US','2026-11-30');"
            "insert into screener_snapshot values ('NSE','2026-11-30','A'),('NSE','2026-12-01','A'),('US','2026-11-30','A');"
        )
        d1.request("DELETE", "https://x/rest/v1/screener_runs", params={"market": "eq.NSE", "run_date": "eq.2026-11-30"})
        self.assertEqual(
            db.execute("select market, run_date from screener_snapshot order by 1, 2").fetchall(),
            [("NSE", "2026-12-01"), ("US", "2026-11-30")],
        )


class LayoutTests(unittest.TestCase):
    def test_the_layout_carries_the_indexes_the_generator_writes(self):
        laid = "".join((SCHEMA_DIR / f"{database}.sql").read_text() for database in ("core", "evidence", "history"))
        for table, indexes in d1_tables.INDEXES.items():
            for index in indexes:
                self.assertIn(index, laid, table)

    def test_every_copied_table_has_its_key_order(self):
        self.assertEqual(sorted(set(d1_tables.ORDER) - set(d1_tables.KEY_ORDER)), [])

    def test_apply_goes_on_past_a_unique_index_d1_refuses(self):
        applied = []

        def execute(table, sql, args):
            if sql.startswith("CREATE UNIQUE INDEX") and "transcripts_natural_key" in sql:
                raise RuntimeError("D1 400: UNIQUE constraint failed")
            applied.append(sql)
            return [], 0

        with mock.patch("sys.stderr"):
            d1_tables.apply_schema(execute)
        self.assertTrue(any("transcript_sentiments_natural_key" in sql for sql in applied))
        # the planner's statistics, once per database, after its tables and indexes
        self.assertEqual(applied.count("PRAGMA optimize"), len(set(d1_tables.TABLES.values())))
        self.assertEqual(applied[-1], "PRAGMA optimize")

        def refuse_tables(table, sql, args):
            raise RuntimeError("D1 down")

        with self.assertRaises(RuntimeError):
            d1_tables.apply_schema(refuse_tables)


if __name__ == "__main__":
    unittest.main()
