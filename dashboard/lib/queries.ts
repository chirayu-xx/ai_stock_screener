import "server-only";

import { cache } from "react";

import { isAdmin } from "@/lib/auth";
import { gridProjection } from "@/lib/columns";
import { SHOW_VERDICT, isVerdictField, withoutRatings, withoutVerdict } from "@/lib/ratings.mjs";
import { RANGES, columnBounds } from "@/lib/screener-ranges.mjs";
import { SIZE_UNITS } from "@/lib/event-filters.mjs";
import { RUN_COLUMNS as SCORE_RUN_COLUMNS, formatWeights, parseWeights, rankScores, scoreRun } from "@/lib/custom-score.mjs";
import {
  priceCalendarPath,
  priceSeriesPath,
  readMarketObject,
  snapshotPayloadPath,
} from "@/lib/market-data";
import {
  LIVE_MOVERS_LIMIT,
  normalizeLiveMarket,
  type LiveMarket,
} from "@/lib/live-market";
import { readsFromCloudflare } from "@/lib/db/market-repository";
import { createAdminClient } from "@/lib/supabase/admin";
import { createClient } from "@/lib/supabase/server";
import { indexSlug, withNseIndices } from "@/lib/indices.mjs";
import { readIndexBarDirectory, readIndexMembers } from "@/lib/sector-objects";
import { BSE_SUFFIX } from "@/lib/listing.mjs";
import { cachedOr, sharedRead } from "@/lib/home-cache";
import { readCallOutlooks } from "@/lib/concalls";
import { outlookSince } from "@/lib/concalls.mjs";
import type { Reader } from "@/lib/results";
import { sharedMemo } from "@/lib/shared-memo.mjs";
import { createDayMemo, localDay, MARKET_DAY_COLUMNS, marketDayFromRow, type MarketDay } from "@/lib/market-calendar.mjs";
import type { MarketCode } from "@/lib/markets";
import type {
  HistoryRow,
  IndexInfo,
  MoverRow,
  ScreenerFilters,
  ScreenerRun,
  StageBreak,
  SearchEntry,
  SnapshotRow,
  SnapshotRowWithPayload,
} from "@/lib/types";

export const PAGE_SIZE = 100;

/** PostgREST caps a single response; anything universe-wide must be paged. */
const FETCH_CHUNK = 1000;

/**
 * Chunk offsets for a universe-wide read, given a known row count.
 *
 * The run manifest already carries `row_count`, so the number of chunks is
 * known before the first request. That lets a full-universe read issue its
 * chunks concurrently instead of discovering the end by walking them one at a
 * time -- three sequential round trips become one round trip's worth of wall
 * clock. Callers without a count fall back to the sequential walk.
 */
function chunkOffsets(rowCount: number): number[] {
  const chunks = Math.max(1, Math.ceil(rowCount / FETCH_CHUNK));
  return Array.from({ length: chunks }, (_, index) => index * FETCH_CHUNK);
}

/**
 * Columns the on-screen grid renders, when nothing is hidden.
 *
 * Derived from the column registry rather than listed here, so a column and the
 * fields it reads are declared in one place and cannot drift apart -- the way
 * `pb_ratio` and `roe` once did in the export, where the column map named them
 * but the select did not and they were written empty for every row.
 *
 * This read is payload-bound rather than latency-bound: measured against this
 * database, 100 rows of 61 columns is 155 KB and 301 ms, while the same 100
 * rows of the ~34 columns the grid actually displays is 66 KB and 171 ms --
 * within noise of the 167 ms network round trip. Every unused column is pure
 * transfer cost on every sort, filter and page change, which is why hiding a
 * column narrows this select instead of only hiding cells in the browser.
 *
 * Sorting is unaffected by what is selected: `.order()` runs in Postgres, so a
 * sortable column need not appear here. The CSV export needs a different and
 * partly wider set, which is why EXPORT_COLUMNS exists separately.
 */
const GRID_COLUMNS = gridProjection([]);

/**
 * Columns the CSV export writes.
 *
 * A superset of the grid in places and a subset in others, so it is listed
 * independently. `pb_ratio` and `roe` appear in the export's own column map but
 * were missing from the single shared select, which meant those two columns
 * were written empty for every row -- selecting them here is what fixes that.
 */
const EXPORT_COLUMNS = [
  "run_date",
  "symbol",
  "company",
  "sector",
  "investment_rank",
  "actionable_rank",
  "fundamental_score",
  "technical_score",
  "combined_score",
  "evidence_score",
  "decision_score",
  "final_score",
  "rating",
  "buy_eligible",
  "strong_buy_eligible",
  "rating_capped",
  "rating_cap_reason",
  "decision_cap_reason",
  "gate_failure_count",
  "gate_failures",
  "fundamental_coverage",
  "technical_coverage",
  "fund_fields_present",
  "fund_fields_expected",
  "current_price",
  "pct_change_1d",
  "pct_change_1m",
  "pct_change_3m",
  "market_cap",
  "pe_ratio",
  // Written by the export's column map but previously never selected, so these
  // two were emitted empty for every row.
  "pb_ratio",
  "roe",
  "dcf_status",
  "dcf_base_case_upside",
  "dcf_valuation_score",
  "transcript_status",
  "transcript_scoring_eligible",
  "transcript_guidance",
  "red_flag_status",
  "red_flag_severity",
  "shadow_red_flag_would_change",
  "liquidity_grade",
  "portfolio_actionable",
  "median_turnover_20d_inr",
  "price_bar_aligned",
  // The session of current_price, so the grid knows whether a live quote is
  // newer (see lib/live-quotes.mjs).
  "price_bar_as_of",
  "fund_data_stale",
  // Model 5.0. Null on 4.x rows; the export writes them regardless so a
  // downstream consumer can tell which model scored the run.
  "factor_model_applied",
  "research_score",
  "quality_percentile",
  "growth_percentile",
  "momentum_percentile",
  "risk_percentile",
  "eligibility_class",
  "primary_gate",
  "gate_severity",
  "research_rating",
  "policy_eligible_rating",
  "execution_status",
  "market_regime",
  "price_to_ma200_pct",
  "ma200_slope_pct",
  "momentum_12_1_pct",
  "rs_market_6m_pct",
  "roic",
  // Entry timing. Null on 4.x runs and on runs published before stages existed.
  "stage",
  "days_in_stage",
  "advance_age_days",
  "rs_rating",
  "rs_rating_change_1m",
  "entry_state",
].join(",");

/** Sorts whose order is the rating's (or its eligibility class's): refused to a non-admin. */
const RATING_DERIVED_SORTS = new Set(["rating", "decision_score", "eligibility_class", "gate_severity", "actionable_rank"]);

const SORTABLE = new Set([
  "investment_rank",
  "actionable_rank",
  "decision_score",
  "final_score",
  "evidence_score",
  "fundamental_score",
  "technical_score",
  "current_price",
  "pct_change_1d",
  "pct_change_1m",
  "pct_change_3m",
  "market_cap",
  "pe_ratio",
  "dcf_base_case_upside",
  "median_turnover_20d_inr",
  "symbol",
  "company",
  "sector",
  "rating",
  // Model 5.0. eligibility_class ascends by default like the rank columns,
  // because class 0 (clears every gate) is the best, not the worst.
  "research_score",
  "quality_percentile",
  "growth_percentile",
  "momentum_percentile",
  "value_percentile",
  "risk_percentile",
  "eligibility_class",
  "gate_severity",
  "price_to_ma200_pct",
  "momentum_12_1_pct",
  "rs_market_6m_pct",
  "roic",
  // Entry timing.
  "rs_rating",
  "rs_rating_change_1m",
  "days_in_stage",
  "advance_age_days",
  "stage2_entry_date",
]);

/** Sort keys where a LOWER value is better, so they default to ascending. */
const ASCENDING_BY_DEFAULT = new Set([
  "eligibility_class",
  "gate_severity",
  // Fewest days first: the freshest stage transitions are what a stage column
  // is sorted to find.
  "days_in_stage",
  "advance_age_days",
]);

/**
 * Run manifest columns, minus `manifest` itself.
 *
 * That one jsonb column is 7.1 KB of an 8.2 KB row and nothing in the dashboard
 * reads it -- it is an archival record of the run, kept for forensics against
 * the database rather than for display. Selecting it cost 256 ms against 172 ms
 * for the same row without it, on every page load, because this read sits on the
 * critical path in the app layout.
 *
 * Listed explicitly rather than filtered client-side because PostgREST has no
 * "everything except" syntax. A new run column must be added here to reach the
 * dashboard, which is the cost of the 84 ms.
 */
const RUN_COLUMNS = [
  "run_date",
  "generated_at_utc",
  "price_bar_as_of",
  "analysis_as_of",
  "row_count",
  "model_version",
  "recommendation_policy_version",
  "output_schema_version",
  "model_validation_status",
  "config_sha256",
  "git_sha",
  "git_dirty",
  "market_calendar_version",
  "universe_selected_count",
  "technical_requested_count",
  "technical_collected_count",
  "technical_failed_count",
  "fundamental_missing_count",
  "strong_buy_count",
  "buy_count",
  "hold_count",
  "reduce_count",
  "sell_count",
  "sectors",
  "factor_model_applied",
  "ingested_at",
].join(",");

/**
 * The newest run each viewer has read, kept for RUN_MEMO_MS.
 *
 * Nearly every page waits on the run before its own query can start, because
 * that query is keyed on the run date: a sort or page change on the screener
 * was two round trips end to end, the manifest and then the rows, and the
 * manifest changes once a day. Remembering it turns that into one.
 *
 * Keyed by the viewer, not shared between them. An entry is only ever a row
 * that viewer's own RLS-checked read returned, so nobody is served a row their
 * session could not have read; what it trades is freshness -- a run published
 * in the last RUN_MEMO_MS, or an invitation withdrawn in it, reaches this read
 * that much later. The rows behind the manifest are still read live under RLS.
 * Module scope, so it lives as long as the server instance and is simply empty
 * on a cold one.
 */
/** `rows` as this viewer may see them: ratings are admin-only, the verdict nobody's (lib/ratings.mjs). */
async function forViewer<T>(rows: T[]): Promise<T[]> {
  if (!(await isAdmin())) return rows.map((row) => withoutRatings(row) as T);
  return SHOW_VERDICT ? rows : rows.map((row) => withoutVerdict(row) as T);
}

const RUN_MEMO_MS = 120_000;
const RUN_MEMO_MAX = 500;
const runMemo = new Map<string, { at: number; run: ScreenerRun }>();

/**
 * Wrapped in React's cache() so the shell layout, the screener layout and the
 * page itself share one round trip rather than asking three times per render.
 */
export const getLatestRun = cache(
  async (market: MarketCode): Promise<ScreenerRun | null> => {
  const supabase = await createClient();
  // Verified locally against the cached signing key, as in lib/auth.ts: no
  // round trip, and a forged cookie yields no viewer and so no memo.
  const { data: auth } = await supabase.auth.getClaims();
  const viewer = auth?.claims?.sub;
  const key = viewer ? `${viewer}:${market}` : null;
  const remembered = key ? runMemo.get(key) : undefined;
  if (remembered && Date.now() - remembered.at < RUN_MEMO_MS) {
    return (await forViewer([remembered.run]))[0];
  }

  const { data, error } = await supabase
    .from("screener_runs_visible")
    .select(RUN_COLUMNS)
    .eq("market", market)
    // The publisher reserves a run_date with row_count=0 before writing its
    // dependent rows, then replaces this with the completed manifest. Never
    // let an in-flight or abandoned reservation displace the last good run.
    .gt("row_count", 0)
    .order("run_date", { ascending: false })
    .limit(1)
    .maybeSingle();

  if (error) {
    console.error("getLatestRun failed", error.message);
    return null;
  }
  const run = data as unknown as ScreenerRun | null;
  if (key && run) {
    if (runMemo.size >= RUN_MEMO_MAX) runMemo.clear();
    runMemo.set(key, { at: Date.now(), run });
  }
  return run && (await forViewer([run]))[0];
  },
);

export async function getRecentRuns(
  market: MarketCode,
  limit = 30,
): Promise<ScreenerRun[]> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("screener_runs_visible")
    // Same exclusion as getLatestRun, and it matters more here: 30 runs of the
    // 7.1 KB manifest is ~213 KB transferred to render a list of dates.
    .select(RUN_COLUMNS)
    .eq("market", market)
    .gt("row_count", 0)
    .order("run_date", { ascending: false })
    .limit(limit);

  if (error) {
    console.error("getRecentRuns failed", error.message);
    return [];
  }
  // Double cast, as in getSnapshotPage: a runtime column string gives
  // PostgREST's generic no shape to infer, so it widens to GenericStringError[].
  return forViewer((data ?? []) as unknown as ScreenerRun[]);
}

/**
 * Filtered, sorted, paginated grid read.
 *
 * Filtering runs in Postgres rather than the browser so the page weight stays
 * constant as the universe grows, and so a filter reflects the whole universe
 * rather than whatever subset happened to be loaded.
 *
 * The projection follows the caller's hidden-column set, so hiding columns is a
 * transfer saving on every subsequent sort, filter and page change rather than
 * only a visual one. An explicit `columns` option still wins, which is how the
 * export asks for its own wider set.
 *
 * `symbols` restricts the read to an explicit set, which is what lets the
 * watchlist page reuse this function whole rather than growing a parallel query
 * that would have to re-implement the projection, the sort whitelist, all
 * fourteen filters and the pagination -- and then drift from them.
 */
export async function getSnapshotPage(
  market: MarketCode,
  runDate: string,
  filters: ScreenerFilters,
  options: {
    columns?: string;
    symbols?: readonly string[];
    /**
     * Restrict to one Market-page breadth list (`hi`, `s2`, ...). Read
     * through the `breadth_snapshot` function rather than an `in` filter: a
     * list runs to ~2,000 symbols, well past what fits in a URL.
     */
    breadth?: string;
    industry?: string;
  } = {},
): Promise<{ rows: SnapshotRow[]; total: number }> {
  const supabase = await createClient();
  const admin = await isAdmin();
  // A rating filter or sort would reveal the rating it filters on.
  if (!admin) {
    filters = { ...filters, rating: [], buyEligibleOnly: false, excludeCapped: false, eligibility: [], actionableOnly: false };
    if (filters.sort && RATING_DERIVED_SORTS.has(filters.sort)) filters.sort = undefined;
  }
  // The model's score and rank are nobody's, admins' included: neither sort nor filter on them.
  if (!(admin && SHOW_VERDICT)) {
    if (filters.sort && isVerdictField(filters.sort)) filters = { ...filters, sort: "market_cap", dir: undefined };
    filters = { ...filters, minScore: undefined };
  }
  const projection =
    options.columns ??
    (filters.hiddenColumns?.length
      ? gridProjection(filters.hiddenColumns)
      : GRID_COLUMNS);

  // An empty restriction means "nothing", never "everything" (see the symbols filter below).
  if (options.symbols && !options.symbols.length) return { rows: [], total: 0 };

  /** The run's rows under these filters, reading `select`; the grid and the weighted ranking share it. */
  const build = (select: string, withCount: boolean) => {
    // PostgREST applies the same select, filters, order and range to a
    // set-returning function as to the table, so everything below is shared.
    const source = options.breadth
      ? supabase
          .rpc(
            "breadth_snapshot",
            { p_market: market, p_metric: options.breadth },
            withCount ? { count: "exact" } : undefined,
          )
          .select(select)
      : supabase.from("screener_snapshot_visible").select(select, withCount ? { count: "exact" } : undefined);

    let query = source.eq("market", market).eq("run_date", runDate);

    // A company the run could not rate has a page and a row, but no score or
    // rank to sort, total or export: it is listed apart (getUnratedRows). A
    // watchlist still shows the ones it holds.
    if (!options.symbols && !options.breadth) query = query.is("unrated_reason", null);

    if (options.industry) {
      query = query.eq("industry", options.industry);
    }

    if (options.symbols) {
      // An empty restriction means "nothing", never "everything". Falling through
      // to an unrestricted read would show an empty watchlist the entire
      // universe, which is the worst possible failure for this feature.
      // PostgREST expresses this as `symbol=in.(A,B,C)` in the query string, so
      // the set size is bounded by URL length. WATCHLIST_MAX_SYMBOLS keeps it
      // inside a couple of kilobytes.
      query = query.in("symbol", [...options.symbols]);
    }

    if (filters.q?.trim()) {
      const term = filters.q.trim().replace(/[%,()]/g, "");
      if (term) {
        query = query.or(`symbol.ilike.%${term}%,company.ilike.%${term}%`);
      }
    }
    if (filters.rating?.length) {
      query = query.in("rating", filters.rating);
    }
    if (filters.sector?.length) {
      query = query.in("sector", filters.sector);
    }
    // Filter on the number the table displays. Since Model 5.1 that is the
    // uncapped published score; filtering on the capped decision_score would
    // silently exclude rows whose visible score is inside the requested range.
    if (typeof filters.minScore === "number") {
      query = query.gte("final_score", filters.minScore);
    }
    if (typeof filters.maxScore === "number") {
      query = query.lte("final_score", filters.maxScore);
    }
    if (filters.actionableOnly) {
      query = query.eq("portfolio_actionable", true);
    }
    if (filters.buyEligibleOnly) {
      query = query.eq("buy_eligible", true);
    }
    if (filters.excludeCapped) {
      query = query.or("rating_capped.is.null,rating_capped.eq.false");
    }
    if (filters.hasTranscript) {
      query = query.eq("transcript_scoring_eligible", true);
    }
    if (filters.redFlagsOnly) {
      query = query.gt("red_flag_severity", 0);
    }
    // Model 5.0 filters. On a 4.x run these columns are null, and PostgREST
    // comparison operators exclude nulls, so applying one would empty the grid
    // rather than be ignored. That is the correct behaviour -- the filter asks
    // for evidence the run does not have -- and the filter bar hides these
    // controls entirely unless the run used the factor model.
    if (filters.eligibility?.length) {
      const classes = filters.eligibility
        .map((value) => Number(value))
        .filter((value) => Number.isInteger(value));
      if (classes.length) {
        query = query.in("eligibility_class", classes);
      }
    }
    if (filters.aboveMa200) {
      query = query.gte("price_to_ma200_pct", 0);
    }
    // Entry timing. Null on runs without stages, so these empty the grid there
    // for the same reason the factor filters do; the filter bar hides them.
    if (filters.stage?.length) {
      query = query.in("stage", filters.stage);
    }
    // One exchange, not both: a row is either NSE-listed or BSE-only.
    const listing = new Set(filters.listing ?? []);
    if (listing.has("nse") !== listing.has("bse")) {
      query = listing.has("bse")
        ? query.like("symbol", `%${BSE_SUFFIX}`)
        : query.not("symbol", "like", `%${BSE_SUFFIX}`);
    }
    // Every numeric range (lib/screener-ranges.mjs). A row with no value is
    // excluded, as PostgREST drops nulls from a comparison: a bound cannot vouch
    // for a figure that was never reported.
    for (const range of RANGES) {
      const value = filters.ranges?.[range.key];
      if (!value) continue;
      const { min, max } = columnBounds(range, value, SIZE_UNITS[market].factor);
      if (min !== undefined) query = query.gte(range.column, min);
      if (max !== undefined) query = query.lte(range.column, max);
    }
    if (filters.industry?.length) query = query.in("industry", filters.industry);
    const board = new Set(filters.board ?? []);
    if (board.has("main") !== board.has("sme")) query = query.eq("is_sme", board.has("sme"));
    if (filters.liquidity?.length) query = query.in("liquidity_grade", filters.liquidity);
    if (filters.dcf?.length) query = query.in("dcf_assessment", filters.dcf);
    if (filters.guidance?.length) query = query.in("transcript_guidance", filters.guidance);
    return query;
  };

  const page = Math.max(1, filters.page ?? 1);
  const from = (page - 1) * PAGE_SIZE;

  // A score the viewer built from their own weights (lib/custom-score.mjs), worked out over
  // the whole run (its percentile and medians are the run's, whatever the filters) and
  // ordered here, since Postgres cannot sort by it; the page is then read by symbol.
  const weights = parseWeights(filters.weights);
  const scores = weights ? await runScores(supabase, market, runDate, weights) : null;
  if (weights && !scores) return { rows: [], total: 0 };
  if (scores && filters.sort === "custom_score") {
    const chunk = (at: number, withCount: boolean) =>
      build("symbol", withCount).order("symbol", { ascending: true }).range(at, at + FETCH_CHUNK - 1);
    const first = await chunk(0, true);
    const offsets: number[] = [];
    for (let at = FETCH_CHUNK; at < (first.count ?? 0); at += FETCH_CHUNK) offsets.push(at);
    const results = [first, ...(await Promise.all(offsets.map((at) => chunk(at, false))))];
    const failed = results.find((result) => result.error);
    if (failed?.error) {
      console.error("getSnapshotPage (weighted) failed", failed.error.message);
      return { rows: [], total: 0 };
    }
    const symbols = results.flatMap((result) => ((result.data ?? []) as unknown as { symbol: string }[]).map((row) => row.symbol));
    const ranked = rankScores(scores, symbols, filters.dir);
    const slice = ranked.slice(from, from + PAGE_SIZE);
    if (!slice.length) return { rows: [], total: ranked.length };
    const { data, error } = await build(projection, false).in("symbol", slice.map((entry) => entry.symbol));
    if (error) {
      console.error("getSnapshotPage (weighted) failed", error.message);
      return { rows: [], total: 0 };
    }
    const bySymbol = new Map(((data ?? []) as unknown as SnapshotRow[]).map((row) => [row.symbol, row]));
    const rows = slice.flatMap(({ symbol, score }) => {
      const row = bySymbol.get(symbol);
      return row ? [{ ...row, custom_score: score }] : [];
    });
    return { rows: await forViewer(rows), total: ranked.length };
  }

  const query = build(projection, true);

  const sortColumn =
    filters.sort && SORTABLE.has(filters.sort) ? filters.sort : "market_cap";
  const ascending = filters.dir
    ? filters.dir === "asc"
    : sortColumn.endsWith("rank") || ASCENDING_BY_DEFAULT.has(sortColumn);

  // nullsFirst:false keeps rows with no value for the sort key at the bottom,
  // so an unranked or uncovered stock never displaces a scored one at the top.
  const { data, error, count } = await query
    .order(sortColumn, { ascending, nullsFirst: false })
    .order("symbol", { ascending: true })
    .range(from, from + PAGE_SIZE - 1);

  if (error) {
    console.error("getSnapshotPage failed", error.message);
    return { rows: [], total: 0 };
  }

  const rows = (data ?? []) as unknown as SnapshotRow[];
  return {
    rows: await forViewer(
      scores ? rows.map((row) => ({ ...row, custom_score: scores.get(row.symbol) ?? null })) : rows,
    ),
    total: count ?? 0,
  };
}

/**
 * Slim universe index for instant client-side typeahead.
 *
 * ~2,400 entries at five short fields each compresses to well under 100 KB,
 * which buys a keystroke-latency search with no network round trip. The full
 * grid still filters server-side; this only powers "jump to a stock".
 */
const searchIndexMemo = sharedMemo<SearchEntry[]>(60_000);

export const getSearchIndex = cache(
  async (
    market: MarketCode,
    runDate: string,
    rowCount?: number,
  ): Promise<SearchEntry[]> => {
    const supabase = await createClient();
    const select = "symbol, company, rating, logo_domain";
    // The index is built here and shipped to the browser, so a viewer's copy carries no rating.
    const admin = await isAdmin();
    const toEntry = (row: Record<string, unknown>): SearchEntry => ({
      s: row.symbol as string,
      c: (row.company as string) ?? "",
      r: null,
      g: admin ? (row.rating as string | null) : null,
      d: null,
      l: (row.logo_domain as string | null) ?? null,
    });

    const chunk = (offset: number) =>
      supabase
        .from("screener_snapshot_visible")
        .select(select)
        .eq("market", market)
        .eq("run_date", runDate)
        .order("market_cap", { ascending: false, nullsFirst: false })
        .order("symbol", { ascending: true })
        .range(offset, offset + FETCH_CHUNK - 1);

    // Everyone but an admin gets the same index, so it is read once for all of them (not once per viewer,
    // 5 requests and ~4,700 rows each time) and kept in R2 and, for a minute, in the instance's memory.
    // No rating, rank or score is read on the shared path (lib/ratings.mjs).
    if (!admin && rowCount && rowCount > 0) {
      const shared = (offset: number) =>
        searchIndexMemo(`${market}:${runDate}:${offset}`, () =>
          cachedOr(
            // v2: a viewer's copy carries no rank or score and is ordered by size, not by rank.
            "search-index-v2",
            market,
            3600,
            async (db) => {
              const { data, error } = await (db ?? supabase)
                .from(db ? "screener_snapshot" : "screener_snapshot_visible")
                .select("symbol, company, logo_domain")
                .eq("market", market)
                .eq("run_date", runDate)
                .order("market_cap", { ascending: false, nullsFirst: false })
                // A tie-break: rows of equal size must not move between chunks.
                .order("symbol", { ascending: true })
                .range(offset, offset + FETCH_CHUNK - 1);
              if (error) throw new Error(error.message);
              return (data ?? []).map((row) => toEntry(row as Record<string, unknown>));
            },
            [runDate, String(offset)],
          ),
        );
      try {
        return (await Promise.all(chunkOffsets(rowCount).map(shared))).flat();
      } catch (error) {
        console.error("getSearchIndex failed", error instanceof Error ? error.message : error);
        return [];
      }
    }

    if (rowCount && rowCount > 0) {
      const results = await Promise.all(chunkOffsets(rowCount).map(chunk));
      const entries: SearchEntry[] = [];
      for (const { data, error } of results) {
        if (error) {
          console.error("getSearchIndex failed", error.message);
          continue;
        }
        for (const row of data ?? []) entries.push(toEntry(row));
      }
      return entries;
    }

    const entries: SearchEntry[] = [];
    for (let offset = 0; ; offset += FETCH_CHUNK) {
      const { data, error } = await chunk(offset);
      if (error) {
        console.error("getSearchIndex failed", error.message);
        break;
      }
      if (!data?.length) break;
      for (const row of data) entries.push(toEntry(row));
      if (data.length < FETCH_CHUNK) break;
    }
    return entries;
  },
);

/** The facts about one company a feed filter can test; see lib/event-filters.mjs. */
export type CompanyFacts = {
  symbol: string;
  industry: string | null;
  market_cap: number | null;
  turnover: number | null;
  pe_ratio: number | null;
  final_score: number | null;
  /** For the company's logo on a feed row; not a filter. */
  logo_domain: string | null;
};

/** One cross-instance entry for the whole list, so a fresh instance makes one cache read, not five (0.7-2.2 s each from R2). */
const factsMemo = sharedMemo<CompanyFacts[]>(60_000);

/**
 * Every company in the latest run with the facts a feed is filtered by.
 *
 * Notifications and Concalls rows carry a symbol and no size or industry, so
 * their filters are answered from the run instead. Null when there is no run
 * or any part of the read failed -- a partial list would silently hide the
 * companies in the missing part, so the caller is told there is nothing to
 * filter by and shows the feed unfiltered.
 */
export const getCompanyFacts = cache(
  async (market: MarketCode): Promise<CompanyFacts[] | null> => {
    const run = await getLatestRun(market);
    if (!run) return null;
    // The score is nobody's (lib/ratings.mjs), so every viewer shares one cross-instance read.
    const supabase = await createClient();
    try {
      return await factsMemo(`${market}:${run.run_date}`, () =>
        cachedOr(
          "facts",
          market,
          900,
          (db) => readAllFacts(db ?? supabase, market, run, db ? "screener_snapshot" : "screener_snapshot_visible", false),
          [run.run_date, "all"],
        ),
      );
    } catch (error) {
      console.error("getCompanyFacts failed", error instanceof Error ? error.message : error);
      return null;
    }
  },
);

/** The run's whole facts list, chunk by chunk in parallel; a cached loader, so it reads only the client it is handed. */
async function readAllFacts(
  supabase: Awaited<ReturnType<typeof createClient>>,
  market: MarketCode,
  run: { run_date: string; row_count: number },
  table: string,
  withScore: boolean,
): Promise<CompanyFacts[]> {
  const chunks = await Promise.all(
    chunkOffsets(run.row_count).map((offset) => readFactChunk(supabase, market, run.run_date, offset, table, withScore)),
  );
  return chunks.flat();
}

/** One chunk of the run's company facts; throws on a failed read so a cache never keeps it. */
async function readFactChunk(
  supabase: Awaited<ReturnType<typeof createClient>>,
  market: MarketCode,
  runDate: string,
  offset: number,
  table: string,
  withScore: boolean,
): Promise<CompanyFacts[]> {
  const { data, error } = await supabase
    .from(table)
    .select(`symbol, industry, market_cap, median_turnover_20d_inr, pe_ratio, logo_domain${withScore ? ", final_score" : ""}`)
    .eq("market", market)
    .eq("run_date", runDate)
    .order("symbol", { ascending: true })
    .range(offset, offset + FETCH_CHUNK - 1);
  if (error) throw new Error(error.message);
  return ((data ?? []) as unknown as Record<string, unknown>[]).map((row) => ({
    symbol: row.symbol as string,
    industry: row.industry as string | null,
    market_cap: row.market_cap as number | null,
    turnover: row.median_turnover_20d_inr as number | null,
    pe_ratio: row.pe_ratio as number | null,
    final_score: (row.final_score as number | null | undefined) ?? null,
    logo_domain: row.logo_domain as string | null,
  }));
}

/**
 * Did this run score with the Model 5.0 factor architecture?
 *
 * Asked of the run rather than of the current page, because the page is
 * already filtered: a filter that returns no rows would otherwise hide the
 * factor columns and controls exactly when the user is trying to adjust them.
 * A run is entirely one model or the other, so one row settles it.
 */
export const runUsesFactorModel = cache(
  async (market: MarketCode, runDate: string): Promise<boolean> => {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("screener_snapshot_visible")
    .select("symbol")
    .eq("market", market)
    .eq("run_date", runDate)
    .eq("factor_model_applied", true)
    .limit(1);

  if (error) {
    // A pre-migration database has no such column. Falling back to "4.x" keeps
    // the dashboard working instead of failing the whole page render.
    console.error("runUsesFactorModel failed", error.message);
    return false;
  }
  return (data?.length ?? 0) > 0;
});

/**
 * One snapshot row with its complete source record.
 *
 * The record is a Storage object beside the run (lib/market-data.ts); a row
 * published before it moved there still carries it in `payload`. The object
 * is asked for alongside the row, so the page waits for one round trip, not
 * two. A missing object leaves an empty payload, which the page renders as
 * fields not reported rather than failing.
 */
export async function getStock(
  market: MarketCode,
  runDate: string,
  symbol: string,
): Promise<SnapshotRowWithPayload | null> {
  const supabase = await createClient();
  const code = symbol.toUpperCase();
  // The payload holds the ratings, so the bucket's policy keeps `snapshot-payload/`
  // from viewers (storage/market_data_storage.sql); the server reads it as the
  // service role and only returns it once the viewer's own row query has passed.
  const payloadReader = createAdminClient() ?? supabase;
  const [{ data, error }, stored] = await Promise.all([
    supabase
      .from("screener_snapshot_visible")
      .select("*")
      .eq("market", market)
      .eq("run_date", runDate)
      .eq("symbol", code)
      .maybeSingle(),
    readMarketObject<Record<string, unknown>>(payloadReader, snapshotPayloadPath(market, runDate, code)),
  ]);

  if (error) {
    console.error("getStock failed", error.message);
    return null;
  }
  if (!data) return null;
  // The stored payload is the publisher's, ratings included, so it is redacted here.
  const row = { ...data, payload: data.payload ?? stored ?? {} } as SnapshotRowWithPayload;
  return (await forViewer([row]))[0];
}

/**
 * The encoded daily price series for one symbol, plus the shared calendar.
 *
 * Both are objects in the `market-data` Storage bucket (lib/market-data.ts),
 * not table rows. The calendar is one object per market -- NSE and NYSE
 * sessions do not line up -- and is `cache()`d per request, so a page that
 * renders several charts pays for it once.
 *
 * Returns null rather than throwing when an object is missing, so the rest of
 * the stock page renders normally without a chart.
 */
export const getPriceCalendar = cache(
  async (market: MarketCode): Promise<string[] | null> => {
  const supabase = await createClient();
  const calendar = await readMarketObject<{ sessions?: string }>(supabase, priceCalendarPath(market));
  if (!calendar?.sessions) return null;
  try {
    return JSON.parse(calendar.sessions) as string[];
  } catch {
    console.error("getPriceCalendar: sessions is not valid JSON");
    return null;
  }
});

export type PriceSeriesRow = {
  session_deltas: string;
  closes: string;
  volumes: string;
  points: number;
  first_session: string;
  last_session: string;
};

export async function getPriceSeries(
  market: MarketCode,
  symbol: string,
): Promise<PriceSeriesRow | null> {
  const supabase = await createClient();
  return readMarketObject<PriceSeriesRow>(supabase, priceSeriesPath(market, symbol.toUpperCase()));
}

export type FinancialStatementSeries = {
  periods: string[];
  rows: Record<string, (number | null)[]>;
};

export type FinancialStatementsRow = {
  statements: {
    v: number;
    annual?: {
      income?: FinancialStatementSeries;
      balance?: FinancialStatementSeries;
      cashflow?: FinancialStatementSeries;
    };
    quarterly?: { income?: FinancialStatementSeries };
  };
  has_data: boolean;
  currency: string;
  source: string;
  latest_annual: string | null;
  latest_quarter: string | null;
  fetched_at: string;
};

/**
 * Reported statements for the Financials tab: one small row per symbol,
 * refreshed in the background by workers/financial_statements.py. Null means
 * the worker has not reached this symbol yet (or the table is not deployed),
 * which the tab distinguishes from `has_data: false` -- "the source reports
 * nothing".
 */
export async function getFinancialStatements(
  market: MarketCode,
  symbol: string,
): Promise<FinancialStatementsRow | null> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("financial_statements")
    .select("statements, has_data, currency, source, latest_annual, latest_quarter, fetched_at")
    .eq("market", market)
    .eq("symbol", symbol.toUpperCase())
    .maybeSingle();

  if (error) {
    console.error("getFinancialStatements failed", error.message);
    return null;
  }
  return (data as FinancialStatementsRow | null) ?? null;
}

/** One quarter's shareholding pattern as filed. See storage/shareholding_schema.sql. */
export type ShareholdingPatternRow = {
  period_end: string;
  filed_at: string;
  document_url: string;
  promoter: number | null;
  fii: number | null;
  dii: number | null;
  public: number | null;
  shareholders: number | null;
  holders: { name: string; group: "promoter" | "fii" | "dii" | "public"; pct: number; shares: number | null }[];
};

export type BulkBlockDealRow = {
  kind: "bulk" | "block";
  deal_date: string;
  client_name: string;
  side: string;
  quantity: number;
  price: number;
  remarks: string | null;
};

export type Shareholding = {
  patterns: ShareholdingPatternRow[];
  deals: BulkBlockDealRow[];
};

/** Deals listed on the tab: the newest, which on any company is years of them. */
const DEALS_SHOWN = 200;

/**
 * The Shareholding tab's filings and deals (workers/shareholding.py). NSE
 * only; any other market has neither and is not asked. Like the statements,
 * read on every view so the tab switch needs no round trip.
 */
export async function getShareholding(
  market: MarketCode,
  symbol: string,
): Promise<Shareholding | null> {
  if (market !== "NSE") return null;
  const supabase = await createClient();
  const code = symbol.toUpperCase();
  const [patterns, deals] = await Promise.all([
    supabase
      .from("shareholding_patterns")
      .select("period_end, filed_at, document_url, promoter, fii, dii, public, shareholders, holders")
      .eq("market", market)
      .eq("symbol", code)
      .order("period_end", { ascending: false })
      .limit(16),
    supabase
      .from("bulk_block_deals")
      .select("kind, deal_date, client_name, side, quantity, price, remarks")
      .eq("market", market)
      .eq("symbol", code)
      .order("deal_date", { ascending: false })
      .limit(DEALS_SHOWN),
  ]);
  if (patterns.error || deals.error) {
    console.error("getShareholding failed", (patterns.error ?? deals.error)!.message);
    return null;
  }
  return {
    patterns: (patterns.data ?? []) as ShareholdingPatternRow[],
    deals: (deals.data ?? []) as BulkBlockDealRow[],
  };
}

export type NewListingStatus =
  | "insufficient_history"
  | "below_liquidity_floor"
  | "no_price_data"
  | "pending_run";

/** A recent listing the latest run has not rated. See workers/new_listings.py. */
export type NewListingRow = {
  symbol: string;
  company: string | null;
  series: string | null;
  listed_on: string;
  status: NewListingStatus;
  sessions: number | null;
  sessions_required: number;
  first_session: string | null;
  first_close: number | null;
  last_session: string | null;
  last_close: number | null;
  change_since_first_pct: number | null;
  avg_turnover_20d: number | null;
  median_turnover_20d: number | null;
  turnover_floor: number;
  market_cap: number | null;
  /** Absent until the column's migration is applied; see new_listings_schema.sql. */
  logo_domain?: string | null;
  updated_at: string;
};

/*
 * Every column, deliberately. The table is narrow, and naming columns would
 * make the page fail outright between a deploy and the migration that adds a
 * new one (logo_domain did exactly that); with `*` it simply arrives when it
 * exists.
 */
const NEW_LISTING_COLUMNS = "*";

/**
 * Recent listings not yet rated, newest first. A few hundred rows at most, so
 * one read. Empty (not an error) when the table is not deployed or the market
 * has no listing dates.
 */
export const getNewListings = cache(
  async (market: MarketCode): Promise<NewListingRow[]> => {
    const supabase = await createClient();
    const { data, error } = await supabase
      .from("new_listings")
      .select(NEW_LISTING_COLUMNS)
      .eq("market", market)
      .order("listed_on", { ascending: false })
      .order("symbol", { ascending: true })
      .limit(1000);
    if (error) {
      console.error("getNewListings failed", error.message);
      return [];
    }
    return (data as unknown as NewListingRow[]) ?? [];
  },
);

/**
 * The listings shown after the ranked rows, newest first: `new_listings` minus
 * any symbol the given run already rates. The table refreshes after the
 * evening publish, so for a short window a just-rated symbol is in both.
 * `runDate` is the run `getLatestRun` returned, so a reserved, still-empty run
 * cannot hide the overlap. Empty -- never an error -- on any failure, so the
 * grid renders as it always did. `q` is the grid's own symbol/company search.
 */
export async function getNotRatedRows(
  market: MarketCode,
  runDate: string,
  q?: string,
): Promise<NewListingRow[]> {
  const listings = await getNewListings(market);
  if (!listings.length) return [];

  const supabase = await createClient();
  const rated = new Set<string>();
  // `in` rides in the URL, so ask in slices.
  for (let i = 0; i < listings.length; i += 200) {
    const { data, error } = await supabase
      .from("screener_snapshot_visible")
      .select("symbol")
      .eq("market", market)
      .eq("run_date", runDate)
      .in("symbol", listings.slice(i, i + 200).map((row) => row.symbol));
    if (error) {
      // Without the overlap check a rated symbol would show twice: show none.
      console.error("getNotRatedRows failed", error.message);
      return [];
    }
    for (const row of data ?? []) rated.add(row.symbol as string);
  }

  const term = q?.trim().toLowerCase();
  return listings.filter(
    (row) =>
      !rated.has(row.symbol) &&
      (!term ||
        row.symbol.toLowerCase().includes(term) ||
        (row.company ?? "").toLowerCase().includes(term)),
  );
}

export type UnratedRow = Pick<
  SnapshotRow,
  "symbol" | "company" | "logo_domain" | "is_sme" | "unrated_reason" | "current_price" | "market_cap" | "price_bar_as_of"
>;

/** Most unrated rows the Not rated list draws; the full set is searchable from the box above the grid. */
export const UNRATED_LIST_LIMIT = 100;

/**
 * The run's companies with no rating (an SME with no statement record yet, or
 * too little price history), largest first. `total` counts them all; `rows`
 * is the first UNRATED_LIST_LIMIT that match `q`. Empty on any failure.
 */
export async function getUnratedRows(
  market: MarketCode,
  runDate: string,
  q?: string,
): Promise<{ rows: UnratedRow[]; total: number }> {
  const supabase = await createClient();
  let query = supabase
    .from("screener_snapshot_visible")
    .select("symbol, company, logo_domain, is_sme, unrated_reason, current_price, market_cap, price_bar_as_of", { count: "exact" })
    .eq("market", market)
    .eq("run_date", runDate)
    .not("unrated_reason", "is", null);
  const term = q?.trim().replace(/[%,()]/g, "");
  if (term) query = query.or(`symbol.ilike.%${term}%,company.ilike.%${term}%`);
  const { data, error, count } = await query
    .order("market_cap", { ascending: false, nullsFirst: false })
    .limit(UNRATED_LIST_LIMIT);
  if (error) {
    console.error("getUnratedRows failed", error.message);
    return { rows: [], total: 0 };
  }
  return { rows: (data ?? []) as unknown as UnratedRow[], total: count ?? 0 };
}

/**
 * Companies in a run that carry a rank. `row_count` also counts the unrated
 * ones, so a "rank of N" or a universe tile reads this instead.
 */
export const getRankedCount = cache(
  async (market: MarketCode, runDate: string, rowCount: number): Promise<number> => {
    const supabase = await createClient();
    const { count, error } = await supabase
      .from("screener_snapshot_visible")
      .select("symbol", { count: "exact", head: true })
      .eq("market", market)
      .eq("run_date", runDate)
      .is("unrated_reason", null);
    if (error) {
      console.error("getRankedCount failed", error.message);
      return rowCount;
    }
    return count ?? rowCount;
  },
);

/** How many of a run's rows are companies listed on BSE alone (`SYMBOL.BO`). */
export const countBseOnly = cache(
  async (market: MarketCode, runDate: string): Promise<number> => {
    const supabase = await createClient();
    const { count, error } = await supabase
      .from("screener_snapshot_visible")
      .select("symbol", { count: "exact", head: true })
      .eq("market", market)
      .eq("run_date", runDate)
      .is("unrated_reason", null)
      .like("symbol", `%${BSE_SUFFIX}`);
    if (error) {
      console.error("countBseOnly failed", error.message);
      return 0;
    }
    return count ?? 0;
  },
);

export async function getNewListing(
  market: MarketCode,
  symbol: string,
): Promise<NewListingRow | null> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("new_listings")
    .select(NEW_LISTING_COLUMNS)
    .eq("market", market)
    .eq("symbol", symbol.toUpperCase())
    .maybeSingle();
  if (error) {
    console.error("getNewListing failed", error.message);
    return null;
  }
  return (data as unknown as NewListingRow | null) ?? null;
}

/**
 * Sessions observed after the published series ends.
 *
 * The base series is rebuilt from the archive only periodically, because it is
 * back-adjusted -- a new split has to restate every historical price, which an
 * append cannot do. Between rebuilds the daily run is already writing a row per
 * symbol into `screener_history`, so the chart reads that tail rather than
 * going stale.
 *
 * These closes are unadjusted, which is correct until the next corporate
 * action: they are on the same scale as the adjusted base right up to the
 * moment a split happens, after which a rebuild restates both.
 */
export async function getPriceTail(
  market: MarketCode,
  symbol: string,
  after: string,
): Promise<{ time: string; close: number; volume: number }[]> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("screener_history_visible")
    .select("observed_on, current_price, volume")
    .eq("market", market)
    .eq("symbol", symbol.toUpperCase())
    .gt("observed_on", after)
    .order("observed_on", { ascending: true });

  if (error) {
    // A stale tail is a far smaller problem than a blank stock page.
    console.error("getPriceTail failed", error.message);
    return [];
  }
  return (data ?? [])
    .filter((row) => row.current_price !== null && Number(row.current_price) > 0)
    .map((row) => ({
      time: row.observed_on as string,
      close: Number(row.current_price),
      volume: row.volume === null ? 0 : Number(row.volume),
    }));
}

/** Rows of rank history the stock page reads; also bounds `tailFromHistory`. */
export const STOCK_HISTORY_LIMIT = 180;

export async function getStockHistory(
  market: MarketCode,
  symbol: string,
  limit = STOCK_HISTORY_LIMIT,
): Promise<HistoryRow[]> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("screener_history_visible")
    .select(
      "observed_on, symbol, investment_rank, decision_score, final_score, fundamental_score, technical_score, rating, current_price, volume",
    )
    .eq("market", market)
    .eq("symbol", symbol.toUpperCase())
    .order("observed_on", { ascending: false })
    .limit(limit);

  if (error) {
    console.error("getStockHistory failed", error.message);
    return [];
  }
  // Reversed so charts read left-to-right in time order.
  return (await forViewer((data ?? []) as HistoryRow[])).reverse();
}

/**
 * Distinct sectors in a run.
 *
 * PostgREST has no DISTINCT, so this still reads one column across the whole
 * universe to collapse ~2,400 rows into ~11 values. Passing the manifest's
 * row count lets the chunks go out concurrently, and the result is invariant
 * per run, so the screener layout fetches it once rather than once per sort.
 */
export const getSectors = cache(
  async (
    market: MarketCode,
    runDate: string,
    rowCount?: number,
  ): Promise<string[]> => {
    const supabase = await createClient();
    const sectors = new Set<string>();

    const chunk = (offset: number) =>
      supabase
        .from("screener_snapshot_visible")
        .select("sector")
        .eq("market", market)
        .eq("run_date", runDate)
        .range(offset, offset + FETCH_CHUNK - 1);

    if (rowCount && rowCount > 0) {
      const results = await Promise.all(chunkOffsets(rowCount).map(chunk));
      for (const { data, error } of results) {
        if (error) {
          console.error("getSectors failed", error.message);
          continue;
        }
        for (const row of data ?? []) {
          if (row.sector) sectors.add(row.sector as string);
        }
      }
      return [...sectors].sort();
    }

    for (let offset = 0; ; offset += FETCH_CHUNK) {
      const { data, error } = await chunk(offset);
      if (error || !data?.length) break;
      for (const row of data) {
        if (row.sector) sectors.add(row.sector as string);
      }
      if (data.length < FETCH_CHUNK) break;
    }

    return [...sectors].sort();
  },
);

/**
 * Each sector's industries in one run, for the filter panel: the same for every
 * viewer and every request of the run, so it is one cross-instance read a run.
 */
export const getIndustries = cache(
  async (market: MarketCode, runDate: string, rowCount?: number): Promise<{ sector: string; industries: string[] }[]> => {
    const supabase = await createClient();
    const read = async (db?: Reader) => {
      const pairs = new Map<string, Set<string>>();
      const offsets = rowCount && rowCount > 0 ? chunkOffsets(rowCount) : [0];
      const results = await Promise.all(
        offsets.map((offset) =>
          (db ?? supabase)
            .from(db ? "screener_snapshot" : "screener_snapshot_visible")
            .select("sector, industry")
            .eq("market", market)
            .eq("run_date", runDate)
            .order("symbol", { ascending: true })
            .range(offset, offset + FETCH_CHUNK - 1),
        ),
      );
      for (const { data, error } of results) {
        if (error) throw new Error(error.message);
        for (const row of (data ?? []) as { sector: string | null; industry: string | null }[]) {
          if (!row.sector || !row.industry) continue;
          if (!pairs.has(row.sector)) pairs.set(row.sector, new Set());
          pairs.get(row.sector)!.add(row.industry);
        }
      }
      return [...pairs]
        .sort(([a], [b]) => a.localeCompare(b))
        .map(([sector, industries]) => ({ sector, industries: [...industries].sort() }));
    };
    try {
      return await cachedOr("industries", market, 3600, read, [runDate]);
    } catch (error) {
      console.error("getIndustries failed", error instanceof Error ? error.message : error);
      return [];
    }
  },
);

export type MoverBuckets = {
  /** The read failed: the buckets are empty because nothing was read, not because nothing moved. */
  failed: boolean;
  observedOn: string | null;
  previousOn: string | null;
  climbers: MoverRow[];
  fallers: MoverRow[];
  upgrades: MoverRow[];
  downgrades: MoverRow[];
  entrants: MoverRow[];
};

const RATING_ORDER: Record<string, number> = {
  SELL: 0,
  REDUCE: 1,
  HOLD: 2,
  BUY: 3,
  "STRONG BUY": 4,
};

function ratingRank(rating: string | null): number | null {
  if (!rating) return null;
  const value = RATING_ORDER[rating.trim().toUpperCase()];
  return value === undefined ? null : value;
}

/** What the Movers page and getMovers read; the view's sector and score-delta columns are not used. */
const MOVER_COLUMNS =
  "observed_on, symbol, company, investment_rank, prev_investment_rank, rank_change, rating, prev_rating, rating_changed, decision_score, final_score, prev_observed_on, is_new_entrant";

/**
 * Day-over-day movement, bucketed for display.
 *
 * The view already diffs against the previous *available* observation rather
 * than the previous calendar day, so a Monday is compared with Friday instead
 * of reporting the whole universe as new after every weekend.
 */
export async function getMovers(
  market: MarketCode,
  runDate: string,
  limit = 25,
): Promise<MoverBuckets> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("screener_movers")
    .select(MOVER_COLUMNS)
    .eq("market", market)
    .eq("observed_on", runDate);

  if (error) {
    console.error("getMovers failed", error.message);
    return {
      failed: true,
      observedOn: runDate,
      previousOn: null,
      climbers: [],
      fallers: [],
      upgrades: [],
      downgrades: [],
      entrants: [],
    };
  }

  // Redacted rows carry no rating change, so upgrades and downgrades come out empty.
  const rows = await forViewer((data ?? []) as MoverRow[]);
  const previousOn =
    rows.find((row) => row.prev_observed_on)?.prev_observed_on ?? null;

  const ranked = rows.filter(
    (row) => row.rank_change !== null && !row.is_new_entrant,
  );

  const climbers = [...ranked]
    .filter((row) => (row.rank_change ?? 0) > 0)
    .sort((a, b) => (b.rank_change ?? 0) - (a.rank_change ?? 0))
    .slice(0, limit);

  const fallers = [...ranked]
    .filter((row) => (row.rank_change ?? 0) < 0)
    .sort((a, b) => (a.rank_change ?? 0) - (b.rank_change ?? 0))
    .slice(0, limit);

  const changed = rows.filter(
    (row) => row.rating_changed && row.prev_rating && !row.is_new_entrant,
  );

  const direction = (row: MoverRow) => {
    const now = ratingRank(row.rating);
    const before = ratingRank(row.prev_rating);
    if (now === null || before === null) return 0;
    return now - before;
  };

  const upgrades = changed
    .filter((row) => direction(row) > 0)
    .sort((a, b) => direction(b) - direction(a))
    .slice(0, limit);

  const downgrades = changed
    .filter((row) => direction(row) < 0)
    .sort((a, b) => direction(a) - direction(b))
    .slice(0, limit);

  const entrants = rows
    .filter((row) => row.is_new_entrant)
    .sort(
      (a, b) => (a.investment_rank ?? 1e9) - (b.investment_rank ?? 1e9),
    )
    .slice(0, limit);

  return {
    failed: false,
    observedOn: runDate,
    previousOn,
    climbers,
    fallers,
    upgrades,
    downgrades,
    entrants,
  };
}

/**
 * Today's movers within each index, from the five-minute quotes.
 *
 * One call for every index: the `live_market` function returns the whole
 * answer (~15 KB) as one JSON value, so switching index on the page needs no
 * round trip. Null when the table or function is not deployed, or nothing is
 * quoted yet -- the page then leaves the section out.
 */
const liveMarketMemo = sharedMemo<{ data: unknown; error: { message: string } | null }>(60_000);

export const getLiveMarket = cache(async (
  market: MarketCode,
): Promise<{ live: LiveMarket | null; failed: boolean }> => {
  // The RPC's answer is the same for every viewer and the quotes move every
  // five minutes, so it is read once a minute per instance; ratings are
  // stripped per viewer below, after the memo.
  const admin = await isAdmin();
  // The admin flag is in the key: the RPC may answer an admin with more than a
  // viewer, and one must never be served the other's memo.
  const { data, error } = await liveMarketMemo(
    `${market}:${admin ? "admin" : "viewer"}`,
    async () => {
      if (readsFromCloudflare("live_quotes")) {
        // Imported here: lib/live-data reads the latest run from this module.
        const { liveMarketData, withMoverRatings } = await import("@/lib/live-data");
        return liveMarketData(market, LIVE_MOVERS_LIMIT).then(
          async (data) => ({ data: (admin ? await withMoverRatings(market, data) : data) as unknown, error: null }),
          (cause: unknown) => ({ data: null, error: { message: cause instanceof Error ? cause.message : String(cause) } }),
        );
      }
      const supabase = await createClient();
      return supabase.rpc("live_market", { p_market: market, p_limit: LIVE_MOVERS_LIMIT });
    },
    (result) => !result.error,
  );
  // A failed read is told apart from an empty one, so the page can say the
  // prices could not be read rather than that there are none.
  if (error) {
    console.error("getLiveMarket failed", error.message);
    return { live: null, failed: true };
  }
  return { live: normalizeLiveMarket(data, admin), failed: false };
});


/**
 * Full filtered result set for CSV export, paged past the PostgREST cap.
 *
 * Selects EXPORT_COLUMNS rather than the grid's leaner set: a download is not
 * latency-sensitive and is expected to carry every field the CSV declares.
 */
/**
 * Watched stocks that broke into Stage 3 or 4 after they were added.
 *
 * The P5 exit rule, as a reader-facing alert: in 2018-2026 selling a holding
 * the session after it broke into Stage 3 or 4 raised Sharpe and cut the worst
 * drawdown in both halves of the data (docs/Review/p5_stage_overlay_preregistration.md).
 * A symbol added while it was already in Stage 3/4 is not reported -- the rule
 * is about deterioration after the decision, not about the decision itself.
 *
 * One read for the whole list, restricted server-side to rows with a dated
 * breakdown, so the comparison with `added_at` runs on a handful of rows.
 */
export async function getStageBreaks(
  market: MarketCode,
  runDate: string,
  addedAt: Record<string, string>,
): Promise<StageBreak[]> {
  const symbols = Object.keys(addedAt);
  if (!runDate || !symbols.length) return [];
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("screener_snapshot_visible")
    .select("symbol, company, stage, breakdown_date, breakdown_age_days, breakdown_from")
    .eq("market", market)
    .eq("run_date", runDate)
    .in("symbol", symbols)
    .not("breakdown_date", "is", null);

  if (error) {
    // A failed read must not look like "nothing broke down"; it is logged and
    // the page shows no alert rather than a false all-clear message.
    console.error("getStageBreaks failed", error.message);
    return [];
  }
  type Row = Omit<StageBreak, "added_at">;
  return ((data ?? []) as Row[])
    .filter((row) => {
      const added = addedAt[row.symbol];
      // Compare calendar dates in IST: added_at is a timestamp, the breakdown
      // is an exchange session date. A break on the day of adding counts,
      // because the session that closed below the line had not been seen yet.
      const addedDay = new Date(added).toLocaleDateString("en-CA", {
        timeZone: "Asia/Kolkata",
      });
      return row.breakdown_date >= addedDay;
    })
    .map((row) => ({ ...row, added_at: addedAt[row.symbol] }))
    .sort((a, b) => b.breakdown_date.localeCompare(a.breakdown_date));
}

export async function getExportRows(
  market: MarketCode,
  runDate: string,
  filters: ScreenerFilters,
  maxRows = 5000,
): Promise<SnapshotRow[]> {
  const rows: SnapshotRow[] = [];
  for (let page = 1; rows.length < maxRows; page += 1) {
    const { rows: chunk, total } = await getSnapshotPage(
      market,
      runDate,
      { ...filters, page },
      { columns: EXPORT_COLUMNS },
    );
    rows.push(...chunk);
    if (!chunk.length || rows.length >= total) break;
  }
  return rows.slice(0, maxRows);
}

export type BreadthScope = "market" | "sector" | "industry" | "index";

export type BreadthGroup = {
  scope: BreadthScope;
  name: string;
  parent: string | null;
  members: number | null;
};

export type BreadthRow = BreadthGroup & {
  position: number | null;
  last_session: string;
  sessions: string;
  series: string;
};

const BREADTH_COLUMNS = "scope, name, parent, members, position, last_session, sessions, series";

/**
 * Everything the Market page draws: the groups a reader can filter to, the
 * selected group's breadth history, and the headline indices.
 *
 * Three reads, issued together. The group list selects no series, so it stays
 * a few KB however many industries there are; only the one group on screen
 * pays for its ~90 KB history. Returns empty results rather than throwing when
 * a read fails, with `failed` set, so the page can explain itself instead of
 * erroring -- and say the read failed rather than that nothing is published.
 */
export async function getMarketBreadth(
  market: MarketCode,
  selected: { scope: BreadthScope; name: string },
): Promise<{
  groups: BreadthGroup[];
  group: BreadthRow | null;
  indices: BreadthRow[];
  /** A read failed: what is missing is unknown, not unpublished. */
  failed: boolean;
}> {
  // Published once a day, same for every viewer, no rating: read once and
  // shared across instances (the group's ~90 KB history is its own entry).
  const read = <T,>(name: string, table: (db: Reader) => PromiseLike<{ data: T | null; error: { message: string } | null }>, extra: string[] = []) =>
    cachedOr<T | null>(name, market, 600, async (db) => {
      const { data, error } = await table(db ?? ((await createClient()) as unknown as Reader));
      if (error) {
        if (db) throw new Error(error.message);
        console.error("getMarketBreadth failed", error.message);
        failed = true;
      }
      return data;
    }, extra).catch((error) => {
      console.error("getMarketBreadth failed", error instanceof Error ? error.message : error);
      failed = true;
      return null;
    });
  // Set by the loader only on a cache miss that failed; a hit never failed.
  let failed = false;
  const [groups, group, indices] = await Promise.all([
    read<BreadthGroup[]>("breadth-groups", (db) =>
      db.from("market_breadth").select("scope, name, parent, members").eq("market", market).in("scope", ["market", "sector", "industry"]).order("name"),
    ),
    read<BreadthRow>("breadth-group", (db) =>
      db.from("market_breadth").select(BREADTH_COLUMNS).eq("market", market).eq("scope", selected.scope).eq("name", selected.name).maybeSingle(),
      [selected.scope, selected.name],
    ),
    read<BreadthRow[]>("breadth-indices", (db) =>
      db.from("market_breadth").select(BREADTH_COLUMNS).eq("market", market).eq("scope", "index").order("position"),
    ),
  ]);
  return { failed, groups: groups ?? [], group, indices: indices ?? [] };
}

/**
 * Every index the market publishes constituents or a level history for, in
 * the Market page's order: the live indices' own order first, then any index
 * that only has a chart, then NSE's own indices with candles (lib/indices.mjs
 * withNseIndices).
 *
 * `index_members` is read whole (~1,300 short rows across NSE's indices) and
 * counted here, since PostgREST's aggregates are off; it is paged because the
 * API caps a read at 1,000 rows. Cached per request, so the index page and
 * the search route each pay for it once, and remembered for two minutes per
 * server instance: it is the same for every viewer and changes once a day.
 */
export const getIndexDirectory = cache(async (market: MarketCode): Promise<IndexInfo[]> => {
  const remembered = directoryMemo.get(market);
  if (remembered && Date.now() - remembered.at < DIRECTORY_MEMO_MS) return remembered.directory;
  const { directory, complete } = await readIndexDirectory(market);
  // A read that errored (even one page of it) is partial; remembering it would hide indices for the whole window.
  if (complete && directory.length) directoryMemo.set(market, { at: Date.now(), directory });
  return directory;
});

const DIRECTORY_MEMO_MS = 120_000;
const directoryMemo = new Map<MarketCode, { at: number; directory: IndexInfo[] }>();

async function readIndexDirectory(market: MarketCode): Promise<{ directory: IndexInfo[]; complete: boolean }> {
  const supabase = await createClient();
  const page = (from: number) =>
    supabase
      .from("index_members")
      .select("index_name, position", { count: from === 0 ? "exact" : undefined })
      .eq("market", market)
      .order("position")
      .order("symbol")
      .range(from, from + FETCH_CHUNK - 1);

  const [first, charts, nse] = await Promise.all([
    page(0),
    supabase
      .from("market_breadth")
      .select("name, position")
      .eq("market", market)
      .eq("scope", "index")
      .order("position"),
    // NSE's own indices with candles (R2): the directory adds them; a miss leaves the rest whole.
    readIndexBarDirectory(market).catch((error) => {
      console.error("getIndexDirectory NSE indices failed", error);
      return null;
    }),
  ]);
  let complete = !first.error && !charts.error;
  if (first.error) console.error("getIndexDirectory members failed", first.error.message);
  if (charts.error) console.error("getIndexDirectory charts failed", charts.error.message);

  type MemberRow = { index_name: string; position: number };
  const rows: MemberRow[] = [...((first.data as MemberRow[] | null) ?? [])];
  const total = first.count ?? rows.length;
  if (total > rows.length) {
    const rest = await Promise.all(
      chunkOffsets(total)
        .filter((offset) => offset > 0)
        .map(page),
    );
    for (const result of rest) {
      if (result.error) {
        complete = false;
        console.error("getIndexDirectory members failed", result.error.message);
      }
      rows.push(...((result.data as MemberRow[] | null) ?? []));
    }
  }

  const listed = new Map<string, { position: number; members: number }>();
  for (const row of rows) {
    const entry = listed.get(row.index_name);
    if (entry) entry.members += 1;
    else listed.set(row.index_name, { position: row.position, members: 1 });
  }
  const charted = new Set(
    ((charts.data as { name: string }[] | null) ?? []).map((row) => row.name),
  );

  const ordered = [...listed.entries()]
    .sort((a, b) => a[1].position - b[1].position)
    .map(([name, entry]) => ({ name, members: entry.members as number | null }));
  for (const row of (charts.data as { name: string }[] | null) ?? []) {
    if (!listed.has(row.name)) ordered.push({ name: row.name, members: null });
  }
  const directory = withNseIndices(
    ordered.map(({ name, members }) => ({ slug: indexSlug(name), name, members, chart: charted.has(name) })),
    nse?.indices,
  );
  return { directory, complete };
}

/** One index's constituents as the provider lists them: `index_members` for a tracked index, R2 for NSE's others. */
export async function getIndexMembers(
  market: MarketCode,
  { name, slug, tracked }: Pick<IndexInfo, "name" | "slug" | "tracked">,
): Promise<{ symbol: string; company: string | null }[]> {
  if (!tracked) {
    const members = await readIndexMembers(market, slug).catch((error) => {
      console.error("getIndexMembers R2 failed", error);
      return null;
    });
    return members ?? [];
  }
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("index_members")
    .select("symbol, company")
    .eq("market", market)
    .eq("index_name", name)
    .order("symbol")
    .range(0, FETCH_CHUNK - 1);
  if (error) {
    console.error("getIndexMembers failed", error.message);
    return [];
  }
  return (data as { symbol: string; company: string | null }[] | null) ?? [];
}

/** One index's level history, as the Market page charts it. */
export async function getIndexChart(market: MarketCode, name: string): Promise<BreadthRow | null> {
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("market_breadth")
    .select(BREADTH_COLUMNS)
    .eq("market", market)
    .eq("scope", "index")
    .eq("name", name)
    .maybeSingle();
  if (error) console.error("getIndexChart failed", error.message);
  return (data as BreadthRow | null) ?? null;
}

/**
 * Which of `symbols` the run rates. An index lists stocks the screener has
 * no row for -- too new, too illiquid -- and those have no stock page, so the
 * index page names them apart from the table rather than dropping them.
 */
export async function getRatedSymbols(
  market: MarketCode,
  runDate: string,
  symbols: readonly string[],
): Promise<Set<string>> {
  if (!symbols.length) return new Set();
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("screener_snapshot_visible")
    .select("symbol")
    .eq("market", market)
    .eq("run_date", runDate)
    .in("symbol", [...symbols]);
  if (error) {
    console.error("getRatedSymbols failed", error.message);
    // Unknown is not "none rated": with no answer, name nobody as unrated.
    return new Set(symbols);
  }
  return new Set(((data as { symbol: string }[] | null) ?? []).map((row) => row.symbol));
}

/**
 * Today's calendar row, kept per server instance. It is the same for every
 * viewer and changes at most once a day, and it sits on every page's critical
 * path, so it is read once per DAY_MEMO_MS rather than per request. "No row"
 * and "table not applied" are kept too; any other error is not, so a blip is
 * retried. The key carries the local day, so midnight rolls over by itself.
 */
const DAY_MEMO_MS = 300_000;
const TABLE_MISSING = new Set(["PGRST205", "42P01"]);
const dayMemo = createDayMemo(DAY_MEMO_MS);

/**
 * The exchange calendar's row for today on the market's clock, or null: an
 * ordinary day, an empty table, and a table not yet applied all read the
 * same, so the page keeps the regular hours.
 */
export const getMarketDay = cache(
  async (market: MarketCode, timeZone: string): Promise<MarketDay | null> => {
    const day = localDay(Date.now(), timeZone);
    return dayMemo(`${market}:${day}`, Date.now(), async () => {
      const supabase = await createClient();
      const { data, error } = await supabase
        .from("market_calendar")
        .select(MARKET_DAY_COLUMNS)
        .eq("market", market)
        .eq("day", day)
        .maybeSingle();
      const row = marketDayFromRow(data);
      return { row, keep: !error || TABLE_MISSING.has(error.code) };
    });
  },
);

/**
 * The viewer's score (lib/custom-score.mjs) for every rated row of a run; null on a failed read.
 * Reads only columns every viewer sees, plus each company's latest call outlook from `concall_feed`.
 */
/**
 * "Your score" for every company in a run, by symbol. One mix is worked out once per run and
 * shared by every viewer and instance: reading the run and its calls is the costly part, and a
 * Worker request has a small CPU allowance.
 */
async function runScores(
  supabase: Awaited<ReturnType<typeof createClient>>,
  market: MarketCode,
  runDate: string,
  weights: Record<string, number>,
): Promise<Map<string, number | null> | null> {
  try {
    const scores = await sharedRead(
      "run-scores-v2", // v1 cached empty results read through the view
      market,
      3600,
      // The shared read runs as the service role, which the `*_visible` view returns no rows to; the
      // base table holds the same columns, and none read here is a rating field.
      (db) => readRunScores((db ?? supabase) as typeof supabase, db ? "screener_snapshot" : "screener_snapshot_visible", market, runDate, weights),
      [runDate, formatWeights(weights)],
    );
    return new Map(Object.entries(scores));
  } catch (error) {
    console.error("runScores failed", error instanceof Error ? error.message : error);
    return null;
  }
}

async function readRunScores(
  supabase: Awaited<ReturnType<typeof createClient>>,
  table: "screener_snapshot" | "screener_snapshot_visible",
  market: MarketCode,
  runDate: string,
  weights: Record<string, number>,
): Promise<Record<string, number | null>> {
  const readAll = async (read: (from: number, to: number) => PromiseLike<{ data: unknown; error: { message: string } | null }>) => {
    const rows: Record<string, unknown>[] = [];
    for (let offset = 0; ; offset += FETCH_CHUNK) {
      const { data, error } = await read(offset, offset + FETCH_CHUNK - 1);
      if (error) throw new Error(error.message);
      const page = (data ?? []) as Record<string, unknown>[];
      rows.push(...page);
      if (page.length < FETCH_CHUNK) return rows;
    }
  };
  const [run, outlooks] = await Promise.all([
    readAll((from, to) =>
      supabase
        .from(table)
        .select(SCORE_RUN_COLUMNS.join(","))
        .eq("market", market)
        .eq("run_date", runDate)
        .is("unrated_reason", null)
        .order("symbol", { ascending: true })
        .range(from, to),
    ),
    weights.c ? readCallOutlooks(supabase, market, outlookSince(runDate)) : Promise.resolve({}),
  ]);
  // An empty run is a failed read, never a result: thrown, so it is not cached.
  if (!run.length) throw new Error(`no ${table} rows for ${market} ${runDate}`);
  return Object.fromEntries(scoreRun(run, weights, new Map(Object.entries(outlooks))));
}
