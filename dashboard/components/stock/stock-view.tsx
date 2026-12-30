import Link from "next/link";
import { ArrowLeft } from "lucide-react";

import { AddToWatchlist } from "@/components/watchlist/add-to-watchlist";
import { CompanyLogo } from "@/components/company-logo";
import { EntryBadge } from "@/components/entry-badge";
import { SymbolText } from "@/components/symbol-text";
import { LiveChange, LivePrice } from "@/components/live-quote";
import { callPanels } from "@/lib/concalls.mjs";
import { decodeSeries, withTail } from "@/lib/price-series.mjs";
import { cn } from "@/lib/utils";
import { PUBLISHED_SCORE_INFO, SHOW_VERDICT, publicText } from "@/lib/ratings.mjs";
import { marketPath, type Market } from "@/lib/markets";
import { ZoomIn } from "@/components/motion";
import { DecisionScore } from "@/components/stock/decision-score";
import { FactorBlocks, researchBasisNote } from "@/components/stock/factor-blocks";
import { FactorRose, KeyMetricStrip } from "@/components/stock/key-fundamentals";
import { CallCard, ExpectationsCard, TrendCard } from "@/components/stock/overview-cards";
import { BLEND_LABEL } from "@/lib/cupel-blend.mjs";
import { factorInputs } from "@/lib/factor-inputs.mjs";
import { keyFundamentals } from "@/lib/key-fundamentals.mjs";
import { useStrictBlend } from "@/lib/strict-blend-reads";
import { blockFactor } from "@/lib/custom-score.mjs";
import { FACTOR_BLOCKS } from "@/lib/types";
import { FieldList, Panel, type Field } from "@/components/stock/field-list";
import { RankHistoryChart } from "@/components/stock/rank-history-chart";
import { PayloadExplorer } from "@/components/stock/payload-explorer";
import { ScoreWaterfall } from "@/components/stock/score-waterfall";
import { stageMarkers } from "@/components/stock/stage-summary";
import { Financials } from "@/components/stock/financials";
import { UpcomingResultChip } from "@/components/upcoming/upcoming-result-chip";
import { Shareholding } from "@/components/stock/shareholding";
import { Documents } from "@/components/stock/documents";
import { Announcements } from "@/components/stock/announcements";
import { StockTabs } from "@/components/stock/stock-tabs";
import { EarningsCalls } from "@/components/stock/earnings-calls";
import { Timeline } from "@/components/stock/timeline";
import { CALLS_TAB } from "@/lib/call-highlights.mjs";
import { BusinessCard } from "@/components/stock/business-card";
import { GrowthCard } from "@/components/stock/growth-card";
import { TIMELINE_TAB } from "@/lib/commitments.mjs";
import { PriceChart } from "@/components/stock/price-chart";
import { StockChart } from "@/components/stock/stock-chart";
import { NotRatedBadge } from "@/components/new-listing";
import { HalfYearResults } from "@/components/stock/half-year-results";
import { SectorPeers } from "@/components/stock/sector-peers";
import { IndexMemberships } from "@/components/stock/index-memberships";
import { byNseGroup } from "@/lib/indices.mjs";
import { industryPath, stockIndustry } from "@/lib/industries.mjs";
import type { StockParts } from "@/lib/stock-reads";
import { ChartSkeleton, OverviewSkeleton } from "@/components/stock/stock-skeleton";
import { PanelSkeleton } from "@/components/skeletons";
import { Skeleton } from "@/components/ui/skeleton";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import {
  formatDate,
  formatMoneyCompact,
  formatNumber,
  formatPercent,
  formatRatioAsPercent,
  formatScore,
  MISSING,
} from "@/lib/format";
import {
  dataQuality,
  eligibilityClass,
  marketRegime,
  primaryGate,
  stabilityStatus,
} from "@/lib/labels";

function pick(payload: Record<string, unknown>, key: string): unknown {
  const value = payload?.[key];
  return value === "" ? null : value;
}

function text(payload: Record<string, unknown>, key: string): string {
  const value = pick(payload, key);
  return value === null || value === undefined ? MISSING : String(value);
}

function numeric(payload: Record<string, unknown>, key: string): number | null {
  const value = pick(payload, key);
  if (typeof value === "number" && Number.isFinite(value)) return value;
  if (typeof value === "string") {
    const parsed = Number(value);
    return Number.isFinite(parsed) ? parsed : null;
  }
  return null;
}

function reasons(value: unknown): string[] {
  if (Array.isArray(value)) {
    return value.map(String).map((item) => item.trim()).filter(Boolean);
  }
  if (typeof value !== "string" || !value.trim()) return [];
  try {
    const parsed: unknown = JSON.parse(value);
    if (Array.isArray(parsed)) {
      return parsed.map(String).map((item) => item.trim()).filter(Boolean);
    }
  } catch {
    // Older exports used a semicolon-delimited scalar. It remains authoritative.
  }
  return value.split(";").map((item) => item.trim()).filter(Boolean);
}

type ValueInputAudit = {
  input: string;
  weight: number;
  status: "available" | "missing" | "not_applicable";
  source: string;
  reason: string;
};

function valueInputAudit(value: unknown): ValueInputAudit[] {
  let parsed: unknown = value;
  if (typeof value === "string") {
    try {
      parsed = JSON.parse(value);
    } catch {
      return [];
    }
  }
  if (!Array.isArray(parsed)) return [];
  return parsed.flatMap((item) => {
    if (!item || typeof item !== "object") return [];
    const record = item as Record<string, unknown>;
    const status = String(record.status ?? "");
    if (!new Set(["available", "missing", "not_applicable"]).has(status)) {
      return [];
    }
    const weight = Number(record.weight);
    return [{
      input: String(record.input ?? "Unknown input"),
      weight: Number.isFinite(weight) ? weight : 0,
      status: status as ValueInputAudit["status"],
      source: String(record.source ?? ""),
      reason: String(record.reason ?? ""),
    }];
  });
}

const VALUE_INPUT_LABELS: Record<string, string> = {
  Earnings_Yield: "Earnings yield",
  FCF_Yield: "Free-cash-flow yield",
  EBIT_To_EV: "EBIT / enterprise value",
  Book_Yield: "Book yield",
  DCF_Valuation_Score: "Reverse DCF",
};

/**
 * The stock page of a scored company (components/stock/stock-page.tsx reads its data). It draws as
 * the reads land: a section whose data is still undefined holds its place with a skeleton, since
 * null or an empty list there means the company has none.
 */
export function StockView({
  market,
  tab,
  admin,
  data,
}: {
  market: Market;
  tab: string;
  admin: boolean;
  data: StockParts;
}) {
  const { run, row, payload: record, history, priceSeries, priceTail, sessions, financials, shareholding, documents, watchlists, watchlistMembership, latestCalls, upcomingResult, rankedCount, halfYears, sector, sectorSymbols, indexLinks } = data;
  const strict = useStrictBlend();
  // Last completed session's move. Now that the model publishes it, the row is
  // the source: it puts this tile on the same number the screener grid's 1D
  // column shows, and on the same adjusted-close basis as the 1M and 3M tiles
  // beside it -- the derivation below reads the chart tail, which carries raw
  // closes, so the two disagreed on any ex-dividend or split session.
  //
  // The chart derivation is kept as a fallback for runs published before the
  // column existed. It is second, not first, so a corporate action cannot make
  // the tile contradict the grid.
  const chartPoints = withTail(
    decodeSeries(priceSeries ?? null, sessions ?? []).points,
    priceTail ?? [],
  );
  const chartRead = priceSeries !== undefined && priceTail !== undefined && sessions !== undefined;
  const derivedChange1d =
    chartPoints.length >= 2
      ? (() => {
          const previous = chartPoints[chartPoints.length - 2].close;
          const latest = chartPoints[chartPoints.length - 1].close;
          return previous > 0 ? (latest / previous - 1) * 100 : null;
        })()
      : null;
  const change1d = row.pct_change_1d ?? derivedChange1d;
  const industry = stockIndustry(sectorSymbols?.industries, row.symbol, row.industry, sectorSymbols?.subs);

  const payload = record ?? {};
  const rowWithRecord = { ...row, payload };
  const callTabs = callPanels(payload, latestCalls ?? []);
  const valueAudit = valueInputAudit(pick(payload, "Value_Input_Audit"));
  const missingFundamentalFields = text(payload, "Fundamental_Missing_Fields");
  const missingTechnicalComponents = text(payload, "Technical_Missing_Components");
  const factorModel = row.factor_model_applied === true;
  const buyFundamentalCoverageMargin = numeric(
    payload,
    "Buy_Fundamental_Coverage_Margin",
  );
  const buyTechnicalCoverageMargin = numeric(
    payload,
    "Buy_Technical_Coverage_Margin",
  );
  const gate = primaryGate(row.primary_gate);
  const regime = marketRegime(row.market_regime);
  const eligibility = eligibilityClass(row.eligibility_class);
  // Since Model 5.1 a policy gate reports rather than reduces. `capFlagged`
  // means a gate fired; `capEnforced` means it actually moved the published
  // score, which now only evidence-quality gates do. Conflating the two printed
  // "Rating capped: Yes" beside an unchanged score.
  const capFlagged =
    row.decision_cap_applied === true || row.rating_capped === true;
  const gateWarning = text(payload, "Gate_Warning");
  // The model's score and rank: shown to nobody while SHOW_VERDICT is off (lib/ratings.mjs).
  const verdict = admin && SHOW_VERDICT;

  // Display-only diagnostics from screener/expectations.py. Read through the
  // payload rather than a promoted column: they change nothing that scores, so
  // they do not earn a place in the snapshot schema.
  const expectations = {
    status: text(payload, "Expectations_Status"),
    warning: text(payload, "Expectations_Warning") === MISSING
      ? ""
      : text(payload, "Expectations_Warning"),
    forwardEps: numeric(payload, "Expected_EPS_Forward"),
    changePct: numeric(payload, "Expected_EPS_Change_Pct"),
    trailingEps: numeric(payload, "EPS"),
    impliedGrowthPct: (() => {
      const raw = numeric(payload, "DCF_Implied_FCF_CAGR");
      return raw === null ? null : raw * 100;
    })(),
    assumedGrowthPct: (() => {
      const raw = numeric(payload, "DCF_Assumed_Growth");
      return raw === null ? null : raw * 100;
    })(),
    growthGapPct: numeric(payload, "Implied_Growth_Gap_Pct"),
    guidanceTransition: text(payload, "Guidance_Transition") === MISSING
      ? ""
      : text(payload, "Guidance_Transition"),
    guidanceDowngraded: payload["Guidance_Downgraded"] === true
      || String(payload["Guidance_Downgraded"] ?? "").toLowerCase() === "true",
  };
  const capReasons = reasons(
    row.decision_cap_reason ??
      row.rating_cap_reason ??
      pick(payload, "Gate_Failures"),
  );
  const evidenceScore = row.evidence_score;
  // The ceiling the gates imply. Since Model 5.1 this no longer reduces the
  // published score -- it limits the rating -- so it is a comparison point,
  // not the number shown.
  const decisionScore = row.decision_score ?? row.final_score;
  const pointsRemoved =
    evidenceScore !== null && decisionScore !== null
      ? Math.max(0, evidenceScore - decisionScore)
      : null;
  const capEnforced = pointsRemoved !== null && pointsRemoved > 0.005;

  const policyFields: Field[] = [
    ...(admin
      ? ([
          {
            label: "Research rating",
            value: row.research_rating ?? row.evidence_rating ?? MISSING,
            hint: "The rating implied by research evidence before policy eligibility checks.",
          },
          {
            label: "Policy-eligible rating",
            value: row.policy_eligible_rating ?? row.decision_rating ?? MISSING,
            tone: capFlagged ? "caution" : "default",
            hint: "The highest rating allowed after applying this row's observed gates.",
          },
        ] satisfies Field[])
      : []),
    // The model's scores, its ceiling and what the gates took off (lib/ratings.mjs).
    ...(verdict
      ? ([
        {
          label: "Evidence score",
          value: formatScore(evidenceScore),
          hint: "Score entering the policy stage.",
        },
        {
          label: "Decision ceiling",
          value: formatScore(row.decision_score_ceiling),
          tone: capFlagged ? "caution" : "muted",
          hint: !admin
            ? undefined
            : capFlagged && !capEnforced
              ? "The ceiling this row's gates imply. Not applied: Model 5.1 publishes research merit for policy gates and reports them instead."
              : "Maximum score permitted by the active gate combination.",
        },
        {
          label: "Published score",
          value: formatScore(row.final_score ?? evidenceScore),
          hint: admin ? "Uncapped. Policy gates limit the rating, not this number." : "Uncapped.",
        },
        {
          label: "Points removed",
          value: capEnforced ? `-${formatNumber(pointsRemoved as number, 2)}` : "None",
          tone: capEnforced ? "negative" : "muted",
          hint:
            admin && capFlagged && !capEnforced
              ? "A policy gate fired but did not reduce the score. Only evidence-quality gates still cap."
              : undefined,
        },
        ] satisfies Field[])
      : []),
    // The constraint and eligibility class are how the rating is decided.
    ...(admin
      ? ([
          {
            label: "Primary constraint",
            value: gate.label,
            tone: capFlagged ? "caution" : "muted",
            hint: gate.meaning || undefined,
          },
          {
            label: "Eligibility class",
            value: eligibility.label,
            hint: eligibility.meaning || undefined,
          },
        ] satisfies Field[])
      : []),
  ];

  const gateFields: Field[] = [
    ...(admin
      ? ([
          {
            label: "Published rating",
            value: <EntryBadge row={row} size="md" showReason={false} />,
          },
          {
            label: "BUY gates",
            value: row.buy_eligible ? "Passed" : "Failed",
            tone: row.buy_eligible ? "positive" : "caution",
            hint: row.buy_eligible ? undefined : text(payload, "Buy_Gate_Reason"),
          },
          {
            label: "STRONG BUY gates",
            value: row.strong_buy_eligible ? "Passed" : "Failed",
            tone: row.strong_buy_eligible ? "positive" : "muted",
            hint: row.strong_buy_eligible
              ? undefined
              : text(payload, "Strong_Buy_Gate_Reason"),
          },
        ] satisfies Field[])
      : []),
    {
      label: "Policy gate",
      value: capFlagged ? (capEnforced ? "Capped" : "Flagged, not applied") : "Clear",
      tone: capFlagged ? "caution" : "muted",
      hint: capFlagged
        ? (gateWarning ?? row.rating_cap_reason ?? undefined)
        : undefined,
    },
    ...(admin
      ? ([
          {
            label: "Trend confirmed",
            value: row.trend_confirmed ? "Yes" : "No",
            tone: row.trend_confirmed ? "positive" : "caution",
            hint: "BUY requires a constructive medium-term chart, not valuation alone.",
          },
        ] satisfies Field[])
      : []),
    {
      label: "Data quality",
      value: dataQuality(row.data_quality).label,
      hint: publicText(admin, dataQuality(row.data_quality).meaning) || undefined,
    },
    // Which gates failed and how stable the decision is describe the rating.
    ...(admin
      ? ([
          {
            label: "Gate failures",
            value: row.gate_failure_count ?? 0,
            tone: (row.gate_failure_count ?? 0) > 0 ? "caution" : "muted",
            hint: row.gate_failures ?? undefined,
          },
          {
            label: "Stability",
            value: stabilityStatus(row.decision_stability_status).label,
            hint: stabilityStatus(row.decision_stability_status).meaning || undefined,
          },
        ] satisfies Field[])
      : []),
  ];

  const coverageFields: Field[] = [
    {
      label: "Factor coverage",
      value: formatRatioAsPercent(row.factor_coverage, 0),
    },
    {
      label: "Quality coverage",
      value: formatRatioAsPercent(row.quality_coverage, 0),
    },
    {
      label: "Growth coverage",
      value: formatRatioAsPercent(row.growth_coverage, 0),
    },
    {
      label: "Value coverage",
      value: formatRatioAsPercent(row.value_coverage, 0),
    },
    {
      label: "Momentum coverage",
      value: formatRatioAsPercent(row.momentum_coverage, 0),
    },
    {
      label: "Risk coverage",
      value: formatRatioAsPercent(row.risk_coverage, 0),
    },
    {
      label: "Fundamental coverage",
      value: formatRatioAsPercent(row.fundamental_coverage, 0),
      hint:
        buyFundamentalCoverageMargin === null || !admin
          ? undefined
          : `BUY-floor margin ${formatRatioAsPercent(buyFundamentalCoverageMargin, 1, true)}.`,
    },
    {
      label: "Technical coverage",
      value: formatRatioAsPercent(row.technical_coverage, 0),
      hint:
        buyTechnicalCoverageMargin === null || !admin
          ? undefined
          : `BUY-floor margin ${formatRatioAsPercent(buyTechnicalCoverageMargin, 1, true)}.`,
    },
    {
      label: "Missing fundamental fields",
      value: missingFundamentalFields === MISSING || !missingFundamentalFields
        ? "None"
        : missingFundamentalFields,
      tone: missingFundamentalFields === MISSING || !missingFundamentalFields
        ? "muted"
        : "caution",
      hint: "Expected fields still unavailable after safe statement fallbacks.",
    },
    {
      label: "Missing technical components",
      value: missingTechnicalComponents === MISSING || !missingTechnicalComponents
        ? "None"
        : missingTechnicalComponents,
      tone: missingTechnicalComponents === MISSING || !missingTechnicalComponents
        ? "muted"
        : "caution",
    },
    {
      label: "Price session aligned",
      value:
        row.price_bar_aligned === null
          ? MISSING
          : row.price_bar_aligned
            ? "Yes"
            : "No",
      tone:
        row.price_bar_aligned === null
          ? "muted"
          : row.price_bar_aligned
            ? "positive"
            : "caution",
      hint: row.price_bar_aligned === true
        ? "Technical evidence uses the run's expected completed session."
        : row.price_bar_aligned === false
          ? publicText(admin, "An older vendor bar is retained for audit but cannot support BUY conviction.") ||
            "An older vendor bar is retained for audit."
          : undefined,
    },
    {
      label: "Market regime",
      value: regime.label,
      hint: publicText(admin, regime.meaning) || undefined,
    },
  ];

  // The price ratios follow the live quote during the session; the run scored the close's.
  const live = { symbol: row.symbol, barDate: row.price_bar_as_of };
  const liquidityFields: Field[] = [
    { label: "Grade", value: row.liquidity_grade ?? MISSING },
    // portfolio_actionable tracks a BUY-grade rating, so only an admin sees it.
    ...(admin
      ? ([
          {
            // Describes the stock's liquidity, not an instruction: research, not
            // advice. "Executable" read as a go-ahead.
            label: "Buildable at size",
            value: row.portfolio_actionable ? "Yes" : "No",
            tone: row.portfolio_actionable ? "positive" : "caution",
          },
        ] satisfies Field[])
      : []),
    { label: "20D median turnover", value: formatMoneyCompact(row.median_turnover_20d_inr, market) },
    // Impact cost and the liquidity group are the exchange's own figures and
    // are collected on NSE only; elsewhere the label would sit over a dash.
    ...(market.nseEvidence
      ? [
          { label: "NSE impact cost", value: formatPercent(row.nse_impact_cost_pct, 2) },
          { label: "NSE group", value: text(payload, "NSE_Liquidity_Group") },
        ]
      : []),
    { label: "Est. build days", value: formatNumber(row.portfolio_estimated_build_days, 1) },
    { label: "Rank among buildable", value: row.actionable_rank ?? MISSING },
    { label: "Trading frequency 60D", value: formatPercent(numeric(payload, "Trading_Frequency_60D"), 1) },
  ];

  const redFlagFields: Field[] = [
    { label: "Status", value: row.red_flag_status ?? MISSING },
    { label: "Issuer severity", value: row.red_flag_issuer_severity ?? MISSING },
    { label: "Trading severity", value: row.red_flag_trading_severity ?? MISSING },
    { label: "Flag count", value: row.red_flag_count ?? MISSING },
    { label: "Summary", value: text(payload, "Red_Flag_Summary") },
    { label: "As of", value: formatDate(text(payload, "Red_Flag_As_Of")) },
    {
      label: "If confirmed",
      value: text(payload, "Shadow_Red_Flag_Rating_If_Confirmed"),
      hint: "Counterfactual only. The live rating above is unchanged.",
    },
    { label: "Promoter encumbered", value: formatPercent(numeric(payload, "Red_Flag_Promoter_Encumbered_Pct"), 1) },
  ];

  return (
    /*
      Arriving here is always a drill-down from a grid row, so the page scales
      up into place rather than cross-fading. That reads as pushing *into* the
      row that was clicked instead of as an unrelated page swapping in. Kept to
      450ms with a small overshoot -- long enough to register the direction of
      travel, short enough that the financials are readable immediately.
    */
    <ZoomIn className="space-y-4 px-4 py-5 sm:px-6">
        {/*
          Hero band. The headline figures -- rank, score, price, 1D, 1M, 3M --
          and the price chart are pulled up here rather than sitting in cards
          further down. The previous header used a full-width row for a ticker
          and a company name and nothing else, leaving most of the fold empty
          while the numbers a reader opens this page for were below it. The
          chart belongs with the return figures for the same reason: they answer
          one question between them, and separating them meant scrolling from
          the numbers to the shape they describe.
        */}
        <div className="panel p-5 sm:p-6">
          <Link
            href={marketPath(market.slug, "/screener")}
            className="inline-flex items-center gap-1 rounded-md text-xs text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            <ArrowLeft className="size-3" aria-hidden />
            Back to screener
          </Link>

          <div className="mt-3 flex items-center gap-3">
            <CompanyLogo
              symbol={row.symbol}
              domain={row.logo_domain}
              size="lg"
            />
            <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
              {/* The company is part of the heading: a screen reader that
                  lands here should hear which company, not a bare ticker. */}
              <h1 className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
                <span className="font-mono text-2xl font-bold leading-tight tracking-tight sm:text-[1.75rem]">
                  <SymbolText symbol={row.symbol} sme={row.is_sme} />
                </span>
                <span className="basis-full text-sm font-normal text-muted-foreground sm:basis-auto sm:text-heading">
                  {row.company}
                </span>
              </h1>
              {row.unrated_reason ? <NotRatedBadge size="md" /> : <EntryBadge row={row} size="md" />}
            </div>
            {/* Right-aligned, beside the identity rather than down with the
                numbers. Watching is a decision about this company, not a fact
                about its current evidence. */}
            <div className="ml-auto shrink-0 self-start">
              {watchlists && watchlistMembership ? (
                <AddToWatchlist
                  symbol={row.symbol}
                  lists={watchlists}
                  memberOf={watchlistMembership}
                />
              ) : (
                <Skeleton className="h-8 w-20 max-sm:size-9" />
              )}
            </div>
          </div>

          <div className="mt-1.5 text-xs text-muted-foreground">
            {sector ? (
              <Link
                prefetch={false}
                href={marketPath(market.slug, `/sectors/${sector.slug}`)}
                className="rounded underline decoration-border underline-offset-2 transition-colors hover:text-foreground hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {sector.name}
              </Link>
            ) : sector === undefined ? (
              <Skeleton className="inline-block h-3 w-28 align-middle" />
            ) : (
              (row.sector ?? MISSING)
            )}
            {industry ? " · " : ""}
            {industry?.slug ? (
              <Link
                prefetch={false}
                href={marketPath(market.slug, industryPath(industry.slug))}
                className="rounded underline decoration-border underline-offset-2 transition-colors hover:text-foreground hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {industry.name}
              </Link>
            ) : (
              industry?.name
            )}{" "}
            · Market cap{" "}
            {formatMoneyCompact(row.market_cap, market)}
          </div>
          {indexLinks?.length ? <IndexMemberships market={market.slug} sections={byNseGroup(indexLinks)} /> : null}
          {row.unrated_reason ? (
            <p className="mt-2 text-sm text-muted-foreground">
              {row.unrated_reason}. It has no score or rank until the run has what it needs.
            </p>
          ) : null}

          {/*
            The price leads, large, with today's move beside it; the returns over
            1M to Max sit on the chart's range buttons below, so the figures and
            the shape they describe are read together.
          */}
          <div className="mt-5 flex flex-wrap items-start gap-x-4 gap-y-3">
            <div className="numeral tabular text-[2rem] font-semibold leading-tight tracking-tight">
              <LivePrice symbol={row.symbol} barDate={row.price_bar_as_of} close={row.current_price} />
            </div>
            <div className="tabular pt-2.5 text-lead font-semibold">
              <LiveChange symbol={row.symbol} barDate={row.price_bar_as_of} change={change1d} />
              <span className="ml-1.5 text-xs font-normal text-muted-foreground">1D</span>
            </div>
            {verdict ? (
              <dl className="ml-auto flex gap-6 pt-1">
                <div>
                  <dt className="text-[11px] uppercase tracking-wider text-muted-foreground">Rank</dt>
                  <dd className="tabular text-lead font-semibold">
                    {row.investment_rank ?? MISSING}
                    <span className="ml-1 text-xs font-normal text-muted-foreground">of {formatNumber(rankedCount ?? null, 0)}</span>
                  </dd>
                </div>
                <div>
                  <dt className="text-[11px] uppercase tracking-wider text-muted-foreground">Score</dt>
                  <dd className="tabular text-lead font-semibold">{formatScore(row.final_score ?? row.evidence_score)}</dd>
                </div>
              </dl>
            ) : null}
          </div>

          {/*
            Part of the summary rather than a panel further down. Price, the
            return figures above it and the rating are one thought -- "what has
            this done lately" -- and splitting them meant scrolling between the
            numbers and the shape they describe.
          */}
          <div className="mt-4">
            <StockChart
              market={market.code}
              symbol={row.symbol}
              sector={sector ? { name: sector.name, level: sector.level } : null}
            >
              {chartRead ? (
                <PriceChart
                  series={priceSeries}
                  sessions={sessions ?? []}
                  tail={priceTail}
                  height={300}
                  markers={stageMarkers(row)}
                  live={{ symbol: row.symbol, barDate: row.price_bar_as_of ?? null }}
                />
              ) : (
                <ChartSkeleton />
              )}
            </StockChart>
          </div>
        </div>

        {/*
          The stock among its sector, between the hero and the tabs so it is
          on every tab: the sector heatmap was a page readers never found
          from here.
        */}
        {sector ? (
          <SectorPeers market={market} sector={sector} symbol={row.symbol} pe={row.pe_ratio} barDate={row.price_bar_as_of} />
        ) : sector === undefined ? (
          <PanelSkeleton lines={3} />
        ) : null}

        {/*
          The page's depth lives behind three tabs rather than one long scroll.
          Overview answers "what does the model think"; Financials is the
          company's reported numbers; Audit keeps every gate check and the
          complete exported record -- essential for verifying a decision, but
          not what a reader opens the page for, so it is one tap away rather
          than the last 549 rows of the page. The hero above stays on every
          tab: it is the context each of them is read against.
        */}
        <StockTabs
          initial={typeof tab === "string" ? tab : "overview"}
          tabs={[
            {
              key: "overview",
              label: "Overview",
              content: !record ? (
                <OverviewSkeleton />
              ) : (
                <>
                  {/*
                    Order is the argument: the score and how it was produced
                    first, then its history, then the evidence that argues with
                    it (expectations, the latest call), then the unscored stage
                    read, then the detail behind each block. Opening on panels
                    that say "not scored" made the page dispute its ranking
                    before stating it.

                    The score and what it is made of are one panel: the ring in
                    a narrow column beside the blocks that produce it. As two
                    panels the ring's column ran the height of the blocks plus
                    a waterfall, and sat mostly empty. The waterfall itself
                    repeated the blocks' total, a reverse-DCF step that is
                    always zero under the factor model (it is inside Value),
                    the transcript step (now a row of the blocks) and a policy
                    ceiling that limits the rating, not this score -- that is
                    the Audit tab's story. It stays for a pre-factor row, where
                    it is the only breakdown there is.
                  */}
                  <Panel
                    title={verdict ? "Published score" : "Factor profile"}
                    info={
                      !verdict ? (
                        <>
                          <p>
                            Each slice is how this stock compares with every stock
                            in the {market.label} market on the last run, one
                            factor at a time; the figures beside it are what that
                            factor is scored on. The centre is {BLEND_LABEL}, the
                            screener&apos;s own mix. Facts, not a recommendation.
                          </p>
                        </>
                      ) : (
                      <>
                        <p>{publicText(admin, PUBLISHED_SCORE_INFO)}</p>
                        {factorModel ? (
                          <>
                            <p>
                              Each economic concept is ranked separately, then
                              blended at the weight beside its name. A block is
                              marked when less than all of its evidence was
                              observed. The transcript is added after the blend,
                              measured against the median call of the run.
                            </p>
                            <p>{researchBasisNote(rowWithRecord)}</p>
                          </>
                        ) : null}
                        {capFlagged && (gateWarning !== MISSING || row.rating_cap_reason) ? (
                          <p>
                            {gateWarning !== MISSING ? gateWarning : row.rating_cap_reason}
                          </p>
                        ) : null}
                      </>
                      )
                    }
                  >
                    <div className={cn("grid items-start gap-6 md:gap-8", verdict && "md:grid-cols-[13rem_minmax(0,1fr)]")}>
                      {/* One line under the score: what the gates do to the
                          rating. Since Model 5.1 they hold the rating down and
                          leave this score alone, so "capped" under an
                          unchanged number read as a contradiction. */}
                      {verdict ? (
                      <DecisionScore
                        score={row.final_score ?? row.evidence_score}
                        rating={row.rating}
                        bands={admin}
                        caption={
                          !capFlagged || !admin
                            ? undefined
                            : row.policy_eligible_rating && row.policy_eligible_rating !== row.rating
                              ? `${gate.label} would hold the rating at ${row.policy_eligible_rating}`
                              : `Rating held at ${row.rating ?? row.policy_eligible_rating ?? MISSING} by ${gate.label.toLowerCase()}`
                        }
                      />
                      ) : null}
                      {factorModel && !verdict ? (
                        <FactorRose
                          factors={FACTOR_BLOCKS.map((block) => ({
                            key: block.key,
                            label: block.label,
                            caption: blockFactor(block.key)?.caption ?? null,
                            percentile: row[`${block.key}_percentile`],
                            coverage: row[`${block.key}_coverage`],
                          }))}
                          inputs={Object.fromEntries(FACTOR_BLOCKS.map((block) => [block.key, factorInputs(block.key, payload)]))}
                          valueCapped={row.value_quality_cap_applied === true}
                          market={market.code}
                          runDate={row.run_date}
                          rowCount={run.row_count ?? null}
                          symbol={row.symbol}
                        />
                      ) : factorModel ? (
                        <FactorBlocks row={rowWithRecord} admin={verdict} />
                      ) : verdict ? (
                        <ScoreWaterfall row={rowWithRecord} />
                      ) : null}
                    </div>
                  </Panel>

                  {factorModel && !verdict ? (
                    <Panel
                      title="Key metrics"
                      info={
                        <p>
                          ROCE, CFO / EBITDA, EPS and cash flow growth are from the
                          latest annual statements: EBIT is profit before tax plus
                          interest, EBITDA adds depreciation, capital employed is
                          equity plus borrowings. PEG is P/E over EPS growth a year,
                          up to three years; where no EPS is reported, both are on
                          net profit and say so. Green and red: ROCE from 20% / under
                          10%, CFO / EBITDA from 75% / under 45%, EV / EBITDA up to
                          10× / from 20×, PEG under 1.5 / over 2, RS from 80 / under
                          50. A figure the statements do not give shows as {MISSING}.
                        </p>
                      }
                    >
                      {financials === undefined ? (
                        <Skeleton className="h-16 w-full" />
                      ) : (
                        <KeyMetricStrip
                          metrics={keyFundamentals({
                            annual: financials?.statements?.annual,
                            peRatio: row.pe_ratio,
                            evEbitda: numeric(payload, "EV_EBITDA"),
                            rsRating: row.rs_rating,
                            stage: row.stage,
                            future: strict?.rows.get(row.symbol),
                          })}
                          live={live}
                        />
                      )}
                    </Panel>
                  ) : null}

                  {verdict ? (
                    <Panel
                      title="Rank history"
                      info={`Position in the ${market.label} universe on each run, #1 at the top.`}
                    >
                      <RankHistoryChart history={history ?? []} />
                    </Panel>
                  ) : null}

                  {/* As many in a row as fit, so three cards or four leave no gap; five are three and two. The last two are there only for a company with plans or drivers. */}
                  <div className="grid gap-4 [grid-template-columns:repeat(auto-fit,minmax(min(100%,16.5rem),1fr))] lg:has-[>:nth-child(5)]:[grid-template-columns:repeat(6,minmax(0,1fr))] lg:has-[>:nth-child(5)]:[&>*]:col-span-2 lg:has-[>:nth-child(5)]:[&>:nth-child(n+4)]:col-span-3">
                    {factorModel ? (
                      <TrendCard row={row} asOf={row.price_bar_as_of ?? run.price_bar_as_of} />
                    ) : null}
                    {latestCalls ? <CallCard symbol={row.symbol} panels={callTabs} /> : <PanelSkeleton lines={2} />}
                    <ExpectationsCard data={expectations} market={market} />
                    <GrowthCard symbol={row.symbol} market={market} />
                    <BusinessCard symbol={row.symbol} market={market} />
                  </div>
                </>
              ),
            },
            {
              key: "financials",
              label: "Financials",
              content: (
                <Panel
                  title="Financials"
                  info="Quarterly results, profit and loss, balance sheet and cash flow as reported, with growth measured against the same period a quarter and a year earlier."
                >
                  {upcomingResult ? <UpcomingResultChip date={upcomingResult} /> : null}
                  {financials === undefined ? (
                    <Skeleton className="h-80 w-full" />
                  ) : (
                    <Financials
                      data={financials}
                      market={market}
                      symbol={row.symbol}
                      asOf={row.price_bar_as_of ?? run.price_bar_as_of}
                    />
                  )}
                  <HalfYearResults halfYears={halfYears ?? []} market={market} />
                </Panel>
              ),
            },
            // NSE only: no other market files a shareholding pattern.
            ...(market.code === "NSE"
              ? [
                  {
                    key: "shareholding",
                    label: "Shareholding",
                    content: (
                      <Panel
                        title="Shareholding"
                        info="Promoter, FII, DII and public stakes by quarter as filed with NSE, the named holders behind them, and bulk and block deals."
                      >
                        {shareholding === undefined ? (
                          <Skeleton className="h-80 w-full" />
                        ) : (
                          <Shareholding data={shareholding} market={market} symbol={row.symbol} />
                        )}
                      </Panel>
                    ),
                  },
                ]
              : []),
            // NSE only: no other market has a source for them.
            ...(market.code === "NSE"
              ? [
                  {
                    key: "announcements",
                    label: "Announcements",
                    content: (
                      <Panel title="Announcements">
                        <Announcements symbol={row.symbol} />
                      </Panel>
                    ),
                  },
                  {
                    key: CALLS_TAB,
                    label: "Earnings calls",
                    content: (
                      <Panel title="Earnings calls">
                        <EarningsCalls symbol={row.symbol} />
                      </Panel>
                    ),
                  },
                  {
                    key: TIMELINE_TAB,
                    label: "Timeline",
                    content: (
                      <Panel title="Timeline">
                        <Timeline symbol={row.symbol} financials={financials} nextResult={upcomingResult} />
                      </Panel>
                    ),
                  },
                  {
                    key: "documents",
                    label: "Documents",
                    content: (
                      <Panel
                        title="Documents"
                        info="Links to the company's filings and documents on the exchange, newest first. Nothing is copied here."
                      >
                        {documents ? <Documents rows={documents} symbol={row.symbol} /> : <Skeleton className="h-80 w-full" />}
                      </Panel>
                    ),
                  },
                ]
              : []),
            // The decision record is the owner's: users see the Overview's figures, not the audit (16 Dec 2026).
            ...(admin
              ? [
                {
                  key: "audit",
                  label: "Audit",
                  content: !record ? (
                    <PanelSkeleton lines={4} />
                  ) : (
                    <>
                      <Panel
                        title="Decision audit"
                        info="Every explanation below comes from this row's exported evidence and policy fields; no company-specific rules are used."
                      >
                        <Tabs defaultValue="policy" className="gap-4">
                          <TabsList variant="line" aria-label="Decision audit views" className="max-w-full overflow-x-auto overflow-y-hidden">
                            <TabsTrigger value="policy">Policy ceiling</TabsTrigger>
                            <TabsTrigger value="gates">Gate checks</TabsTrigger>
                            <TabsTrigger value="coverage">Evidence coverage</TabsTrigger>
                          </TabsList>

                          <TabsContent value="policy" className="space-y-4">
                            <div
                              className={`rounded-row border p-4 ${
                                capFlagged
                                  ? "border-caution/40 bg-caution/5"
                                  : "border-border bg-muted/20"
                              }`}
                            >
                              <p className="text-sm font-medium">
                                {capFlagged
                                  ? capEnforced
                                    ? `${gate.label} limited the published decision.`
                                    : admin
                                      ? `${gate.label} would cap this at ${row.policy_eligible_rating ?? "a lower rating"}. Model 5.1 publishes research merit and reports the gate instead.`
                                      : `${gate.label} is flagged. Model 5.1 publishes research merit and reports the gate instead.`
                                  : "No policy ceiling reduced this decision."}
                              </p>
                              {capReasons.length ? (
                                <ul className="mt-2 space-y-1 text-xs leading-relaxed text-muted-foreground">
                                  {capReasons.map((reason) => (
                                    <li key={reason} className="flex gap-2">
                                      <span aria-hidden>&bull;</span>
                                      <span>{reason}</span>
                                    </li>
                                  ))}
                                </ul>
                              ) : (
                                <p className="mt-1 text-xs text-muted-foreground">
                                  The exported row contains no active cap reason.
                                </p>
                              )}
                            </div>
                            <FieldList fields={policyFields} columns={4} />
                          </TabsContent>

                          <TabsContent value="gates">
                            <FieldList fields={gateFields} columns={4} />
                          </TabsContent>

                          <TabsContent value="coverage" className="space-y-5">
                            <FieldList fields={coverageFields} columns={4} />
                            <div>
                              <h3 className="text-sm font-medium">Value evidence inputs</h3>
                              <p className="mt-1 text-xs text-muted-foreground">
                                Coverage counts only inputs applicable to this row&apos;s sector and evidence state.
                              </p>
                              {valueAudit.length ? (
                                <div className="mt-3 overflow-x-auto rounded-row border border-border">
                                  <table className="w-full min-w-[640px] text-left text-xs">
                                    <thead className="bg-muted/40 text-muted-foreground">
                                      <tr>
                                        <th scope="col" className="px-3 py-2 font-medium">Input</th>
                                        <th scope="col" className="px-3 py-2 font-medium">Weight</th>
                                        <th scope="col" className="px-3 py-2 font-medium">Status</th>
                                        <th scope="col" className="px-3 py-2 font-medium">Source or reason</th>
                                      </tr>
                                    </thead>
                                    <tbody className="divide-y divide-border">
                                      {valueAudit.map((item) => (
                                        <tr key={item.input}>
                                          <th scope="row" className="px-3 py-2.5 font-medium">
                                            {VALUE_INPUT_LABELS[item.input] ?? item.input}
                                          </th>
                                          <td className="px-3 py-2.5 font-mono tabular-nums">
                                            {formatPercent(item.weight * 100, 0)}
                                          </td>
                                          <td className={`px-3 py-2.5 font-medium ${
                                            item.status === "available"
                                              ? "text-positive"
                                              : item.status === "missing"
                                                ? "text-caution"
                                                : "text-muted-foreground"
                                          }`}>
                                            {item.status === "not_applicable"
                                              ? "Not applicable"
                                              : item.status === "available"
                                                ? "Available"
                                                : "Missing"}
                                          </td>
                                          <td className="px-3 py-2.5 text-muted-foreground">
                                            {item.reason || item.source || MISSING}
                                            {item.reason && item.source ? ` Source: ${item.source}.` : ""}
                                          </td>
                                        </tr>
                                      ))}
                                    </tbody>
                                  </table>
                                </div>
                              ) : (
                                <p className="mt-3 rounded-row border border-border bg-muted/20 p-3 text-xs text-muted-foreground">
                                  Per-input availability will appear after the next snapshot is published.
                                </p>
                              )}
                            </div>
                          </TabsContent>
                        </Tabs>
                      </Panel>

                      {/*
                        Execution and counterfactual evidence. Neither moves the
                        research score, so they sit with the gate checks they feed
                        rather than among the Overview's scored evidence.
                      */}
                      <div className="grid gap-4 lg:grid-cols-2">
                        <Panel
                          title="Liquidity and execution"
                          info={
                            publicText(
                              admin,
                              factorModel
                                ? "Execution evidence. It never changes the research score, but it can cap BUY eligibility and therefore affect the rating and eligibility-class rank."
                                : "An execution overlay. It never changes the score, rating, or investment rank.",
                            ) || "Execution evidence. It never changes the research score."
                          }
                          className={market.nseEvidence ? undefined : "lg:col-span-2"}
                        >
                          <FieldList fields={liquidityFields} columns={2} />
                        </Panel>

                        {market.nseEvidence ? (
                          <Panel
                            title="Red-flag evidence"
                            tag="Not scored"
                            info="Counterfactual audit only. These never change the live score or rating."
                          >
                            <FieldList fields={redFlagFields} columns={2} />
                          </Panel>
                        ) : null}
                      </div>

                      <Panel
                        title="Complete source record"
                        info="Every field the screener exported for this row, including audit columns not surfaced above."
                      >
                        <PayloadExplorer payload={payload} />
                      </Panel>
                    </>
                  ),
                },
                ]
              : []),
          ]}
        />
    </ZoomIn>
  );
}
