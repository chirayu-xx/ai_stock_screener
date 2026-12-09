"""Publish a screener CSV into the Supabase dashboard read model.

Run after a successful screener run:

    python -m workers.dashboard_publisher --csv reports_advanced/advanced_analysis_20260812.csv

The screener's column set grows as evidence stages add audit fields, so this
publisher is written to tolerate both directions of drift: a CSV missing a
mapped column writes null for it, and a CSV carrying unmapped columns still
reaches the dashboard through `payload`. Neither case fails the load, because a
schema mismatch should degrade the dashboard's filters, not block the day's
data entirely.
"""

from __future__ import annotations

import argparse
import json
import logging
import math
import os
import re
import sys
from datetime import UTC, date, datetime
from pathlib import Path
from typing import Any

import pandas as pd

from screener.markets import DEFAULT_MARKET
from screener.markets import resolve as resolve_market
from screener.numeric import round_half_up
from storage.dashboard_repository import DashboardRepository
from workers import ownership_flows, results_timing

logger = logging.getLogger("dashboard_publisher")

RATING_COUNT_FIELDS = {
    "STRONG BUY": "strong_buy_count",
    "BUY": "buy_count",
    "HOLD": "hold_count",
    "REDUCE": "reduce_count",
    "SELL": "sell_count",
}

TRUE_TOKENS = {"true", "t", "yes", "y", "1"}
FALSE_TOKENS = {"false", "f", "no", "n", "0"}

# A run with fewer rows than this share of the last published one is refused.
MIN_ROWS_VS_PREVIOUS_RUN = 0.5


# (db_column, csv_column, kind). `kind` is either a scalar type name or
# "num:precision,scale" matching the column definition in dashboard_schema.sql,
# so an out-of-range value is caught here instead of being rejected by Postgres
# mid-batch.
SNAPSHOT_COLUMNS: list[tuple[str, str, str]] = [
    ("symbol", "Symbol", "text"),
    ("company", "Company", "text"),
    ("logo_domain", "Logo_Domain", "text"),
    ("sector", "Sector", "text"),
    ("industry", "Industry", "text"),

    ("investment_rank", "Investment_Rank", "int"),
    ("score_rank", "Score_Rank", "int"),
    ("recommendation_rank", "Recommendation_Rank", "int"),
    ("actionable_rank", "Actionable_Rank", "int"),

    ("fundamental_score", "Fundamental_Score", "num:6,2"),
    ("technical_score", "Technical_Score", "num:6,2"),
    ("combined_score", "Combined_Score", "num:6,2"),
    ("score_after_dcf", "Score_After_DCF", "num:6,2"),
    ("evidence_score", "Evidence_Score", "num:6,2"),
    ("decision_score_ceiling", "Decision_Score_Ceiling", "num:6,2"),
    ("decision_score", "Decision_Score", "num:6,2"),
    ("final_score", "Final_Score", "num:6,2"),

    ("rating", "Rating", "text"),
    ("investment_rating", "Investment_Rating", "text"),
    ("evidence_rating", "Evidence_Rating", "text"),
    ("decision_rating", "Decision_Rating", "text"),
    ("pre_dcf_rating", "Pre_DCF_Rating", "text"),

    ("buy_eligible", "Buy_Eligible", "bool"),
    ("strong_buy_eligible", "Strong_Buy_Eligible", "bool"),
    ("trend_confirmed", "Trend_Confirmed", "bool"),
    ("coverage_eligible", "Coverage_Eligible", "bool"),
    ("rating_capped", "Rating_Capped", "bool"),
    ("rating_cap_reason", "Rating_Cap_Reason", "text"),
    ("decision_cap_applied", "Decision_Cap_Applied", "bool"),
    ("decision_cap_reason", "Decision_Cap_Reason", "text"),
    ("gate_failure_count", "Gate_Failure_Count", "int"),
    ("gate_failures", "Gate_Failures", "text"),
    ("gate_borderline", "Gate_Borderline", "bool"),
    ("decision_stability_status", "Decision_Stability_Status", "text"),
    ("data_quality", "Data_Quality", "text"),

    ("fundamental_coverage", "Fundamental_Coverage", "num:6,4"),
    ("technical_coverage", "Technical_Coverage", "num:6,4"),
    ("fund_fields_present", "Fund_Fields_Present", "int"),
    ("fund_fields_expected", "Fund_Fields_Expected", "int"),
    ("fundamental_model", "Fundamental_Model", "text"),
    ("specialized_quality_eligible", "Specialized_Quality_Eligible", "bool"),
    ("fundamental_anomaly", "Fundamental_Anomaly", "bool"),

    ("current_price", "Current_Price", "num:14,2"),
    ("pct_change_1d", "Pct_Change_1D", "num:10,2"),
    ("pct_change_1m", "Pct_Change_1M", "num:10,2"),
    ("pct_change_3m", "Pct_Change_3M", "num:10,2"),
    ("pct_change_6m", "Pct_Change_6M", "num:10,2"),
    ("rsi_14", "RSI_14", "num:8,2"),
    ("adx_14", "ADX_14", "num:8,2"),

    ("market_cap", "Market_Cap", "num:20,2"),
    ("pe_ratio", "PE_Ratio", "num:12,2"),
    ("pb_ratio", "PB_Ratio", "num:12,2"),
    ("ev_ebitda", "EV_EBITDA", "num:12,2"),
    ("ps_ratio", "PS_Ratio", "num:12,2"),
    # The latest filed quarter's operating margin and its move from the year-ago quarter (NSE filings).
    ("opm_latest_q_pct", "OPM_Latest_Q_Pct", "num:8,2"),
    ("opm_change_yoy_pp", "OPM_Change_YoY_Pp", "num:8,2"),
    ("roe", "ROE", "num:12,4"),
    ("debt_to_equity", "Debt_to_Equity", "num:12,2"),
    ("revenue_growth", "Revenue_Growth", "num:12,4"),
    ("earnings_growth", "Earnings_Growth", "num:12,4"),
    ("dividend_yield", "Dividend_Yield", "num:12,4"),

    ("dcf_status", "DCF_Status", "text"),
    ("dcf_valuation_score", "DCF_Valuation_Score", "num:6,2"),
    ("dcf_base_case_upside", "DCF_Base_Case_Upside", "num:12,4"),
    ("dcf_assessment", "DCF_Assessment", "text"),
    ("dcf_blend_eligible", "DCF_Blend_Eligible", "bool"),

    ("transcript_status", "Transcript_Status", "text"),
    ("transcript_score", "Transcript_Score", "num:6,2"),
    ("transcript_scoring_eligible", "Transcript_Scoring_Eligible", "bool"),
    # The Concall guidance filter's column: the outlook's reading where the call has one.
    ("transcript_guidance", "Concall_Guidance", "text"),
    ("transcript_age_days", "Transcript_Age_Days", "int"),

    ("red_flag_status", "Red_Flag_Status", "text"),
    ("red_flag_severity", "Red_Flag_Severity", "int"),
    ("red_flag_issuer_severity", "Red_Flag_Issuer_Severity", "int"),
    ("red_flag_trading_severity", "Red_Flag_Trading_Severity", "int"),
    ("red_flag_count", "Red_Flag_Count", "int"),
    ("shadow_red_flag_would_change", "Shadow_Red_Flag_Would_Change", "bool"),

    ("liquidity_grade", "Liquidity_Grade", "text"),
    ("liquidity_status", "Liquidity_Status", "text"),
    ("portfolio_actionable", "Portfolio_Actionable", "bool"),
    ("median_turnover_20d_inr", "Median_Turnover_20D_INR", "num:20,2"),
    ("nse_impact_cost_pct", "NSE_Impact_Cost_Pct", "num:10,4"),
    ("portfolio_estimated_build_days", "Portfolio_Estimated_Build_Days", "num:12,2"),

    ("price_bar_as_of", "Price_Bar_As_Of", "date"),
    ("price_bar_aligned", "Price_Bar_Aligned", "bool"),
    ("fund_data_stale", "Fund_Data_Stale", "bool"),
    ("news_sentiment", "News_Sentiment", "text"),

    # Model 5.0 factor architecture. A 4.x CSV has none of these columns, and
    # map_row writes null for an absent column rather than omitting the key, so
    # publishing a 4.x run against this schema clears them correctly instead of
    # leaving yesterday's factor values behind on a re-ingest.
    ("factor_model_applied", "Factor_Model_Applied", "bool"),
    ("research_score", "Research_Score", "num:6,2"),
    ("research_score_raw", "Research_Score_Raw", "num:6,2"),
    ("research_score_basis", "Research_Score_Basis", "text"),

    ("quality_score", "Quality_Score", "num:6,2"),
    ("growth_score", "Growth_Score", "num:6,2"),
    ("value_score", "Value_Score", "num:6,2"),
    ("momentum_score", "Momentum_Score", "num:6,2"),
    ("risk_score", "Risk_Score", "num:6,2"),
    ("quality_percentile", "Quality_Percentile", "num:6,2"),
    ("growth_percentile", "Growth_Percentile", "num:6,2"),
    ("value_percentile", "Value_Percentile", "num:6,2"),
    ("momentum_percentile", "Momentum_Percentile", "num:6,2"),
    ("risk_percentile", "Risk_Percentile", "num:6,2"),
    ("quality_coverage", "Quality_Coverage", "num:6,4"),
    ("growth_coverage", "Growth_Coverage", "num:6,4"),
    ("value_coverage", "Value_Coverage", "num:6,4"),
    ("momentum_coverage", "Momentum_Coverage", "num:6,4"),
    ("risk_coverage", "Risk_Coverage", "num:6,4"),
    ("factor_coverage", "Factor_Coverage", "num:6,4"),
    ("value_score_uncapped", "Value_Score_Uncapped", "num:6,2"),
    ("value_quality_cap_applied", "Value_Quality_Cap_Applied", "bool"),

    ("research_rating", "Research_Rating", "text"),
    ("policy_eligible_rating", "Policy_Eligible_Rating", "text"),
    ("execution_status", "Execution_Status", "text"),
    ("eligibility_class", "Eligibility_Class", "int"),
    ("primary_gate", "Primary_Gate", "text"),
    ("gate_severity", "Gate_Severity", "int"),
    ("market_regime", "Market_Regime", "text"),

    ("ma200", "MA200", "num:14,2"),
    ("ma200_slope_pct", "MA200_Slope_Pct", "num:10,4"),
    ("price_to_ma200_pct", "Price_To_MA200_Pct", "num:10,3"),
    ("ma50_to_ma200_pct", "MA50_To_MA200_Pct", "num:10,3"),
    ("below_ma200_streak", "Below_MA200_Streak", "int"),
    ("momentum_12_1_pct", "Momentum_12_1_Pct", "num:10,2"),
    ("momentum_6_1_pct", "Momentum_6_1_Pct", "num:10,2"),
    ("pct_change_12m", "Pct_Change_12M", "num:10,2"),
    ("rs_market_6m_pct", "RS_Market_6M_Pct", "num:10,3"),
    ("rs_market_12m_pct", "RS_Market_12M_Pct", "num:10,3"),
    ("rs_sector_6m_pct", "RS_Sector_6M_Pct", "num:10,3"),
    ("trend_quality_r2", "Trend_Quality_R2", "num:8,4"),

    ("volatility_ann_pct", "Volatility_Ann_Pct", "num:10,3"),
    ("max_drawdown_1y_pct", "Max_Drawdown_1Y_Pct", "num:10,3"),
    ("downside_deviation_pct", "Downside_Deviation_Pct", "num:10,3"),
    ("roic", "ROIC", "num:12,4"),

    # Entry timing (screener/stage.py). Display and ordering only: no rating,
    # gate or research score reads these.
    ("stage", "Stage", "text"),
    ("days_in_stage", "Days_In_Stage", "int"),
    ("advance_age_days", "Advance_Age_Days", "int"),
    ("price_to_ma150_pct", "Price_To_MA150_Pct", "num:10,3"),
    ("rs_rating", "RS_Rating", "num:5,1"),
    ("rs_rating_change_1m", "RS_Rating_Change_1M", "num:6,1"),
    ("timing_score", "Timing_Score", "num:6,2"),
    ("timing_weight", "Timing_Weight", "num:4,3"),
    ("action_score", "Action_Score", "num:6,2"),
    ("action_rank", "Action_Rank", "int"),
    ("entry_state", "Entry_State", "text"),
    # When the current Stage 3/4 run began, and from which stage. The P5 exit
    # signal; the watchlist alert compares it with each item's added_at.
    ("breakdown_date", "Breakdown_Date", "date"),
    ("breakdown_age_days", "Breakdown_Age_Days", "int"),
    ("breakdown_from", "Breakdown_From", "text"),
    # Stage history for the stock page. Display only.
    ("stage_entry_date", "Stage_Entry_Date", "date"),
    ("return_since_stage_entry_pct", "Return_Since_Stage_Entry_Pct", "num:12,2"),
    ("stage2_entry_date", "Stage2_Entry_Date", "date"),
    ("stage2_entry_price", "Stage2_Entry_Price", "num:14,2"),
    ("stage2_exit_date", "Stage2_Exit_Date", "date"),
    ("stage2_entry_censored", "Stage2_Entry_Censored", "bool"),
    ("return_since_stage2_entry_pct", "Return_Since_Stage2_Entry_Pct", "num:12,2"),
    ("advance_age_censored", "Advance_Age_Censored", "bool"),
    ("pct_from_52w_high", "Pct_From_52W_High", "num:10,3"),
    # Display flags, readable by every viewer (neither name is a rating field).
    ("is_sme", "Is_SME", "bool"),
    ("unrated_reason", "Unrated_Reason", "text"),
]

HISTORY_COLUMNS: list[tuple[str, str, str]] = [
    ("symbol", "Symbol", "text"),
    ("company", "Company", "text"),
    ("sector", "Sector", "text"),
    ("investment_rank", "Investment_Rank", "int"),
    ("actionable_rank", "Actionable_Rank", "int"),
    ("decision_score", "Decision_Score", "num:6,2"),
    ("evidence_score", "Evidence_Score", "num:6,2"),
    ("final_score", "Final_Score", "num:6,2"),
    ("fundamental_score", "Fundamental_Score", "num:6,2"),
    ("technical_score", "Technical_Score", "num:6,2"),
    ("rating", "Rating", "text"),
    ("current_price", "Current_Price", "num:14,2"),
    # Volume on the same completed bar as current_price. Carried so the stock
    # chart's volume bars continue past the archive backfill rather than
    # stopping on the day the series was last published.
    ("volume", "Latest_Volume", "bigint"),
    ("buy_eligible", "Buy_Eligible", "bool"),
    ("strong_buy_eligible", "Strong_Buy_Eligible", "bool"),
    ("rating_capped", "Rating_Capped", "bool"),
    # Model 5.0: the slim history exists to answer "what moved and what changed
    # rating". Under the factor model the published rating is capped, so
    # research score and eligibility class are what actually move first.
    ("research_score", "Research_Score", "num:6,2"),
    ("eligibility_class", "Eligibility_Class", "int"),
    ("primary_gate", "Primary_Gate", "text"),
    # Entry timing: the stage a name was in on each day, and where the timing
    # blend ranked it, survive snapshot pruning.
    ("stage", "Stage", "text"),
    ("rs_rating", "RS_Rating", "num:5,1"),
    ("action_rank", "Action_Rank", "int"),
    # Days since the current Stage 2 advance began, so the Returns page can
    # pick "fresh Stage 2" names from any past ranking.
    ("advance_age_days", "Advance_Age_Days", "int"),
    # The Returns page's size pick filters past rankings on market cap, and
    # the snapshot holds only the latest run's.
    ("market_cap", "Market_Cap", "num:20,2"),
]


# Analyst consensus as the vendor served it on the fetch, for estimate_history.
# A row is written only when the fetch time and at least one estimate exist.
ESTIMATE_COLUMNS: list[tuple[str, str, str]] = [
    ("symbol", "Symbol", "text"),
    ("fetched_at", "Fundamental_Fetched_At", "timestamp"),
    ("forward_eps", "Forward_EPS", "num:18,4"),
    ("forward_pe", "Forward_PE", "num:18,4"),
    ("trailing_eps", "EPS", "num:18,4"),
    ("analyst_count", "Analyst_Count", "int"),
    ("target_mean_price", "Target_Mean_Price", "num:18,4"),
    ("recommendation_mean", "Recommendation_Mean", "num:8,4"),
    ("price", "Current_Price", "num:14,2"),
]
ESTIMATE_FIELDS = ("forward_eps", "forward_pe", "analyst_count", "target_mean_price")

# The company's side of every price ratio (screener.valuation_basis), for
# valuation_basis. A row is written only when there is something to divide by.
BASIS_COLUMNS: list[tuple[str, str, str]] = [
    ("symbol", "Symbol", "text"),
    ("shares_outstanding", "Shares_Outstanding", "num:24,2"),
    ("net_profit_ttm", "Basis_Net_Profit_TTM", "num:24,2"),
    ("book_equity", "Basis_Book_Equity", "num:24,2"),
    ("ebitda_ttm", "EBITDA", "num:24,2"),
    ("revenue_ttm", "Total_Revenue", "num:24,2"),
    ("total_debt", "Total_Debt", "num:24,2"),
    ("total_cash", "Total_Cash", "num:24,2"),
    ("dividend_per_share", "Basis_Dividend_Per_Share", "num:18,4"),
    ("period_end", "Basis_Period_End", "date"),
    ("statement_basis", "Basis_Statement", "text"),
    ("source", "Basis_Source", "text"),
]
BASIS_FIELDS = ("shares_outstanding", "net_profit_ttm", "book_equity", "ebitda_ttm")



class CoercionReport:
    """Counts values dropped during coercion.

    Silent nulling would let a unit or precision regression reach the dashboard
    unnoticed, so every drop is counted and surfaced in the run summary.
    """

    def __init__(self) -> None:
        self.out_of_range: dict[str, int] = {}
        self.unparseable: dict[str, int] = {}

    def record_out_of_range(self, column: str) -> None:
        self.out_of_range[column] = self.out_of_range.get(column, 0) + 1

    def record_unparseable(self, column: str) -> None:
        self.unparseable[column] = self.unparseable.get(column, 0) + 1

    @property
    def total(self) -> int:
        return sum(self.out_of_range.values()) + sum(self.unparseable.values())

    def summary(self) -> str:
        if not self.total:
            return "no values dropped"
        parts = []
        if self.out_of_range:
            worst = sorted(self.out_of_range.items(), key=lambda kv: -kv[1])[:5]
            parts.append(
                "out of range: " + ", ".join(f"{col}={n}" for col, n in worst)
            )
        if self.unparseable:
            worst = sorted(self.unparseable.items(), key=lambda kv: -kv[1])[:5]
            parts.append(
                "unparseable: " + ", ".join(f"{col}={n}" for col, n in worst)
            )
        return "; ".join(parts)


def is_missing(value: Any) -> bool:
    if value is None:
        return True
    if isinstance(value, float) and (math.isnan(value) or math.isinf(value)):
        return True
    if isinstance(value, str) and value.strip() in {"", "nan", "NaN", "None", "-"}:
        return True
    try:
        return bool(pd.isna(value))
    except (TypeError, ValueError):
        return False


def coerce_text(value: Any) -> str | None:
    if is_missing(value):
        return None
    text = str(value).strip()
    return text or None


def coerce_bool(value: Any) -> bool | None:
    if is_missing(value):
        return None
    if isinstance(value, bool):
        return value
    token = str(value).strip().lower()
    if token in TRUE_TOKENS:
        return True
    if token in FALSE_TOKENS:
        return False
    return None


def coerce_int(value: Any) -> int | None:
    if is_missing(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    # Postgres `integer` is 32-bit; a larger value must be dropped rather than
    # wrapped, because a wrapped rank or count would be silently wrong.
    if not -2_147_483_648 <= number <= 2_147_483_647:
        return None
    return int(round_half_up(number, 0))


def coerce_bigint(value: Any) -> int | None:
    """64-bit counterpart of :func:`coerce_int`.

    Daily share volume is the reason this exists: an NSE penny stock can trade
    well past 2^31 shares in a session, and coerce_int would drop exactly those
    rows -- the most heavily traded ones -- to null.
    """
    if is_missing(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    if not -9_223_372_036_854_775_808 <= number <= 9_223_372_036_854_775_807:
        return None
    return int(round_half_up(number, 0))


def coerce_numeric(value: Any, precision: int, scale: int) -> float | None:
    if is_missing(value):
        return None
    try:
        number = float(value)
    except (TypeError, ValueError):
        return None
    if math.isnan(number) or math.isinf(number):
        return None
    limit = 10 ** (precision - scale)
    if abs(number) >= limit:
        return None
    return round_half_up(number, scale)


def coerce_date(value: Any) -> str | None:
    if is_missing(value):
        return None
    try:
        parsed = pd.to_datetime(value, errors="coerce", utc=False)
    except (TypeError, ValueError):
        return None
    if parsed is None or pd.isna(parsed):
        return None
    return parsed.date().isoformat()


def coerce_timestamp(value: Any) -> str | None:
    if is_missing(value):
        return None
    try:
        parsed = pd.to_datetime(value, errors="coerce", utc=True)
    except (TypeError, ValueError):
        return None
    if parsed is None or pd.isna(parsed):
        return None
    return parsed.isoformat()


def coerce(value: Any, kind: str, column: str, report: CoercionReport) -> Any:
    if kind == "text":
        return coerce_text(value)
    if kind == "bool":
        result = coerce_bool(value)
        if result is None and not is_missing(value):
            report.record_unparseable(column)
        return result
    if kind == "int":
        result = coerce_int(value)
        if result is None and not is_missing(value):
            report.record_out_of_range(column)
        return result
    if kind == "bigint":
        result = coerce_bigint(value)
        if result is None and not is_missing(value):
            report.record_out_of_range(column)
        return result
    if kind == "date":
        return coerce_date(value)
    if kind == "timestamp":
        return coerce_timestamp(value)
    if kind.startswith("num:"):
        precision, scale = (int(part) for part in kind[4:].split(","))
        result = coerce_numeric(value, precision, scale)
        if result is None and not is_missing(value):
            report.record_out_of_range(column)
        return result
    raise ValueError(f"Unknown coercion kind: {kind}")


def json_safe(value: Any) -> Any:
    """Convert one CSV cell into something `json.dumps` accepts.

    NaN is JSON-invalid but `json.dumps` emits it by default, producing a body
    PostgREST rejects. Normalising to null here keeps the payload parseable.
    """
    if is_missing(value):
        return None
    if isinstance(value, (bool, int, str)):
        return value
    if isinstance(value, float):
        return None if (math.isnan(value) or math.isinf(value)) else value
    if isinstance(value, (datetime, date)):
        return value.isoformat()
    if hasattr(value, "item"):  # numpy scalar
        try:
            return json_safe(value.item())
        except (AttributeError, ValueError):
            pass
    return str(value)


def build_payload(row: dict[str, Any]) -> dict[str, Any]:
    return {key: json_safe(value) for key, value in row.items()}


def map_row(
    row: dict[str, Any],
    columns: list[tuple[str, str, str]],
    report: CoercionReport,
) -> dict[str, Any]:
    mapped: dict[str, Any] = {}
    for db_column, csv_column, kind in columns:
        if csv_column not in row:
            # Absent column: write null rather than omitting the key, so a
            # re-ingest of the same date clears a value that used to be present.
            mapped[db_column] = None
            continue
        mapped[db_column] = coerce(row[csv_column], kind, csv_column, report)
    return mapped


def universe_index_row(df: pd.DataFrame, run_date: str) -> dict[str, Any] | None:
    """This session's equal-weight return across every ranked stock.

    Feeds the Returns page's "all ranked stocks" comparison. `Pct_Change_1D`
    is already on adjusted closes and in percent. None when the run carries no
    ranked one-day returns (a first run, or a pre-2026-08 export).
    """
    if "Pct_Change_1D" not in df.columns or "Investment_Rank" not in df.columns:
        return None
    ranked = df[pd.to_numeric(df["Investment_Rank"], errors="coerce").notna()]
    moves = pd.to_numeric(ranked["Pct_Change_1D"], errors="coerce").dropna()
    if moves.empty:
        return None
    return {
        "observed_on": run_date,
        "ew_return_pct": coerce_numeric(float(moves.mean()), 10, 4),
        "members": int(moves.size),
        "source": "publisher",
    }


def estimate_row(record: dict[str, Any], run_date: str, report: CoercionReport) -> dict[str, Any] | None:
    """One estimate observation, or None when there is nothing to record."""
    row = map_row(record, ESTIMATE_COLUMNS, report)
    if not row["fetched_at"] or all(row[field] is None for field in ESTIMATE_FIELDS):
        return None
    row["observed_on"] = run_date
    return row


def basis_row(record: dict[str, Any], run_date: str, report: CoercionReport) -> dict[str, Any] | None:
    """One symbol's valuation basis, or None when it has nothing to divide by."""
    row = map_row(record, BASIS_COLUMNS, report)
    if all(row[field] is None for field in BASIS_FIELDS):
        return None
    row["run_date"] = run_date
    row["updated_at"] = datetime.now(UTC).isoformat()
    return row


def _existing_run(repository: DashboardRepository, run_date: str) -> dict[str, Any] | None:
    """Return existing metadata for ``run_date``, if any.

    Replacing an existing date cannot be made atomic through the current
    PostgREST adapter: snapshot rows are written in chunks, so a later failure
    could leave a previously successful run only partly overwritten. Refusing
    that operation before the first write is the fail-closed choice. A row with
    ``row_count=0`` is different: it is an incomplete publisher reservation and
    can be reclaimed before retrying the serialized scheduled workflow.
    """
    # Scoped to the repository's market like every repository method. Both
    # markets publish a run for the same calendar date, so an unscoped lookup
    # finds the other market's run and refuses a publish that is not a
    # replacement at all.
    rows = repository._request(  # noqa: SLF001 - repository has no dated lookup
        "GET",
        "screener_runs",
        params=repository._scoped({  # noqa: SLF001 - same publisher protocol
            "select": "run_date,row_count",
            "run_date": f"eq.{run_date}",
            "limit": "1",
        }),
    )
    return rows[0] if rows else None


def _reserve_run(
    repository: DashboardRepository,
    run_date: str,
    generated_at_utc: str,
) -> None:
    """Create the minimum parent row required by the snapshot foreign key.

    This is deliberately a plain INSERT rather than an upsert. The prior
    existence check gives a useful error, while the primary-key constraint
    closes the race if another publisher reserves the date concurrently.
    Complete run metadata is not written until snapshot and history writes have
    both succeeded.
    """
    # The market is part of the key the snapshot's foreign key points at.
    # Left to the column default, a US reservation is filed as NSE: the US
    # snapshot rows then fail their foreign key, and the compensation below
    # runs against a date that belongs to the other market.
    repository._request(  # noqa: SLF001 - reservation is a publisher protocol
        "POST",
        "screener_runs",
        json={
            "market": repository.market,
            "run_date": run_date,
            "generated_at_utc": generated_at_utc,
            "row_count": 0,
        },
        headers={"Prefer": "return=minimal"},
    )


def _remove_failed_reservation(
    repository: DashboardRepository,
    run_date: str,
) -> list[str]:
    """Best-effort compensation for a failed multi-request publication.

    Deleting the reserved run cascades to partial snapshot rows. History has no
    foreign key to ``screener_runs``, so it must be removed explicitly. A true
    all-or-nothing guarantee would require a database transaction/RPC; until
    that exists, returning cleanup errors lets the caller fail loudly rather
    than claim that the old dashboard state was preserved.
    """
    errors: list[str] = []
    history_cleaned = False
    # Both deletes are scoped to this publisher's market, and must be. Unscoped
    # they match the other market's rows for the same date -- its history
    # directly, and its snapshot through the run's cascading foreign key -- so
    # a failed US publish would erase the live NSE run for that day.
    try:
        repository._request(  # noqa: SLF001 - compensating publisher protocol
            "DELETE",
            "screener_history",
            params=repository._scoped({"observed_on": f"eq.{run_date}"}),  # noqa: SLF001
            headers={"Prefer": "return=minimal"},
            retries=2,
        )
        history_cleaned = True
    except Exception as exc:  # noqa: BLE001 - retain the original publish error
        errors.append(f"history cleanup failed: {exc}")

    # Retain the zero-row reservation when history cleanup fails. Otherwise a
    # later retry would see no reservation, skip recovery, and merge its history
    # over orphan rows left by this attempt.
    if history_cleaned:
        try:
            repository._request(  # noqa: SLF001 - compensating publisher protocol
                "DELETE",
                "screener_runs",
                params=repository._scoped({"run_date": f"eq.{run_date}"}),  # noqa: SLF001
                headers={"Prefer": "return=minimal"},
                retries=2,
            )
        except Exception as exc:  # noqa: BLE001 - retain the original publish error
            errors.append(f"run reservation cleanup failed: {exc}")
    return errors


def resolve_run_date(df: pd.DataFrame, csv_path: Path, override: str | None) -> str:
    """Determine the run date, preferring evidence inside the file.

    The filename is the last resort: a replayed or renamed export would then
    claim the wrong trading date and corrupt the movers view, which diffs
    strictly by date.
    """
    if override:
        return coerce_date(override) or override

    if "Price_Bar_As_Of" in df.columns:
        # The session most rows were measured on, not the first row's: the
        # export is sorted by rank, so a single lagging leader would otherwise
        # date the whole cross-section.
        bar_dates = df["Price_Bar_As_Of"].map(coerce_date).dropna()
        if not bar_dates.empty:
            resolved = bar_dates.mode().max()
            expected = (
                df["Expected_Price_Bar_As_Of"].map(coerce_date).dropna().unique()
                if "Expected_Price_Bar_As_Of" in df.columns
                else ()
            )
            if len(expected) == 1 and resolved != expected[0]:
                # Built for one session, measured on an older one. Skipping it
                # as "already published" would report success for a run that
                # refreshed nothing, so refuse loudly instead.
                raise ValueError(
                    f"{csv_path.name} was built for session {expected[0]} but "
                    f"its bars are from {resolved}; the price vendor had not "
                    "finalised the session. Rerun the screener, or pass "
                    "--run-date to publish it deliberately."
                )
            return resolved

    if "Analysis_As_Of" in df.columns:
        values = df["Analysis_As_Of"].dropna()
        if not values.empty:
            resolved = coerce_date(values.iloc[0])
            if resolved:
                return resolved

    match = re.search(r"(\d{4})(\d{2})(\d{2})", csv_path.name)
    if match:
        return f"{match.group(1)}-{match.group(2)}-{match.group(3)}"

    raise ValueError(
        f"Cannot determine run date for {csv_path.name}: no Price_Bar_As_Of, "
        "no Analysis_As_Of, and no YYYYMMDD in the filename. Pass --run-date."
    )


def build_run_row(
    df: pd.DataFrame,
    run_date: str,
    manifest: dict[str, Any] | None,
) -> dict[str, Any]:
    def first(column: str) -> Any:
        if column not in df.columns:
            return None
        values = df[column].dropna()
        return values.iloc[0] if not values.empty else None

    ratings = (
        df["Rating"].astype(str).str.strip().str.upper().value_counts()
        if "Rating" in df.columns
        else pd.Series(dtype=int)
    )

    generated_at = coerce_timestamp(first("Analysis_As_Of"))
    if not generated_at and manifest:
        generated_at = coerce_timestamp(manifest.get("generated_at_utc"))

    # Both of these are properties of the run as a whole, and both were being
    # rederived by the dashboard on every page load: the sector list by reading
    # one column across the entire universe to collapse ~2,400 rows into ~11
    # values, and the model flag by a separate probe. Writing them once here
    # turns two round trips per page load into zero. A run is entirely one model
    # or the other, so a single true row settles the flag.
    sectors: list[str] = []
    if "Sector" in df.columns:
        sectors = sorted(
            {
                sector
                for sector in (
                    coerce_text(value) for value in df["Sector"].dropna().unique()
                )
                if sector
            }
        )

    factor_model_applied = False
    if "Factor_Model_Applied" in df.columns:
        factor_model_applied = any(
            coerce_bool(value) is True for value in df["Factor_Model_Applied"]
        )

    run: dict[str, Any] = {
        "run_date": run_date,
        "generated_at_utc": generated_at or datetime.now(UTC).isoformat(),
        "model_version": coerce_text(first("Model_Version")),
        "recommendation_policy_version": coerce_text(
            first("Recommendation_Policy_Version")
        ),
        "output_schema_version": coerce_text(first("Output_Schema_Version")),
        "model_validation_status": coerce_text(first("Model_Validation_Status")),
        "config_sha256": coerce_text(first("Model_Config_SHA256")),
        "git_sha": coerce_text(first("Run_Git_SHA")),
        "git_dirty": coerce_bool(first("Run_Git_Dirty")),
        "market_calendar_version": coerce_text(first("Run_Market_Calendar_Version")),
        "price_bar_as_of": coerce_date(first("Price_Bar_As_Of")),
        "analysis_as_of": coerce_timestamp(first("Analysis_As_Of")),
        "row_count": int(len(df)),
        "universe_selected_count": coerce_int(first("Run_Universe_Selected_Count")),
        "technical_requested_count": coerce_int(first("Run_Technical_Requested_Count")),
        "technical_collected_count": coerce_int(first("Run_Technical_Collected_Count")),
        "technical_failed_count": coerce_int(first("Run_Technical_Failed_Count")),
        "fundamental_missing_count": coerce_int(first("Run_Fundamental_Missing_Count")),
        "sectors": sectors,
        "factor_model_applied": factor_model_applied,
        "manifest": manifest,
    }
    for rating, field in RATING_COUNT_FIELDS.items():
        run[field] = int(ratings.get(rating, 0))
    return run


def _stamp(snapshot_rows: list[dict[str, Any]], fields: dict[str, dict[str, Any]], columns: tuple[str, ...]) -> None:
    """Every row gets every key, null where there is nothing: a bulk upsert needs one shape."""
    for row in snapshot_rows:
        found = fields.get(row["symbol"], {})
        row.update({column: found.get(column) for column in columns})


def stamp_ownership_flows(repository: Any, snapshot_rows: list[dict[str, Any]], run_date: str) -> None:
    """Shareholding, deal and sector FPI flow columns (workers/ownership_flows.py) on every row."""
    _stamp(snapshot_rows, ownership_flows.snapshot_fields(repository, snapshot_rows, run_date), ownership_flows.COLUMNS)


def stamp_results_timing(repository: Any, snapshot_rows: list[dict[str, Any]], run_date: str, timezone: str) -> None:
    """Days since and to results (workers/results_timing.py) on every row."""
    _stamp(snapshot_rows, results_timing.snapshot_fields(repository, run_date, timezone), results_timing.COLUMNS)


def publish(
    csv_path: Path,
    manifest_path: Path | None = None,
    run_date_override: str | None = None,
    keep_runs: int = 1,
    chunk_size: int = 200,
    dry_run: bool = False,
    if_exists: str = "error",
    market: str = DEFAULT_MARKET,
) -> dict[str, Any]:
    if if_exists not in {"error", "skip"}:
        raise ValueError("if_exists must be either 'error' or 'skip'")
    # Validated before the CSV is read, so a typo'd market fails on the command
    # line rather than after a few minutes of parsing.
    market = resolve_market(market).code

    df = pd.read_csv(csv_path, low_memory=False)
    if "Symbol" not in df.columns:
        raise ValueError(f"{csv_path.name} has no Symbol column; not a screener export")

    manifest: dict[str, Any] | None = None
    if manifest_path is None:
        candidate = csv_path.with_suffix(".manifest.json")
        manifest_path = candidate if candidate.exists() else None
    if manifest_path and manifest_path.exists():
        manifest = json.loads(manifest_path.read_text(encoding="utf-8"))

    run_date = resolve_run_date(df, csv_path, run_date_override)
    run_row = build_run_row(df, run_date, manifest)

    report = CoercionReport()
    records = df.to_dict(orient="records")

    snapshot_rows: list[dict[str, Any]] = []
    # Symbol -> complete source record, stored in Storage beside the run.
    payloads: dict[str, dict[str, Any]] = {}
    history_rows: list[dict[str, Any]] = []
    estimate_rows: list[dict[str, Any]] = []
    basis_rows: list[dict[str, Any]] = []
    seen_symbols: set[str] = set()
    duplicate_symbols: list[str] = []

    for record in records:
        symbol = coerce_text(record.get("Symbol"))
        if not symbol:
            continue
        if symbol in seen_symbols:
            # The primary key would silently collapse these. Report instead:
            # a duplicated symbol means the universe build produced two rows
            # for one company, which is a data bug worth seeing.
            duplicate_symbols.append(symbol)
            continue
        seen_symbols.add(symbol)

        snapshot = map_row(record, SNAPSHOT_COLUMNS, report)
        snapshot["run_date"] = run_date
        snapshot_rows.append(snapshot)
        payloads[symbol] = build_payload(record)

        history = map_row(record, HISTORY_COLUMNS, report)
        history["observed_on"] = run_date
        history_rows.append(history)

        estimate = estimate_row(record, run_date, report)
        if estimate is not None:
            estimate_rows.append(estimate)

        basis = basis_row(record, run_date, report)
        if basis is not None:
            basis_rows.append(basis)

    summary: dict[str, Any] = {
        "csv": str(csv_path),
        "run_date": run_date,
        "rows": len(snapshot_rows),
        "duplicate_symbols": duplicate_symbols,
        "coercion": report.summary(),
        "mapped_columns": len(SNAPSHOT_COLUMNS),
        "missing_columns": sorted(
            csv_column
            for _, csv_column, _ in SNAPSHOT_COLUMNS
            if csv_column not in df.columns
        ),
        "payload_columns": len(df.columns),
        "estimate_rows": len(estimate_rows),
        "basis_rows": len(basis_rows),
        "dry_run": dry_run,
        "market": market,
    }

    if dry_run:
        return summary

    repository = DashboardRepository.from_environment(market)
    existing_run = _existing_run(repository, run_date)
    if existing_run is not None:
        existing_row_count = coerce_int(existing_run.get("row_count"))
        if existing_row_count != 0:
            if if_exists == "skip":
                summary.update(
                    {
                        "skipped": True,
                        "skip_reason": "already_published",
                        "existing_row_count": existing_row_count,
                    }
                )
                logger.info(
                    "Run %s is already published; leaving its snapshot unchanged",
                    run_date,
                )
                return summary
            raise RuntimeError(
                f"Run {run_date} is already published; refusing a non-atomic "
                "same-date replacement that could damage its snapshot"
            )

        # Scheduled publishers are serialized by the workflow concurrency
        # group. A zero-row parent can therefore only be an abandoned prior
        # reservation, not a live peer. Remove orphan history first, then the
        # parent (which cascades to partial snapshot rows), before reserving the
        # date again.
        cleanup_errors = _remove_failed_reservation(repository, run_date)
        if cleanup_errors:
            raise RuntimeError(
                f"Incomplete reservation for {run_date} could not be reclaimed: "
                + "; ".join(cleanup_errors)
            )
        logger.warning("Reclaimed incomplete dashboard reservation for %s", run_date)

    # A failed universe download leaves only the built-in safety net (~45
    # names). Published, it would replace the full snapshot -- one run is kept
    # -- and count as the day's success, so no later slot would retry. Failing
    # here keeps yesterday's run on the dashboard and lets the next slot run.
    previous_run = repository.latest_completed_run() or {}
    previous_rows = coerce_int(previous_run.get("row_count")) or 0
    if len(snapshot_rows) < MIN_ROWS_VS_PREVIOUS_RUN * previous_rows:
        raise RuntimeError(
            f"Run {run_date} has {len(snapshot_rows)} rows against {previous_rows} in "
            f"the last published run ({previous_run.get('run_date')}); refusing to "
            "replace it with a shrunken universe"
        )

    if market == "NSE":
        stamp_ownership_flows(repository, snapshot_rows, run_date)
    stamp_results_timing(repository, snapshot_rows, run_date, resolve_market(market).timezone)

    # screener_snapshot has a foreign key to screener_runs, so a minimal parent
    # must exist before the chunked dependent writes. It is only a reservation:
    # the complete row (including row_count and model identity) is published
    # after every snapshot/history write succeeds. On failure, compensation
    # removes the reservation and cascades away partial snapshot chunks.
    _reserve_run(repository, run_date, run_row["generated_at_utc"])
    try:
        written = repository.replace_snapshot_rows(run_date, snapshot_rows, chunk_size)
        repository.delete_stale_snapshot_rows(run_date, seen_symbols)
        # Before the run is published: the stock page reads a row's payload
        # from Storage, so a complete run must have every one there.
        payloads_written = repository.upsert_snapshot_payloads(run_date, payloads)
        history_written = repository.upsert_history_rows(history_rows)
        repository.upsert_run(run_row)
    except Exception as exc:
        cleanup_errors = _remove_failed_reservation(repository, run_date)
        if cleanup_errors:
            raise RuntimeError(
                f"Publish failed for {run_date}: {exc}; " + "; ".join(cleanup_errors)
            ) from exc
        raise

    prune_error = None
    pruned = payloads_pruned = 0
    try:
        pruned = repository.prune_snapshots(keep_runs)
        payloads_pruned = repository.prune_snapshot_payloads()
    except Exception as exc:  # noqa: BLE001 - retention must not invalidate a publish
        # The new run is already complete and visible. Retention is housekeeping,
        # so failing it must not turn the workflow red and trigger a same-date
        # retry that is correctly refused as a non-atomic replacement.
        prune_error = str(exc)
        logger.warning("Dashboard snapshot pruning failed after publish: %s", exc)

    # Estimates are recorded after the run is complete and, like retention,
    # never fail it: the table is an optional migration, and a missing row of
    # consensus is a gap in a history no score reads yet, not a bad publish.
    estimate_error = None
    try:
        estimates_written = repository.upsert_estimate_rows(estimate_rows)
    except Exception as exc:  # noqa: BLE001 - optional history must not invalidate a publish
        estimates_written = 0
        estimate_error = str(exc)
        logger.warning(
            "Estimate history write failed after publish (apply "
            "storage/estimate_history_schema.sql if the table is missing): %s",
            exc,
        )

    # Same footing as estimates: the table is an optional migration, and a
    # missing day in the index is a gap in a comparison, not a bad publish.
    universe_error = None
    universe_row = universe_index_row(df, run_date)
    try:
        universe_written = repository.upsert_universe_index([universe_row] if universe_row else [])
    except Exception as exc:  # noqa: BLE001 - optional history must not invalidate a publish
        universe_written = 0
        universe_error = str(exc)
        logger.warning(
            "Universe index write failed after publish (apply "
            "storage/returns_backfill_schema.sql if the table is missing): %s",
            exc,
        )

    # Same footing again: the live ratios fall back to the close's until the
    # next run writes the basis.
    basis_error = None
    try:
        basis_written = repository.upsert_valuation_basis(basis_rows)
    except Exception as exc:  # noqa: BLE001 - optional display data must not invalidate a publish
        basis_written = 0
        basis_error = str(exc)
        logger.warning(
            "Valuation basis write failed after publish (apply "
            "storage/valuation_basis_schema.sql if the table is missing): %s",
            exc,
        )

    # The Cloudflare dashboard's copies (docs/d1_migration_plan.md): the run's
    # search object, its company facts (the Results page reads them, and falls
    # back to the snapshot without them) and the full history archive. None
    # fails a publish; the archive is checked by reading it back.
    cloudflare_error = None
    history_archive = None
    try:
        repository.put_search_index(run_date, snapshot_rows)
        repository.put_company_facts(run_date, run_row.get("price_bar_as_of"), snapshot_rows)
        history_archive = repository.archive_history(run_date, history_rows)
    except Exception as exc:  # noqa: BLE001 - not yet read; must not invalidate a publish
        cloudflare_error = str(exc)
        logger.warning("Cloudflare search or facts object or history archive failed after publish: %s", exc)

    summary.update(
        {
            "history_archive": history_archive,
            "cloudflare_error": cloudflare_error,
            "snapshot_rows_written": written,
            "payload_objects_written": payloads_written,
            "history_rows_written": history_written,
            "runs_pruned": pruned,
            "payload_objects_pruned": payloads_pruned,
            "prune_error": prune_error,
            "estimate_rows_written": estimates_written,
            "estimate_error": estimate_error,
            "universe_index_written": universe_written,
            "universe_index_error": universe_error,
            "basis_rows_written": basis_written,
            "basis_error": basis_error,
        }
    )
    return summary


def load_env_file(path: Path) -> int:
    """Load KEY=VALUE lines from a local .env, without adding a dependency.

    GitHub Actions and Railway inject these as real environment variables, so
    this exists only so a local run can be driven from the gitignored .env the
    repository already documents -- rather than requiring the operator to export
    a service-role key by hand each session.

    Existing environment variables always win, so this can never silently
    override a value the CI runner set.
    """
    if not path.exists():
        return 0

    loaded = 0
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, value = line.partition("=")
        key = key.strip()
        value = value.strip().strip('"').strip("'")
        if key and key not in os.environ:
            os.environ[key] = value
            loaded += 1
    return loaded


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--csv", required=True, type=Path, help="Screener CSV export")
    parser.add_argument(
        "--market",
        default=os.getenv("MARKET", DEFAULT_MARKET),
        help=(
            "Market this export belongs to: NSE or US "
            "(default: env MARKET, else NSE)"
        ),
    )
    parser.add_argument(
        "--manifest",
        type=Path,
        default=None,
        help="Run manifest JSON (defaults to <csv>.manifest.json when present)",
    )
    parser.add_argument(
        "--run-date",
        default=None,
        help="Override the resolved run date (YYYY-MM-DD)",
    )
    parser.add_argument(
        "--keep-runs",
        type=int,
        # One full snapshot per market. The free database stops accepting
        # writes at 500 MB and each snapshot is ~90 MB; nothing reads the
        # previous one -- Movers and the session-move backfill use
        # screener_history, which keeps every day.
        default=1,
        help="Full snapshots to retain after loading (default: 1)",
    )
    parser.add_argument("--chunk-size", type=int, default=200)
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="Parse, map, and report without contacting Supabase",
    )
    parser.add_argument(
        "--if-exists",
        choices=("error", "skip"),
        default="error",
        help=(
            "Behavior when the resolved trading date is already published "
            "(default: error)"
        ),
    )
    parser.add_argument(
        "--env-file",
        type=Path,
        default=Path(".env"),
        help="Local KEY=VALUE file for Supabase credentials (default: .env)",
    )
    args = parser.parse_args(argv)

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )

    loaded = load_env_file(args.env_file)
    if loaded:
        logger.info("Loaded %d value(s) from %s", loaded, args.env_file)

    if not args.csv.exists():
        logger.error("CSV not found: %s", args.csv)
        return 2

    try:
        summary = publish(
            csv_path=args.csv,
            manifest_path=args.manifest,
            run_date_override=args.run_date,
            keep_runs=args.keep_runs,
            chunk_size=args.chunk_size,
            dry_run=args.dry_run,
            if_exists=args.if_exists,
            market=args.market,
        )
    except Exception as exc:  # noqa: BLE001 - surfaced as a job failure
        logger.error("Publish failed: %s", exc)
        return 1

    logger.info("Publish summary: %s", json.dumps(summary, indent=2, default=str))
    if summary["missing_columns"]:
        logger.warning(
            "%d mapped column(s) absent from this CSV (written as null): %s",
            len(summary["missing_columns"]),
            ", ".join(summary["missing_columns"]),
        )
    if summary["duplicate_symbols"]:
        logger.warning(
            "%d duplicate symbol(s) skipped: %s",
            len(summary["duplicate_symbols"]),
            ", ".join(summary["duplicate_symbols"][:10]),
        )
    return 0


if __name__ == "__main__":
    sys.exit(main())
