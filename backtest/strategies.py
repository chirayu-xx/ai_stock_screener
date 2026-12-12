"""Price-only strategies and benchmarks for the Phase A milestone.

These exist to answer `p0.md` §7E -- *is Model 5.0 primarily a momentum strategy
with fundamental decoration?* -- before any point-in-time fundamental data is
available. The momentum and risk blocks need only price history, and the
equal-weight eligible-universe benchmark needs only the universe, so both come
straight from the bhavcopy archive.

The momentum weights are the production weights from
`screener.factors.MOMENTUM_FEATURES`, with one documented omission:
``RS_Sector_6M_Pct`` (weight 0.20) requires sector classification, which the
bhavcopy does not carry. The remaining four inputs are renormalised over the 0.80
that is left. A momentum-only result from this module is therefore *not* the
production momentum block exactly -- it is that block without its sector-relative
term, and any comparison must say so.

Scoring reuses `screener.factors._block_score` rather than reimplementing the
composite. It is private by naming convention, but copying the coverage-shrinkage
arithmetic here would let the two drift apart, and a divergence between the
ablation's scorer and production's would silently become part of every comparison.
Reusing it means the only difference between a run here and the production block
is the input set, which is the thing being tested.

Note that the production percentile is a pure rank transform with no
winsorization: `FACTOR_WINSOR_LOWER_PCT` / `FACTOR_WINSOR_UPPER_PCT` exist in
config but are read by nothing. Rank transforms bound outlier influence anyway, so
nothing here compensates for their absence.
"""

from __future__ import annotations

import copy
import logging

import numpy as np
import pandas as pd

logger = logging.getLogger(__name__)

# (column, weight, higher_is_better) -- production MOMENTUM_FEATURES minus the
# sector-relative term, renormalised over the surviving 0.80.
MOMENTUM_PRICE_FEATURES = (
    ("RiskAdj_Momentum_12_1", 0.30 / 0.80, True),
    ("RiskAdj_Momentum_6_1", 0.25 / 0.80, True),
    ("RS_Market_6M_Pct", 0.15 / 0.80, True),
    ("Trend_Quality_R2", 0.10 / 0.80, True),
)

# Production RISK_FEATURES minus Trading_Frequency_60D's exact definition, which
# is approximated here by Trading_Frequency from the archive.
RISK_PRICE_FEATURES = (
    ("Volatility_Ann_Pct", 0.25, False),
    ("Max_Drawdown_1Y_Pct", 0.20, True),
    ("Trading_Frequency", 0.20, True),
    ("Downside_Deviation_Pct", 0.15, False),
    ("Gap_Risk_Pct", 0.10, False),
    ("Return_Concentration_1Y", 0.10, False),
)


def weighted_block(frame, features, *, min_coverage=0.50, min_group=8, groups=None):
    """Coverage-shrunk weighted percentile composite, via the production scorer.

    Delegates to `screener.factors._block_score`, which applies the production
    rule that absence lowers confidence rather than asserting the worst: a missing
    input leaves both the numerator and the denominator, and the block is then
    shrunk toward neutral 50 by its own coverage.

    ``groups`` is None by default because the bhavcopy archive carries no sector
    classification. Production ranks inside sector; these price-only ablations
    rank market-wide. That is a real difference and is stated in the run report
    rather than hidden.
    """
    from screener.factors import _block_score

    score, coverage, _sufficient, _percentiles = _block_score(
        frame,
        features,
        groups,
        min_group=int(min_group),
        min_coverage=float(min_coverage),
    )
    return score, coverage


def attach_market_relative(frame, *, benchmark_return_6m=None,
                           benchmark_return_12m=None):
    """Market-relative 6-month strength.

    The benchmark is the equal-weight median of the cross-section itself rather
    than an index, because the eligible universe *is* the comparison the model
    makes. Using an index would fold a size bet into a momentum measurement.
    """
    working = frame.copy()

    def column(name):
        # ``frame.get`` returns None for an absent column, and pd.to_numeric on
        # None yields a scalar NaN rather than a Series -- which then blows up
        # on ``.notna()``. An absent input must produce an all-NaN column so the
        # gate reading it fails on absence instead of crashing.
        values = working.get(name)
        if values is None:
            return pd.Series(np.nan, index=working.index, dtype=float)
        return pd.to_numeric(values, errors="coerce")

    six_month = column("Momentum_6_1_Pct")
    reference = (
        float(benchmark_return_6m)
        if benchmark_return_6m is not None
        else float(six_month.median())
        if six_month.notna().any()
        else np.nan
    )
    working["RS_Market_6M_Pct"] = six_month - reference

    # The STRONG BUY gate reads a 12-month relative strength on the same basis.
    twelve_month = column("Pct_Change_12M")
    reference_12m = (
        float(benchmark_return_12m)
        if benchmark_return_12m is not None
        else float(twelve_month.median())
        if twelve_month.notna().any()
        else np.nan
    )
    working["RS_Market_12M_Pct"] = twelve_month - reference_12m
    return working


class Strategy:
    """A named scoring rule over a point-in-time cross-section.

    ``score`` may accept a ``shared`` mapping of work already done for this
    cross-section. The runner scores Model 5.0 once per rebalance and passes it
    through, so the five block-level ablations read from that result instead of
    recomputing the whole factor model five more times.
    """

    name = "abstract"
    #: Whether this strategy reads ``shared["model_5"]``.
    needs_model5 = False

    def score(self, frame, shared=None):  # pragma: no cover - interface
        raise NotImplementedError


class MomentumOnly(Strategy):
    """Production momentum block minus its sector-relative term."""

    name = "momentum_only"

    def score(self, frame, shared=None):
        working = attach_market_relative(frame)
        score, coverage = weighted_block(working, MOMENTUM_PRICE_FEATURES)
        working["Score"] = score
        working["Score_Coverage"] = coverage
        return working


class RiskOnly(Strategy):
    """Production risk block, price-derived inputs only."""

    name = "risk_only"

    def score(self, frame, shared=None):
        working = frame.copy()
        score, coverage = weighted_block(working, RISK_PRICE_FEATURES)
        working["Score"] = score
        working["Score_Coverage"] = coverage
        return working


class MomentumRiskBlend(Strategy):
    """Momentum and risk at their production relative weights (25 vs 5).

    The closest price-only approximation of Model 5.0 available before the
    fundamental blocks land. It is not Model 5.0 and must not be reported as it --
    quality, growth and value together carry 70% of the production score.
    """

    name = "momentum_risk_blend"

    def score(self, frame, shared=None):
        working = attach_market_relative(frame)
        momentum, momentum_coverage = weighted_block(working, MOMENTUM_PRICE_FEATURES)
        risk, risk_coverage = weighted_block(working, RISK_PRICE_FEATURES)
        weights = {"momentum": 0.25, "risk": 0.05}
        total = sum(weights.values())
        numerator = momentum.fillna(50.0) * weights["momentum"] + risk.fillna(
            50.0
        ) * weights["risk"]
        working["Score"] = numerator / total
        working["Momentum_Score"] = momentum
        working["Risk_Score"] = risk
        working["Score_Coverage"] = (momentum_coverage + risk_coverage) / 2.0
        return working


class EqualWeightUniverse(Strategy):
    """The benchmark from `p0.md` §7B: every eligible name, equally weighted.

    Scores every security identically, so a portfolio drawn from it is the
    universe average. This controls for the size and breadth exposure that a
    small-cap-heavy strategy would otherwise be credited with.
    """

    name = "equal_weight_universe"

    def score(self, frame, shared=None):
        working = frame.copy()
        working["Score"] = 50.0
        working["Score_Coverage"] = 1.0
        return working


class RandomRanking(Strategy):
    """A seeded random score -- the null hypothesis, made explicit.

    Not in `p0.md`, but worth running: it calibrates what a rank IC of "about
    zero" actually looks like on this universe and horizon, so a small positive
    IC can be judged against a measured null rather than an assumed one.
    """

    name = "random_ranking"

    def __init__(self, seed=7):
        self.seed = int(seed)

    def score(self, frame, shared=None):
        import hashlib

        working = frame.copy()
        # Seeded per signal date so the null varies across dates -- one seed for
        # the whole run would impose the same ordering every month and create
        # artificial serial correlation in a benchmark that must have none.
        #
        # The digest is blake2b rather than the builtin hash(): Python randomises
        # string hashing per process, so hash() gave a different null on every
        # invocation. The measured "no signal" baseline has to be reproducible or
        # it cannot calibrate anything.
        signal = str(working.get("Signal_Date", pd.Series(["x"])).iloc[0])
        digest = hashlib.blake2b(
            f"{self.seed}:{signal}".encode(), digest_size=8
        ).digest()
        generator = np.random.default_rng(int.from_bytes(digest, "big") % (2**32))
        working["Score"] = generator.uniform(0, 100, len(working))
        working["Score_Coverage"] = 1.0
        return working


def _model5_result(frame, shared):
    """The shared Model 5.0 scoring for this cross-section, computing it only if
    the runner did not already."""
    if shared is not None and "model_5" in shared:
        return shared["model_5"].copy()
    return Model5().score(frame)


class Model5(Strategy):
    """The production Model 5.0 score, run on point-in-time evidence.

    Delegates to `screener.factors.FactorModel` unchanged. That is the whole
    point of the exercise -- a reimplementation would be testing a lookalike, and
    the only defensible answer to "does Model 5.0 predict returns" comes from
    running the object that makes the production decision.

    Two documented departures from the production configuration, both forced by
    what the archive carries rather than chosen:

    * **Ranking is market-wide, not sector-neutral.** The bhavcopy has no sector
      classification, and the obvious substitute -- today's sector map from the
      production fundamental cache -- exists only for companies still listed
      today. Joining it would quietly reintroduce the survivorship bias the whole
      archive was built to remove, since delisted names would fall into an
      "Unknown" bucket and be ranked against each other. Ranking market-wide is
      a real methodological difference and is stated, not hidden.
    * **The DCF block is disabled.** It needs free cash flow, and the filings
      carry operating cash flow with no capital expenditure. Its weight is
      redistributed by the block's own coverage machinery rather than being
      filled with a guess.
    """

    name = "model_5"
    produces_model5 = True

    def __init__(self, config=None):
        self.config = config or self._default_config()

    @staticmethod
    def _default_config():
        from screener.runtime import Config

        class BacktestConfig:
            pass

        config = BacktestConfig()
        for attribute in dir(Config):
            if attribute.startswith("FACTOR_"):
                setattr(config, attribute, getattr(Config, attribute))
        # See the class docstring: no point-in-time sector map exists that does
        # not smuggle survivorship back in.
        config.FACTOR_SECTOR_NEUTRAL = False
        return config

    def score(self, frame, shared=None):
        from screener.factors import FactorModel

        working = attach_market_relative(frame)
        working = self._prepare(working)
        # FactorModel recomputes RS_Market_6M/12M from market_context and
        # overwrites whatever the caller attached. Passing no context left both
        # terms NaN for every security, silently deleting 15% of the momentum
        # block (and 20% more via the absent sector map) from every model_5
        # result. The benchmark is the cross-sectional median, the same basis
        # attach_market_relative uses -- the eligible universe is the comparison
        # the model makes, and an index would fold a size bet into it.
        scored = FactorModel(self.config).score(
            working, market_context=self._market_context(working)
        )
        scored["Score"] = scored["Research_Score"]
        scored["Score_Coverage"] = scored[
            ["Quality_Coverage", "Growth_Coverage", "Value_Coverage",
             "Momentum_Coverage", "Risk_Coverage"]
        ].mean(axis=1)
        return scored

    @staticmethod
    def _market_context(frame):
        context = {}
        for horizon, column in (("6M", "Pct_Change_6M"), ("12M", "Pct_Change_12M")):
            values = pd.to_numeric(frame.get(column), errors="coerce")
            if values is not None and getattr(values, "notna", lambda: None)() is not None:
                median = float(values.median()) if values.notna().any() else np.nan
            else:
                median = np.nan
            context[f"Benchmark_Return_{horizon}_Pct"] = median
        return context

    @staticmethod
    def _prepare(frame):
        """Supply the columns FactorModel expects but the archive cannot."""
        working = frame.copy()
        if "Sector" not in working:
            working["Sector"] = "Unknown"
        if "Fundamental_Model" not in working:
            # Every row scored on the generic template. The specialist bank and
            # NBFC templates need regulatory line items the results XBRL does not
            # carry, so routing financials there would score them on absence.
            working["Fundamental_Model"] = "Generic Fundamental Model"
        for column, default in (
            ("DCF_Blend_Eligible", False),
            ("DCF_Valuation_Score", np.nan),
            ("Trading_Frequency_60D", np.nan),
        ):
            if column not in working:
                working[column] = default
        if "DCF_Status" not in working:
            working["DCF_Status"] = "unavailable: no capex in the filing feed"
        # The production risk block reads Trading_Frequency_60D; the archive
        # computes the same quantity under a shorter name.
        if "Trading_Frequency" in working:
            working["Trading_Frequency_60D"] = working["Trading_Frequency_60D"].fillna(
                working["Trading_Frequency"]
            )
        return working


class Model5Gated(Strategy):
    """Model 5.0 ranked the way the dashboard ranks it -- gates included.

    Every other strategy here ranks on `Research_Score` alone. Production does
    not: `screener.recommendation` caps names that fail an eligibility gate and
    sorts `Eligibility_Class` first, `Research_Score` second. So the published
    top-20 is drawn from the gated ordering, and comparing this against
    `model_5` is the only way to learn whether the gates earn their place or
    merely cost return.

    The score published here is a rank surrogate, not a rating: eligible names
    keep their research score, and each failing class is pushed strictly below
    every better class. Ranking on the *capped* score directly would sort a
    column that is constant within a class -- the exact failure mode the
    production code comments on -- so the class offset preserves research order
    inside each band while eligibility still dominates across bands.

    See `backtest.gates` for which production gates are reproduced and which the
    archive cannot support.
    """

    name = "model_5_gated"
    needs_model5 = True

    #: Width of one eligibility band. Scores are 0-100, so a 1000-point step
    #: cannot be closed by any research-score difference.
    CLASS_OFFSET = 1000.0

    def __init__(self, config=None):
        from .gates import GateConfig

        self.config = config or GateConfig.from_runtime()

    def score(self, frame, shared=None):
        from .gates import apply_gates

        scored = _model5_result(frame, shared)
        regime = (shared or {}).get("market_regime")
        gated = apply_gates(scored, self.config, regime=regime)

        research = pd.to_numeric(gated["Score"], errors="coerce").fillna(0.0)
        klass = pd.to_numeric(gated["Eligibility_Class"], errors="coerce").fillna(3)
        gated["Score"] = research - klass * self.CLASS_OFFSET
        return gated


class QualityOnly(Strategy):
    """Model 5.0's quality block alone -- `p0.md` §7D."""

    name = "quality_only"

    needs_model5 = True

    def score(self, frame, shared=None):
        scored = _model5_result(frame, shared)
        scored["Score"] = scored["Quality_Score"]
        scored["Score_Coverage"] = scored["Quality_Coverage"]
        return scored


class GrowthOnly(Strategy):
    """Model 5.0's growth block alone -- `p0.md` §7 strategy 5."""

    name = "growth_only"

    needs_model5 = True

    def score(self, frame, shared=None):
        scored = _model5_result(frame, shared)
        scored["Score"] = scored["Growth_Score"]
        scored["Score_Coverage"] = scored["Growth_Coverage"]
        return scored


class ValueOnly(Strategy):
    """Model 5.0's value block alone -- `p0.md` §7F."""

    name = "value_only"

    needs_model5 = True

    def score(self, frame, shared=None):
        scored = _model5_result(frame, shared)
        scored["Score"] = scored["Value_Score"]
        scored["Score_Coverage"] = scored["Value_Coverage"]
        return scored


class SimpleQualityMomentum(Strategy):
    """The 50/50 challenger from `p0.md` §7G.

    Deliberately simple, and the most important comparison in the matrix: if a
    two-block average matches the full model, the extra complexity has not earned
    its place.
    """

    name = "simple_quality_momentum"

    needs_model5 = True

    def score(self, frame, shared=None):
        scored = _model5_result(frame, shared)
        quality = pd.to_numeric(scored["Quality_Score"], errors="coerce")
        momentum = pd.to_numeric(scored["Momentum_Score"], errors="coerce")
        scored["Score"] = 0.5 * quality.fillna(50.0) + 0.5 * momentum.fillna(50.0)
        scored["Score_Coverage"] = (
            scored["Quality_Coverage"] + scored["Momentum_Coverage"]
        ) / 2.0
        return scored


class Model5GrowthVariant(Model5):
    """Model 5.1 with the growth block's inputs reweighted.

    Everything else -- block weights, the other four blocks, the percentile
    re-rank, the market-relative context -- is the production object. The only
    difference is the trailing-versus-turning balance inside the growth block,
    supplied as a declared weight map.

    These exist to run the pre-registered ladder in
    `docs/Review/p1_growth_reweight_preregistration.md`. They are not
    production candidates on their own; promotion requires the decision rule
    recorded there, and that rule keeps the production default at G0 even on a
    clean win, pending live out-of-sample evidence.
    """

    produces_model5 = False

    def __init__(self, name, weights, config=None):
        super().__init__(config=config)
        self.name = name
        # Copy, so sibling variants in the same run cannot share a config
        # object and overwrite each other's weights.
        self.config = copy.copy(self.config)
        self.config.FACTOR_GROWTH_FEATURE_WEIGHTS = dict(weights)


# The pre-registered ladder: trailing-heavy to turning-heavy, one step at a
# time. G0 is the production baseline and is already covered by `model_5`, so
# it is not duplicated here.
GROWTH_REWEIGHT_GRID = {
    "g1_minimal_swap": {
        "Revenue_CAGR_3Y": 0.25,
        "EPS_CAGR_3Y": 0.15,
        "Revenue_Acceleration": 0.15,
        "EPS_Acceleration": 0.20,
        "Margin_Direction": 0.15,
        "Cash_Conversion": 0.10,
    },
    "g2_decel_tilted": {
        "Revenue_CAGR_3Y": 0.20,
        "EPS_CAGR_3Y": 0.15,
        "Revenue_Acceleration": 0.20,
        "EPS_Acceleration": 0.20,
        "Margin_Direction": 0.15,
        "Cash_Conversion": 0.10,
    },
    "g3_turning_dominant": {
        "Revenue_CAGR_3Y": 0.15,
        "EPS_CAGR_3Y": 0.10,
        "Revenue_Acceleration": 0.25,
        "EPS_Acceleration": 0.25,
        "Margin_Direction": 0.15,
        "Cash_Conversion": 0.10,
    },
}


def growth_reweight_strategies():
    """The declared ladder as strategy objects, in declared order."""
    return tuple(
        Model5GrowthVariant(f"model_5_{name}", weights)
        for name, weights in GROWTH_REWEIGHT_GRID.items()
    )


class Model5BlockWeightVariant(Model5):
    """Model 5.1 with the five block weights replaced by a declared set.

    Everything inside each block is the production object; only the blend
    changes. For the value-weight ladder below.
    """

    produces_model5 = False

    def __init__(self, name, weights, config=None):
        super().__init__(config=config)
        self.name = name
        self.config = copy.copy(self.config)
        for block, weight in weights.items():
            key = f"FACTOR_WEIGHT_{block.upper()}"
            if not hasattr(self.config, key):
                raise ValueError(f"unknown factor block: {block}")
            setattr(self.config, key, float(weight))


# Value stepped down from 0.25, the weight it gives up split equally between
# growth and momentum; quality and risk held fixed so the ladder varies one
# thing. Declared 2026-10-07, before it was run, to ask whether the last
# twelve months reward a lower value weight -- and run over the earlier
# windows too, so a recent-regime effect is not mistaken for a durable one.
#
# NOTE: Model 5.2 adopted 0.15, so `model_5` and `v1_value_15` now score
# identically and `v0_value_25` is the former production blend. The recorded
# results were produced with 0.25 as `model_5`. Kept so the ladder stays
# reproducible, as with the gate grid above.
VALUE_WEIGHT_GRID = {
    "v0_value_25": {"Quality": 0.25, "Growth": 0.20, "Value": 0.25, "Momentum": 0.25, "Risk": 0.05},
    "v1_value_15": {"Quality": 0.25, "Growth": 0.25, "Value": 0.15, "Momentum": 0.30, "Risk": 0.05},
    "v2_value_10": {"Quality": 0.25, "Growth": 0.275, "Value": 0.10, "Momentum": 0.325, "Risk": 0.05},
    "v3_value_00": {"Quality": 0.25, "Growth": 0.325, "Value": 0.0, "Momentum": 0.375, "Risk": 0.05},
}


def value_weight_strategies():
    """The declared value-weight ladder as strategy objects, in declared order."""
    return tuple(
        Model5BlockWeightVariant(f"model_5_{name}", weights)
        for name, weights in VALUE_WEIGHT_GRID.items()
    )


class Model5QuarterShareVariant(Model5):
    """Model 5.2 with a different share of the growth block for the latest quarter."""

    produces_model5 = False

    def __init__(self, name, share, config=None):
        super().__init__(config=config)
        self.name = name
        self.config = copy.copy(self.config)
        self.config.FACTOR_GROWTH_QUARTER_SHARE = float(share)


# The production share is 0.35 (`model_5`), set on 2026-10-07 before any
# point-in-time quarterly figures existed. Declared the same day, before the
# quarterly panel was built: zero is Model 5.2 without the quarter inputs, and
# the two others bracket production so the response shows a direction.
QUARTER_SHARE_GRID = {
    "q00_no_quarter": 0.0,
    "q20_quarter": 0.20,
    "q50_quarter": 0.50,
}


def quarter_share_strategies():
    """The declared latest-quarter share ladder, in declared order."""
    return tuple(
        Model5QuarterShareVariant(f"model_5_{name}", share)
        for name, share in QUARTER_SHARE_GRID.items()
    )


class Model5GateVariant(Model5Gated):
    """`model_5_gated` with selected gate thresholds overridden.

    Only the thresholds named in `overrides` move; every other gate keeps its
    production value, so a variant cannot quietly disable a risk-control gate
    the declared grid did not name.

    For the pre-registered ladder in
    `docs/Review/p2_relative_strength_gate_preregistration.md`.
    """

    def __init__(self, name, overrides, config=None):
        super().__init__(config=config)
        self.name = name
        # Copy, so sibling variants cannot share one GateConfig and overwrite
        # each other's thresholds.
        self.config = copy.copy(self.config)
        for key, value in overrides.items():
            if not hasattr(self.config, key):
                raise ValueError(f"unknown gate threshold: {key}")
            setattr(self.config, key, value)


# Progressive removal of the relative-strength requirements. Risk-control gates
# (MA200 band and slope, confirmed breakdown, bullish stack, risk-off regime,
# quality/growth floors) are untouched in every variant -- see the
# pre-registration for the full list of what is deliberately held fixed.
#
# The RS floors are exclusive comparisons (`rs <= floor` fails), so a large
# negative sentinel disables the gate without changing the comparison's shape.
RS_GATE_OFF = -1.0e9

GATE_RELAXATION_GRID = {
    "r1_no_6m_rs": {
        "BUY_MIN_RS_6M": RS_GATE_OFF,
    },
    "r2_no_rs": {
        "BUY_MIN_RS_6M": RS_GATE_OFF,
        "STRONG_BUY_MIN_RS_12M": RS_GATE_OFF,
    },
    "r3_risk_control_only": {
        "BUY_MIN_RS_6M": RS_GATE_OFF,
        "STRONG_BUY_MIN_RS_12M": RS_GATE_OFF,
        "STRONG_BUY_MIN_MOMENTUM_PCT": 0.0,
        "REGIME_NEUTRAL_MIN_MOMENTUM_PCT_FOR_STRONG_BUY": 0.0,
    },
    # Decomposition, declared after R1-R3 ran and before R4 did: R3 moves four
    # thresholds at once, and R1/R2 showed the two RS gates do nothing, so R4
    # isolates the remaining pair. Its job is to attribute R3's result, not to
    # find a better variant. See the P2 result section for the two outcomes
    # declared in advance.
    # NOTE: as of recommendation policy 5.2.0 these two thresholds ARE the
    # production defaults, so `model_5_gated` and this variant now score
    # identically. The recorded R1-R4 results were produced against the 5.1.0
    # baseline (floors at 70/85); re-running the grid today compares 5.2.0
    # against itself. Kept so the declared grid remains reproducible from the
    # tagged commit, not because it still discriminates.
    "r4_momentum_floors_only": {
        "STRONG_BUY_MIN_MOMENTUM_PCT": 0.0,
        "REGIME_NEUTRAL_MIN_MOMENTUM_PCT_FOR_STRONG_BUY": 0.0,
    },
}


def gate_relaxation_strategies():
    """The declared gate ladder as strategy objects, in declared order."""
    return tuple(
        Model5GateVariant(f"model_5_{name}", overrides)
        for name, overrides in GATE_RELAXATION_GRID.items()
    )


class Model5Timing(Strategy):
    """Model 5.1 research score blended with the stage/RS entry-timing score.

    ``Score = (1 - w) * Research_Score + w * Timing_Score``, via
    `screener.stage.attach_timing` -- the function production publishes
    ``Action_Score`` with -- so the ranking measured here is the ranking that
    would ship. ``demote_stage_4`` pushes every Stage 4 name below every other
    name, the one hard rule declared alongside the weight grid.

    For the pre-registered grid in
    `docs/Review/p3_stage_timing_preregistration.md`.
    """

    needs_model5 = True

    #: Larger than any Action_Score difference, as in `Model5Gated`.
    DEMOTION_OFFSET = 1000.0

    def __init__(self, name, timing_weight, *, demote_stage_4=False):
        self.name = name
        self.timing_weight = float(timing_weight)
        self.demote_stage_4 = bool(demote_stage_4)

    def score(self, frame, shared=None):
        from screener.stage import STAGE_4, attach_timing

        scored = _model5_result(frame, shared)
        timed = attach_timing(scored, timing_weight=self.timing_weight)
        score = pd.to_numeric(timed["Action_Score"], errors="coerce")
        if self.demote_stage_4:
            score = score - self.DEMOTION_OFFSET * timed["Stage"].eq(STAGE_4).astype(float)
        timed["Score"] = score
        return timed


# The pre-registered grid: timing weight from 10% to 40%, then Stage 4 demotion
# alone at zero weight so its contribution can be separated from the blend's.
# w = 0 without demotion is `model_5` itself and is not duplicated.
TIMING_WEIGHT_GRID = {
    "t1_w10": (0.10, False),
    "t2_w20": (0.20, False),
    "t3_w30": (0.30, False),
    "t4_w40": (0.40, False),
    "t5_stage4_demotion_only": (0.0, True),
}


def timing_strategies():
    """The declared timing grid as strategy objects, in declared order."""
    return tuple(
        Model5Timing(f"model_5_{name}", weight, demote_stage_4=demote)
        for name, (weight, demote) in TIMING_WEIGHT_GRID.items()
    )


# Price-only strategies. Runnable without any fundamental data.
PRICE_ONLY_STRATEGIES = (
    MomentumOnly(),
    RiskOnly(),
    MomentumRiskBlend(),
    EqualWeightUniverse(),
    RandomRanking(),
)

# The full benchmark matrix, requiring the fundamental panel.
FUNDAMENTAL_STRATEGIES = (
    Model5(),
    Model5Gated(),
    QualityOnly(),
    GrowthOnly(),
    ValueOnly(),
    MomentumOnly(),
    SimpleQualityMomentum(),
    EqualWeightUniverse(),
    RandomRanking(),
)

DEFAULT_STRATEGIES = PRICE_ONLY_STRATEGIES


class Model5Announcements(Model5):
    """`model_5` with exchange announcements as a sixth block, as production would add it.

    Attaches ``Announcement_Signal`` (``screener.announcements.announcement_signal``
    over the events ``backtest.announcements.load_events`` read, as of the signal
    day's close) and lets the production ``FactorModel`` score the Events block at
    ``weight``. See docs/Review/p12_announcements_preregistration.md.
    """

    produces_model5 = False

    def __init__(self, events, weight, config=None):
        super().__init__(config=config)
        self.events = events
        self.name = f"model_5_events_{round(weight * 100):02d}"
        self.config = copy.copy(self.config)
        self.config.FACTOR_WEIGHT_EVENTS = float(weight)

    def attach(self, frame):
        from screener.announcements import announcement_signal

        from .announcements import signal_moment

        working = frame.copy()
        ids = working["Security_ID"].astype(str).str.upper()
        cap = pd.Series(pd.to_numeric(working.get("Market_Cap"), errors="coerce").to_numpy() / 1e7, index=ids.to_numpy())
        signal = announcement_signal(
            self.events, ids, signal_moment(working["Signal_Date"].iloc[0]),
            market_cap_cr=cap[~cap.index.duplicated()],
        )
        working["Announcement_Signal"] = ids.map(signal).to_numpy()
        return working

    def score(self, frame, shared=None):
        return super().score(self.attach(frame), shared)


# Declared 12 Dec 2026, before the run: production's default weight and twice it.
ANNOUNCEMENT_WEIGHTS = (0.10, 0.20)


def announcement_strategies(events):
    return tuple(Model5Announcements(events, weight) for weight in ANNOUNCEMENT_WEIGHTS)
