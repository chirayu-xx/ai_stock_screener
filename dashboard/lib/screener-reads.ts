import type { SupabaseClient } from "@supabase/supabase-js";

import { gridProjection } from "@/lib/columns";
import { latestOutlooks, outlookSince } from "@/lib/concalls.mjs";
import { RUN_COLUMNS as SCORE_RUN_COLUMNS, parseWeights, rankScores, scoreRun } from "@/lib/custom-score.mjs";
import { SIZE_UNITS } from "@/lib/event-filters.mjs";
import { BSE_SUFFIX } from "@/lib/listing.mjs";
import { trailingLists } from "@/lib/new-listings.mjs";
import type { MarketCode } from "@/lib/markets";
import { SHOW_VERDICT, isVerdictField, withoutRatings, withoutVerdict } from "@/lib/ratings.mjs";
import { readPages } from "@/lib/paged-read.mjs";
import { RANGES, columnBounds } from "@/lib/screener-ranges.mjs";
import type { ScreenerFilters, ScreenerRun, SnapshotRow } from "@/lib/types";

/*
 * The screener's reads, shared by the server (lib/queries.ts wraps them in its caches and the
 * viewer's session) and the static screener page, which runs them in the browser
 * (docs/static_pages_plan.md). Every read goes through `db`, the caller's Supabase client, so
 * access is RLS's on either side: the `*_visible` views null ratings for a non-admin. `admin`
 * only narrows what a non-admin may filter or sort on, and strips what the view leaves.
 */

export type Reader = SupabaseClient;

export const PAGE_SIZE = 100;

/** PostgREST caps a single response; anything universe-wide must be paged. */
export const FETCH_CHUNK = 1000;

/**
 * Chunk offsets for a universe-wide read, given a known row count.
 *
 * The run manifest already carries `row_count`, so the number of chunks is
 * known before the first request. That lets a full-universe read issue its
 * chunks concurrently instead of discovering the end by walking them one at a
 * time -- three sequential round trips become one round trip's worth of wall
 * clock. Callers without a count fall back to the sequential walk.
 */
export function chunkOffsets(rowCount: number): number[] {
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
export const RUN_COLUMNS = [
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

/** `rows` as this viewer may see them: ratings are admin-only, the verdict nobody's (lib/ratings.mjs). */
export function rowsForViewer<T>(admin: boolean, rows: T[]): T[] {
  if (!admin) return rows.map((row) => withoutRatings(row) as T);
  return SHOW_VERDICT ? rows : rows.map((row) => withoutVerdict(row) as T);
}

/** The newest completed run, as `db`'s viewer may read it; null on failure. */
export async function readLatestRun(db: Reader, market: MarketCode): Promise<ScreenerRun | null> {
  const { data, error } = await db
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
    console.error("readLatestRun failed", error.message);
    return null;
  }
  return (data as unknown as ScreenerRun | null) ?? null;
}

export type SnapshotPageOptions = {
  columns?: string;
  symbols?: readonly string[];
  /**
   * Restrict to one Market-page breadth list (`hi`, `s2`, ...). Read
   * through the `breadth_snapshot` function rather than an `in` filter: a
   * list runs to ~2,000 symbols, well past what fits in a URL.
   */
  breadth?: string;
  /**
   * Restrict to the stocks the announcement filter kept (lib/announcements.mjs announcedSymbols,
   * from the R2 object). Read through `snapshot_for_symbols`, a POST: hundreds of symbols do not
   * fit in a URL, and Supabase holds no announcement rows to join.
   */
  announced?: readonly string[];
  industry?: string;
  /** The run's custom scores for `weights`; defaults to reading them through `db` (readRunScores). */
  scores?: (weights: Record<string, number>) => Promise<Map<string, number | null> | null>;
};

/**
 * The filters a viewer may apply: a rating filter or sort would reveal the rating it filters
 * on, so a non-admin's are dropped; the model's score and rank are nobody's, admins' included.
 */
export function filtersForViewer(admin: boolean, filters: ScreenerFilters): ScreenerFilters {
  if (!admin) {
    filters = { ...filters, rating: [], buyEligibleOnly: false, excludeCapped: false, eligibility: [], actionableOnly: false };
    if (filters.sort && RATING_DERIVED_SORTS.has(filters.sort)) filters.sort = undefined;
  }
  if (!(admin && SHOW_VERDICT)) {
    if (filters.sort && isVerdictField(filters.sort)) filters = { ...filters, sort: "market_cap", dir: undefined };
    filters = { ...filters, minScore: undefined };
  }
  return filters;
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
export async function readSnapshotPage(
  db: Reader,
  admin: boolean,
  market: MarketCode,
  runDate: string,
  filters: ScreenerFilters,
  options: SnapshotPageOptions = {},
): Promise<{ rows: SnapshotRow[]; total: number }> {
  filters = filtersForViewer(admin, filters);
  const projection =
    options.columns ??
    (filters.hiddenColumns?.length
      ? gridProjection(filters.hiddenColumns)
      : GRID_COLUMNS);

  // An empty restriction means "nothing", never "everything" (see the symbols filter below).
  if (options.symbols && !options.symbols.length) return { rows: [], total: 0 };
  if (options.announced && !options.announced.length) return { rows: [], total: 0 };

  /** The run's rows under these filters, reading `select`; the grid and the weighted ranking share it. */
  const build = (select: string, withCount: boolean) => {
    // PostgREST applies the same select, filters, order and range to a
    // set-returning function as to the table, so everything below is shared.
    const announced = options.breadth ? null : options.announced;
    const source = options.breadth
      ? db
          .rpc(
            "breadth_snapshot",
            { p_market: market, p_metric: options.breadth },
            withCount ? { count: "exact" } : undefined,
          )
          .select(select)
      : announced
        ? db
            .rpc(
              "snapshot_for_symbols",
              { p_market: market, p_symbols: [...announced] },
              withCount ? { count: "exact" } : undefined,
            )
            .select(select)
        : db.from("screener_snapshot_visible").select(select, withCount ? { count: "exact" } : undefined);

    let query = source.eq("market", market).eq("run_date", runDate);

    // A company the run could not rate has a page and a row, but no score or
    // rank to sort, total or export: it is listed apart (readUnratedRows). A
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
  const readScores =
    options.scores ??
    ((w: Record<string, number>) =>
      readRunScores(db, "screener_snapshot_visible", market, runDate, w).then(
        (scores) => new Map(Object.entries(scores)),
        (error) => {
          console.error("readRunScores failed", error instanceof Error ? error.message : error);
          return null;
        },
      ));
  // Which symbols pass the filters does not depend on the scores, so a custom sort reads them
  // alongside the scores instead of after them.
  const chunk = (at: number, withCount: boolean) =>
    build("symbol", withCount).order("symbol", { ascending: true }).range(at, at + FETCH_CHUNK - 1);
  const filtered =
    weights && filters.sort === "custom_score"
      ? (async () => {
          const first = await chunk(0, true);
          const offsets: number[] = [];
          for (let at = FETCH_CHUNK; at < (first.count ?? 0); at += FETCH_CHUNK) offsets.push(at);
          return [first, ...(await Promise.all(offsets.map((at) => chunk(at, false))))];
        })()
      : null;
  filtered?.catch(() => {}); // awaited below; if the scores fail first, its own failure is dropped with them
  const scores = weights ? await readScores(weights) : null;
  if (weights && !scores) return { rows: [], total: 0 };
  if (scores && filtered) {
    const results = await filtered;
    const failed = results.find((result) => result.error);
    if (failed?.error) {
      console.error("readSnapshotPage (weighted) failed", failed.error.message);
      return { rows: [], total: 0 };
    }
    const symbols = results.flatMap((result) => ((result.data ?? []) as unknown as { symbol: string }[]).map((row) => row.symbol));
    const ranked = rankScores(scores, symbols, filters.dir);
    const slice = ranked.slice(from, from + PAGE_SIZE);
    if (!slice.length) return { rows: [], total: ranked.length };
    const { data, error } = await build(projection, false).in("symbol", slice.map((entry) => entry.symbol));
    if (error) {
      console.error("readSnapshotPage (weighted) failed", error.message);
      return { rows: [], total: 0 };
    }
    const bySymbol = new Map(((data ?? []) as unknown as SnapshotRow[]).map((row) => [row.symbol, row]));
    const rows = slice.flatMap(({ symbol, score }) => {
      const row = bySymbol.get(symbol);
      return row ? [{ ...row, custom_score: score }] : [];
    });
    return { rows: rowsForViewer(admin, rows), total: ranked.length };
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
    console.error("readSnapshotPage failed", error.message);
    return { rows: [], total: 0 };
  }

  const rows = (data ?? []) as unknown as SnapshotRow[];
  return {
    rows: rowsForViewer(
      admin,
      scores ? rows.map((row) => ({ ...row, custom_score: scores.get(row.symbol) ?? null })) : rows,
    ),
    total: count ?? 0,
  };
}

const OUTLOOK_PAGE = 1000;
// ~2,500 NSE calls in the 180-day window (14 Dec 2026): three pages, read together.
const OUTLOOK_PAGES_AT_ONCE = 3;

/** A company's latest earnings call, as the Earnings call measure reads it (`latestOutlooks`). */
export type LatestCall = { outlook: number; tone: number | null; callDate: string };

/**
 * Each company's latest earnings call with an outlook since `since`, by symbol (`latestOutlooks`).
 * An investor call is shown on the Concalls page, never scored.
 * Through `db`'s `from`, so it reads D1 wherever TABLE_BACKEND has moved
 * `concall_feed` there. Throws on a failed read, so nothing caches it.
 */
export async function readCallOutlooks(db: Reader, market: MarketCode, since: string): Promise<Record<string, LatestCall>> {
  type FeedRow = { symbol: unknown; call_date: unknown; outlook_score: unknown; tone_score: unknown };
  const feed = await readPages(
    (from: number, to: number) =>
      db
        .from("concall_feed")
        .select("symbol, call_date, outlook_score, tone_score")
        .eq("market", market)
        .eq("kind", "earnings")
        .gte("call_date", since)
        .not("outlook_score", "is", null)
        .order("call_date", { ascending: false })
        .order("symbol", { ascending: true })
        .range(from, to) as unknown as PromiseLike<{ data: FeedRow[] | null; error: { message: string } | null }>,
    OUTLOOK_PAGE,
    OUTLOOK_PAGES_AT_ONCE,
  );
  return latestOutlooks(feed);
}

/** Every rated row's custom score under `weights` (lib/custom-score.mjs); throws on a failed or empty read. */
export async function readRunScores(
  db: Reader,
  table: "screener_snapshot" | "screener_snapshot_visible",
  market: MarketCode,
  runDate: string,
  weights: Record<string, number>,
  rowCount?: number,
): Promise<Record<string, number | null>> {
  const readAll = async (read: (from: number, to: number) => PromiseLike<{ data: unknown; error: { message: string } | null }>) => {
    const rows: Record<string, unknown>[] = [];
    // With the run's row count (an upper bound: it counts the unrated too) the chunks go at once.
    if (rowCount && rowCount > 0) {
      for (const { data, error } of await Promise.all(chunkOffsets(rowCount).map((at) => read(at, at + FETCH_CHUNK - 1)))) {
        if (error) throw new Error(error.message);
        rows.push(...((data ?? []) as Record<string, unknown>[]));
      }
      return rows;
    }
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
      db
        .from(table)
        .select(SCORE_RUN_COLUMNS.join(","))
        .eq("market", market)
        .eq("run_date", runDate)
        .is("unrated_reason", null)
        .order("symbol", { ascending: true })
        .range(from, to),
    ),
    weights.c ? readCallOutlooks(db, market, outlookSince(runDate)) : Promise.resolve({}),
  ]);
  // An empty run is a failed read, never a result: thrown, so it is not cached.
  if (!run.length) throw new Error(`no ${table} rows for ${market} ${runDate}`);
  return Object.fromEntries(scoreRun(run, weights, new Map(Object.entries(outlooks))));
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
export const NEW_LISTING_COLUMNS = "*";

/**
 * Recent listings not yet rated, newest first. A few hundred rows at most, so
 * one read. Empty (not an error) when the table is not deployed or the market
 * has no listing dates.
 */
export async function readNewListings(db: Reader, market: MarketCode): Promise<NewListingRow[]> {
  const { data, error } = await db
    .from("new_listings")
    .select(NEW_LISTING_COLUMNS)
    .eq("market", market)
    .order("listed_on", { ascending: false })
    .order("symbol", { ascending: true })
    .limit(1000);
  if (error) {
    console.error("readNewListings failed", error.message);
    return [];
  }
  return (data as unknown as NewListingRow[]) ?? [];
}

/**
 * The listings shown after the ranked rows, newest first: `listings` minus
 * any symbol the given run already rates. The table refreshes after the
 * evening publish, so for a short window a just-rated symbol is in both.
 * `runDate` is the latest completed run, so a reserved, still-empty run
 * cannot hide the overlap. Empty -- never an error -- on any failure, so the
 * grid renders as it always did. `q` is the grid's own symbol/company search.
 */
export async function readNotRatedRows(
  db: Reader,
  market: MarketCode,
  runDate: string,
  listings: NewListingRow[],
  q?: string,
): Promise<NewListingRow[]> {
  if (!listings.length) return [];
  const rated = new Set<string>();
  // `in` rides in the URL, so ask in slices.
  for (let i = 0; i < listings.length; i += 200) {
    const { data, error } = await db
      .from("screener_snapshot_visible")
      .select("symbol")
      .eq("market", market)
      .eq("run_date", runDate)
      .in("symbol", listings.slice(i, i + 200).map((row) => row.symbol));
    if (error) {
      // Without the overlap check a rated symbol would show twice: show none.
      console.error("readNotRatedRows failed", error.message);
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
export async function readUnratedRows(
  db: Reader,
  market: MarketCode,
  runDate: string,
  q?: string,
): Promise<{ rows: UnratedRow[]; total: number }> {
  let query = db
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
    console.error("readUnratedRows failed", error.message);
    return { rows: [], total: 0 };
  }
  return { rows: (data ?? []) as unknown as UnratedRow[], total: count ?? 0 };
}

/**
 * Companies in a run that carry a rank. `row_count` also counts the unrated
 * ones, so a "rank of N" or a universe tile reads this instead.
 */
export async function readRankedCount(db: Reader, market: MarketCode, runDate: string, rowCount: number): Promise<number> {
  const { count, error } = await db
    .from("screener_snapshot_visible")
    .select("symbol", { count: "exact", head: true })
    .eq("market", market)
    .eq("run_date", runDate)
    .is("unrated_reason", null);
  if (error) {
    console.error("readRankedCount failed", error.message);
    return rowCount;
  }
  return count ?? rowCount;
}

/** How many of a run's rows are companies listed on BSE alone (`SYMBOL.BO`). */
export async function readBseOnlyCount(db: Reader, market: MarketCode, runDate: string): Promise<number> {
  const { count, error } = await db
    .from("screener_snapshot_visible")
    .select("symbol", { count: "exact", head: true })
    .eq("market", market)
    .eq("run_date", runDate)
    .is("unrated_reason", null)
    .like("symbol", `%${BSE_SUFFIX}`);
  if (error) {
    console.error("readBseOnlyCount failed", error.message);
    return 0;
  }
  return count ?? 0;
}

/** The run's distinct sectors, for a run published before the manifest recorded them. */
export async function readSectors(db: Reader, market: MarketCode, runDate: string, rowCount?: number): Promise<string[]> {
  const sectors = new Set<string>();
  const chunk = (offset: number) =>
    db
      .from("screener_snapshot_visible")
      .select("sector")
      .eq("market", market)
      .eq("run_date", runDate)
      .range(offset, offset + FETCH_CHUNK - 1);

  if (rowCount && rowCount > 0) {
    const results = await Promise.all(chunkOffsets(rowCount).map(chunk));
    for (const { data, error } of results) {
      if (error) {
        console.error("readSectors failed", error.message);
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
}

export type SectorIndustries = { sector: string; industries: string[] };

/** Each sector's industries in one run, for the filter panel. Throws on a failed read. */
export async function readIndustries(
  db: Reader,
  table: "screener_snapshot" | "screener_snapshot_visible",
  market: MarketCode,
  runDate: string,
  rowCount?: number,
): Promise<SectorIndustries[]> {
  const pairs = new Map<string, Set<string>>();
  const offsets = rowCount && rowCount > 0 ? chunkOffsets(rowCount) : [0];
  const results = await Promise.all(
    offsets.map((offset) =>
      db
        .from(table)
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
}

/** Whether the run scored with the factor model, for a run published before the manifest said so. */
export async function readFactorModel(db: Reader, market: MarketCode, runDate: string): Promise<boolean> {
  const { data, error } = await db
    .from("screener_snapshot_visible")
    .select("symbol")
    .eq("market", market)
    .eq("run_date", runDate)
    .eq("factor_model_applied", true)
    .limit(1);
  if (error) {
    // A pre-migration database has no such column. Falling back to "4.x" keeps
    // the dashboard working instead of failing the whole page render.
    console.error("readFactorModel failed", error.message);
    return false;
  }
  return (data?.length ?? 0) > 0;
}

export type ScreenerChrome = {
  run: ScreenerRun | null;
  sectors: string[];
  industries: SectorIndustries[];
  factorModel: boolean;
  bseOnly: number;
  /** Rated companies, for the admin-only summary tiles; the run's row count for anyone else. */
  ranked: number;
};

/**
 * What the screener draws around its grid, which depends only on the published run. The
 * publisher records the sectors and the model on the run; the reads behind them are for runs
 * published before it did.
 */
export async function loadScreenerChrome(db: Reader, market: MarketCode, admin: boolean, run: ScreenerRun | null): Promise<ScreenerChrome> {
  if (!run) return { run: null, sectors: [], industries: [], factorModel: false, bseOnly: 0, ranked: 0 };
  const [sectors, factorModel, bseOnly, ranked, industries] = await Promise.all([
    run.sectors?.length ? run.sectors : readSectors(db, market, run.run_date, run.row_count),
    // `??` rather than `||`: a run that scored without the factor model reads false, not unknown.
    run.factor_model_applied ?? readFactorModel(db, market, run.run_date),
    market === "NSE" ? readBseOnlyCount(db, market, run.run_date) : 0,
    admin ? readRankedCount(db, market, run.run_date, run.row_count) : run.row_count,
    readIndustries(db, "screener_snapshot_visible", market, run.run_date, run.row_count).catch((error) => {
      console.error("readIndustries failed", error instanceof Error ? error.message : error);
      return [];
    }),
  ]);
  return { run: rowsForViewer(admin, [run])[0], sectors, industries, factorModel, bseOnly, ranked };
}

export type ScreenerGrid = {
  rows: SnapshotRow[];
  total: number;
  notRated: NewListingRow[];
  unrated: { rows: UnratedRow[]; total: number };
};

/** One page of the grid under `filters`, and the unrated lists that follow its last page. */
export async function loadScreenerGrid(
  db: Reader,
  market: MarketCode,
  admin: boolean,
  run: ScreenerRun | null,
  filters: ScreenerFilters,
  scores?: SnapshotPageOptions["scores"],
  announced?: readonly string[] | null,
): Promise<ScreenerGrid> {
  if (!run) return { rows: [], total: 0, notRated: [], unrated: { rows: [], total: 0 } };
  const { rows, total } = await readSnapshotPage(db, admin, market, run.run_date, filters, { scores, announced: announced ?? undefined });
  const lists = trailingLists(market, total, PAGE_SIZE, filters);
  const [notRated, unrated] = await Promise.all([
    lists.notRated
      ? readNewListings(db, market).then((listings) => readNotRatedRows(db, market, run.run_date, listings, filters.q))
      : [],
    lists.unrated ? readUnratedRows(db, market, run.run_date, filters.q) : { rows: [], total: 0 },
  ]);
  return { rows, total, notRated, unrated };
}
