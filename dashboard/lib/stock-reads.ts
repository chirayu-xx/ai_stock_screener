import { readObject } from "@/lib/browser-objects";
import { CONCALL_COLUMNS } from "@/lib/concalls.mjs";
import { readCompanyDocuments } from "@/lib/document-reads";
import { stockIndices, withNseIndices } from "@/lib/indices.mjs";
import type { Market, MarketCode } from "@/lib/markets";
import { tailFromHistory } from "@/lib/price-series.mjs";
import { rowForViewer } from "@/lib/ratings.mjs";
import { halfYearResults } from "@/lib/results.mjs";
import {
  NEW_LISTING_COLUMNS,
  readLatestRun,
  readRankedCount,
  rowsForViewer,
  type NewListingRow,
  type Reader,
} from "@/lib/screener-reads";
import { stockSectorSlug } from "@/lib/sectors.mjs";
import { MISSING_TABLE } from "@/lib/upcoming-reads";
import { readWatchlistMembership, readWatchlists } from "@/lib/watchlist-reads";
import type { ConcallWithOutlook } from "@/lib/concalls";
import type { DocumentRow } from "@/lib/document-reads";
import type {
  BulkBlockDealRow,
  FinancialStatementsRow,
  PriceSeriesRow,
  Shareholding,
  ShareholdingPatternRow,
} from "@/lib/queries";
import type { HalfYear } from "@/lib/results";
import type { IndexBarDirectory, SectorObject, SectorSymbols } from "@/lib/sector-objects";
import type { HistoryRow, IndexInfo, ScreenerRun, SnapshotRowWithPayload, Watchlist } from "@/lib/types";

/*
 * The stock page's reads, in the browser (app/(static)/[market]/stock): the tables under RLS
 * through the `*_visible` views, the objects through /api/objects, which redacts the company's
 * payload for the viewer (lib/object-gate.mjs). The server's loader was the same graph.
 */

/** Days of the rank history the page reads; the chart's tail comes from it when it reaches back far enough. */
export const STOCK_HISTORY_LIMIT = 180;
/** Enough of a company's newest calls to hold its latest of each kind (`callPanels`). */
const LATEST_CALLS = 4;
const DEALS_SHOWN = 200;

export type PriceTail = { time: string; close: number; volume: number }[];

export type StockReads = {
  run: ScreenerRun;
  row: SnapshotRowWithPayload | null;
  listing: NewListingRow | null;
  history: HistoryRow[];
  priceSeries: PriceSeriesRow | null;
  priceTail: PriceTail;
  sessions: string[] | null;
  financials: FinancialStatementsRow | null;
  shareholding: Shareholding | null;
  documents: DocumentRow[];
  watchlists: Watchlist[];
  watchlistMembership: string[];
  latestCalls: ConcallWithOutlook[];
  upcomingResult: string | null;
  rankedCount: number;
  halfYears: HalfYear[];
  sector: SectorObject | null;
  sectorSymbols: SectorSymbols | null;
  indexLinks: IndexInfo[];
};

/**
 * Everything the stock page shows, or null when there is no run or the company is in neither
 * the run nor the new listings (the page's not found). Each read waits only on what it needs:
 * the row on the run date, the chart's tail on the base series' last session.
 */
export async function loadStock(db: Reader, market: Market, rawSymbol: string, admin: boolean): Promise<StockReads | null> {
  const code = market.code;
  const symbol = rawSymbol.toUpperCase();
  const runRead = readLatestRun(db, code).then((run) => (run ? rowsForViewer(admin, [run])[0] : null));
  const rowRead = runRead.then((run) => (run ? readStockRow(db, code, run.run_date, symbol, admin) : null));
  const seriesRead = readObject<PriceSeriesRow>(code, "price-series", symbol);
  const sectorSymbolsRead = readObject<SectorSymbols>(code, "sector-symbols");
  const historyRead = readStockHistory(db, code, symbol, admin);
  // Sessions since the base series was last rebuilt; the history already read covers them
  // unless the base is older than its window.
  const tailRead = Promise.all([seriesRead, historyRead]).then(([series, rows]) =>
    series ? (tailFromHistory(rows, series.last_session, STOCK_HISTORY_LIMIT) ?? readPriceTail(db, code, symbol, series.last_session)) : [],
  );
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: market.timezone }).format(new Date());

  const [run, row, listing, history, priceSeries, priceTail, sessions, financials, shareholding, documents, watchlists, watchlistMembership, latestCalls, upcomingResult, rankedCount, halfYears, sector, sectorSymbols, indexLinks] =
    await Promise.all([
      runRead,
      rowRead,
      // Not in the scored universe: a recent listing still gets a page.
      Promise.all([runRead, rowRead]).then(([r, scored]) => (r && !scored ? readNewListing(db, code, symbol) : null)),
      historyRead,
      seriesRead,
      tailRead,
      readPriceCalendar(code),
      readFinancialStatements(db, code, symbol),
      readShareholding(db, code, symbol),
      readCompanyDocuments(db, code, symbol),
      readWatchlists(db, code),
      readWatchlistMembership(db, code, symbol),
      readLatestConcalls(db, code, symbol),
      readUpcomingResultDate(db, code, symbol, today),
      // "Rank of N" counts ranked companies only; row_count includes the unrated.
      runRead.then((r) => (r ? readRankedCount(db, code, r.run_date, r.row_count) : 0)),
      readHalfYears(db, code, symbol),
      // Display evidence: a failed read drops only the peers panel.
      Promise.all([rowRead, sectorSymbolsRead]).then(([r, index]) => {
        const slug = r && stockSectorSlug(index?.symbols, r.symbol, r.sector);
        return slug ? readObject<SectorObject>(code, "sector", slug) : null;
      }),
      sectorSymbolsRead,
      readIndexLinks(code, symbol),
    ]);
  if (!run || (!row && !listing)) return null;
  return { run, row, listing, history, priceSeries, priceTail, sessions, financials, shareholding, documents, watchlists, watchlistMembership, latestCalls, upcomingResult, rankedCount, halfYears, sector, sectorSymbols, indexLinks };
}

/** The company's row on the run, with its full record from Storage. A failed read throws: the page keeps what it drew. */
async function readStockRow(db: Reader, market: MarketCode, runDate: string, symbol: string, admin: boolean) {
  const [{ data, error }, stored] = await Promise.all([
    db.from("screener_snapshot_visible").select("*").eq("market", market).eq("run_date", runDate).eq("symbol", symbol).maybeSingle(),
    readObject<Record<string, unknown>>(market, "snapshot-payload", `${runDate}/${symbol}`),
  ]);
  if (error) throw new Error(`stock row: ${error.message}`);
  if (!data) return null;
  return rowForViewer(admin, { ...data, payload: data.payload ?? stored ?? {} }) as SnapshotRowWithPayload;
}

async function readStockHistory(db: Reader, market: MarketCode, symbol: string, admin: boolean): Promise<HistoryRow[]> {
  const { data, error } = await db
    .from("screener_history_visible")
    .select("observed_on, symbol, investment_rank, decision_score, final_score, fundamental_score, technical_score, rating, current_price, volume")
    .eq("market", market)
    .eq("symbol", symbol)
    .order("observed_on", { ascending: false })
    .limit(STOCK_HISTORY_LIMIT);
  if (error) throw new Error(`stock history: ${error.message}`);
  // Reversed so charts read left to right in time.
  return rowsForViewer(admin, (data ?? []) as HistoryRow[]).reverse();
}

async function readPriceTail(db: Reader, market: MarketCode, symbol: string, after: string): Promise<PriceTail> {
  const { data, error } = await db
    .from("screener_history_visible")
    .select("observed_on, current_price, volume")
    .eq("market", market)
    .eq("symbol", symbol)
    .gt("observed_on", after)
    .order("observed_on", { ascending: true });
  // A stale tail is a far smaller problem than a blank page.
  if (error) return [];
  return (data ?? [])
    .filter((row) => row.current_price !== null && Number(row.current_price) > 0)
    .map((row) => ({ time: row.observed_on as string, close: Number(row.current_price), volume: row.volume === null ? 0 : Number(row.volume) }));
}

async function readPriceCalendar(market: MarketCode): Promise<string[] | null> {
  const calendar = await readObject<{ sessions?: string }>(market, "price-calendar");
  try {
    return calendar?.sessions ? (JSON.parse(calendar.sessions) as string[]) : null;
  } catch {
    return null;
  }
}

async function readFinancialStatements(db: Reader, market: MarketCode, symbol: string): Promise<FinancialStatementsRow | null> {
  const { data, error } = await db
    .from("financial_statements")
    .select("statements, has_data, currency, source, latest_annual, latest_quarter, fetched_at")
    .eq("market", market)
    .eq("symbol", symbol)
    .maybeSingle();
  return error ? null : ((data as FinancialStatementsRow | null) ?? null);
}

async function readShareholding(db: Reader, market: MarketCode, symbol: string): Promise<Shareholding | null> {
  if (market !== "NSE") return null;
  const [patterns, deals] = await Promise.all([
    db
      .from("shareholding_patterns")
      .select("period_end, filed_at, document_url, promoter, fii, dii, public, shareholders, holders")
      .eq("market", market)
      .eq("symbol", symbol)
      .order("period_end", { ascending: false })
      .limit(16),
    db
      .from("bulk_block_deals")
      .select("kind, deal_date, client_name, side, quantity, price, remarks")
      .eq("market", market)
      .eq("symbol", symbol)
      .order("deal_date", { ascending: false })
      .limit(DEALS_SHOWN),
  ]);
  if (patterns.error || deals.error) return null;
  return { patterns: (patterns.data ?? []) as ShareholdingPatternRow[], deals: (deals.data ?? []) as BulkBlockDealRow[] };
}

/** A company's newest calls with their full outlooks, newest first, any kind. */
async function readLatestConcalls(db: Reader, market: MarketCode, symbol: string): Promise<ConcallWithOutlook[]> {
  const read = (columns: string) =>
    db.from("concall_feed").select(columns).eq("market", market).eq("symbol", symbol).order("call_date", { ascending: false }).limit(LATEST_CALLS);
  let { data, error } = await read(`${CONCALL_COLUMNS}, outlook_detail, kind`);
  // Without the kind column yet: every row is an earnings call.
  if (error) ({ data, error } = await read(`${CONCALL_COLUMNS}, outlook_detail`));
  return error ? [] : ((data ?? []) as unknown as ConcallWithOutlook[]);
}

async function readUpcomingResultDate(db: Reader, market: MarketCode, symbol: string, today: string): Promise<string | null> {
  const { data, error } = await db
    .from("upcoming_events")
    .select("next_result_date")
    .eq("market", market)
    .eq("symbol", symbol)
    .gte("next_result_date", today)
    .maybeSingle();
  if (error && !MISSING_TABLE.has(error.code)) console.error("upcoming result date", error.message);
  return (data?.next_result_date as string | undefined) ?? null;
}

async function readHalfYears(db: Reader, market: MarketCode, symbol: string): Promise<HalfYear[]> {
  const { data, error } = await db
    .from("quarterly_filings")
    .select("period_end, is_consolidated, lines")
    .eq("market", market)
    .eq("symbol", symbol)
    .order("period_end", { ascending: false })
    .limit(40);
  return error ? [] : (halfYearResults(data) as HalfYear[]);
}

async function readNewListing(db: Reader, market: MarketCode, symbol: string): Promise<NewListingRow | null> {
  const { data, error } = await db.from("new_listings").select(NEW_LISTING_COLUMNS).eq("market", market).eq("symbol", symbol).maybeSingle();
  if (error) throw new Error(`new listing: ${error.message}`);
  return (data as unknown as NewListingRow | null) ?? null;
}

/** The NSE indices the stock is listed in; display evidence, so a failed read drops only the links. */
async function readIndexLinks(market: MarketCode, symbol: string): Promise<IndexInfo[]> {
  const [symbols, directory] = await Promise.all([
    readObject<Record<string, string[]>>(market, "index-symbols"),
    readObject<IndexBarDirectory>(market, "index-bar-directory"),
  ]);
  return symbols && directory ? (stockIndices(symbols, symbol, withNseIndices([], directory.indices)) as IndexInfo[]) : [];
}
