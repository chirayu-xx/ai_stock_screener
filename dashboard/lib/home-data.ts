import type { SupabaseClient } from "@supabase/supabase-js";

import { readWatchedSymbols, readBellState, type BellState } from "@/lib/bell-reads";
import { HOME_ANNOUNCEMENT_DAYS } from "@/lib/announcements.mjs";
import { readObject } from "@/lib/browser-objects";
import type { Ipo } from "@/lib/ipos";
import { issueStatus } from "@/lib/ipos.mjs";
import { monthsBefore } from "@/lib/financials.mjs";
import { addDays } from "@/lib/home.mjs";
import { monthlyMovers, profitMovers, pulseBases } from "@/lib/home-market.mjs";
import { normalizeLiveMarket, LIVE_MOVERS_LIMIT, type LiveMarket } from "@/lib/live-market";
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
import { readUpcoming, type UpcomingEvent } from "@/lib/upcoming-reads";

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
/** Closes drawn in the index tile's sparkline. */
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

export type PulseIndex = NonNullable<ReturnType<typeof pulseBases>> & { name: string; trend: number[] };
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
  bell: BellState;
  live: LiveMarket | null;
  pulse: PulseIndex[];
  monthly: MonthlyMovers;
  breadth: BreadthNow | null;
  season: ResultsSeason | null;
  linedUp: LinedUp | null;
  shareholding: ShareholdingFiling[];
  deals: { deals: WatchedDeal[]; newest: string | null };
  upcoming: UpcomingEvent[];
  signals: SignalRow[];
  announcements: HomeAnnouncement[];
};

export type HomeAnnouncement = {
  seq_id: string;
  symbol: string;
  announced_at: string;
  category: string;
  direction: number;
  summary: string;
  subject: string;
  url: string | null;
};

/** The market's positive and negative announcements of the last week (NSE only; workers/announcements.py). */
async function readRecentAnnouncements(db: Db, market: MarketCode, today: string): Promise<HomeAnnouncement[]> {
  if (market !== "NSE") return [];
  const { data, error } = await db
    .from("company_announcements")
    .select("seq_id, symbol, announced_at, category, direction, summary, subject, url")
    .eq("market", market)
    .neq("direction", 0)
    .gte("announced_at", addDays(today, -HOME_ANNOUNCEMENT_DAYS))
    .order("announced_at", { ascending: false })
    .limit(400);
  if (error) throw new Error(error.message);
  return (data ?? []) as HomeAnnouncement[];
}

/** Home's reads through the Worker's `/api/objects`, kept apart from HomeData (loadHomeObjects). */
export type HomeObjects = {
  volumes: Record<string, number[]>;
  /** NSE issues whose bidding ends today; the card drops them at 5 pm IST. */
  lastDay: Ipo[];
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

/** The headline indices' closes, reduced to the bases the pulse card's changes are measured from. */
export async function readPulseIndices(db: Db, market: MarketCode): Promise<PulseIndex[]> {
  const { data, error } = await db
    .from("market_breadth")
    .select("name, sessions, series")
    .eq("market", market)
    .eq("scope", "index")
    .order("position")
    .limit(PULSE_INDICES);
  if (error) throw new Error(error.message);
  return (data ?? []).flatMap((row) => {
    const points = indexPoints(decodeRow(row));
    const bases = pulseBases(points);
    return bases ? [{ name: row.name as string, ...bases, trend: points.slice(-PULSE_TREND).map((point: { value: number }) => point.value) }] : [];
  });
}

/** One-month gainers and losers inside each of `indices`, from the run's `pct_change_1m`; no rating is read. */
export async function readMonthlyMovers(db: Db, market: MarketCode, indices: string[], runDate: string): Promise<MonthlyMovers> {
  if (!indices.length) return {};
  const members = await readAll<{ index_name: string; symbol: string }>((from, to) =>
    db.from("index_members").select("index_name, symbol").eq("market", market).in("index_name", indices).order("symbol").range(from, to),
  );
  // Only the members' rows, in chunks that keep the URL short, rather than paging through the whole run.
  const symbols = [...new Set(members.map((member) => member.symbol))];
  const stocks: MonthlyMover[] = [];
  for (let at = 0; at < symbols.length; at += SYMBOL_CHUNK) {
    stocks.push(
      ...(await readAll<MonthlyMover>((from, to) =>
        db
          .from("screener_snapshot_visible")
          .select("symbol, company, pct_change_1m")
          .eq("market", market)
          .eq("run_date", runDate)
          .not("investment_rank", "is", null)
          .in("symbol", symbols.slice(at, at + SYMBOL_CHUNK))
          .order("symbol")
          .range(from, to),
      )),
    );
  }
  const bySymbols = new Map<string, string[]>();
  for (const { index_name, symbol } of members) bySymbols.set(index_name, [...(bySymbols.get(index_name) ?? []), symbol]);
  return Object.fromEntries(monthlyMovers(bySymbols, stocks, MONTHLY_LIMIT)) as MonthlyMovers;
}

/**
 * Companies that reported on the latest day anyone did and the largest year-on-year net
 * profit rises and falls among them, by the Results page's own card rule. Null when no result is stored.
 */
export async function readResultsSeason(db: Db, market: MarketCode, today: string, timeZone: string): Promise<ResultsSeason | null> {
  const offered = quarterEnds(today);
  const quarter = (await readLatestResultQuarter(db, market, offered)) ?? offered[0];
  const { entries } = await readResultFeed(db, market, { quarter, limit: SEASON_READ });
  const latest = groupByAnnouncedDay(entries, timeZone)[0];
  if (!latest?.date) return null;
  const periods = [quarter, monthsBefore(quarter, 3), monthsBefore(quarter, 12)];
  const lines = await readQuarterLines(db, market, periods, latest.entries.map((entry) => entry.symbol));
  const filingsOf = new Map<string, QuarterFiling[]>();
  for (const filing of lines) filingsOf.set(filing.symbol, [...(filingsOf.get(filing.symbol) ?? []), filing]);
  const cards = latest.entries.map((entry) => resultCard(entry, filingsOf.get(entry.symbol) ?? [], entry.period_end));
  return { day: latest.date, count: latest.entries.length, ...profitMovers(cards, SEASON_LIMIT) };
}

/** The market's share of stocks above their 50- and 200-day averages at the last published close, in percent. */
export async function readBreadthNow(db: Db, market: MarketCode): Promise<BreadthNow | null> {
  const { data, error } = await db
    .from("market_breadth")
    .select("sessions, series")
    .eq("market", market)
    .eq("scope", "market")
    .eq("name", "")
    .maybeSingle();
  if (error) throw new Error(error.message);
  const decoded = decodeRow(data);
  if (!decoded) return null;
  const share = (key: string) => metricPoints(decoded, key, `${key}d`, "share").at(-1)?.value ?? null;
  const trend50 = metricPoints(decoded, "e50", "e50d", "share")
    .slice(-BREADTH_TREND)
    .map((point: { value: number }) => point.value);
  return { session: decoded.dates.at(-1) as string, e50: share("e50"), e200: share("e200"), trend50 };
}

/** Results due in the next week, minus the companies that have declared, with the soonest few. */
export async function readLinedUp(db: Db, market: MarketCode, today: string): Promise<LinedUp | null> {
  const quarter = quarterEnds(today)[0];
  const until = addDays(today, LINED_UP_DAYS);
  const [dated, declared] = await Promise.all([
    readAll<{ symbol: string; next_result_date: string }>((from, to) =>
      db
        .from("upcoming_events")
        .select("symbol, next_result_date")
        .eq("market", market)
        .gte("next_result_date", today)
        .lt("next_result_date", until)
        .order("symbol")
        .range(from, to),
    ),
    readDeclaredSymbols(db, market, quarter),
  ]);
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

/** The watched stocks' results and calls from `today` on, with the run's company names. */
async function readWatchedUpcoming(db: Db, market: MarketCode, symbols: string[], today: string, runDate: string | null): Promise<UpcomingEvent[]> {
  // The US has result dates but no earnings-call notices.
  const kinds = market === "NSE" ? (["results", "call"] as const) : (["results"] as const);
  const [names, ...rows] = await Promise.all([
    runDate
      ? db.from("screener_snapshot_visible").select("symbol, company").eq("market", market).eq("run_date", runDate).in("symbol", symbols)
      : Promise.resolve({ data: [] }),
    ...kinds.map((kind) => readUpcoming(db, market, kind, today, symbols)),
  ]);
  const company = new Map(((names.data ?? []) as { symbol: string; company: string | null }[]).map((row) => [row.symbol, row.company]));
  return kinds.flatMap((kind, at) =>
    eventsFromRows((rows[at] ?? []).map((row) => ({ ...row, company: company.get(row.symbol) ?? null })), kind, today) as UpcomingEvent[],
  );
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

function settle<T>(read: Promise<T>, fallback: T, name: string): Promise<T> {
  return read.catch((error: unknown) => {
    console.error(`home ${name} failed`, error instanceof Error ? error.message : error);
    return fallback;
  });
}

/**
 * Every card's data in one object, read in parallel. `admin` decides only whether the live
 * movers keep their ratings, as the server's getLiveMarket does.
 */
export async function loadHome(db: Db, market: { code: MarketCode; timezone: string }, today: string, admin: boolean): Promise<HomeData> {
  const code = market.code;
  // Each card waits only on what it needs: the market cards start at once, the movers on the
  // live indices, the watchlist cards on the viewer's symbols.
  const watchedP = settle(readWatchedSymbols(db, code), [] as string[], "watched");
  const runP = settle(
    Promise.resolve(
      db.from("screener_runs_visible").select("run_date").eq("market", code).gt("row_count", 0).order("run_date", { ascending: false }).limit(1).maybeSingle(),
    ).then(({ data }) => (data?.run_date as string | undefined) ?? null),
    null,
    "run",
  );
  const liveP = settle(
    Promise.resolve(db.rpc("live_market", { p_market: code, p_limit: LIVE_MOVERS_LIMIT })).then(({ data, error }) => (error ? null : normalizeLiveMarket(data, admin))),
    null,
    "live",
  );
  const monthlyP = Promise.all([runP, liveP]).then(([run, live]): Promise<MonthlyMovers> =>
    run ? settle(readMonthlyMovers(db, code, live?.indices.map((entry) => entry.name) ?? [], run), {}, "movers") : Promise.resolve({}),
  );
  const noDeals = { deals: [] as WatchedDeal[], newest: null };
  const watchP = Promise.all([watchedP, runP]).then(([watched, run]) =>
    Promise.all([
      watched.length ? settle(readRecentShareholding(db, code, watched, today), [], "shareholding") : [],
      watched.length ? settle(readRecentDeals(db, code, watched, today), noDeals, "deals") : noDeals,
      watched.length ? settle(readWatchedUpcoming(db, code, watched, today, run), [], "coming-up") : [],
      watched.length && run ? settle(readSignalRows(db, code, watched, run), [], "signals") : [],
    ]),
  );
  const [watched, live, monthly, bell, pulse, breadth, season, linedUp, [shareholding, deals, upcoming, signals], announcements] = await Promise.all([
    watchedP,
    liveP,
    monthlyP,
    readBellState(db, code),
    settle(readPulseIndices(db, code), [], "pulse"),
    settle(readBreadthNow(db, code), null, "breadth"),
    settle(readResultsSeason(db, code, today, market.timezone), null, "season"),
    settle(readLinedUp(db, code, today), null, "lined-up"),
    watchP,
    settle(readRecentAnnouncements(db, code, today), [] as HomeAnnouncement[], "announcements"),
  ]);
  return { watched, bell, live, pulse, monthly, breadth, season, linedUp, shareholding, deals, upcoming, signals, announcements };
}

/**
 * Home's reads through the Worker, which the page draws without: from India that route was
 * 5-50 times slower than Supabase's (10 Dec 2026, Free-plan zone served from Paris), and 21
 * of these reads are the watched stocks' price series.
 */
export async function loadHomeObjects(market: MarketCode, watched: string[], today: string): Promise<HomeObjects> {
  const [volumes, lastDay] = await Promise.all([
    watched.length ? settle(readRecentVolumes(market, watched.slice(0, SIGNAL_SERIES)), {}, "volumes") : {},
    settle(readLastDay(market, today), [] as Ipo[], "last-day"),
  ]);
  return { volumes, lastDay };
}
