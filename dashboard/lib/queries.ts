import "server-only";

import { cache } from "react";

import { isAdmin } from "@/lib/auth";
import { formatWeights } from "@/lib/custom-score.mjs";
import {
  FETCH_CHUNK,
  NEW_LISTING_COLUMNS,
  RUN_COLUMNS,
  chunkOffsets,
  readBseOnlyCount,
  readFactorModel,
  readIndustries,
  readLatestRun,
  readNewListings,
  readNotRatedRows,
  readRankedCount,
  readRunScores,
  readSectors,
  readSnapshotPage,
  readUnratedRows,
  rowsForViewer,
  type NewListingRow,
  type SectorIndustries,
  type SnapshotPageOptions,
  type UnratedRow,
} from "@/lib/screener-reads";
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
import { cachedOr, sharedRead } from "@/lib/home-cache";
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

export { PAGE_SIZE, UNRATED_LIST_LIMIT } from "@/lib/screener-reads";
export type { NewListingRow, NewListingStatus, UnratedRow } from "@/lib/screener-reads";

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
async function forViewer<T>(rows: T[]): Promise<T[]> {
  return rowsForViewer(await isAdmin(), rows);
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

  const run = await readLatestRun(supabase, market);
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

/** The grid read (lib/screener-reads.ts) as this request's viewer; custom scores shared across instances. */
export async function getSnapshotPage(
  market: MarketCode,
  runDate: string,
  filters: ScreenerFilters,
  options: Omit<SnapshotPageOptions, "scores"> = {},
): Promise<{ rows: SnapshotRow[]; total: number }> {
  const supabase = await createClient();
  return readSnapshotPage(supabase, await isAdmin(), market, runDate, filters, {
    ...options,
    scores: (weights) => runScores(supabase, market, runDate, weights),
  });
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

export const runUsesFactorModel = cache(
  async (market: MarketCode, runDate: string): Promise<boolean> => readFactorModel(await createClient(), market, runDate),
);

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

export const getNewListings = cache(
  async (market: MarketCode): Promise<NewListingRow[]> => readNewListings(await createClient(), market),
);

export async function getNotRatedRows(market: MarketCode, runDate: string, q?: string): Promise<NewListingRow[]> {
  const listings = await getNewListings(market);
  return readNotRatedRows(await createClient(), market, runDate, listings, q);
}

export async function getUnratedRows(
  market: MarketCode,
  runDate: string,
  q?: string,
): Promise<{ rows: UnratedRow[]; total: number }> {
  return readUnratedRows(await createClient(), market, runDate, q);
}

export const getRankedCount = cache(
  async (market: MarketCode, runDate: string, rowCount: number): Promise<number> =>
    readRankedCount(await createClient(), market, runDate, rowCount),
);

export const countBseOnly = cache(
  async (market: MarketCode, runDate: string): Promise<number> => readBseOnlyCount(await createClient(), market, runDate),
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

export const getSectors = cache(
  async (market: MarketCode, runDate: string, rowCount?: number): Promise<string[]> =>
    readSectors(await createClient(), market, runDate, rowCount),
);

/**
 * Each sector's industries in one run, for the filter panel: the same for every
 * viewer and every request of the run, so it is one cross-instance read a run.
 */
export const getIndustries = cache(
  async (market: MarketCode, runDate: string, rowCount?: number): Promise<SectorIndustries[]> => {
    const supabase = await createClient();
    try {
      return await cachedOr(
        "industries",
        market,
        3600,
        (db?: Reader) => readIndustries(db ?? supabase, db ? "screener_snapshot" : "screener_snapshot_visible", market, runDate, rowCount),
        [runDate],
      );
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

