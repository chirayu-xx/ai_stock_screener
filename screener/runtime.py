"""Runtime configuration and shared infrastructure."""

import importlib.util
import logging
import os
import smtplib
import socket
from pathlib import Path

import yfinance as yf

from .markets import resolve as resolve_market

logger = logging.getLogger(__name__)

def _env_bool(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "y", "on"}


def _env_int(name, default):
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    try:
        return int(value)
    except ValueError:
        logger.warning(f"Invalid integer for {name}: {value!r}; using {default!r}")
        return default


def _env_float(name, default):
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    try:
        return float(value)
    except ValueError:
        logger.warning(f"Invalid float for {name}: {value!r}; using {default!r}")
        return default


def _env_list(name, default):
    value = os.getenv(name)
    if value is None or value.strip() == "":
        return default
    return [item.strip().upper() for item in value.split(",") if item.strip()]


class IPv4SMTP(smtplib.SMTP):
    def _get_socket(self, host, port, timeout):
        addr = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
        return socket.create_connection(addr, timeout, self.source_address)


class IPv4SMTP_SSL(smtplib.SMTP_SSL):
    def _get_socket(self, host, port, timeout):
        if self.debuglevel > 0:
            self._print_debug("connect:", (host, port))
        addr = socket.getaddrinfo(host, port, socket.AF_INET, socket.SOCK_STREAM)[0][4]
        new_socket = socket.create_connection(addr, timeout, self.source_address)
        return self.context.wrap_socket(new_socket, server_hostname=host)

# =====================================================
# CONFIGURATION
# =====================================================
class Config:
    # Which exchange this run screens. Everything below that used to be an NSE
    # literal now takes its default from the profile, so an unset MARKET
    # resolves to exactly the values this file carried before it was
    # market-aware. Declared first because the defaults below read it.
    MARKET = os.getenv("MARKET", "NSE")
    _PROFILE = resolve_market(MARKET)
    MARKET_CURRENCY = _PROFILE.currency

    # Model and policy versions are deliberately separate from the report schema.
    # Any semantic ranking change must bump MODEL_VERSION; additive audit columns
    # bump OUTPUT_SCHEMA_VERSION without pretending the signal itself changed.
    MODEL_VERSION = os.getenv("MODEL_VERSION", "4.0.0-candidate")
    RECOMMENDATION_POLICY_VERSION = os.getenv(
        "RECOMMENDATION_POLICY_VERSION", "4.0.0-candidate"
    )
    # 4.2.0 adds Pct_Change_1D: an additive, display-only export column. No
    # score, gate or rank reads it, so the model and policy versions are
    # deliberately untouched.
    OUTPUT_SCHEMA_VERSION = os.getenv("OUTPUT_SCHEMA_VERSION", "4.2.0")
    MODEL_VALIDATION_STATUS = os.getenv(
        "MODEL_VALIDATION_STATUS",
        "Research model; point-in-time out-of-sample validation pending",
    )
    # --- Email (disabled by default; enable via config_local.py) ---
    EMAIL_ENABLED = _env_bool("EMAIL_ENABLED", False)
    EMAIL_DELIVERY_METHOD = os.getenv("EMAIL_DELIVERY_METHOD", "SMTP").strip().upper()  # SMTP | BREVO | GMAIL_API
    SMTP_SERVER = os.getenv("SMTP_SERVER", "smtp.gmail.com")
    SMTP_PORT = _env_int("SMTP_PORT", 465)   # 465=SSL (preferred on Railway), 587=STARTTLS
    SMTP_TIMEOUT_SECONDS = _env_int("SMTP_TIMEOUT_SECONDS", 30)
    SMTP_FORCE_IPV4 = _env_bool("SMTP_FORCE_IPV4", True)
    BREVO_API_KEY = os.getenv("BREVO_API_KEY", "")
    BREVO_API_URL = os.getenv("BREVO_API_URL", "https://api.brevo.com/v3/smtp/email")
    GMAIL_CLIENT_ID = os.getenv("GMAIL_CLIENT_ID", "")
    GMAIL_CLIENT_SECRET = os.getenv("GMAIL_CLIENT_SECRET", "")
    GMAIL_REFRESH_TOKEN = os.getenv("GMAIL_REFRESH_TOKEN", "")
    GMAIL_TOKEN_URL = os.getenv("GMAIL_TOKEN_URL", "https://oauth2.googleapis.com/token")
    GMAIL_SEND_URL = os.getenv("GMAIL_SEND_URL", "https://gmail.googleapis.com/gmail/v1/users/me/messages/send")
    EMAIL_SENDER = os.getenv("EMAIL_SENDER", "nilesh.shah1807@gmail.com")
    EMAIL_PASSWORD = os.getenv("EMAIL_PASSWORD", "")  # Gmail APP password
    # Comma-separated list of recipients, e.g. "a@x.com,b@y.com,c@z.com" - acts as a
    # "group": every address in the list gets the same report (all methods below
    # split/parse this consistently). No group-name/mailing-list feature is needed.
    EMAIL_RECEIVER = os.getenv("EMAIL_RECEIVER", "nilesh.shah1807@gmail.com")
    ATTACH_CSV = _env_bool("ATTACH_CSV", True)  # attach results CSV to the email
    ATTACH_PDF = _env_bool("ATTACH_PDF", True)  # attach a formatted PDF report to the email
    EMAIL_SUBJECT_PREFIX = "Advanced Stock Analysis"

    # --- WhatsApp (disabled by default) ---
    WHATSAPP_ENABLED = False
    WHATSAPP_METHOD = "TWILIO"  # TWILIO | CALLMEBOT | PYWHATKIT
    TWILIO_ACCOUNT_SID = os.getenv("TWILIO_ACCOUNT_SID", "")
    TWILIO_AUTH_TOKEN = os.getenv("TWILIO_AUTH_TOKEN", "")
    TWILIO_WHATSAPP_NUMBER = "whatsapp:+14155238886"
    WHATSAPP_RECEIVER = "+91XXXXXXXXXX"
    CALLMEBOT_API_KEY = os.getenv("CALLMEBOT_API_KEY", "")
    CALLMEBOT_PHONE = "+91XXXXXXXXXX"
    PYWHATKIT_PHONE = "+919898869125"
    PYWHATKIT_WAIT_TIME = 15

    # --- Scanning ---
    # Which universe source the US market reads: sp1500 (default), sp500 or
    # all_listed. A setting rather than a literal so the universe can be
    # widened once a real run has been measured against the job timeout.
    US_UNIVERSE_SOURCE = os.getenv("US_UNIVERSE_SOURCE", "").strip().lower()
    # nse_equity_l (default) or nse_with_bse_only, which adds BSE-only listings.
    NSE_UNIVERSE_SOURCE = os.getenv("NSE_UNIVERSE_SOURCE", "").strip().lower()
    SCAN_ALL_NSE = _env_bool("SCAN_ALL_NSE", True)  # Set to True for full NSE scan, False for custom watchlist (faster for testing)
    CUSTOM_WATCHLIST = _env_list("CUSTOM_WATCHLIST", list(_PROFILE.fallback_symbols))
    TOP_STOCKS_COUNT = _env_int("TOP_STOCKS_COUNT", 20)
    WHATSAPP_TOP_COUNT = _env_int("WHATSAPP_TOP_COUNT", 10)
    NEWS_SENTIMENT_TOP_N = _env_int("NEWS_SENTIMENT_TOP_N", 20)     # fetch news sentiment for top N picks only
    PRICE_CACHE_MAX_AGE_HOURS = _env_int("PRICE_CACHE_MAX_AGE_HOURS", 18)
    FUND_CACHE_MAX_AGE_DAYS = _env_int("FUND_CACHE_MAX_AGE_DAYS", 7)
    ANALYSIS_TIMEZONE = os.getenv("ANALYSIS_TIMEZONE", _PROFILE.timezone)
    # Named "_IST" for compatibility: it is read as market-local wall clock
    # time, which is IST for NSE and ET for US. Renaming it would churn the
    # workflows and config_local files for no behavioural gain.
    MARKET_BAR_COMPLETE_AFTER_IST = os.getenv(
        "MARKET_BAR_COMPLETE_AFTER_IST", _PROFILE.bar_complete_after
    )
    # Share of collected symbols whose last usable bar must be the expected
    # completed session. A healthy run sits above 99.9%; a vendor that has not
    # yet finalised the session's bars leaves every symbol one session behind,
    # and that cross-section must fail the run rather than be scored and
    # published as the previous session under today's name.
    MIN_PRICE_SESSION_ALIGNMENT = _env_float("MIN_PRICE_SESSION_ALIGNMENT", 0.90)
    # Ask Yahoo for ~20 bellwethers before the full download and stop early if
    # they lack the expected session (see screener/price_probe.py). Off unless
    # a workflow opts in, so an unset environment behaves exactly as before.
    PRICE_BAR_PROBE_ENABLED = _env_bool("PRICE_BAR_PROBE_ENABLED", False)
    PRICE_BAR_PROBE_MIN_ALIGNMENT = _env_float("PRICE_BAR_PROBE_MIN_ALIGNMENT", 0.5)
    # How long the probe keeps re-asking before it fails the run, and how often.
    # Zero keeps the old fail-at-once behaviour.
    PRICE_BAR_PROBE_WAIT_MINUTES = _env_float("PRICE_BAR_PROBE_WAIT_MINUTES", 0.0)
    PRICE_BAR_PROBE_RETRY_MINUTES = _env_float("PRICE_BAR_PROBE_RETRY_MINUTES", 15.0)
    # Fill a symbol's missing expected-session bar from the exchange's own
    # daily file where the market has one (see screener/session_bars.py). Off
    # unless a workflow opts in, so an unset environment behaves exactly as
    # before and no test reaches the exchange.
    PRICE_BAR_FALLBACK_ENABLED = _env_bool("PRICE_BAR_FALLBACK_ENABLED", False)
    # Price an NSE SME name Yahoo has no history for from the exchange's daily
    # files (see screener/sme_bars.py). Off unless a workflow opts in.
    SME_BHAVCOPY_PRICES_ENABLED = _env_bool("SME_BHAVCOPY_PRICES_ENABLED", False)
    # Restate vendor history across changes in the price basis the vendor
    # missed, where the market profile says how to recognise one (see
    # screener/price_basis.py). Off unless a workflow opts in, for the same
    # reasons as the fallback above.
    PRICE_BASIS_RESTATEMENT_ENABLED = _env_bool(
        "PRICE_BASIS_RESTATEMENT_ENABLED", False
    )
    # Fail closed after the completion cutoff if a normal weekday has no
    # same-session bar. Populate official weekday exchange holidays as ISO dates.
    NSE_MARKET_HOLIDAYS = _env_list("NSE_MARKET_HOLIDAYS", [])
    NSE_MARKET_CALENDAR_VERSION = os.getenv(
        "NSE_MARKET_CALENDAR_VERSION",
        "unconfigured-local-calendar",
    )
    ALLOW_PROVISIONAL_MARKET_BARS = _env_bool(
        "ALLOW_PROVISIONAL_MARKET_BARS", False
    )

    # --- P3: liquidity pre-filter (applied before the slow fundamentals stage) ---
    LIQUIDITY_FILTER_ENABLED = _env_bool("LIQUIDITY_FILTER_ENABLED", True)
    # In v4 liquidity is an execution overlay, not a research-universe selector.
    # Set this legacy escape hatch only when runtime/API constraints make a full
    # research pass impossible; the output then names itself as filtered.
    PREFILTER_RESEARCH_UNIVERSE_BY_LIQUIDITY = _env_bool(
        "PREFILTER_RESEARCH_UNIVERSE_BY_LIQUIDITY", False
    )
    MIN_PRICE_INR = _env_float("MIN_PRICE_INR", 0.0)          # drop penny stocks
    # Rupee-value average daily turnover (Avg_Volume * Current_Price), not just a raw
    # share count - a 50-lakh turnover bar is a much more meaningful liquidity floor
    # across price points than a fixed share count.
    MIN_AVG_TURNOVER_INR = _env_float("MIN_AVG_TURNOVER_INR", 50_00_000.0)  # Rs 50 lakh/day
    # A median of actual daily Close * Volume is resistant to block trades and
    # one-day spikes. Keep the broad-universe floor permissive; a stricter
    # high-conviction gate is applied after scoring.
    MIN_MEDIAN_TURNOVER_20D_INR = _env_float(
        "MIN_MEDIAN_TURNOVER_20D_INR", 50_00_000.0
    )
    # Execution is position-size dependent. NSE's monthly Group I/II/III file
    # supplies six-month trading-frequency and mean impact-cost evidence for a
    # Rs1 lakh order. Median turnover is only a proxy for custom/larger sizes.
    NSE_LIQUIDITY_ENABLED = _env_bool("NSE_LIQUIDITY_ENABLED", True)
    NSE_LIQUIDITY_CACHE_MAX_AGE_DAYS = _env_int(
        "NSE_LIQUIDITY_CACHE_MAX_AGE_DAYS", 35
    )
    NSE_LIQUIDITY_TIMEOUT_SECONDS = _env_int(
        "NSE_LIQUIDITY_TIMEOUT_SECONDS", 20
    )
    PORTFOLIO_TARGET_POSITION_INR = _env_float(
        "PORTFOLIO_TARGET_POSITION_INR", 1_00_000.0
    )
    LIQUIDITY_POSITION_PARTICIPATION_RATE = _env_float(
        "LIQUIDITY_POSITION_PARTICIPATION_RATE", 0.01
    )
    LIQUIDITY_MIN_TRADING_FREQUENCY = _env_float(
        "LIQUIDITY_MIN_TRADING_FREQUENCY", 0.80
    )
    LIQUIDITY_MAX_TURNOVER_TOP5_SHARE = _env_float(
        "LIQUIDITY_MAX_TURNOVER_TOP5_SHARE", 0.50
    )

    # --- P2: data-completeness gate ---
    FUNDAMENTAL_MIN_COVERAGE_FOR_BUY = _env_float(
        "FUNDAMENTAL_MIN_COVERAGE_FOR_BUY", 0.55
    )
    FUNDAMENTAL_MIN_COVERAGE_FOR_STRONG_BUY = _env_float(
        "FUNDAMENTAL_MIN_COVERAGE_FOR_STRONG_BUY", 0.75
    )
    TECHNICAL_MIN_COVERAGE_FOR_BUY = _env_float(
        "TECHNICAL_MIN_COVERAGE_FOR_BUY", 0.75
    )
    TECHNICAL_MIN_COVERAGE_FOR_STRONG_BUY = _env_float(
        "TECHNICAL_MIN_COVERAGE_FOR_STRONG_BUY", 0.90
    )

    # A valuation/fundamental score may identify a research candidate, but BUY
    # still requires a constructive medium-term chart.
    REQUIRE_UPTREND_FOR_BUY = _env_bool("REQUIRE_UPTREND_FOR_BUY", True)
    BUY_MIN_MA50_SLOPE = _env_float("BUY_MIN_MA50_SLOPE", 0.0)
    BUY_MIN_3M_RETURN = _env_float("BUY_MIN_3M_RETURN", 0.0)
    # A row measured on an older session cannot be compared with the rest of the
    # cross-section, so it is published but cannot hold BUY conviction. Disable
    # only if you accept mixed measurement dates inside one ranking.
    REQUIRE_ALIGNED_PRICE_BAR_FOR_BUY = _env_bool(
        "REQUIRE_ALIGNED_PRICE_BAR_FOR_BUY", True
    )

    # Sectors listed here must use a dedicated fundamental branch rather than
    # generic industrial-company ratios before they can receive a BUY rating.
    SPECIALIZED_FUNDAMENTAL_SECTORS = _env_list(
        "SPECIALIZED_FUNDAMENTAL_SECTORS",
        ["Financial Services", "Real Estate"],
    )

    # A STRONG BUY is a high-conviction label, not merely a high blended score.
    # Require independent evidence of both an operating-growth tailwind and a
    # confirmed price trend. These gates do not remove a stock from the ranking;
    # they cap an otherwise-high score at BUY when that evidence is absent.
    STRONG_BUY_MIN_GROWTH = _env_float("STRONG_BUY_MIN_GROWTH", 0.05)
    STRONG_BUY_MIN_TECH_SCORE = _env_float("STRONG_BUY_MIN_TECH_SCORE", 55.0)
    STRONG_BUY_MIN_ADX = _env_float("STRONG_BUY_MIN_ADX", 20.0)

    # Audit-only stability bands. They do not change a rating; they identify
    # observations close enough to a hard policy boundary that a small data
    # revision could flip the label. Widths must be validated before any future
    # stateful hysteresis policy is enabled.
    BORDERLINE_SCORE_BAND = _env_float("BORDERLINE_SCORE_BAND", 1.0)
    BORDERLINE_PRICE_MA50_PCT_BAND = _env_float(
        "BORDERLINE_PRICE_MA50_PCT_BAND", 1.0
    )
    BORDERLINE_MA50_SLOPE_PCT_BAND = _env_float(
        "BORDERLINE_MA50_SLOPE_PCT_BAND", 0.25
    )
    BORDERLINE_3M_RETURN_PCT_BAND = _env_float(
        "BORDERLINE_3M_RETURN_PCT_BAND", 1.0
    )
    BORDERLINE_GROWTH_RATIO_BAND = _env_float(
        "BORDERLINE_GROWTH_RATIO_BAND", 0.01
    )
    BORDERLINE_ADX_BAND = _env_float("BORDERLINE_ADX_BAND", 1.0)
    BORDERLINE_DI_BAND = _env_float("BORDERLINE_DI_BAND", 1.0)
    BORDERLINE_TECH_SCORE_BAND = _env_float(
        "BORDERLINE_TECH_SCORE_BAND", 2.0
    )
    BORDERLINE_COVERAGE_BAND = _env_float("BORDERLINE_COVERAGE_BAND", 0.05)

    # --- Sector-relative fundamental scoring ---
    # Blend each fundamental ratio's fixed absolute-threshold score with its
    # percentile rank against same-sector peers in the current scan, so e.g. a PE
    # of 18 is judged against other IT names rather than a single universal bar.
    SECTOR_RELATIVE_FUND_SCORING_ENABLED = _env_bool("SECTOR_RELATIVE_FUND_SCORING_ENABLED", True)
    MIN_SECTOR_PEERS = _env_int("MIN_SECTOR_PEERS", 5)             # need >= this many same-sector peers to trust the percentile
    SECTOR_RELATIVE_FUND_WEIGHT = _env_float("SECTOR_RELATIVE_FUND_WEIGHT", 0.5)  # 0=pure absolute, 1=pure sector-percentile

    # --- Reverse DCF ---
    # Institutional reverse DCF style: infer the cash-flow assumptions already
    # embedded in the current market cap, rather than publishing a single target price.
    REVERSE_DCF_ENABLED = _env_bool("REVERSE_DCF_ENABLED", True)
    REVERSE_DCF_FORECAST_YEARS = _env_int("REVERSE_DCF_FORECAST_YEARS", 5)
    REVERSE_DCF_DISCOUNT_RATE = _env_float("REVERSE_DCF_DISCOUNT_RATE", 0.11)          # required equity return for the Yahoo FCF proxy
    REVERSE_DCF_TERMINAL_GROWTH = _env_float("REVERSE_DCF_TERMINAL_GROWTH", 0.04)       # fixed terminal growth for implied FCF CAGR
    REVERSE_DCF_FCF_MARGIN_FALLBACK = _env_float("REVERSE_DCF_FCF_MARGIN_FALLBACK", 0.08)   # used only when FCF is missing but revenue exists
    REVERSE_DCF_MIN_GROWTH = _env_float("REVERSE_DCF_MIN_GROWTH", -0.30)
    REVERSE_DCF_MAX_GROWTH = _env_float("REVERSE_DCF_MAX_GROWTH", 0.60)
    REVERSE_DCF_MIN_TERMINAL_GROWTH = _env_float("REVERSE_DCF_MIN_TERMINAL_GROWTH", -0.05)
    REVERSE_DCF_MAX_TERMINAL_GROWTH = _env_float("REVERSE_DCF_MAX_TERMINAL_GROWTH", 0.09)
    REVERSE_DCF_MIN_VALID_FCF_YIELD = _env_float("REVERSE_DCF_MIN_VALID_FCF_YIELD", 0.005)
    REVERSE_DCF_RANKING_WEIGHT = _env_float("REVERSE_DCF_RANKING_WEIGHT", 0.10)
    CAP_STRONG_BUY_ON_REPORTED_NEGATIVE_FCF = _env_bool(
        "CAP_STRONG_BUY_ON_REPORTED_NEGATIVE_FCF", True
    )
    # Smooth score mapping and neutral band for the single independent
    # value-to-market signal. These replace stacked threshold bonuses.
    REVERSE_DCF_SCORE_LOG_SCALE = _env_float(
        "REVERSE_DCF_SCORE_LOG_SCALE", 1.0
    )
    REVERSE_DCF_NEUTRAL_LOG_BAND = _env_float(
        "REVERSE_DCF_NEUTRAL_LOG_BAND", 0.05
    )

    # --- Earnings transcript sentiment ---
    TRANSCRIPT_SENTIMENT_ENABLED = _env_bool("TRANSCRIPT_SENTIMENT_ENABLED", True)
    # 0.15 -> 0.30 on 2026-10-09, with the outlook score. For 597 calls held
    # 7 Aug - 1 Sep 2026, a point of the tone-and-outlook signal was followed
    # by as much one-month excess return as 3.7 points of the model's score
    # (middle 80% of a bootstrap: 1.6 to 9.9; 2.9 after controlling for the
    # past three months' return). That would support a far larger weight; one
    # results season at one horizon does not, so it is doubled and no more.
    #
    # 0.30 -> 1.0 on 2026-10-15, with the outlook share 0.5 -> 0.85: the outlook
    # 0.15 -> 0.85 of a point per point, tone held at 0.15. Re-ranking every
    # published day from 11 Aug to 9 Sep 2026 (rankings without an outlook,
    # ~2,330 names, ~1,150 with a call on record 7 days before) with the outlook
    # added: next-21-session excess return of the top tenth +1.15% with none,
    # +1.32% at 0.15, +1.68% at 0.9, +1.88% at 1.5; rank correlation 0.083,
    # 0.087, 0.104, 0.110. One month -- two independent periods -- so not the
    # peak of that curve: 1.0 is the most the clamp in `recommendation.py`
    # allows without making the weight more than a share of the score. The
    # outlook's own signal survives the stock's prior three-month run (0.11-0.12
    # in both seasons; `tools.evaluate_outlook_returns`). Re-measure on
    # October's calls once they have a month of returns.
    TRANSCRIPT_SENTIMENT_WEIGHT = _env_float("TRANSCRIPT_SENTIMENT_WEIGHT", 1.0)
    # Model 5.2: transcript evidence moves the score both ways, measured against
    # the median scored call of the run instead of 50. False restores the
    # downside-only policy. Over the April-June 2026 calls the top fifth by
    # score returned +4.6% above the universe in the following three months and
    # the bottom fifth -0.1% (1,169 calls, one results season).
    TRANSCRIPT_TWO_SIDED = _env_bool("TRANSCRIPT_TWO_SIDED", True)
    # Below this many scored calls the run median is not a stable centre, so
    # the adjustment falls back to 50.
    TRANSCRIPT_NEUTRAL_MIN_CALLS = _env_int("TRANSCRIPT_NEUTRAL_MIN_CALLS", 30)
    # The language-model outlook of a call (sentiment/outlook.py: guidance,
    # order book, capacity, demand, margins) takes this share of the transcript
    # weight where the call has one, and tone keeps the rest; a call without an
    # outlook is not evidence until it has one (policy 5.5.0). 0 restores
    # tone-only. Half each, on two
    # results seasons (2,105 calls): over the following month a share of 50-75%
    # ranked returns best in both (rank correlation 0.12-0.13 against 0.06 for
    # tone alone); over three months, measurable only for April-June calls,
    # 0-25% did (0.117 against 0.108 at 50%). Half was inside both. 0.85 since
    # 2026-10-15, with the weight at 1.0, so tone keeps the 0.15 it had and the
    # outlook takes the rest (see TRANSCRIPT_SENTIMENT_WEIGHT).
    TRANSCRIPT_OUTLOOK_ENABLED = _env_bool("TRANSCRIPT_OUTLOOK_ENABLED", True)
    TRANSCRIPT_OUTLOOK_SHARE = _env_float("TRANSCRIPT_OUTLOOK_SHARE", 0.85)
    # Empty reads any model's extraction of the current outlook version.
    TRANSCRIPT_OUTLOOK_MODEL = os.getenv("TRANSCRIPT_OUTLOOK_MODEL", "")
    REQUIRE_TRANSCRIPT_FOR_STRONG_BUY = _env_bool("REQUIRE_TRANSCRIPT_FOR_STRONG_BUY", False)
    TRANSCRIPT_MAX_EVIDENCE_AGE_DAYS = _env_int("TRANSCRIPT_MAX_EVIDENCE_AGE_DAYS", 180)
    TRANSCRIPT_MIN_PRIORITY_SCORE = _env_float("TRANSCRIPT_MIN_PRIORITY_SCORE", 55.0)
    TRANSCRIPT_MAX_PRIORITY_RISK = _env_float("TRANSCRIPT_MAX_PRIORITY_RISK", 60.0)
    TRANSCRIPT_RECENCY_HALF_LIFE_DAYS = _env_float(
        "TRANSCRIPT_RECENCY_HALF_LIFE_DAYS", 90.0
    )
    TRANSCRIPT_CYCLE_TAPER_DAYS = _env_int(
        "TRANSCRIPT_CYCLE_TAPER_DAYS", 20
    )
    TRANSCRIPT_FAIL_ON_ERROR = _env_bool("TRANSCRIPT_FAIL_ON_ERROR", True)
    # Shadow mode: adds evidence columns only and never mutates score/rating.
    RED_FLAG_ENRICHMENT_ENABLED = _env_bool("RED_FLAG_ENRICHMENT_ENABLED", False)
    SUPABASE_URL = os.getenv("SUPABASE_URL", "")
    SUPABASE_SERVICE_ROLE_KEY = os.getenv("SUPABASE_SERVICE_ROLE_KEY", "")
    # Validation runs read cached transcript sentiment but must not mutate it.
    SUPABASE_READ_ONLY = _env_bool("SUPABASE_READ_ONLY", False)
    SUPABASE_TIMEOUT_SECONDS = _env_int("SUPABASE_TIMEOUT_SECONDS", 30)

    # =================================================================
    # Model 5.0 factor architecture (candidate; disabled by default)
    # =================================================================
    # The 4.x core score blends one undifferentiated fundamental block with ten
    # partly-redundant technical components. Model 5.0 separates the economic
    # concepts (quality, growth, value, momentum, risk) and demotes the
    # short-horizon indicators to entry-timing diagnostics. It is gated because
    # it re-ranks the universe: promote it only after the candidate-validation
    # workflow has compared it against the 4.x baseline on identical inputs.
    FACTOR_MODEL_ENABLED = _env_bool("FACTOR_MODEL_ENABLED", False)
    # Model 5.1 weights. Point-in-time validation over four windows -- a bear
    # market (2018-11..2020-06), the main window, the balance-sheet era and a
    # forward slice -- found value positive against the equal-weight universe in
    # every one (+27.4/+43.9/+31.1/+21.4) and quality negative in every one
    # (-1.4/-9.9/-3.7/-17.2), including both windows where quality had real
    # balance-sheet inputs. Ten points move from the block that never worked to
    # the only block that always did. See docs/Review/p0_implementation_plan.md.
    #
    # Model 5.2 weights: value 0.25 -> 0.15, the ten points split equally
    # between growth and momentum. Value alone led the universe through
    # 2018-2024 and has not since: over 2025-10..2026-09 its top 20 returned
    # -1.2% a quarter against the universe, and the 0.15 blend beat the 0.25
    # blend in three of four windows (bear +9.4 vs +9.0, 2025-02..09 +4.0 vs
    # +2.3, last twelve months +4.4 vs +2.1 top-20 3M excess, net). It cost
    # 1.5 points a quarter in 2020-07..2025-01 (+3.9 vs +5.5), and removing
    # value altogether was the worst variant in that window, so this is a
    # reduction and not a removal. Set the three variables to 0.20/0.25/0.25
    # to restore 5.1. See docs/model_methodology.md.
    FACTOR_WEIGHT_QUALITY = _env_float("FACTOR_WEIGHT_QUALITY", 0.25)
    FACTOR_WEIGHT_GROWTH = _env_float("FACTOR_WEIGHT_GROWTH", 0.25)
    FACTOR_WEIGHT_VALUE = _env_float("FACTOR_WEIGHT_VALUE", 0.15)
    FACTOR_WEIGHT_MOMENTUM = _env_float("FACTOR_WEIGHT_MOMENTUM", 0.30)
    FACTOR_WEIGHT_RISK = _env_float("FACTOR_WEIGHT_RISK", 0.05)
    # Exchange announcements as a sixth block (screener/announcements.py): read
    # only with ANNOUNCEMENT_SCORE_ENABLED, and only where the market profile names
    # a source (NSE). Off: the frame carries no signal and the model is the five
    # blocks above, unchanged. Not turned on: the point-in-time study did not
    # clear its bar (docs/Review/p12_announcements_preregistration.md).
    ANNOUNCEMENT_SCORE_ENABLED = _env_bool("ANNOUNCEMENT_SCORE_ENABLED", False)
    FACTOR_WEIGHT_EVENTS = _env_float("FACTOR_WEIGHT_EVENTS", 0.10)
    # Within-block weight override for the growth block, keyed by the input
    # names in screener.factors.GROWTH_FEATURES. `None` means "use the module
    # defaults", so production is unchanged unless this is set deliberately.
    # It exists so the trailing-versus-turning balance can be varied as a
    # declared backtest grid instead of by editing the module constant; see
    # docs/Review/p1_growth_reweight_preregistration.md. Unknown names are
    # rejected rather than silently ignored, and the weights are renormalized
    # so a variant cannot change the block's total influence by accident.
    FACTOR_GROWTH_FEATURE_WEIGHTS = None
    # Model 5.2: share of the growth block carried by the latest reported
    # quarter (revenue and earnings against the same quarter a year earlier).
    # The annual inputs are scaled into the remainder. 0 restores 5.1 exactly.
    # Set as a judgment, then run as a ladder (0 / 0.20 / 0.35 / 0.50) once the
    # quarterly filings were backfilled: rank IC rose in order in all three
    # windows and 0.35 was the best top-20 setting in two. See
    # docs/model_methodology.md for the table and the window that disagreed.
    FACTOR_GROWTH_QUARTER_SHARE = _env_float("FACTOR_GROWTH_QUARTER_SHARE", 0.35)
    # Rank each factor inside its own sector where the sector has enough usable
    # peers. A utility and a software company do not share a normal ROIC, growth
    # rate, or earnings yield, so a single market-wide percentile would encode a
    # sector bet as if it were stock selection.
    FACTOR_SECTOR_NEUTRAL = _env_bool("FACTOR_SECTOR_NEUTRAL", True)
    FACTOR_MIN_SECTOR_PEERS = _env_int("FACTOR_MIN_SECTOR_PEERS", 8)
    # Cross-sectional winsorization before ranking. Ranks are already robust to
    # outliers; this bounds the derived ratios that feed continuous sub-scores.
    FACTOR_WINSOR_LOWER_PCT = _env_float("FACTOR_WINSOR_LOWER_PCT", 0.05)
    FACTOR_WINSOR_UPPER_PCT = _env_float("FACTOR_WINSOR_UPPER_PCT", 0.95)
    # A cheap multiple on a low-quality business is the classic value trap. Cap
    # the value contribution rather than deleting it, so the evidence stays
    # visible in the export.
    FACTOR_VALUE_QUALITY_FLOOR_PCT = _env_float(
        "FACTOR_VALUE_QUALITY_FLOOR_PCT", 30.0
    )
    FACTOR_VALUE_CEILING_WHEN_LOW_QUALITY = _env_float(
        "FACTOR_VALUE_CEILING_WHEN_LOW_QUALITY", 50.0
    )
    # A factor block computed from almost no observed inputs is not evidence.
    # Below this the block is published but shrunk toward neutral 50.
    FACTOR_MIN_BLOCK_COVERAGE = _env_float("FACTOR_MIN_BLOCK_COVERAGE", 0.50)
    # Publish the blended score as its cross-sectional percentile. Averaging
    # five already-uniform percentile blocks concentrates the result around 50,
    # which leaves the 70/60/50/40 rating bands -- calibrated for the 4.x
    # absolute score -- effectively unreachable. Ranking the blend restores
    # them: >=70 is the top 30% of the cross-section. Model 5.0 ratings are
    # therefore relative; the absolute protection is the regime overlay plus the
    # hard trend, quality and liquidity gates.
    FACTOR_SCORE_AS_PERCENTILE = _env_bool("FACTOR_SCORE_AS_PERCENTILE", True)

    # --- Price history depth -------------------------------------------------
    # 12-1 momentum needs ~273 sessions, a rising-MA200 test needs ~220. The
    # legacy 6-month window cannot express either. Features that are defined on
    # a six-month window (6M return/high/low, average turnover) stay pinned to
    # LEGACY_HISTORY_WINDOW_SESSIONS so lengthening this does not silently
    # redefine them.
    PRICE_HISTORY_PERIOD = os.getenv("PRICE_HISTORY_PERIOD", "2y")
    LEGACY_HISTORY_WINDOW_SESSIONS = _env_int(
        "LEGACY_HISTORY_WINDOW_SESSIONS", 126
    )
    MIN_PRICE_SESSIONS_REQUIRED = _env_int("MIN_PRICE_SESSIONS_REQUIRED", 60)

    # --- Benchmark, relative strength and market regime ----------------------
    # Nifty 500 (^CRSLDX) is the broadest liquid total-market proxy Yahoo serves
    # for India; ^NSEI is the fallback when it is unavailable.
    BENCHMARK_INDEX_SYMBOL = os.getenv(
        "BENCHMARK_INDEX_SYMBOL", _PROFILE.benchmark_symbol
    )
    BENCHMARK_INDEX_FALLBACK = os.getenv(
        "BENCHMARK_INDEX_FALLBACK", _PROFILE.benchmark_fallback
    )
    MARKET_REGIME_ENABLED = _env_bool("MARKET_REGIME_ENABLED", True)
    # The regime overlay changes deployment conviction only. It never edits a
    # factor score, so the underlying research rank stays visible in RISK_OFF.
    MARKET_REGIME_MA_SESSIONS = _env_int("MARKET_REGIME_MA_SESSIONS", 200)
    MARKET_REGIME_SLOPE_SESSIONS = _env_int("MARKET_REGIME_SLOPE_SESSIONS", 20)
    MARKET_REGIME_NEUTRAL_BAND_PCT = _env_float(
        "MARKET_REGIME_NEUTRAL_BAND_PCT", 2.0
    )
    # Off from policy 5.4.0. A risk-off index switched STRONG BUY off for
    # every name, so a stock clearing every gate of its own read BUY for as
    # long as the index stayed down. The stock's own trend gates -- the MA200
    # band and slope, confirmed breakdown, the MA50/MA200 stack and positive
    # relative strength -- still bar a name that is falling with the market.
    # Risk-off keeps its BUY momentum floor below.
    REGIME_RISK_OFF_DISABLES_STRONG_BUY = _env_bool(
        "REGIME_RISK_OFF_DISABLES_STRONG_BUY", False
    )
    REGIME_RISK_OFF_MIN_MOMENTUM_PCT = _env_float(
        "REGIME_RISK_OFF_MIN_MOMENTUM_PCT", 90.0
    )
    # Disabled in policy 5.2.0 together with STRONG_BUY_MIN_MOMENTUM_PCT below.
    # Both were momentum *percentile* floors, and a percentile floor is
    # cross-sectional: in a falling market the top 30% by momentum is still the
    # top 30%, so the floor keeps clearing and buys no absolute protection. The
    # gates that do buy it -- the MA200 band and slope, confirmed breakdown, the
    # MA50/MA200 stack, and (until policy 5.4.0) REGIME_RISK_OFF_DISABLES_STRONG_BUY
    # -- were unchanged.
    # Measured in docs/Review/p2_relative_strength_gate_preregistration.md (R4).
    # Restore the previous policy with the env var; no code change needed.
    REGIME_NEUTRAL_MIN_MOMENTUM_PCT_FOR_STRONG_BUY = _env_float(
        "REGIME_NEUTRAL_MIN_MOMENTUM_PCT_FOR_STRONG_BUY", 0.0
    )

    # --- MA200 trend gate with hysteresis ------------------------------------
    # An exact one-rupee boundary makes a stock oscillating around its average
    # flip rating daily. The BUY test therefore uses a tolerance band and the
    # SELL side requires a confirmed, persistent breakdown instead.
    REQUIRE_MA200_TREND_FOR_BUY = _env_bool("REQUIRE_MA200_TREND_FOR_BUY", True)
    BUY_MA200_TOLERANCE = _env_float("BUY_MA200_TOLERANCE", 0.98)
    BUY_MIN_MA200_SLOPE_PCT = _env_float("BUY_MIN_MA200_SLOPE_PCT", 0.0)
    STRONG_BUY_REQUIRE_MA50_ABOVE_MA200 = _env_bool(
        "STRONG_BUY_REQUIRE_MA50_ABOVE_MA200", True
    )
    # Policy 5.3.0: price may sit up to 2% under its MA50 and still count as
    # stacked, mirroring BUY_MA200_TOLERANCE. 1.0 restores the exact boundary.
    STRONG_BUY_MA50_TOLERANCE = _env_float("STRONG_BUY_MA50_TOLERANCE", 0.98)
    STRONG_BUY_MIN_RS_6M = _env_float("STRONG_BUY_MIN_RS_6M", 0.0)
    STRONG_BUY_MIN_RS_12M = _env_float("STRONG_BUY_MIN_RS_12M", 0.0)
    BUY_MIN_RS_6M = _env_float("BUY_MIN_RS_6M", 0.0)
    # Confirmed-breakdown hysteresis for the downgrade side.
    BREAKDOWN_CONFIRM_SESSIONS = _env_int("BREAKDOWN_CONFIRM_SESSIONS", 10)
    # Percentile gates on the factor blocks themselves.
    BUY_MIN_QUALITY_PCT = _env_float("BUY_MIN_QUALITY_PCT", 40.0)
    STRONG_BUY_MIN_QUALITY_PCT = _env_float("STRONG_BUY_MIN_QUALITY_PCT", 70.0)
    STRONG_BUY_MIN_GROWTH_PCT = _env_float("STRONG_BUY_MIN_GROWTH_PCT", 60.0)
    # 70.0 -> 0.0 in policy 5.2.0. See the note on
    # REGIME_NEUTRAL_MIN_MOMENTUM_PCT_FOR_STRONG_BUY above; the quality and
    # growth percentile floors either side of this line are unchanged.
    STRONG_BUY_MIN_MOMENTUM_PCT = _env_float("STRONG_BUY_MIN_MOMENTUM_PCT", 0.0)
    # Model 5.0 tightens the BUY coverage floors the proposal calls out.
    FACTOR_FUNDAMENTAL_MIN_COVERAGE_FOR_BUY = _env_float(
        "FACTOR_FUNDAMENTAL_MIN_COVERAGE_FOR_BUY", 0.70
    )
    FACTOR_TECHNICAL_MIN_COVERAGE_FOR_BUY = _env_float(
        "FACTOR_TECHNICAL_MIN_COVERAGE_FOR_BUY", 0.90
    )
    # Execution liquidity as a BUY requirement, not only an Actionable_Rank
    # overlay. Research_Rating stays uncapped so the research view is preserved.
    REQUIRE_LIQUIDITY_FOR_BUY = _env_bool("REQUIRE_LIQUIDITY_FOR_BUY", True)
    # Gross NPA, net NPA, capital adequacy and solvency are declared as
    # required specialist evidence but NO collector in this repository ever
    # populates them -- Yahoo does not publish them. The practical effect is
    # that every bank, NBFC and insurer is permanently barred from BUY, which
    # silently removes the single largest sector of the Indian market from the
    # actionable universe.
    #
    # Model 5.0 scores financials on the statement evidence that IS reported
    # (return on equity/assets, equity-to-assets, margin, earnings stability),
    # at full coverage. Setting this True accepts that template as sufficient
    # for BUY and keeps the regulatory-evidence requirement for STRONG BUY
    # only. It defaults False so the existing fail-closed behaviour is
    # preserved until this is a deliberate, reviewed decision.
    FACTOR_FINANCIAL_STATEMENT_QUALITY_SUFFICIENT = _env_bool(
        "FACTOR_FINANCIAL_STATEMENT_QUALITY_SUFFICIENT", False
    )
    # Rank capped candidates by eligibility class then research score, instead
    # of letting every gate failure collapse onto an identical 59.99.
    # The rating cap stays ON. It was briefly removed during 5.1 on the strength
    # of the ranking result, which does not extend to it: the backtest buys the
    # top 20 regardless of rating, so it never measured a rating at all.
    #
    # Research_Score is a cross-sectional percentile, so >=70 is "top 30% of
    # today's universe" by construction and roughly 30% of any universe clears
    # STRONG BUY in any market. The gates are the only absolute check standing
    # between that and "top 30% of a collapsing market" -- see the comment above
    # FACTOR_SCORE_AS_PERCENTILE in screener/factors.py. Without the cap, a
    # simulated risk-off universe below a falling MA200 published exactly the
    # same rating distribution as a bull market: 60 STRONG BUY of 200 either way.
    #
    # The information the cap used to destroy is recovered by ranking on
    # research merit instead (RANK_BY_ELIGIBILITY_CLASS below), which is the
    # change the evidence actually supports.
    APPLY_RATING_CAP = _env_bool("APPLY_RATING_CAP", True)

    # False since Model 5.1: ranking eligibility-first cost 5-16 CAGR points in
    # every validation window where the gates bound, and changed nothing in the
    # drawdown window (all names capped => constant sort key). Gates are still
    # computed and published; they rate and label, they no longer rank.
    RANK_BY_ELIGIBILITY_CLASS = _env_bool("RANK_BY_ELIGIBILITY_CLASS", False)

    # --- Entry timing (screener/stage.py) ------------------------------------
    # Stage, RS rating and Entry_State are published as display-only evidence
    # under the factor model. A non-zero TIMING_WEIGHT additionally publishes
    #   Action_Rank on (1 - w) * Research_Score + w * Timing_Score
    # beside Investment_Rank, which it never replaces. It stays 0: the
    # pre-registered grid in docs/Review/p3_stage_timing_preregistration.md
    # refuted every weight from 0.10 to 0.40 (net CAGR lower in every main
    # window, monotonically worse with weight, turnover up to double). The knob
    # remains so the result can be re-tested, not so it can be tuned.
    STAGE_TIMING_ENABLED = _env_bool("STAGE_TIMING_ENABLED", True)
    TIMING_WEIGHT = _env_float("TIMING_WEIGHT", 0.0)

    # --- Financial-statement collection (Model 5.0 inputs) -------------------
    # Yahoo's quote metadata has no total assets, EBIT, gross profit, cash flow
    # history, or multi-year series, and it omits ROE/ROA outright for part of
    # the universe. Quality, growth and accrual evidence therefore require the
    # annual statements. They restate quarterly at most, so the cache TTL is
    # long and the steady-state fetch cost is near zero.
    STATEMENT_COLLECTION_ENABLED = _env_bool("STATEMENT_COLLECTION_ENABLED", True)
    STATEMENT_CACHE_MAX_AGE_DAYS = _env_int("STATEMENT_CACHE_MAX_AGE_DAYS", 90)
    STATEMENT_FETCH_MAX_SYMBOLS_PER_RUN = _env_int(
        "STATEMENT_FETCH_MAX_SYMBOLS_PER_RUN", 2500
    )
    # Model 5 computes cross-sectional percentiles. Publishing a universe with
    # statement evidence for only the first cache tranche would therefore make
    # data availability, rather than the model, decide who can rank. Fail the
    # run before scoring or any side effects unless nearly the whole research
    # universe has usable statement records.
    FACTOR_MIN_STATEMENT_UNIVERSE_COVERAGE = _env_float(
        "FACTOR_MIN_STATEMENT_UNIVERSE_COVERAGE", 0.95
    )
    STATEMENT_REQUESTS_PER_MINUTE = _env_int("STATEMENT_REQUESTS_PER_MINUTE", 40)
    # Where annual statements come from. "yahoo" is the only source for NSE.
    # "edgar" reads US filers' own XBRL filings from the SEC first and asks
    # Yahoo only for what EDGAR cannot serve (screener/edgar.py). SEC requires
    # every client to name a contact in its User-Agent, so EDGAR is not used
    # unless SEC_USER_AGENT is set.
    STATEMENT_SOURCE = os.getenv("STATEMENT_SOURCE", "yahoo").strip().lower()
    SEC_USER_AGENT = os.getenv("SEC_USER_AGENT", "").strip()
    STATEMENT_MIN_YEARS_FOR_CAGR = _env_int("STATEMENT_MIN_YEARS_FOR_CAGR", 4)

    # Measure latest-quarter growth (Revenue_Growth, Earnings_Growth) from the
    # exchange's results filings where the market has an index of them (see
    # screener/quarterly_results.py), with the vendor's figures for whatever
    # the filings cannot serve. The filings are read from the quarterly_filings
    # table (workers/quarterly_filings.py), so this needs SUPABASE_URL too.
    # Off unless a workflow opts in, so an unset environment behaves exactly
    # as before and no test reaches the store.
    QUARTERLY_RESULTS_FILINGS_ENABLED = _env_bool(
        "QUARTERLY_RESULTS_FILINGS_ENABLED", False
    )
    # The latest filed quarter must have ended within this many days to count
    # as current: the value the quarter inputs were backtested under.
    QUARTERLY_RESULTS_MAX_AGE_DAYS = _env_int("QUARTERLY_RESULTS_MAX_AGE_DAYS", 200)

    # A snapshot score is not a backtest. Measure the realized return after a
    # fixed holding period before making any claim about rating performance.
    BACKTEST_HORIZON_DAYS = _env_int("BACKTEST_HORIZON_DAYS", 30)
    BACKTEST_WRITES_ENABLED = _env_bool("BACKTEST_WRITES_ENABLED", True)
    RUN_MANIFEST_ENABLED = _env_bool("RUN_MANIFEST_ENABLED", True)

    OUTPUT_DIR = Path(os.getenv("OUTPUT_DIR", "reports_advanced"))
    YFINANCE_CACHE_DIR = Path(os.getenv("YFINANCE_CACHE_DIR", str(OUTPUT_DIR / "yfinance_cache")))

def load_local_config(config_class, config_path):
    if not config_path.exists():
        logger.info('No config_local.py found; using default Config values')
        return
    spec = importlib.util.spec_from_file_location('config_local', config_path)
    config_local = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(config_local)
    for key in dir(config_local):
        if not key.startswith('__') and not callable(getattr(config_local, key)) and hasattr(config_class, key):
            value = getattr(config_local, key)
            if key in {"OUTPUT_DIR", "YFINANCE_CACHE_DIR"}:
                value = Path(value)
            setattr(config_class, key, value)
    logger.info('Loaded settings from config_local.py')

def configure_runtime_cache(config):
    """Prepare persistent cache folders for price/fundamental data and yfinance metadata."""
    try:
        config.OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
        config.YFINANCE_CACHE_DIR.mkdir(parents=True, exist_ok=True)
        if hasattr(yf, "set_tz_cache_location"):
            yf.set_tz_cache_location(str(config.YFINANCE_CACHE_DIR))
        logger.info(
            f"Cache directories ready: OUTPUT_DIR={config.OUTPUT_DIR}, "
            f"YFINANCE_CACHE_DIR={config.YFINANCE_CACHE_DIR}"
        )
    except Exception as e:
        logger.warning(f"Cache directory setup failed: {e}")
