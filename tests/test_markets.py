import importlib
import os
import unittest
from types import SimpleNamespace
from unittest import mock

from screener import runtime
from screener.markets import (
    MARKETS,
    NSE,
    US,
    active_profile,
    bare_symbol,
    normalize_market,
    resolve,
    ticker_for,
)


class MarketResolutionTests(unittest.TestCase):
    def test_default_market_is_nse(self):
        self.assertEqual(normalize_market(None), NSE)
        self.assertEqual(normalize_market("  "), NSE)
        self.assertEqual(resolve(None).code, NSE)

    def test_market_code_is_case_and_space_insensitive(self):
        self.assertEqual(resolve(" us ").code, US)
        self.assertEqual(resolve("nse").code, NSE)

    def test_unknown_market_raises_rather_than_defaulting(self):
        """A typo must stop the run, not silently publish under the wrong market."""
        with self.assertRaises(ValueError) as caught:
            resolve("LSE")
        self.assertIn("LSE", str(caught.exception))
        self.assertIn("NSE", str(caught.exception))

    def test_config_market_wins_over_environment(self):
        config = SimpleNamespace(MARKET="US")
        with mock.patch.dict(os.environ, {"MARKET": "NSE"}):
            self.assertEqual(active_profile(config).code, US)

    def test_stub_config_without_market_falls_back_to_nse(self):
        """The suite is full of SimpleNamespace configs predating this module."""
        with mock.patch.dict(os.environ, {}, clear=True):
            self.assertEqual(active_profile(SimpleNamespace()).code, NSE)
            self.assertEqual(active_profile(None).code, NSE)


class TickerTranslationTests(unittest.TestCase):
    def test_nse_symbols_take_the_yfinance_suffix(self):
        profile = resolve(NSE)
        self.assertEqual(ticker_for("reliance", profile), "RELIANCE.NS")
        self.assertEqual(bare_symbol("RELIANCE.NS", profile), "RELIANCE")

    def test_us_symbols_are_already_vendor_tickers(self):
        profile = resolve(US)
        self.assertEqual(ticker_for("aapl", profile), "AAPL")
        self.assertEqual(bare_symbol("AAPL", profile), "AAPL")

    def test_bare_symbol_tolerates_an_already_bare_input(self):
        profile = resolve(NSE)
        self.assertEqual(bare_symbol("RELIANCE", profile), "RELIANCE")

    def test_suffix_is_only_stripped_from_the_end(self):
        """A symbol that merely contains the suffix text keeps it."""
        profile = resolve(NSE)
        self.assertEqual(bare_symbol("NSAMPLE", profile), "NSAMPLE")


class ProfileContentTests(unittest.TestCase):
    def test_every_profile_is_self_consistent(self):
        for code, profile in MARKETS.items():
            with self.subTest(market=code):
                self.assertEqual(profile.code, code)
                self.assertTrue(profile.benchmark_symbol)
                self.assertTrue(profile.timezone)
                self.assertTrue(profile.fallback_symbols)
                self.assertTrue(profile.safety_net_symbols)

    def test_us_has_no_impact_cost_provider(self):
        """NSE's monthly impact-cost file has no US equivalent."""
        self.assertIsNone(resolve(US).liquidity_provider)
        self.assertEqual(resolve(NSE).liquidity_provider, "nse_impact_cost")

    def test_nse_defaults_are_unchanged_by_the_market_refactor(self):
        """The regression that matters: an unset MARKET screens NSE as before."""
        profile = resolve(NSE)
        self.assertEqual(profile.timezone, "Asia/Kolkata")
        self.assertEqual(profile.bar_complete_after, "16:15")
        self.assertEqual(profile.benchmark_symbol, "^CRSLDX")
        self.assertEqual(profile.benchmark_fallback, "^NSEI")
        self.assertEqual(profile.ticker_suffix, ".NS")


# Every environment variable a MarketProfile stands in for. The profile only
# supplies defaults, so any of these being set in the environment overrides it
# -- which is the design, and also exactly why a test of the *defaults* has to
# clear them. Both scheduled workflows set several at job level, and they leak
# into the regression-test step: the US workflow's America/New_York timezone
# failed this test on its first two runs.
PROFILE_OVERRIDES = (
    "MARKET",
    "ANALYSIS_TIMEZONE",
    "MARKET_BAR_COMPLETE_AFTER_IST",
    "BENCHMARK_INDEX_SYMBOL",
    "BENCHMARK_INDEX_FALLBACK",
    "CUSTOM_WATCHLIST",
    "US_UNIVERSE_SOURCE",
    "NSE_UNIVERSE_SOURCE",
    "LIQUIDITY_GRADE_LIQUID_TURNOVER_INR",
    "LIQUIDITY_GRADE_LESS_LIQUID_TURNOVER_INR",
)


def config_with_env_cleared(*extra_names):
    """Return a Config class evaluated with no profile overrides in the env.

    ``extra_names`` clears further variables for a test of some other default,
    e.g. a feature flag one workflow switches on at job level.

    Config's attributes are read from the environment when the class body runs,
    at import, so clearing the environment afterwards changes nothing. The
    module is reloaded inside the cleared environment instead, then reloaded
    again outside it so every later test sees the Config the process started
    with. The runtime module has no import-time side effects -- only imports and
    definitions -- so the reload is safe.
    """
    cleared = set(PROFILE_OVERRIDES) | set(extra_names)
    scrubbed = {k: v for k, v in os.environ.items() if k not in cleared}
    try:
        with mock.patch.dict(os.environ, scrubbed, clear=True):
            return importlib.reload(runtime).Config
    finally:
        importlib.reload(runtime)


class DashboardIndexTickerTests(unittest.TestCase):
    """dashboard/lib/indices.mjs reads index candles from Yahoo for these tickers."""

    def dashboard_tickers(self, market):
        import re
        from pathlib import Path

        source = (Path(__file__).resolve().parents[1] / "dashboard" / "lib" / "indices.mjs").read_text()
        block = re.search(rf"\b{market}: \{{(.*?)\}}", source, re.S).group(1)
        return dict(re.findall(r'"([^"]+)": "([^"]+)"', block))

    def profile_tickers(self, market):
        profile = resolve(market)
        quoted = {label.upper(): ticker for ticker, label in profile.headline_indices}
        quoted.update({index.label.upper(): index.quote_symbol for index in profile.live_indices if index.quote_symbol})
        return quoted

    def test_us_candles_are_the_tickers_the_profile_quotes(self):
        self.assertEqual(self.dashboard_tickers("US"), self.profile_tickers("US"))

    def test_nse_candles_include_every_ticker_the_profile_quotes(self):
        dashboard = self.dashboard_tickers("NSE")
        for label, ticker in self.profile_tickers("NSE").items():
            self.assertEqual(dashboard.get(label), ticker, label)


class ConfigDefaultTests(unittest.TestCase):
    """With no overrides in the environment, Config must read as NSE.

    Asserted against a Config built with the overrides cleared rather than the
    one imported at module load: the latter reflects whatever environment the
    suite happens to run in, and CI, the NSE workflow and the US workflow all
    run it in a different one.
    """

    def test_config_defaults_match_the_nse_profile(self):
        Config = config_with_env_cleared()
        profile = resolve(NSE)
        self.assertEqual(Config.MARKET, NSE)
        self.assertEqual(Config.ANALYSIS_TIMEZONE, profile.timezone)
        self.assertEqual(
            Config.MARKET_BAR_COMPLETE_AFTER_IST, profile.bar_complete_after
        )
        self.assertEqual(Config.BENCHMARK_INDEX_SYMBOL, profile.benchmark_symbol)
        self.assertEqual(Config.BENCHMARK_INDEX_FALLBACK, profile.benchmark_fallback)
        self.assertEqual(Config.MARKET_CURRENCY, "INR")
        self.assertEqual(list(Config.CUSTOM_WATCHLIST), list(profile.fallback_symbols))
        # NSE grades by its own impact-cost groups: no turnover grade.
        self.assertIsNone(Config.LIQUIDITY_GRADE_LIQUID_TURNOVER_INR)
        self.assertIsNone(Config.LIQUIDITY_GRADE_LESS_LIQUID_TURNOVER_INR)

    def test_us_grades_liquidity_by_turnover_in_dollars(self):
        scrubbed = {k: v for k, v in os.environ.items() if k not in PROFILE_OVERRIDES}
        try:
            with mock.patch.dict(os.environ, {**scrubbed, "MARKET": US}, clear=True):
                Config = importlib.reload(runtime).Config
        finally:
            importlib.reload(runtime)
        self.assertEqual(Config.LIQUIDITY_GRADE_LIQUID_TURNOVER_INR, 20_000_000.0)
        self.assertEqual(Config.LIQUIDITY_GRADE_LESS_LIQUID_TURNOVER_INR, 5_000_000.0)

    def test_an_explicit_environment_still_overrides_the_profile(self):
        """The other half of the contract: defaults only, never a hard value."""
        scrubbed = {k: v for k, v in os.environ.items() if k not in PROFILE_OVERRIDES}
        scrubbed["ANALYSIS_TIMEZONE"] = "Europe/London"
        try:
            with mock.patch.dict(os.environ, scrubbed, clear=True):
                Config = importlib.reload(runtime).Config
        finally:
            importlib.reload(runtime)
        self.assertEqual(Config.ANALYSIS_TIMEZONE, "Europe/London")
        self.assertEqual(Config.MARKET, NSE)


if __name__ == "__main__":
    unittest.main()


class NewListingsWorkerTests(unittest.TestCase):
    def test_only_nse_shows_young_listings_through_its_own_worker(self):
        from screener.markets import resolve

        self.assertTrue(resolve("NSE").new_listings_worker)
        self.assertFalse(resolve("US").new_listings_worker)
