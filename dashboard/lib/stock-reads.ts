import { readObject } from "@/lib/browser-objects";
import { CONCALL_COLUMNS } from "@/lib/concalls.mjs";
import { readCompanyDocuments } from "@/lib/document-reads";
import { stockIndices, withNseIndices } from "@/lib/indices.mjs";
import type { Market, MarketCode } from "@/lib/markets";
import { keep, pageKey, readKept } from "@/lib/page-cache.mjs";
import { tailFromHistory } from "@/lib/price-series.mjs";
import { SHOW_VERDICT, rowForViewer } from "@/lib/ratings.mjs";
import { readAhead, readInParts } from "@/lib/read-parts.mjs";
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
import { listsHolding, sharedWatchlists } from "@/lib/watchlist-reads";
import type { ConcallWithOutlook } from "@/lib/concalls-data";
import type { DocumentRow } from "@/lib/document-reads";
import type {
  BulkBlockDealRow,
  FinancialStatementsRow,
  PriceSeriesRow,
  Shareholding,
  ShareholdingPatternRow,
} from "@/lib/queries";
import type { HalfYear } from "@/lib/result-reads";
import type { IndexBarDirectory, SectorObject, SectorSymbols } from "@/lib/sector-objects";
import type { HistoryRow, IndexInfo, ScreenerRun, SnapshotRow, SnapshotRowWithPayload, Watchlist } from "@/lib/types";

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
  row: SnapshotRow | null;
  /** The complete source record, from Storage; an empty one when the run published none. */
  payload: Record<string, unknown>;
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

/** A scored company's page while its reads land: a name that is absent is still being read. */
export type StockParts = Partial<StockReads> & { run: ScreenerRun; row: SnapshotRow };

/** What the page needs before it draws: the header and price. The links are here so they do not push the chart down. */
const FIRST: (keyof StockReads)[] = ["run", "row", "sectorSymbols", "indexLinks"];

/**
 * Everything the stock page shows, or null when the company is in neither the run nor the new
 * listings (the page's not found); `onPart` gets a scored company's page as it fills in. Each read
 * waits only on what it needs, and the tabs behind the Overview start after the row, so the first
 * draw does not share the database with them.
 */
export async function loadStock(
  db: Reader,
  market: Market,
  rawSymbol: string,
  admin: boolean,
  onPart: (parts: StockParts) => void,
): Promise<StockReads | null> {
  const code = market.code;
  const symbol = rawSymbol.toUpperCase();
  const runRead = readLatestRun(db, code).then((run) => {
    // A run that could not be read is a failure, not a company that does not exist.
    if (!run) throw new Error("no run");
    return rowsForViewer(admin, [run])[0];
  });
  // The run changes once a day, so the row and its record are asked for under the last one seen.
  const runKey = pageKey("run", code, "date");
  const lastRun = readKept(runKey) as Promise<string | undefined>;
  const runDate = runRead.then((run) => (void keep(runKey, run.run_date), run.run_date));
  const rowRead = readAhead(lastRun, runDate, (date: string) => readStockRow(db, code, date, symbol, admin)) as Promise<SnapshotRowWithPayload | null>;
  const recordRead = readAhead(lastRun, runDate, (date: string) => readObject(code, "snapshot-payload", `${date}/${symbol}`)) as Promise<StockReads["payload"] | null>;
  const afterRow = <T>(read: () => Promise<T>) => rowRead.then(read);

  const seriesRead = readObject<PriceSeriesRow>(code, "price-series", symbol);
  const sectorSymbolsRead = readObject<SectorSymbols>(code, "sector-symbols");
  const historyRead = readStockHistory(db, code, symbol, admin);
  // The header's bell reads the same lists: one read for both.
  const listsRead = sharedWatchlists(db, code).catch((): Watchlist[] => []);
  const today = new Intl.DateTimeFormat("en-CA", { timeZone: market.timezone }).format(new Date());

  const reads: { [K in keyof StockReads]: Promise<StockReads[K]> } = {
    run: runRead,
    row: rowRead,
    payload: Promise.all([rowRead, recordRead]).then(([row, record]) => row?.payload ?? record ?? {}),
    // Not in the scored universe: a recent listing still gets a page.
    listing: rowRead.then((row) => (row ? null : readNewListing(db, code, symbol))),
    history: historyRead,
    priceSeries: seriesRead,
    // Sessions since the base series was last rebuilt; the history already read covers them
    // unless the base is older than its window.
    priceTail: Promise.all([seriesRead, historyRead]).then(([series, rows]) =>
      series ? (tailFromHistory(rows, series.last_session, STOCK_HISTORY_LIMIT) ?? readPriceTail(db, code, symbol, series.last_session)) : [],
    ),
    sessions: readPriceCalendar(code),
    financials: readFinancialStatements(db, code, symbol),
    latestCalls: readLatestConcalls(db, code, symbol),
    watchlists: listsRead,
    watchlistMembership: listsRead.then((lists) => listsHolding(lists, symbol)),
    shareholding: afterRow(() => readShareholding(db, code, symbol)),
    documents: afterRow(() => readCompanyDocuments(db, code, symbol)),
    upcomingResult: afterRow(() => readUpcomingResultDate(db, code, symbol, today)),
    halfYears: afterRow(() => readHalfYears(db, code, symbol)),
    // "Rank of N", shown with the verdict only; row_count includes the unrated.
    rankedCount: admin && SHOW_VERDICT ? runRead.then((run) => readRankedCount(db, code, run.run_date, run.row_count)) : Promise.resolve(0),
    // Display evidence: a failed read drops only the peers panel.
    sector: Promise.all([rowRead, sectorSymbolsRead]).then(([row, index]) => {
      const slug = row && stockSectorSlug(index?.symbols, row.symbol, row.sector);
      return slug ? readObject<SectorObject>(code, "sector", slug) : null;
    }),
    sectorSymbols: sectorSymbolsRead,
    indexLinks: readIndexLinks(code, symbol),
  };
  const whole = (await readInParts(reads, FIRST, (parts: Partial<StockReads>) => {
    if (parts.row) onPart(parts as StockParts);
  })) as StockReads;
  return whole.row || whole.listing ? whole : null;
}

/** The company's row on the run. A failed read throws: the page keeps what it drew. */
async function readStockRow(db: Reader, market: MarketCode, runDate: string, symbol: string, admin: boolean): Promise<SnapshotRowWithPayload | null> {
  const { data, error } = await db.from("screener_snapshot_visible").select("*").eq("market", market).eq("run_date", runDate).eq("symbol", symbol).maybeSingle();
  if (error) throw new Error(`stock row: ${error.message}`);
  return data ? (rowForViewer(admin, data) as SnapshotRowWithPayload) : null;
}

/** The rank history; a failed read is an empty one, and the chart's tail is then read by itself. */
async function readStockHistory(db: Reader, market: MarketCode, symbol: string, admin: boolean): Promise<HistoryRow[]> {
  const { data, error } = await db
    .from("screener_history_visible")
    .select("observed_on, symbol, investment_rank, decision_score, final_score, fundamental_score, technical_score, rating, current_price, volume")
    .eq("market", market)
    .eq("symbol", symbol)
    .order("observed_on", { ascending: false })
    .limit(STOCK_HISTORY_LIMIT);
  if (error) {
    console.error("stock history", error.message);
    return [];
  }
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
