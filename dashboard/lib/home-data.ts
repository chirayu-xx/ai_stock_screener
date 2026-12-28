import type { SupabaseClient } from "@supabase/supabase-js";

import { readWatchedSymbols, readBellState, type BellState } from "@/lib/bell-reads";
import { readRecentAnnouncements, type RecentAnnouncement } from "@/lib/announcement-reads";
import { readObject } from "@/lib/browser-objects";
import type { Ipo } from "@/lib/ipos";
import { issueStatus } from "@/lib/ipos.mjs";
import type { LinePoint } from "@/lib/index-lines.mjs";
import { monthsBefore } from "@/lib/financials.mjs";
import { addDays } from "@/lib/home.mjs";
import { monthlyMovers, profitMovers } from "@/lib/home-market.mjs";
import { LIVE_MOVERS_LIMIT, type LiveMarket } from "@/lib/live-market";
import { readLiveMovers } from "@/lib/live-movers-reads";
import { decodeRow, indexPoints, metricPoints } from "@/lib/market-breadth.mjs";
import type { MarketCode } from "@/lib/markets";
import { decodeSeries } from "@/lib/price-series.mjs";
import type { BulkBlockDealRow, PriceSeriesRow, ShareholdingPatternRow } from "@/lib/queries";
import {
  readDeclaredSymbols,
  readLatestResultQuarter,
  readQuarterLines,
  readResultFeed,
  type QuarterFiling,
} from "@/lib/result-reads";
import { groupByAnnouncedDay, quarterEnds, quarterWindow, resultCard } from "@/lib/results.mjs";
import { readForSymbols } from "@/lib/symbol-scope.mjs";
import { notDeclared, eventsFromRows } from "@/lib/upcoming.mjs";
import { readUpcoming, type UpcomingEvent, type UpcomingRow } from "@/lib/upcoming-reads";

/**
 * Everything Home shows, read in the browser as the viewer (docs/static_pages_plan.md):
 * the market's cards from the market tables, the watchlist cards narrowed to the viewer's
 * symbols. Moved tables go to D1 through the client's seam (lib/db/browser-tables.mjs).
 * Each card's read settles on its own, so one failure drops one card, never the page.
 */

type Db = SupabaseClient;

/** PostgREST returns at most this many rows per request. */
const WINDOW = 1000;
/** Headline indices on the pulse card: the Market page's first ones. */
const PULSE_INDICES = 4;
/** Closes kept for an index tile: its sparkline, and the month its changes reach back. */
const PULSE_TREND = 40;
const MONTHLY_LIMIT = 5;
const SEASON_LIMIT = 3;
/** Enough for a peak day (about 900 companies report in a week). */
const SEASON_READ = 400;
/** Sessions of the 50-day share drawn under the gauges. */
const BREADTH_TREND = 22;
const LINED_UP_DAYS = 7;
const LINED_UP_SHOWN = 5;
/** Symbols per `in` filter: about 8 KB of URL. */
const SYMBOL_CHUNK = 400;
/** Watched stocks whose price series is read for the signals' volume (one object each). */
export const SIGNAL_SERIES = 20;

/** A headline index and its last closes, which its tile's figures and month line come from (lib/index-lines.mjs tileChanges). */
export type PulseIndex = { name: string; points: LinePoint[] };
/** Only rated stocks are read, so each has a page; the rank itself is never read. */
export type MonthlyMover = { symbol: string; company: string | null; pct_change_1m: number };
export type MonthlyMovers = Record<string, { gainers: MonthlyMover[]; losers: MonthlyMover[] }>;
export type SeasonMover = { symbol: string; company: string | null; change: number; loss: boolean };
export type ResultsSeason = {
  /** The market day the count is for: today, or the latest day with results. */
  day: string;
  count: number;
  rises: SeasonMover[];
  falls: SeasonMover[];
};
export type BreadthNow = { session: string; e50: number | null; e200: number | null; trend50: number[] };
export type LinedUp = { count: number; next: { symbol: string; event_date: string }[] };
export type ShareholdingFiling = Pick<ShareholdingPatternRow, "period_end" | "promoter" | "fii" | "dii"> & {
  symbol: string;
  company: string | null;
};
export type WatchedDeal = BulkBlockDealRow & { symbol: string };
/** The snapshot fields the Home's signals read: stage and relative strength, never a rating. */
export type SignalRow = {
  symbol: string;
  company: string | null;
  stage: string | null;
  stage2_entry_date: string | null;
  rs_rating: number | null;
  rs_rating_change_1m: number | null;
};

export type HomeData = {
  watched: string[];
  pulse: PulseIndex[];
  breadth: BreadthNow | null;
  season: ResultsSeason | null;
  linedUp: LinedUp | null;
  deals: { deals: WatchedDeal[]; newest: string | null };
  upcoming: UpcomingEvent[];
  signals: SignalRow[];
  /** The run the stages and RS ratings are of: Home says its date, as the Screener warns of its age. */
  runDate?: string | null;
  /** The reads that failed, by `settle`'s name; `failedCards` says which cards they leave short. */
  failed?: string[];
};

/**
 * What the watched stocks' news takes from D1, whose reads run to seconds from India (28 Dec 2026):
 * apart, so nothing else on Home waits for it (loadHomeNews).
 */
export type HomeNews = { bell: BellState; shareholding: ShareholdingFiling[]; failed?: string[] };

/** The movers, read apart from HomeData so neither waits on the other (loadHomeMarket). */
export type HomeMarket = { live: LiveMarket | null; monthly: MonthlyMovers };

/** Home's reads through the Worker's `/api/objects`, kept apart from HomeData (loadHomeObjects). */
export type HomeObjects = {
  volumes: Record<string, number[]>;
  /** NSE issues whose bidding ends today; the card drops them at 5 pm IST. */
  lastDay: Ipo[];
  /** The last 90 days of positive and negative announcements (live/NSE/announcements.json); null when the read failed. */
  announcements: RecentAnnouncement[] | null;
};

/** NSE issues on their last day of bidding (live/NSE/ipos.json); [] elsewhere. */
async function readLastDay(market: MarketCode, today: string): Promise<Ipo[]> {
  if (market !== "NSE") return [];
  const object = await readObject<{ rows: Ipo[] }>(market, "ipos");
  return (object?.rows ?? []).filter((row) => row.close_date === today && issueStatus(row, today) === "bidding");
}

/** Every row of a ranged read, a window at a time, until a short one. */
async function readAll<T>(read: (from: number, to: number) => PromiseLike<{ data: unknown; error: { message: string } | null }>) {
  const rows: T[] = [];
  for (let from = 0; ; from += WINDOW) {
    const { data, error } = await read(from, from + WINDOW - 1);
    if (error) throw new Error(error.message);
    const page = (data ?? []) as T[];
    rows.push(...page);
    if (page.length < WINDOW) return rows;
  }
}

type MarketRow = { scope: string; name: string; sessions: string; series: string };

/**
 * The breadth and headline-index rows Home draws: the evening publish's own cut of them
 * (`home-market`, 40 sessions), else the table's, which are ten years of every measure.
 */
async function readMarketRows(db: Db, market: MarketCode): Promise<MarketRow[]> {
  const stored = await readObject<{ rows: MarketRow[] }>(market, "home-market");
  if (stored?.rows?.length) return stored.rows;
  const rows = () => db.from("market_breadth").select("scope, name, sessions, series").eq("market", market);
  const [whole, indices] = await Promise.all([rows().eq("scope", "market").eq("name", "").limit(1), rows().eq("scope", "index").order("position").limit(PULSE_INDICES)]);
  if (whole.error || indices.error) throw new Error((whole.error ?? indices.error)!.message);
  return [...(whole.data as MarketRow[]), ...(indices.data as MarketRow[])];
}

/** The headline indices' last closes, for the pulse card's tiles. */
function pulseIndices(rows: MarketRow[]): PulseIndex[] {
  return rows.filter((row) => row.scope === "index").flatMap((row) => {
    const points = indexPoints(decodeRow(row))
      .slice(-PULSE_TREND)
      .map((point: { time: string; value: number }) => ({ t: Date.parse(point.time), v: point.value }));
    return points.length ? [{ name: row.name, points }] : [];
  });
}

/**
 * Companies that reported on the latest day anyone did and the largest year-on-year net
 * profit rises and falls among them, by the Results page's own card rule. Null when no result is stored.
 */
export async function readResultsSeason(db: Db, market: MarketCode, today: string, timeZone: string): Promise<ResultsSeason | null> {
  const offered = quarterEnds(today);
  // The newest quarter's feed is read beside the check that it is the one being filed, not after it:
  // it nearly always is, and in the days before a season's first result it is read again.
  const [filed, newest] = await Promise.all([readLatestResultQuarter(db, market, offered), readResultFeed(db, market, { quarter: offered[0], limit: SEASON_READ })]);
  const quarter = filed ?? offered[0];
  const { entries } = quarter === offered[0] ? newest : await readResultFeed(db, market, { quarter, limit: SEASON_READ });
  const latest = groupByAnnouncedDay(entries, timeZone)[0];
  if (!latest?.date) return null;
  const periods = [quarter, monthsBefore(quarter, 3), monthsBefore(quarter, 12)];
  const lines = await readQuarterLines(db, market, periods, latest.entries.map((entry) => entry.symbol));
  const filingsOf = new Map<string, QuarterFiling[]>();
  for (const filing of lines) filingsOf.set(filing.symbol, [...(filingsOf.get(filing.symbol) ?? []), filing]);
  const cards = latest.entries.map((entry) => resultCard(entry, filingsOf.get(entry.symbol) ?? [], entry.period_end));
  return { day: latest.date, count: latest.entries.length, ...profitMovers(cards, SEASON_LIMIT) };
}

/** The whole market's last sessions of breadth, decoded (lib/market-breadth.mjs): the header menu's. */
export async function readMarketBreadth(db: Db, market: MarketCode) {
  return wholeMarket(await readMarketRows(db, market));
}

function wholeMarket(rows: MarketRow[]) {
  return decodeRow(rows.find((row) => row.scope === "market")) as { dates: string[]; series: Record<string, number[]> } | null;
}

/** The market's share of stocks above their 50- and 200-day averages at the last published close, in percent. */
function breadthNow(rows: MarketRow[]): BreadthNow | null {
  const decoded = wholeMarket(rows);
  if (!decoded) return null;
  const share = (key: string) => metricPoints(decoded, key, `${key}d`, "share").at(-1)?.value ?? null;
  const trend50 = metricPoints(decoded, "e50", "e50d", "share")
    .slice(-BREADTH_TREND)
    .map((point: { value: number }) => point.value);
  return { session: decoded.dates.at(-1) as string, e50: share("e50"), e200: share("e200"), trend50 };
}

/** Each stock's next result and call date, as the Results page reads them (`upcoming`); null when it is not to be had. */
async function readUpcomingRows(market: MarketCode): Promise<UpcomingRow[] | null> {
  return (await readObject<{ rows: UpcomingRow[] }>(market, "upcoming"))?.rows ?? null;
}

/** Results due in the next week, minus the companies that have declared, with the soonest few. */
export async function readLinedUp(db: Db, market: MarketCode, today: string): Promise<LinedUp | null> {
  const quarter = quarterEnds(today)[0];
  const until = addDays(today, LINED_UP_DAYS);
  const [stored, declared] = await Promise.all([readUpcomingRows(market), readDeclaredSymbols(db, market, quarter)]);
  const dated =
    stored?.filter((row): row is UpcomingRow & { next_result_date: string } => row.next_result_date != null && row.next_result_date >= today && row.next_result_date < until) ??
    (await readAll<{ symbol: string; next_result_date: string }>((from, to) =>
      db
        .from("upcoming_events")
        .select("symbol, next_result_date")
        .eq("market", market)
        .gte("next_result_date", today)
        .lt("next_result_date", until)
        .order("symbol")
        .range(from, to),
    ));
  type Due = { symbol: string; event_date: string };
  const rows = (notDeclared(
    dated.map((row) => ({ symbol: row.symbol, event_date: row.next_result_date })),
    declared,
    market === "US" ? quarterWindow(quarter).through : null,
  ) as Due[]).sort((a, b) => a.event_date.localeCompare(b.event_date) || a.symbol.localeCompare(b.symbol));
  return rows.length ? { count: rows.length, next: rows.slice(0, LINED_UP_SHOWN) } : null;
}

/** The last two quarters' stakes for these symbols (a filing a quarter late still has both inside 8 months). */
export async function readRecentShareholding(db: Db, market: MarketCode, symbols: string[], today: string) {
  const { rows, error } = await readForSymbols<ShareholdingFiling>(symbols, 1000, (pushed, from, to) => {
    let query = db
      .from("shareholding_patterns")
      .select("symbol, company, period_end, promoter, fii, dii")
      .eq("market", market)
      .gte("period_end", monthsBefore(today, 8));
    if (pushed) query = query.in("symbol", pushed);
    return query.order("period_end", { ascending: false }).range(from, to);
  });
  if (error) throw new Error(String(error));
  return rows;
}

/** Watched stocks' deals in the last `days`, and the newest deal day of the whole feed (its freshness). */
export async function readRecentDeals(db: Db, market: MarketCode, symbols: string[], today: string, days = 7) {
  const [deals, newest] = await Promise.all([
    readForSymbols<WatchedDeal>(symbols, 200, (pushed, from, to) => {
      let query = db
        .from("bulk_block_deals")
        .select("symbol, kind, deal_date, client_name, side, quantity, price, remarks")
        .eq("market", market)
        .gte("deal_date", addDays(today, -days));
      if (pushed) query = query.in("symbol", pushed);
      return query.order("deal_date", { ascending: false }).range(from, to);
    }),
    db.from("bulk_block_deals").select("deal_date").eq("market", market).order("deal_date", { ascending: false }).limit(1).maybeSingle(),
  ]);
  if (deals.error) throw new Error(String(deals.error));
  return { deals: deals.rows, newest: (newest.data?.deal_date as string | undefined) ?? null };
}

/** The watched stocks' results and calls from `today` on. A signal's name comes from the run's own row. */
async function readWatchedUpcoming(db: Db, market: MarketCode, symbols: string[], today: string): Promise<UpcomingEvent[]> {
  // The US has result dates but no earnings-call notices.
  const kinds = market === "NSE" ? (["results", "call"] as const) : (["results"] as const);
  const watched = new Set(symbols);
  const stored = (await readUpcomingRows(market))?.filter((row) => watched.has(row.symbol));
  const rows = await Promise.all(kinds.map((kind) => stored ?? readUpcoming(db, market, kind, today, symbols)));
  return kinds.flatMap((kind, at) => eventsFromRows(rows[at].map((row) => ({ ...row, company: null })), kind, today) as UpcomingEvent[]);
}

/** Ascending volumes of each stock from its stored price series ([] when it has none). */
async function readRecentVolumes(market: MarketCode, symbols: string[]) {
  const calendar = await readObject<{ sessions?: string }>(market, "price-calendar");
  const sessions = calendar?.sessions ? (JSON.parse(calendar.sessions) as string[]) : [];
  const series = await Promise.all(symbols.map((symbol) => readObject<PriceSeriesRow>(market, "price-series", symbol)));
  return Object.fromEntries(
    symbols.map((symbol, at) => [symbol, (decodeSeries(series[at], sessions).points as { volume: number }[]).map((point) => point.volume)]),
  ) as Record<string, number[]>;
}

/** The run's stage and relative strength for the watched stocks. */
async function readSignalRows(db: Db, market: MarketCode, symbols: string[], runDate: string): Promise<SignalRow[]> {
  const { data, error } = await db
    .from("screener_snapshot_visible")
    .select("symbol, company, stage, stage2_entry_date, rs_rating, rs_rating_change_1m")
    .eq("market", market)
    .eq("run_date", runDate)
    .in("symbol", symbols.slice(0, SYMBOL_CHUNK));
  if (error) throw new Error(error.message);
  return (data ?? []) as SignalRow[];
}

/** `read`, or `fallback` when it fails; the failure is noted in `failed`, so a card can tell it from "nothing". */
function settle<T>(read: Promise<T>, fallback: T, name: string, failed?: string[]): Promise<T> {
  return read.catch((error: unknown) => {
    failed?.push(name);
    console.error(`home ${name} failed`, error instanceof Error ? error.message : error);
    return fallback;
  });
}

/** Every card's data but the movers in one object, read in parallel. */
export async function loadHome(db: Db, market: { code: MarketCode; timezone: string }, today: string): Promise<HomeData> {
  const code = market.code;
  // Each card waits only on what it needs: the market cards start at once, the watchlist
  // cards on the viewer's symbols.
  const failed: string[] = [];
  const marketRowsP = readMarketRows(db, code);
  const watchedP = settle(readWatchedSymbols(db, code), [] as string[], "watched", failed);
  const runP = settle(
    Promise.resolve(
      db.from("screener_runs_visible").select("run_date").eq("market", code).gt("row_count", 0).order("run_date", { ascending: false }).limit(1).maybeSingle(),
    ).then(({ data, error }) => {
      if (error) throw new Error(error.message);
      return (data?.run_date as string | undefined) ?? null;
    }),
    null,
    "run",
    failed,
  );
  const noDeals = { deals: [] as WatchedDeal[], newest: null };
  const watchP = Promise.all([watchedP, runP]).then(([watched, run]) =>
    Promise.all([
      watched.length ? settle(readRecentDeals(db, code, watched, today), noDeals, "deals", failed) : noDeals,
      watched.length ? settle(readWatchedUpcoming(db, code, watched, today), [], "coming-up", failed) : [],
      watched.length && run ? settle(readSignalRows(db, code, watched, run), [], "signals", failed) : [],
    ]),
  );
  const [watched, runDate, pulse, breadth, season, linedUp, [deals, upcoming, signals]] = await Promise.all([
    watchedP,
    runP,
    settle(marketRowsP.then(pulseIndices), [], "pulse", failed),
    settle(marketRowsP.then(breadthNow), null, "breadth", failed),
    settle(readResultsSeason(db, code, today, market.timezone), null, "season", failed),
    settle(readLinedUp(db, code, today), null, "lined-up", failed),
    watchP,
  ]);
  return { watched, runDate, pulse, breadth, season, linedUp, deals, upcoming, signals, failed };
}

/** The bell's events and the watched stocks' stakes (HomeNews). */
export async function loadHomeNews(db: Db, code: MarketCode, today: string): Promise<HomeNews> {
  const failed: string[] = [];
  const [bell, shareholding] = await Promise.all([
    readBellState(db, code),
    settle(readWatchedSymbols(db, code).then((watched) => (watched.length ? readRecentShareholding(db, code, watched, today) : [])), [], "shareholding", failed),
  ]);
  return { bell, shareholding, failed };
}

/**
 * The tape's and the movers card's data: the session's movers (lib/live-movers-reads.ts) and
 * the month's at the close (`period-movers`), two objects read at once, where the month's
 * used to wait on the session's and then read the index lists and the run in turn.
 */
export async function loadHomeMarket(db: Db, code: MarketCode, admin: boolean): Promise<HomeMarket> {
  const [live, period] = await Promise.all([
    settle(readLiveMovers(db, code, LIVE_MOVERS_LIMIT, admin), null, "live"),
    settle(readObject<unknown>(code, "period-movers"), null, "movers"),
  ]);
  return { live, monthly: monthlyMovers(period, MONTHLY_LIMIT) as MonthlyMovers };
}

/**
 * Home's reads through the Worker, which the page draws without: from India that route was
 * 5-50 times slower than Supabase's (10 Dec 2026, Free-plan zone served from Paris), and 21
 * of these reads are the watched stocks' price series.
 */
export async function loadHomeObjects(market: MarketCode, watched: string[], today: string): Promise<HomeObjects> {
  const [volumes, lastDay, announcements] = await Promise.all([
    watched.length ? settle(readRecentVolumes(market, watched.slice(0, SIGNAL_SERIES)), {}, "volumes") : {},
    settle(readLastDay(market, today), [] as Ipo[], "last-day"),
    settle<RecentAnnouncement[] | null>(readRecentAnnouncements(market), null, "announcements"),
  ]);
  return { volumes, lastDay, announcements };
}
