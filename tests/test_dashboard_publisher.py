import json
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import pandas as pd

from storage.dashboard_repository import DashboardRepository
from workers.dashboard_publisher import (
    HISTORY_COLUMNS,
    SNAPSHOT_COLUMNS,
    CoercionReport,
    build_payload,
    build_run_row,
    coerce,
    coerce_bool,
    coerce_int,
    coerce_numeric,
    estimate_row,
    map_row,
    publish,
    resolve_run_date,
)


def minimal_frame(**overrides):
    row = {
        "Symbol": "INFY",
        "Company": "Infosys Limited",
        "Logo_Domain": "infosys.com",
        "Sector": "Technology",
        "Rating": "BUY",
        "Investment_Rank": 3,
        "Decision_Score": 64.25,
        "Final_Score": 64.25,
        "Current_Price": 1520.5,
        "Price_Bar_As_Of": "2026-08-11",
        "Analysis_As_Of": "2026-08-11T16:31:08+05:30",
    }
    row.update(overrides)
    return pd.DataFrame([row])


class RecordingDashboardRepository:
    """Small fake that exposes publication order without contacting Supabase.

    Market-faithful on purpose. It is scoped to one market like the real
    repository, delegates to the real `_scoped`, and answers the date lookup
    the way the database would: a query that names a market sees only that
    market's run, and one that names none sees every market's. An earlier
    version answered as though only one market existed, which is exactly how
    unscoped publisher requests got past it.
    """

    # The real implementation, so these tests exercise the actual scoping
    # rather than a copy of it that could drift.
    _scoped = DashboardRepository._scoped

    def __init__(self, *, existing_run=False, fail_at=None, market="NSE",
                 existing_market=None, previous_row_count=None):
        self.existing_run = existing_run
        self.fail_at = fail_at
        self.market = market
        # Row count of the newest published run before this one; None for none.
        self.previous_row_count = previous_row_count
        # Which market already holds a run on the publish date. Defaults to
        # this repository's own, which is what every single-market test means.
        self.existing_market = existing_market or market
        self.calls = []

    def _request(self, method, path, **kwargs):
        if method == "GET" and path == "screener_runs":
            self.calls.append(("check_run", kwargs))
            wanted = (kwargs.get("params") or {}).get("market")
            if wanted is not None and wanted != f"eq.{self.existing_market}":
                return []
            if self.existing_run == "incomplete":
                return [{"run_date": "2026-08-11", "row_count": 0}]
            return (
                [{"run_date": "2026-08-11", "row_count": 1}]
                if self.existing_run
                else []
            )
        if method == "POST" and path == "screener_runs":
            self.calls.append(("reserve_run", kwargs))
            return None
        if method == "DELETE" and path == "screener_history":
            self.calls.append(("cleanup_history", kwargs))
            return None
        if method == "DELETE" and path == "screener_runs":
            self.calls.append(("cleanup_run", kwargs))
            return None
        raise AssertionError(f"Unexpected repository request: {method} {path}")

    def latest_completed_run(self):
        if self.previous_row_count is None:
            return None
        return {"run_date": "2026-08-10", "row_count": self.previous_row_count}

    def replace_snapshot_rows(self, run_date, rows, chunk_size):
        self.calls.append(("snapshot", {"run_date": run_date, "rows": rows}))
        if self.fail_at == "snapshot":
            raise RuntimeError("snapshot write failed")
        return len(rows)

    def delete_stale_snapshot_rows(self, run_date, symbols):
        self.calls.append(("delete_stale", {"run_date": run_date}))

    def upsert_snapshot_payloads(self, run_date, payloads):
        self.calls.append(("payloads", {"run_date": run_date, "payloads": payloads}))
        if self.fail_at == "payloads":
            raise RuntimeError("payload write failed")
        return len(payloads)

    def put_search_index(self, run_date, rows):
        self.cloudflare = [*getattr(self, "cloudflare", []), ("search", run_date)]

    def put_company_facts(self, run_date, price_bar_as_of, rows):
        self.cloudflare = [*getattr(self, "cloudflare", []), ("facts", run_date)]

    def archive_history(self, run_date, rows):
        self.cloudflare = [*getattr(self, "cloudflare", []), ("archive", run_date)]
        return f"archive/{run_date}"

    def upsert_history_rows(self, rows):
        self.calls.append(("history", {"rows": rows}))
        if self.fail_at == "history":
            raise RuntimeError("history write failed")
        return len(rows)

    def upsert_run(self, row):
        self.calls.append(("publish_run", {"row": row}))
        if self.fail_at == "publish_run":
            raise RuntimeError("run metadata write failed")
        return row

    def prune_snapshots(self, keep_runs):
        self.calls.append(("prune", {"keep_runs": keep_runs}))
        if self.fail_at == "prune":
            raise RuntimeError("snapshot prune failed")
        return 0

    def prune_snapshot_payloads(self):
        self.calls.append(("prune_payloads", {}))
        if self.fail_at == "prune_payloads":
            raise RuntimeError("payload prune failed")
        return 3

    def upsert_estimate_rows(self, rows):
        self.calls.append(("estimates", {"rows": rows}))
        if self.fail_at == "estimates":
            raise RuntimeError('relation "estimate_history" does not exist')
        return len(rows)

    def upsert_universe_index(self, rows):
        self.calls.append(("universe_index", {"rows": rows}))
        if self.fail_at == "universe_index":
            raise RuntimeError('relation "universe_index" does not exist')
        return len(rows)


class CoercionTests(unittest.TestCase):
    def test_numeric_out_of_range_is_dropped_not_wrapped(self):
        # numeric(6,2) tops out below 10000; a larger value must become null
        # rather than silently reaching Postgres and failing the whole batch.
        self.assertIsNone(coerce_numeric(10000.0, 6, 2))
        self.assertEqual(coerce_numeric(9999.99, 6, 2), 9999.99)
        self.assertEqual(coerce_numeric(-64.257, 6, 2), -64.26)

    def test_integer_beyond_postgres_int4_is_dropped(self):
        self.assertIsNone(coerce_int(2_147_483_648))
        self.assertEqual(coerce_int(2_147_483_647), 2_147_483_647)

    def test_missing_markers_become_null(self):
        for marker in [None, float("nan"), "", "  ", "nan", "None", "-"]:
            self.assertIsNone(coerce_numeric(marker, 6, 2))
            self.assertIsNone(coerce_bool(marker))
            self.assertIsNone(coerce_int(marker))

    def test_infinity_is_not_written(self):
        self.assertIsNone(coerce_numeric(float("inf"), 12, 2))
        self.assertIsNone(coerce_numeric(float("-inf"), 12, 2))

    def test_bool_accepts_csv_string_forms(self):
        for truthy in ["True", "true", "TRUE", "yes", "1", True]:
            self.assertIs(coerce_bool(truthy), True)
        for falsy in ["False", "false", "no", "0", False]:
            self.assertIs(coerce_bool(falsy), False)

    def test_unrecognised_bool_is_reported_not_guessed(self):
        report = CoercionReport()
        self.assertIsNone(coerce(" maybe ", "bool", "Buy_Eligible", report))
        self.assertEqual(report.unparseable["Buy_Eligible"], 1)

    def test_dropped_values_are_counted_for_the_run_summary(self):
        report = CoercionReport()
        coerce(10**9, "num:6,2", "Decision_Score", report)
        coerce(10**9, "num:6,2", "Decision_Score", report)
        self.assertEqual(report.out_of_range["Decision_Score"], 2)
        self.assertIn("Decision_Score=2", report.summary())


class PayloadTests(unittest.TestCase):
    def test_payload_is_json_serialisable_without_nan(self):
        payload = build_payload({"a": float("nan"), "b": 1.5, "c": "x", "d": None})
        # json.dumps would happily emit bare NaN, which PostgREST rejects.
        self.assertNotIn("NaN", json.dumps(payload))
        self.assertIsNone(payload["a"])
        self.assertEqual(payload["b"], 1.5)

    def test_payload_preserves_unmapped_columns(self):
        # The long tail of audit columns reaches drill-down only via payload.
        payload = build_payload({"Symbol": "INFY", "Some_Future_Column": 42})
        self.assertEqual(payload["Some_Future_Column"], 42)

    def test_numpy_scalars_are_unwrapped(self):
        frame = pd.DataFrame([{"n": 5, "f": 1.25, "b": True}])
        payload = build_payload(frame.to_dict(orient="records")[0])
        json.dumps(payload)  # must not raise
        self.assertEqual(payload["n"], 5)


class MappingTests(unittest.TestCase):
    def test_absent_column_maps_to_null_rather_than_being_omitted(self):
        # Omitting the key would let a stale value survive a re-ingest of the
        # same date, because the upsert merges rather than replaces.
        columns = [("decision_score", "Decision_Score", "num:6,2")]
        mapped = map_row({"Symbol": "INFY"}, columns, CoercionReport())
        self.assertIn("decision_score", mapped)
        self.assertIsNone(mapped["decision_score"])

    def test_logo_domain_is_published_as_a_typed_snapshot_column(self):
        mapped = map_row(
            {"Symbol": "INFY", "Logo_Domain": "infosys.com"},
            SNAPSHOT_COLUMNS,
            CoercionReport(),
        )

        self.assertEqual(mapped["logo_domain"], "infosys.com")

    def test_the_guidance_filter_column_carries_the_outlooks_reading(self):
        # TDPOWERSYS, Nov 2026: the stock page showed "Guidance raised" from the
        # outlook while the keyword reader said unclear, so the filter missed it.
        mapped = map_row(
            {"Symbol": "TDPOWERSYS", "Transcript_Guidance": "unclear", "Concall_Guidance": "raised"},
            SNAPSHOT_COLUMNS,
            CoercionReport(),
        )

        self.assertEqual(mapped["transcript_guidance"], "raised")


class FactorModelMappingTests(unittest.TestCase):
    """Model 5.0 evidence has to survive the trip into the read model."""

    @staticmethod
    def mapped(row):
        return map_row(row, SNAPSHOT_COLUMNS, CoercionReport())

    def test_factor_columns_are_mapped(self):
        mapped = self.mapped(
            {
                "Symbol": "INFY",
                "Factor_Model_Applied": True,
                "Research_Score": 87.5,
                "Research_Score_Raw": 61.2,
                "Quality_Percentile": 92.31,
                "Momentum_Percentile": 74.0,
                "Eligibility_Class": 1,
                "Primary_Gate": "LOW_QUALITY",
                "Gate_Severity": 3,
                "Market_Regime": "RISK_ON",
                "Price_To_MA200_Pct": 12.345,
                "ROIC": 0.2841,
            }
        )
        self.assertIs(mapped["factor_model_applied"], True)
        self.assertEqual(mapped["research_score"], 87.5)
        self.assertEqual(mapped["research_score_raw"], 61.2)
        self.assertEqual(mapped["quality_percentile"], 92.31)
        self.assertEqual(mapped["eligibility_class"], 1)
        self.assertEqual(mapped["primary_gate"], "LOW_QUALITY")
        self.assertEqual(mapped["gate_severity"], 3)
        self.assertEqual(mapped["market_regime"], "RISK_ON")
        self.assertEqual(mapped["roic"], 0.2841)

    def test_four_x_row_clears_factor_columns_rather_than_omitting_them(self):
        # The upsert merges, so omitting these keys would leave a previous
        # factor run's values attached to a 4.x row for the same date.
        mapped = self.mapped({"Symbol": "INFY", "Decision_Score": 64.0})
        for column in (
            "factor_model_applied",
            "research_score",
            "quality_percentile",
            "eligibility_class",
            "primary_gate",
            "market_regime",
        ):
            self.assertIn(column, mapped)
            self.assertIsNone(mapped[column])

    def test_eligibility_class_zero_survives(self):
        # Class 0 is the BEST class, and a falsy-value bug here would silently
        # demote every fully-eligible row.
        mapped = self.mapped({"Symbol": "INFY", "Eligibility_Class": 0})
        self.assertEqual(mapped["eligibility_class"], 0)
        self.assertIsNotNone(mapped["eligibility_class"])

    def test_negative_drawdown_is_preserved(self):
        mapped = self.mapped({"Symbol": "INFY", "Max_Drawdown_1Y_Pct": -42.5})
        self.assertEqual(mapped["max_drawdown_1y_pct"], -42.5)

    def test_signed_trend_quality_is_preserved(self):
        # Trend quality is signed on [-1, 1]; a clean downtrend is -1, and
        # dropping the sign would make it the best possible reading.
        mapped = self.mapped({"Symbol": "INFY", "Trend_Quality_R2": -0.9812})
        self.assertEqual(mapped["trend_quality_r2"], -0.9812)

    def test_history_carries_the_model_five_movement_fields(self):
        mapped = map_row(
            {
                "Symbol": "INFY",
                "Research_Score": 88.0,
                "Eligibility_Class": 2,
                "Primary_Gate": "ILLIQUID",
            },
            HISTORY_COLUMNS,
            CoercionReport(),
        )
        self.assertEqual(mapped["research_score"], 88.0)
        self.assertEqual(mapped["eligibility_class"], 2)
        self.assertEqual(mapped["primary_gate"], "ILLIQUID")

    def test_entry_timing_columns_are_mapped(self):
        mapped = self.mapped(
            {
                "Symbol": "VENUSREM",
                "Stage": "S2 Candidate",
                "Days_In_Stage": 11.0,
                "Advance_Age_Days": 476.0,
                "Price_To_MA150_Pct": 21.265,
                "RS_Rating": 95.3,
                "RS_Rating_Change_1M": -3.1,
                "Timing_Score": 74.76,
                "Timing_Weight": 0.2,
                "Action_Score": 94.95,
                "Action_Rank": 47,
                "Entry_State": "Stage 2 · pullback",
            }
        )
        self.assertEqual(mapped["stage"], "S2 Candidate")
        self.assertEqual(mapped["days_in_stage"], 11)
        self.assertEqual(mapped["advance_age_days"], 476)
        self.assertEqual(mapped["rs_rating"], 95.3)
        self.assertEqual(mapped["rs_rating_change_1m"], -3.1)
        self.assertEqual(mapped["action_rank"], 47)
        self.assertEqual(mapped["entry_state"], "Stage 2 · pullback")

    def test_history_carries_the_stage_and_action_rank(self):
        mapped = map_row(
            {"Symbol": "INFY", "Stage": "Stage 2", "RS_Rating": 88.0, "Action_Rank": 4},
            HISTORY_COLUMNS,
            CoercionReport(),
        )
        self.assertEqual(mapped["stage"], "Stage 2")
        self.assertEqual(mapped["rs_rating"], 88.0)
        self.assertEqual(mapped["action_rank"], 4)

    def test_snapshot_and_schema_column_names_agree(self):
        # A typo here writes a column PostgREST does not have and fails the
        # whole batch, so the mapping is checked against the DDL itself.
        schema = Path("storage/dashboard_schema.sql").read_text(encoding="utf-8")
        body = schema.split("create table if not exists screener_snapshot", 1)[1]
        body = body.split("primary key", 1)[0]
        declared = set(re.findall(r"^\s{4}([a-z0-9_]+)\s", body, re.MULTILINE))
        for db_column, _, _ in SNAPSHOT_COLUMNS:
            self.assertIn(
                db_column,
                declared,
                f"{db_column} is published but not declared in screener_snapshot",
            )


class RunDateTests(unittest.TestCase):
    def test_price_bar_as_of_wins_over_filename(self):
        frame = minimal_frame()
        resolved = resolve_run_date(frame, Path("advanced_analysis_20260101.csv"), None)
        self.assertEqual(resolved, "2026-08-11")

    def test_analysis_as_of_is_used_when_bar_date_absent(self):
        frame = minimal_frame().drop(columns=["Price_Bar_As_Of"])
        resolved = resolve_run_date(frame, Path("advanced_analysis_20260101.csv"), None)
        self.assertEqual(resolved, "2026-08-11")

    def test_filename_is_the_last_resort(self):
        frame = minimal_frame().drop(columns=["Price_Bar_As_Of", "Analysis_As_Of"])
        resolved = resolve_run_date(frame, Path("advanced_analysis_20260101.csv"), None)
        self.assertEqual(resolved, "2026-01-01")

    def test_undateable_export_raises_instead_of_guessing_today(self):
        frame = minimal_frame().drop(columns=["Price_Bar_As_Of", "Analysis_As_Of"])
        with self.assertRaises(ValueError):
            resolve_run_date(frame, Path("export.csv"), None)

    def test_the_modal_session_dates_the_run_not_the_first_row(self):
        # Rank order puts one lagging name first; the cross-section is still
        # the later session.
        frame = pd.concat(
            [
                minimal_frame(Symbol="LAG", Price_Bar_As_Of="2026-08-10"),
                minimal_frame(Symbol="A"),
                minimal_frame(Symbol="B"),
            ],
            ignore_index=True,
        )
        frame["Expected_Price_Bar_As_Of"] = "2026-08-11"
        resolved = resolve_run_date(frame, Path("advanced_analysis_20260101.csv"), None)
        self.assertEqual(resolved, "2026-08-11")

    def test_export_lagging_its_expected_session_is_refused_not_skipped(self):
        # The 21 Sept 2026 US run: built for Monday, every bar from Friday.
        # Dating it Friday made --if-exists skip report success.
        frame = minimal_frame(
            Price_Bar_As_Of="2026-09-18", Expected_Price_Bar_As_Of="2026-09-21"
        )
        with self.assertRaisesRegex(
            ValueError, r"built for session 2026-09-21 but its bars are from 2026-09-18"
        ):
            resolve_run_date(frame, Path("advanced_analysis_20260921.csv"), None)

    def test_override_wins(self):
        frame = minimal_frame()
        self.assertEqual(
            resolve_run_date(frame, Path("advanced_analysis_20260101.csv"), "2026-07-04"),
            "2026-07-04",
        )


class RunRowTests(unittest.TestCase):
    def test_rating_counts_are_precomputed(self):
        frame = pd.DataFrame(
            [
                {"Symbol": "A", "Rating": "STRONG BUY"},
                {"Symbol": "B", "Rating": "BUY"},
                {"Symbol": "C", "Rating": "buy"},
                {"Symbol": "D", "Rating": "HOLD"},
            ]
        )
        run = build_run_row(frame, "2026-08-11", None)
        self.assertEqual(run["strong_buy_count"], 1)
        self.assertEqual(run["buy_count"], 2)  # case-insensitive
        self.assertEqual(run["hold_count"], 1)
        self.assertEqual(run["sell_count"], 0)
        self.assertEqual(run["row_count"], 4)


class EstimateRowTests(unittest.TestCase):
    def test_no_row_without_a_fetch_time(self):
        record = {"Symbol": "INFY", "Forward_PE": 22.2}
        self.assertIsNone(estimate_row(record, "2026-08-11", CoercionReport()))

    def test_no_row_when_the_vendor_reports_no_estimate(self):
        # Trailing EPS alone is not consensus; an uncovered stock records nothing.
        record = {
            "Symbol": "SMALLCO",
            "Fundamental_Fetched_At": "2026-08-10T21:53:45+05:30",
            "EPS": 4.2,
            "Forward_PE": float("nan"),
        }
        self.assertIsNone(estimate_row(record, "2026-08-11", CoercionReport()))


class PublishTests(unittest.TestCase):
    @staticmethod
    def publish_with(repository, **publish_kwargs):
        with TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "advanced_analysis_20260811.csv"
            minimal_frame().to_csv(csv_path, index=False)
            with patch(
                "workers.dashboard_publisher.DashboardRepository.from_environment",
                return_value=repository,
            ):
                return publish(csv_path=csv_path, **publish_kwargs)

    def test_complete_run_metadata_is_written_after_snapshot_and_history(self):
        repository = RecordingDashboardRepository()

        summary = self.publish_with(repository)

        labels = [name for name, _ in repository.calls]
        self.assertLess(labels.index("snapshot"), labels.index("publish_run"))
        self.assertLess(labels.index("history"), labels.index("publish_run"))
        reservation = next(
            details["json"]
            for name, details in repository.calls
            if name == "reserve_run"
        )
        self.assertEqual(
            set(reservation), {"market", "run_date", "generated_at_utc", "row_count"}
        )
        self.assertEqual(reservation["row_count"], 0)
        published = next(
            details["row"]
            for name, details in repository.calls
            if name == "publish_run"
        )
        self.assertEqual(published["row_count"], 1)
        self.assertEqual(summary["snapshot_rows_written"], 1)

    def test_snapshot_failure_never_publishes_run_metadata_and_cleans_reservation(self):
        repository = RecordingDashboardRepository(fail_at="snapshot")

        with self.assertRaisesRegex(RuntimeError, "snapshot write failed"):
            self.publish_with(repository)

        labels = [name for name, _ in repository.calls]
        self.assertNotIn("publish_run", labels)
        self.assertIn("cleanup_history", labels)
        self.assertIn("cleanup_run", labels)

    def test_the_payload_is_stored_beside_the_run_not_in_its_row(self):
        repository = RecordingDashboardRepository()

        summary = self.publish_with(repository)

        labels = [name for name, _ in repository.calls]
        self.assertLess(labels.index("payloads"), labels.index("publish_run"))
        snapshot = next(details for name, details in repository.calls if name == "snapshot")
        self.assertNotIn("payload", snapshot["rows"][0])
        stored = next(details for name, details in repository.calls if name == "payloads")
        self.assertEqual(stored["run_date"], snapshot["run_date"])
        (symbol, payload), = stored["payloads"].items()
        self.assertEqual(payload["Symbol"], symbol)
        self.assertEqual(summary["payload_objects_written"], 1)

    def test_payload_failure_never_publishes_run_metadata_and_cleans_reservation(self):
        repository = RecordingDashboardRepository(fail_at="payloads")

        with self.assertRaisesRegex(RuntimeError, "payload write failed"):
            self.publish_with(repository)

        labels = [name for name, _ in repository.calls]
        self.assertNotIn("publish_run", labels)
        self.assertIn("cleanup_run", labels)

    def test_payloads_are_pruned_after_the_runs_they_belong_to(self):
        repository = RecordingDashboardRepository()

        summary = self.publish_with(repository)

        labels = [name for name, _ in repository.calls]
        self.assertLess(labels.index("prune"), labels.index("prune_payloads"))
        self.assertEqual(summary["payload_objects_pruned"], 3)

    def test_a_failed_payload_prune_does_not_fail_the_publish(self):
        repository = RecordingDashboardRepository(fail_at="prune_payloads")

        summary = self.publish_with(repository)

        self.assertIn("payload prune failed", summary["prune_error"])
        self.assertEqual(summary["payload_objects_pruned"], 0)

    def test_history_failure_never_publishes_run_metadata_and_cleans_partial_rows(self):
        repository = RecordingDashboardRepository(fail_at="history")

        with self.assertRaisesRegex(RuntimeError, "history write failed"):
            self.publish_with(repository)

        labels = [name for name, _ in repository.calls]
        self.assertNotIn("publish_run", labels)
        self.assertLess(labels.index("history"), labels.index("cleanup_history"))
        self.assertIn("cleanup_run", labels)

    def test_existing_same_date_run_is_preserved_by_refusing_replacement(self):
        repository = RecordingDashboardRepository(existing_run=True)

        with self.assertRaisesRegex(RuntimeError, "already published"):
            self.publish_with(repository)

        self.assertEqual([name for name, _ in repository.calls], ["check_run"])

    def test_existing_same_date_run_can_be_a_successful_no_op(self):
        repository = RecordingDashboardRepository(existing_run=True)

        summary = self.publish_with(repository, if_exists="skip")

        self.assertEqual([name for name, _ in repository.calls], ["check_run"])
        self.assertIs(summary["skipped"], True)
        self.assertEqual(summary["skip_reason"], "already_published")
        self.assertEqual(summary["existing_row_count"], 1)
        self.assertNotIn("snapshot_rows_written", summary)

    def test_a_run_far_smaller_than_the_last_one_is_refused_before_any_write(self):
        # One row against 2,300: the universe download failed and only the
        # safety net was scored. Yesterday's run must stay on the dashboard.
        repository = RecordingDashboardRepository(previous_row_count=2300)

        with self.assertRaisesRegex(RuntimeError, "shrunken universe"):
            self.publish_with(repository)

        self.assertEqual([name for name, _ in repository.calls], ["check_run"])

    def test_a_run_of_similar_size_to_the_last_one_publishes(self):
        repository = RecordingDashboardRepository(previous_row_count=2)

        summary = self.publish_with(repository)

        self.assertEqual(summary["snapshot_rows_written"], 1)

    def test_invalid_if_exists_value_is_rejected_before_reading_the_csv(self):
        with self.assertRaisesRegex(ValueError, "if_exists"):
            publish(
                csv_path=Path("does-not-need-to-exist.csv"),
                if_exists="replace",
            )

    def test_abandoned_same_date_reservation_is_reclaimed_before_retry(self):
        repository = RecordingDashboardRepository(existing_run="incomplete")

        summary = self.publish_with(repository, if_exists="skip")

        labels = [name for name, _ in repository.calls]
        self.assertEqual(
            labels[:4],
            ["check_run", "cleanup_history", "cleanup_run", "reserve_run"],
        )
        self.assertLess(labels.index("cleanup_run"), labels.index("snapshot"))
        self.assertEqual(summary["snapshot_rows_written"], 1)

    # -- market scoping ------------------------------------------------------
    #
    # Both markets publish a run for the same calendar date. The publisher's
    # reservation protocol talks to the tables directly rather than through a
    # repository method, and it did so unscoped: the first US publish was
    # refused because Friday's NSE run existed, and had the check alone been
    # fixed, the reservation would have been filed as NSE and the failure
    # cleanup would have deleted Friday's live NSE run.

    def test_another_markets_run_on_the_same_date_does_not_block_publishing(self):
        repository = RecordingDashboardRepository(
            market="US", existing_run=True, existing_market="NSE"
        )

        summary = self.publish_with(repository, market="US")

        self.assertEqual(summary["snapshot_rows_written"], 1)
        self.assertIn("publish_run", [name for name, _ in repository.calls])

    def test_the_same_markets_run_on_the_same_date_still_blocks(self):
        """Scoping must not weaken the guard against replacing a live run."""
        repository = RecordingDashboardRepository(
            market="US", existing_run=True, existing_market="US"
        )

        with self.assertRaisesRegex(RuntimeError, "already published"):
            self.publish_with(repository, market="US")

    def test_the_existence_check_names_the_publishers_market(self):
        repository = RecordingDashboardRepository(market="US")

        self.publish_with(repository, market="US")

        check = next(d for name, d in repository.calls if name == "check_run")
        self.assertEqual(check["params"]["market"], "eq.US")

    def test_the_reservation_is_filed_under_the_publishers_market(self):
        """Left to the column default, a US reservation would be filed as NSE."""
        repository = RecordingDashboardRepository(market="US")

        self.publish_with(repository, market="US")

        reservation = next(d for name, d in repository.calls if name == "reserve_run")
        self.assertEqual(reservation["json"]["market"], "US")

    def test_failure_cleanup_deletes_only_its_own_markets_rows(self):
        """Unscoped, a failed US publish would erase that day's NSE run."""
        repository = RecordingDashboardRepository(market="US", fail_at="snapshot")

        with self.assertRaisesRegex(RuntimeError, "snapshot write failed"):
            self.publish_with(repository, market="US")

        cleanups = {name: d for name, d in repository.calls if name.startswith("cleanup_")}
        self.assertEqual(set(cleanups), {"cleanup_history", "cleanup_run"})
        for name, details in cleanups.items():
            with self.subTest(cleanup=name):
                self.assertEqual(details["params"]["market"], "eq.US")

    @staticmethod
    def publish_frame(repository, frame):
        with TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "advanced_analysis_20260811.csv"
            frame.to_csv(csv_path, index=False)
            with patch(
                "workers.dashboard_publisher.DashboardRepository.from_environment",
                return_value=repository,
            ):
                return publish(csv_path=csv_path)

    def test_estimates_are_recorded_after_the_run_is_complete(self):
        repository = RecordingDashboardRepository()
        frame = minimal_frame(
            Fundamental_Fetched_At="2026-08-10T21:53:45+05:30",
            Forward_EPS=68.4,
            Forward_PE=22.2,
            EPS=61.9,
            Analyst_Count=41,
            Target_Mean_Price=1710.0,
            Recommendation_Mean=2.1,
        )

        summary = self.publish_frame(repository, frame)

        labels = [name for name, _ in repository.calls]
        self.assertLess(labels.index("publish_run"), labels.index("estimates"))
        rows = next(details["rows"] for name, details in repository.calls if name == "estimates")
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["symbol"], "INFY")
        self.assertEqual(rows[0]["observed_on"], "2026-08-11")
        self.assertEqual(rows[0]["fetched_at"], "2026-08-10T16:23:45+00:00")
        self.assertEqual(rows[0]["forward_eps"], 68.4)
        self.assertEqual(rows[0]["analyst_count"], 41)
        self.assertEqual(rows[0]["price"], 1520.5)
        self.assertEqual(summary["estimate_rows_written"], 1)
        self.assertIsNone(summary["estimate_error"])

    def test_estimate_failure_is_non_fatal_after_completed_publish(self):
        # Before storage/estimate_history_schema.sql is applied the table is
        # missing; the run must still publish.
        repository = RecordingDashboardRepository(fail_at="estimates")
        frame = minimal_frame(
            Fundamental_Fetched_At="2026-08-10T21:53:45+05:30", Forward_PE=22.2
        )

        summary = self.publish_frame(repository, frame)

        labels = [name for name, _ in repository.calls]
        self.assertIn("publish_run", labels)
        self.assertEqual(summary["estimate_rows_written"], 0)
        self.assertIn("estimate_history", summary["estimate_error"])

    def test_universe_index_records_the_ranked_equal_weight_move(self):
        repository = RecordingDashboardRepository()
        frame = pd.concat(
            [
                minimal_frame(Pct_Change_1D=2.0),
                minimal_frame(Symbol="TCS", Investment_Rank=4, Pct_Change_1D=-1.0),
                # Unranked rows are not in the universe the comparison describes.
                minimal_frame(Symbol="NEWCO", Investment_Rank=None, Pct_Change_1D=30.0),
            ],
            ignore_index=True,
        )

        summary = self.publish_frame(repository, frame)

        rows = next(details["rows"] for name, details in repository.calls if name == "universe_index")
        self.assertEqual(rows, [
            {"observed_on": "2026-08-11", "ew_return_pct": 0.5, "members": 2, "source": "publisher"}
        ])
        self.assertEqual(summary["universe_index_written"], 1)

    def test_universe_index_failure_is_non_fatal(self):
        repository = RecordingDashboardRepository(fail_at="universe_index")

        summary = self.publish_frame(repository, minimal_frame(Pct_Change_1D=1.5))

        self.assertIn("publish_run", [name for name, _ in repository.calls])
        self.assertIn("universe_index", summary["universe_index_error"])

    def test_only_the_latest_snapshot_is_kept_by_default(self):
        # Each full snapshot is ~90 MB against the free plan's 500 MB.
        repository = RecordingDashboardRepository()

        self.publish_with(repository)

        prune = next(details for name, details in repository.calls if name == "prune")
        self.assertEqual(prune["keep_runs"], 1)

    def test_prune_failure_is_non_fatal_after_completed_publish(self):
        repository = RecordingDashboardRepository(fail_at="prune")

        summary = self.publish_with(repository)

        labels = [name for name, _ in repository.calls]
        self.assertLess(labels.index("publish_run"), labels.index("prune"))
        self.assertEqual(summary["runs_pruned"], 0)
        self.assertEqual(summary["prune_error"], "snapshot prune failed")

    def test_dry_run_reports_drift_without_failing(self):
        with TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "advanced_analysis_20260811.csv"
            minimal_frame().to_csv(csv_path, index=False)

            summary = publish(csv_path=csv_path, dry_run=True)

        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["run_date"], "2026-08-11")
        # A narrow export is a reportable condition, not a load failure.
        self.assertIn("Gate_Failures", summary["missing_columns"])
        self.assertEqual(summary["coercion"], "no values dropped")

    def test_duplicate_symbols_are_skipped_and_reported(self):
        with TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "advanced_analysis_20260811.csv"
            pd.concat([minimal_frame(), minimal_frame()]).to_csv(csv_path, index=False)

            summary = publish(csv_path=csv_path, dry_run=True)

        self.assertEqual(summary["rows"], 1)
        self.assertEqual(summary["duplicate_symbols"], ["INFY"])

    def test_export_without_symbol_column_is_rejected(self):
        with TemporaryDirectory() as tmp:
            csv_path = Path(tmp) / "advanced_analysis_20260811.csv"
            pd.DataFrame([{"Company": "Infosys"}]).to_csv(csv_path, index=False)

            with self.assertRaises(ValueError):
                publish(csv_path=csv_path, dry_run=True)


if __name__ == "__main__":
    unittest.main()


class EnvFileTests(unittest.TestCase):
    def test_existing_environment_wins_over_file(self):
        import os

        from workers.dashboard_publisher import load_env_file

        with TemporaryDirectory() as tmp:
            env = Path(tmp) / ".env"
            env.write_text(
                "# comment\nSUPABASE_URL=https://from-file\nOTHER_KEY='quoted'\n\n",
                encoding="utf-8",
            )
            os.environ["SUPABASE_URL"] = "https://already-set"
            os.environ.pop("OTHER_KEY", None)
            try:
                load_env_file(env)
                # A CI-injected value must never be clobbered by a stray local file.
                self.assertEqual(os.environ["SUPABASE_URL"], "https://already-set")
                self.assertEqual(os.environ["OTHER_KEY"], "quoted")
            finally:
                os.environ.pop("SUPABASE_URL", None)
                os.environ.pop("OTHER_KEY", None)

    def test_missing_file_is_not_an_error(self):
        from workers.dashboard_publisher import load_env_file

        self.assertEqual(load_env_file(Path("does-not-exist.env")), 0)
