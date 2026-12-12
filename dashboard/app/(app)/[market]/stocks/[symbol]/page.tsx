import { notFound } from "next/navigation";
import Link from "next/link";
import { ArrowLeft } from "lucide-react";

import { AddToWatchlist } from "@/components/watchlist/add-to-watchlist";
import { CompanyLogo } from "@/components/company-logo";
import { EntryBadge } from "@/components/entry-badge";
import { SymbolText } from "@/components/symbol-text";
import { LiveChange, LivePrice, LiveRatio } from "@/components/live-quote";
import { CallOutlook } from "@/components/stock/call-outlook";
import { CallTabs } from "@/components/stock/call-tabs";
import { getLatestConcalls } from "@/lib/concalls";
import { callPanels, runHasCall } from "@/lib/concalls.mjs";
import { ExpectationsGap } from "@/components/stock/expectations-gap";
import { decodeSeries, tailFromHistory, withTail } from "@/lib/price-series.mjs";
import { decodeSymbolParam } from "@/lib/symbol.mjs";
import { isAdmin } from "@/lib/auth";
import { cn } from "@/lib/utils";
import { PUBLISHED_SCORE_INFO, SHOW_VERDICT, publicText } from "@/lib/ratings.mjs";
import { marketFromSlug, marketPath } from "@/lib/markets";
import { ZoomIn } from "@/components/motion";
import { DecisionScore } from "@/components/stock/decision-score";
import { FactorBlocks, researchBasisNote } from "@/components/stock/factor-blocks";
import { FieldList, Panel, type Field } from "@/components/stock/field-list";
import { RankHistoryChart } from "@/components/stock/rank-history-chart";
import { PayloadExplorer } from "@/components/stock/payload-explorer";
import { ScoreWaterfall } from "@/components/stock/score-waterfall";
import { StageSummary, stageMarkers } from "@/components/stock/stage-summary";
import { Financials } from "@/components/stock/financials";
import { UpcomingResultChip } from "@/components/upcoming/upcoming-result-chip";
import { getUpcomingResultDate } from "@/lib/upcoming";
import { Shareholding } from "@/components/stock/shareholding";
import { Documents } from "@/components/stock/documents";
import { Announcements } from "@/components/stock/announcements";
import { getCompanyDocuments } from "@/lib/documents";
import { StockTabs } from "@/components/stock/stock-tabs";
import { PriceChart } from "@/components/stock/price-chart";
import { StockChart } from "@/components/stock/stock-chart";
import { NotRatedBadge } from "@/components/new-listing";
import { HalfYearResults } from "@/components/stock/half-year-results";
import { NewListingView } from "@/components/stock/new-listing-view";
import { SectorPeers } from "@/components/stock/sector-peers";
import { IndexMemberships } from "@/components/stock/index-memberships";
import { readIndexSymbols, readSector, readSectorSymbols } from "@/lib/sector-objects";
import { byNseGroup, stockIndices } from "@/lib/indices.mjs";
import { stockIndustry, stockSectorSlug } from "@/lib/sectors.mjs";
import {
  Tabs,
  TabsContent,
  TabsList,
  TabsTrigger,
} from "@/components/ui/tabs";
import {
  formatDate,
  formatMoney,
  formatMoneyCompact,
  formatNumber,
  formatPercent,
  formatRatioAsPercent,
  formatScore,
  MISSING,
} from "@/lib/format";
import {
  dataQuality,
  dcfStatus,
  eligibilityClass,
  marketRegime,
  primaryGate,
  stabilityStatus,
} from "@/lib/labels";
import {
  getFinancialStatements,
  getLatestRun,
  getNewListing,
  getIndexDirectory,
  getPriceCalendar,
  getPriceSeries,
  getPriceTail,
  getShareholding,
  getRankedCount,
  getStock,
  getStockHistory,
  STOCK_HISTORY_LIMIT,
} from "@/lib/queries";
import { getHalfYears } from "@/lib/results";
import { getWatchlistMembership, getWatchlists } from "@/lib/watchlists";

export const dynamic = "force-dynamic";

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

/** Gain or loss colour, and none for a return that was not reported. */
function changeTone(value: number | null | undefined): string {
  if (value === null || value === undefined || value === 0) return "";
  return value > 0 ? "text-positive" : "text-negative";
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

export async function generateMetadata({
  params,
}: PageProps<"/[market]/stocks/[symbol]">) {
  const { market, symbol } = await params;
  // The same ticker is a different company in each market, so the title says
  // which one -- otherwise two open tabs of "TCS" are indistinguishable.
  const label = marketFromSlug(market)?.label;
  const ticker = decodeSymbolParam(symbol).toUpperCase();
  return { title: label ? `${ticker} · ${label}` : ticker };
}

export default async function StockPage({
  params,
  searchParams,
}: PageProps<"/[market]/stocks/[symbol]">) {
  // Next.js 16: params and searchParams are Promises.
  const { market: marketSlug, symbol: rawSymbol } = await params;
  const { tab } = await searchParams;
  const market = marketFromSlug(marketSlug)!;
  // Whether the host hands this back percent-encoded varies, and ten tickers
  // contain an ampersand. Decoding is idempotent here, so it is correct either
  // way. See lib/symbol.mjs.
  const symbol = decodeSymbolParam(rawSymbol);

  // Every read starts now, and each waits only on what it actually needs: the
  // snapshot row on the run date, the chart's tail on the base series' last
  // session. Everything else is independent of both. Awaited in stages, this
  // was four round trips end to end (~1.2s measured); started together the
  // longest chain is two.
  //
  // Statements are fetched on every view, not only when the Financials tab is
  // asked for: they are one small row, and having them in hand is what makes
  // the tab switch instant instead of a server round trip.
  //
  // The viewer's own lists, and which of them already hold this symbol, are
  // needed to render the Watch control's initial checked state, so they are
  // fetched here rather than by the client on open -- a popover that opens
  // empty and then fills in is worse than one that opens correct. The
  // company's newest call rides along: one row, and "What management said"
  // reads it when it is newer than the call this run scored. On a new listing
  // these three go unused; that is three small reads on a rare page, against a
  // round trip on every scored one.
  const runRead = getLatestRun(market.code);
  const rowRead = runRead.then((run) =>
    run ? getStock(market.code, run.run_date, symbol) : null,
  );
  const seriesRead = getPriceSeries(market.code, symbol);
  // Which sector page and NSE industry the stock has; display evidence, so a failed read drops only them.
  const sectorSymbolsRead = readSectorSymbols(market.code).catch(() => null);
  const historyRead = getStockHistory(market.code, symbol);
  // Sessions since the base series was last rebuilt. The cutoff is the base's
  // own last_session; with no base there is nothing to append to, and the
  // daily rows alone would draw an unadjusted stub. The rank history already
  // read covers it unless the base is older than that window; only then is it
  // a read of its own.
  const tailRead = Promise.all([seriesRead, historyRead]).then(([series, rows]) =>
    series
      ? (tailFromHistory(rows, series.last_session, STOCK_HISTORY_LIMIT) ??
        getPriceTail(market.code, symbol, series.last_session))
      : [],
  );

  const [
    run,
    row,
    history,
    priceSeries,
    priceTail,
    sessions,
    financials,
    shareholding,
    documents,
    watchlists,
    watchlistMembership,
    latestCalls,
    upcomingResult,
    rankedCount,
    halfYears,
    sector,
    sectorSymbols,
    indexLinks,
  ] = await Promise.all([
    runRead,
    rowRead,
    historyRead,
    seriesRead,
    tailRead,
    getPriceCalendar(market.code),
    getFinancialStatements(market.code, symbol),
    getShareholding(market.code, symbol),
    getCompanyDocuments(market.code, symbol),
    getWatchlists(market.code),
    getWatchlistMembership(market.code, symbol),
    getLatestConcalls(market.code, symbol),
    getUpcomingResultDate(
      market.code,
      symbol,
      new Intl.DateTimeFormat("en-CA", { timeZone: market.timezone }).format(new Date()),
    ),
    // "Rank of N" counts ranked companies only; row_count includes the unrated.
    runRead.then((r) => (r ? getRankedCount(market.code, r.run_date, r.row_count) : 0)),
    getHalfYears(market.code, symbol),
    // The stock's sector, for the peers panel; display evidence, so a failed read only drops it.
    Promise.all([rowRead, sectorSymbolsRead])
      .then(([r, index]) => {
        const slug = r && stockSectorSlug(index?.symbols, r.symbol, r.sector);
        return slug ? readSector(market.code, slug) : null;
      })
      .catch(() => null),
    sectorSymbolsRead,
    // The NSE indices the stock is listed in; display evidence, so a failed read drops only the links.
    Promise.all([readIndexSymbols(market.code), getIndexDirectory(market.code)])
      .then(([symbols, directory]) => stockIndices(symbols, symbol, directory))
      .catch(() => []),
  ]);
  if (!run) notFound();

  if (!row) {
    // Not in the scored universe. A recent listing still gets a page -- its
    // facts, why it is waiting, and its statements -- instead of a 404 that
    // reads as "the screener has never heard of this company".
    const listing = await getNewListing(market.code, symbol);
    if (!listing) notFound();
    return (
      <NewListingView
        listing={listing}
        market={market}
        financials={financials}
        shareholding={shareholding}
        watchlists={watchlists}
        watchlistMembership={watchlistMembership}
        priceSeries={priceSeries}
        sessions={sessions ?? []}
        priceTail={priceTail}
        asOf={run.price_bar_as_of}
        tab={typeof tab === "string" ? tab : "overview"}
      />
    );
  }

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
    decodeSeries(priceSeries, sessions ?? []).points,
    priceTail,
  );
  const derivedChange1d =
    chartPoints.length >= 2
      ? (() => {
          const previous = chartPoints[chartPoints.length - 2].close;
          const latest = chartPoints[chartPoints.length - 1].close;
          return previous > 0 ? (latest / previous - 1) * 100 : null;
        })()
      : null;
  const change1d = row.pct_change_1d ?? derivedChange1d;
  const industry = stockIndustry(sectorSymbols?.industries, row.symbol, row.industry);

  const payload = row.payload ?? {};
  const callTabs = callPanels(payload, latestCalls);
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
  // Ratings are admin-only (lib/ratings.mjs); the row arrives without them.
  const admin = await isAdmin();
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
  const ma50 = numeric(payload, "MA50");
  const priceVsMa50 =
    row.current_price !== null && ma50 !== null && ma50 > 0
      ? ((row.current_price / ma50) - 1) * 100
      : null;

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

  // Headline-first: each panel below shows its first few fields (`visible`)
  // and keeps the rest behind "Show more", so these lists lead with what a
  // reader scans for and the full set stays one tap away.
  // The price ratios follow the live quote during the session; the run
  // scored the close's.
  const live = { symbol: row.symbol, barDate: row.price_bar_as_of };
  const fundamentalFields: Field[] = [
    { label: "PE", value: <LiveRatio {...live} metric="pe_ratio" close={row.pe_ratio} format="number1" /> },
    { label: "ROE", value: formatRatioAsPercent(row.roe) },
    {
      label: "Debt / equity",
      value: row.debt_to_equity === null
        ? MISSING
        : `${formatNumber(row.debt_to_equity / 100, 2)}×`,
      hint: `${text(payload, "Debt_to_Equity_Source") === MISSING ? "Provider value" : `Source: ${text(payload, "Debt_to_Equity_Source")}`}; normalized from percentage points to a debt/equity multiple.`,
    },
    { label: "Revenue growth", value: formatRatioAsPercent(row.revenue_growth, 1, true) },
    { label: "Earnings growth", value: formatRatioAsPercent(row.earnings_growth, 1, true) },
    {
      label: "Coverage",
      value: formatRatioAsPercent(row.fundamental_coverage, 0),
      tone:
        factorModel
          ? buyFundamentalCoverageMargin !== null &&
            buyFundamentalCoverageMargin < 0
            ? "caution"
            : "default"
          : (row.fundamental_coverage ?? 1) < 0.55
            ? "caution"
            : "default",
      hint: factorModel
        ? `${row.fund_fields_present ?? MISSING} of ${row.fund_fields_expected ?? MISSING} expected fields. Model 5.0 applies the coverage floors configured for this run.`
        : `${row.fund_fields_present ?? MISSING} of ${row.fund_fields_expected ?? MISSING} fields the selected sector model expects.${admin ? " BUY needs 55%, STRONG BUY 75%." : ""}`,
    },
    { label: "Fundamental score", value: formatScore(row.fundamental_score) },
    { label: "Model", value: row.fundamental_model ?? MISSING },
    { label: "PB", value: <LiveRatio {...live} metric="pb_ratio" close={row.pb_ratio} format="number2" /> },
    {
      label: "ROA",
      value: formatRatioAsPercent(numeric(payload, "ROA")),
      hint: text(payload, "ROA_Source") === MISSING
        ? undefined
        : `Source: ${text(payload, "ROA_Source")}.`,
    },
    {
      label: "Current ratio",
      value: formatNumber(numeric(payload, "Current_Ratio"), 2),
      hint: text(payload, "Current_Ratio_Source") === MISSING
        ? undefined
        : `Source: ${text(payload, "Current_Ratio_Source")}.`,
    },
    {
      label: "EV / EBITDA",
      value: (
        <LiveRatio {...live} metric="ev_ebitda" close={numeric(payload, "EV_EBITDA")} format="number2" />
      ),
      hint: pick(payload, "EV_EBITDA_Price_Aligned") === true
        ? "Recomputed against the completed-session price."
        : undefined,
    },
    { label: "Valuation pts", value: text(payload, "Fund_Valuation_Points") },
    { label: "Quality pts", value: text(payload, "Fund_Quality_Points") },
    { label: "Growth pts", value: text(payload, "Fund_Growth_Points") },
    { label: "Income pts", value: text(payload, "Fund_Income_Points") },
    {
      label: "Market cap",
      value: <LiveRatio {...live} metric="market_cap" close={row.market_cap} format="money" />,
    },
  ];

  const technicalFields: Field[] = [
    { label: "Technical score", value: formatScore(row.technical_score) },
    {
      label: "Coverage",
      value: formatRatioAsPercent(row.technical_coverage, 0),
      tone: factorModel
        ? buyTechnicalCoverageMargin !== null && buyTechnicalCoverageMargin < 0
          ? "caution"
          : "default"
        : (row.technical_coverage ?? 1) < 0.75
          ? "caution"
          : "default",
      hint: factorModel
        ? "Model 5.0 applies the technical-coverage floor configured for this run; missing inputs also shrink the observed score toward neutral."
        : "The observed score is shrunk toward neutral by this factor when inputs are missing.",
    },
    {
      label: "Price vs MA50",
      value: formatPercent(priceVsMa50, 2, true),
      hint: "Current completed-session price relative to the MA50 level.",
    },
    {
      label: "MA50 slope (20 sessions)",
      value: formatPercent(numeric(payload, "MA50_Slope_Pct"), 2, true),
      hint: "Change in the MA50 itself over 20 trading sessions; it is not price versus MA50.",
    },
    { label: "RSI 14", value: formatNumber(row.rsi_14, 1) },
    { label: "ADX 14", value: formatNumber(row.adx_14, 1) },
    {
      label: "Observed score",
      value: formatScore(numeric(payload, "Technical_Observed_Score")),
      hint: "Before the coverage shrink.",
    },
    { label: "MA20", value: formatMoney(numeric(payload, "MA20"), market, 1) },
    { label: "MA50", value: formatMoney(ma50, market, 1) },
    { label: "1M change", value: formatPercent(row.pct_change_1m, 1, true) },
    { label: "3M change", value: formatPercent(row.pct_change_3m, 1, true) },
    { label: "6M change", value: formatPercent(row.pct_change_6m, 1, true) },
    { label: "Demand proxy", value: text(payload, "Demand_Proxy_Status") },
    { label: "CMF 21", value: formatNumber(numeric(payload, "CMF_21"), 3) },
    { label: "Volume ratio", value: formatNumber(numeric(payload, "Vol_Ratio"), 2) },
  ];

  const dcf = dcfStatus(row.dcf_status);

  const dcfFields: Field[] = [
    { label: "Status", value: dcf.label, hint: publicText(admin, dcf.meaning) || undefined },
    {
      label: factorModel ? "Counted in the Value block" : "Counted in the blend",
      value: row.dcf_blend_eligible ? "Yes" : "No",
      tone: row.dcf_blend_eligible ? "positive" : "muted",
      hint: factorModel
        ? row.dcf_blend_eligible
          ? "Included once inside the Value block; no separate post-research adjustment."
          : "Visible as audit evidence but excluded from the Value block."
        : row.dcf_blend_eligible
          ? undefined
          : "Neutral audit evidence: contributes zero to the score.",
    },
    { label: "Base-case upside", value: formatRatioAsPercent(row.dcf_base_case_upside, 1, true) },
    { label: "Implied 5Y FCF CAGR", value: formatRatioAsPercent(numeric(payload, "DCF_Implied_FCF_CAGR")) },
    { label: "Valuation score", value: formatScore(row.dcf_valuation_score) },
    { label: "Assessment", value: row.dcf_assessment ?? MISSING },
    { label: "FCF yield", value: formatRatioAsPercent(numeric(payload, "DCF_FCF_Yield")) },
    { label: "Implied terminal growth", value: formatRatioAsPercent(numeric(payload, "DCF_Implied_Terminal_Growth")) },
    { label: "Discount rate", value: formatRatioAsPercent(numeric(payload, "DCF_Discount_Rate")) },
    { label: "Cash-flow basis", value: text(payload, "DCF_Cash_Flow_Basis") },
  ];

  const transcriptFields: Field[] = [
    { label: "Status", value: row.transcript_status ?? MISSING },
    { label: "Call date", value: formatDate(text(payload, "Transcript_Call_Date")) },
    { label: "Tone score", value: formatScore(row.transcript_score) },
    { label: "Outlook score", value: formatScore(numeric(payload, "Transcript_Outlook_Score")) },
    {
      label: "Counted in the score",
      value: row.transcript_scoring_eligible ? "Yes" : "No",
      tone: row.transcript_scoring_eligible ? "positive" : "muted",
      hint: row.transcript_scoring_eligible
        ? "Measured against the median call of the run, so it can add or subtract."
        : "Shown for context; not counted in any score.",
    },
    { label: "Evidence period", value: text(payload, "Transcript_Evidence_Period") },
    { label: "Expected period", value: text(payload, "Transcript_Expected_Period") },
    { label: "Age (days)", value: row.transcript_age_days ?? MISSING },
    { label: "Guidance", value: row.transcript_guidance ?? MISSING },
    { label: "Risk", value: text(payload, "Transcript_Risk") },
    { label: "Management confidence", value: text(payload, "Transcript_Management_Confidence") },
  ];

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
                <span className="font-mono text-[1.75rem] font-bold leading-tight tracking-tight">
                  <SymbolText symbol={row.symbol} sme={row.is_sme} />
                </span>
                <span className="text-heading font-normal text-muted-foreground">
                  {row.company}
                </span>
              </h1>
              {row.unrated_reason ? <NotRatedBadge size="md" /> : <EntryBadge row={row} size="md" />}
            </div>
            {/* Right-aligned, beside the identity rather than down with the
                numbers. Watching is a decision about this company, not a fact
                about its current evidence. */}
            <div className="ml-auto shrink-0 self-start">
              <AddToWatchlist
                symbol={row.symbol}
                lists={watchlists}
                memberOf={watchlistMembership}
              />
            </div>
          </div>

          <p className="mt-1.5 text-xs text-muted-foreground">
            {sector ? (
              <Link
                prefetch={false}
                href={marketPath(market.slug, `/sectors/${sector.slug}`)}
                className="rounded underline decoration-border underline-offset-2 transition-colors hover:text-foreground hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                {sector.name}
              </Link>
            ) : (
              (row.sector ?? MISSING)
            )}
            {industry ? ` · ${industry}` : ""} · Market cap{" "}
            {formatMoneyCompact(row.market_cap, market)} · Prices as of{" "}
            {formatDate(row.price_bar_as_of ?? run.price_bar_as_of)}
          </p>
          {indexLinks.length ? <IndexMemberships market={market.slug} sections={byNseGroup(indexLinks)} /> : null}
          {row.unrated_reason ? (
            <p className="mt-2 text-sm text-muted-foreground">
              {row.unrated_reason}. It has no score or rank until the run has what it needs.
            </p>
          ) : null}

          {/*
            Rank and score lead: they are what the page exists to explain, and
            every panel below is evidence for them. Six tiles also fill the 2-
            and 3-column phone and tablet grids exactly; five left a hole.
          */}
          <dl className={cn("mt-5 grid grid-cols-2 gap-px overflow-hidden rounded-row bg-border", verdict ? "sm:grid-cols-3 lg:grid-cols-6" : "lg:grid-cols-4")}>
            {[
              ...(verdict ? [{
                label: "Rank",
                value: (
                  <>
                    {row.investment_rank ?? MISSING}
                    <span className="ml-1 text-xs font-normal text-muted-foreground">
                      of {formatNumber(rankedCount, 0)}
                    </span>
                  </>
                ),
                tone: "",
              },
              {
                label: "Score",
                value: formatScore(row.final_score ?? row.evidence_score),
                tone: "",
              }] : []),
              {
                label: "Price",
                value: (
                  <LivePrice
                    symbol={row.symbol}
                    barDate={row.price_bar_as_of}
                    close={row.current_price}
                  />
                ),
                tone: "",
              },
              {
                label: "1D",
                value: (
                  <LiveChange
                    symbol={row.symbol}
                    barDate={row.price_bar_as_of}
                    change={change1d}
                  />
                ),
                tone: "",
              },
              {
                label: "1M",
                value: formatPercent(row.pct_change_1m, 1, true),
                tone: changeTone(row.pct_change_1m),
              },
              {
                label: "3M",
                value: formatPercent(row.pct_change_3m, 1, true),
                tone: changeTone(row.pct_change_3m),
              },
            ].map((stat) => (
              <div key={stat.label} className="bg-muted/40 px-4 py-3">
                <dt className="text-[11px] uppercase tracking-wider text-muted-foreground">
                  {stat.label}
                </dt>
                <dd className={`tabular mt-0.5 text-lead font-semibold ${stat.tone}`}>
                  {stat.value}
                </dd>
              </div>
            ))}
          </dl>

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
              <PriceChart
                series={priceSeries}
                sessions={sessions ?? []}
                tail={priceTail}
                height={300}
                markers={stageMarkers(row)}
                live={{ symbol: row.symbol, barDate: row.price_bar_as_of ?? null }}
              />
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
              content: (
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
                    title={verdict ? "Published score" : "How it measures up"}
                    info={
                      !verdict ? (
                        <p>
                          How this stock compares with every stock in the{" "}
                          {market.label} market on the last run, one measure at a
                          time. Facts, not a recommendation.
                        </p>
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
                            <p>{researchBasisNote(row)}</p>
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
                      {factorModel ? (
                        <FactorBlocks row={row} admin={verdict} />
                      ) : verdict ? (
                        <ScoreWaterfall row={row} />
                      ) : null}
                    </div>
                  </Panel>

                  {verdict ? (
                    <Panel
                      title="Rank history"
                      info={`Position in the ${market.label} universe on each run, #1 at the top.`}
                    >
                      <RankHistoryChart history={history} />
                    </Panel>
                  ) : null}

                  <ExpectationsGap data={expectations} market={market} />

                  {callTabs.length > 1 ? (
                    <CallTabs
                      panels={callTabs.map((panel) => ({ kind: panel.kind, body: <CallOutlook {...panel} bare /> }))}
                    />
                  ) : callTabs.length ? (
                    <CallOutlook {...callTabs[0]} />
                  ) : null}

                  {factorModel ? (
                    <Panel
                      title="Stage"
                      tag="Not scored"
                      info={
                        <>
                          <p>
                            Where the stock is in its cycle, from the 50/150/200-day
                            averages, and what it has done since. The chart&apos;s
                            Stage 2 and S3/S4 markers are these dates.
                          </p>
                          <p>
                            Shown, not scored: adding it to the ranking lowered
                            returns in every validation window, so the rank and
                            rating ignore it.
                          </p>
                        </>
                      }
                    >
                      <StageSummary
                        row={row}
                        asOf={row.price_bar_as_of ?? run.price_bar_as_of}
                        market={market}
                      />
                    </Panel>
                  ) : null}

                  <div className="grid gap-4 lg:grid-cols-2">
                    <Panel
                      title="Fundamentals"
                      info="Scored by the sector-specific model named below, not a single generic ratio set."
                    >
                      <FieldList fields={fundamentalFields} columns={2} visible={6} />
                    </Panel>

                    <Panel
                      title="Technicals"
                      info="All indicators computed on the same completed daily bar."
                    >
                      <FieldList fields={technicalFields} columns={2} visible={6} />
                    </Panel>

                    <Panel
                      title="Reverse DCF"
                      info="Solves the assumptions implied by today's market cap. Evidence, not a target price."
                      // Alone on its row when there is no call to pair it with.
                      className={runHasCall(row.transcript_status) ? undefined : "lg:col-span-2"}
                    >
                      <FieldList fields={dcfFields} columns={2} visible={4} />
                    </Panel>

                    {runHasCall(row.transcript_status) ? (
                      <Panel
                        title="Management transcript"
                        info="How the latest call sounded (tone) and what it said (outlook), each against the median call."
                      >
                        <FieldList fields={transcriptFields} columns={2} visible={5} />
                      </Panel>
                    ) : null}
                  </div>

                  {market.nseEvidence ? null : (
                    <p className="px-1 text-xs leading-relaxed text-muted-foreground">
                      The red-flag feed and impact cost are
                      collected for NSE listings only, so they play no part in a{" "}
                      {market.label} score.
                    </p>
                  )}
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
                  <Financials
                    data={financials}
                    market={market}
                    symbol={row.symbol}
                    asOf={row.price_bar_as_of ?? run.price_bar_as_of}
                  />
                  <HalfYearResults halfYears={halfYears} market={market} />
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
                        <Shareholding data={shareholding} market={market} symbol={row.symbol} />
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
                    key: "documents",
                    label: "Documents",
                    content: (
                      <Panel
                        title="Documents"
                        info="Links to the company's filings and documents on the exchange, newest first. Nothing is copied here."
                      >
                        <Documents rows={documents} symbol={row.symbol} />
                      </Panel>
                    ),
                  },
                ]
              : []),
            {
              key: "audit",
              label: "Audit",
              content: (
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
          ]}
        />
    </ZoomIn>
  );
}
