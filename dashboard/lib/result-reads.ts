import type { SupabaseClient } from "@supabase/supabase-js";

import type { MarketCode } from "@/lib/markets";
import { bucketOf, quarterWindow } from "@/lib/results.mjs";
import { PUSH_DOWN_MAX, readForSymbols } from "@/lib/symbol-scope.mjs";

/**
 * The results reads themselves, on any Supabase client: the server's (lib/results.ts wraps
 * them in its caches) or the browser's on a static page, where a moved table goes to D1
 * through the client's seam. Each throws on a failed read, so no cache keeps one and each
 * caller decides what a failure shows.
 */

/** A Supabase client: the viewer's, the browser's, or the service role for cached non-viewer reads. */
export type Reader = SupabaseClient;

export type ResultFeedEntry = {
  symbol: string;
  period_end: string;
  /** When the company first announced the quarter, on either basis. */
  announced_at: string | null;
  company: string | null;
  has_consolidated: boolean;
  has_standalone: boolean;
};

export type QuarterFiling = {
  symbol: string;
  period_end: string;
  is_consolidated: boolean;
  filed_at: string | null;
  viewer_url?: string | null;
  document_url: string | null;
  lines: Record<string, number | null | Record<string, number | null>>;
};

export type ResultFeedQuery = {
  quarter: string;
  /** Restrict to these symbols; null for the whole market, empty for nothing. */
  symbols?: string[] | null;
  /** Symbol or company containing this text, already through `searchTerm`. */
  search?: string;
  limit?: number;
  /** Order by the quarter's end first: for a US season whose announcement times are not known. */
  byPeriodEnd?: boolean;
};

/** PostgREST returns at most this many rows per request. */
export const READ_WINDOW = 1000;

const FEED_COLUMNS = "symbol, period_end, announced_at, company, has_consolidated, has_standalone";
// viewer_url arrived after the table first shipped; see readQuarterFilings.
const FILING_COLUMNS = "symbol, period_end, is_consolidated, filed_at, document_url, lines";

type Filterable<T> = {
  eq(column: string, value: string): T;
  in(column: string, values: string[]): T;
  or(filters: string): T;
};

/**
 * Narrow a read to the calendar quarters `ends`. NSE companies all end a
 * quarter on the same dates, so it is those dates; a US company's fiscal
 * quarter ends in any month, so it is every quarter ending within the window
 * around each (`quarterWindow`).
 */
export function inQuarters<T>(query: T, market: MarketCode, ends: string[]): T {
  const built = query as unknown as Filterable<T>;
  if (market !== "US") return ends.length === 1 ? built.eq("period_end", ends[0]) : built.in("period_end", ends);
  return built.or(
    ends
      .map((end) => {
        const { after, through } = quarterWindow(end);
        return `and(period_end.gt.${after},period_end.lte.${through})`;
      })
      .join(","),
  );
}

/** The newest of `offered` that anyone has filed for, or null. */
export async function readLatestResultQuarter(db: Reader, market: MarketCode, offered: string[]): Promise<string | null> {
  const base = db.from("quarterly_filings").select("period_end").eq("market", market);
  const { data, error } = await (market === "US" ? base.lte("period_end", quarterWindow(offered[0]).through) : base.in("period_end", offered))
    .order("period_end", { ascending: false })
    .limit(1)
    .maybeSingle();
  if (error) throw new Error(error.message);
  if (!data) return null;
  return market === "US" ? bucketOf(data.period_end as string, offered) : (data.period_end as string);
}

/**
 * One quarter's results, newest announcement first, with how many there are
 * in all -- or null for the count when the symbol filter is too large to send
 * and the feed was read in windows instead (`readForSymbols`). `named` are the
 * symbols whose run name matches `search` (a filing stored before the company's
 * name was kept with it has none of its own).
 */
export async function readResultFeed(
  db: Reader,
  market: MarketCode,
  { quarter, symbols = null, search = "", limit = 30, byPeriodEnd = false }: ResultFeedQuery,
  named: string[] = [],
): Promise<{ entries: ResultFeedEntry[]; total: number | null }> {
  if (symbols && symbols.length === 0) return { entries: [], total: 0 };
  const query = (count: boolean) => {
    let built = inQuarters(
      db.from("quarterly_result_feed").select(FEED_COLUMNS, count ? { count: "exact" } : undefined).eq("market", market),
      market,
      [quarter],
    );
    if (search) {
      const clauses = [`symbol.ilike.*${search}*`, `company.ilike.*${search}*`];
      if (named.length) clauses.push(`symbol.in.(${named.map((s) => `"${s}"`).join(",")})`);
      built = built.or(clauses.join(","));
    }
    if (byPeriodEnd) built = built.order("period_end", { ascending: false });
    return built.order("announced_at", { ascending: false, nullsFirst: false }).order("symbol", { ascending: true });
  };

  if (!symbols || symbols.length <= PUSH_DOWN_MAX) {
    // One request returns at most READ_WINDOW rows; a longer read goes by windows.
    const entries: ResultFeedEntry[] = [];
    let total: number | null = null;
    for (let from = 0; from < limit; from += READ_WINDOW) {
      let built = query(true);
      if (symbols) built = built.in("symbol", symbols);
      const { data, error, count } = await built.range(from, Math.min(from + READ_WINDOW, limit) - 1);
      if (error) throw new Error(error.message);
      const page = (data ?? []) as unknown as ResultFeedEntry[];
      entries.push(...page);
      total = count ?? null;
      if (page.length < READ_WINDOW) break;
    }
    return { entries, total };
  }

  const { rows, error } = await readForSymbols<ResultFeedEntry>(symbols, limit, (_pushed, from, to) => query(false).range(from, to));
  if (error) throw new Error(String(error));
  return { entries: rows, total: null };
}

/** The companies that have filed for a quarter: "declared so far", and not "lined up" any more. */
export async function readDeclaredSymbols(db: Reader, market: MarketCode, quarter: string): Promise<Set<string>> {
  const symbols = new Set<string>();
  for (let from = 0; ; from += READ_WINDOW) {
    const { data, error } = await inQuarters(db.from("quarterly_result_feed").select("symbol").eq("market", market), market, [quarter])
      .order("symbol", { ascending: true })
      .range(from, from + READ_WINDOW - 1);
    if (error) throw new Error(error.message);
    for (const row of data) symbols.add(row.symbol as string);
    if (data.length < READ_WINDOW) break;
  }
  return symbols;
}

/** Every filing of these companies for these quarters, on both bases. */
export async function readQuarterFilings(db: Reader, market: MarketCode, symbols: string[], periods: string[]): Promise<QuarterFiling[]> {
  if (!symbols.length) return [];
  const read = (columns: string) =>
    inQuarters(db.from("quarterly_filings").select(columns).eq("market", market).in("symbol", symbols), market, periods)
      // Two bases for each quarter of each company, well inside one response.
      .limit(symbols.length * periods.length * 2);
  let { data, error } = await read(`${FILING_COLUMNS}, viewer_url`);
  // A table without the readable link still has every figure; the card links the machine-readable document instead.
  if (error) ({ data, error } = await read(FILING_COLUMNS));
  if (error) throw new Error(error.message);
  return (data ?? []) as unknown as QuarterFiling[];
}

type LineRow = Omit<QuarterFiling, "lines"> & {
  revenue: number | null;
  operating_profit: number | null;
  net_profit: number | null;
  period_days: number | null;
  half_revenue: number | null;
  half_operating_profit: number | null;
  half_net_profit: number | null;
  half_eps: number | null;
};

// A half year (period_days over 100) carries its figures as filed under
// `cumulative`, its quarter keys null; a quarter has neither (lib/results.mjs isHalfYear).
const toFiling = ({
  revenue, operating_profit, net_profit, period_days,
  half_revenue, half_operating_profit, half_net_profit, half_eps, ...rest
}: LineRow): QuarterFiling => ({
  ...rest,
  lines: {
    revenue, operating_profit, net_profit,
    ...(period_days
      ? { period_days, cumulative: { revenue: half_revenue, operating_profit: half_operating_profit, net_profit: half_net_profit, eps: half_eps } }
      : {}),
  },
});

/** Every window of the filings' three lines for `periods`, narrowed to `symbols` when given. */
export async function readQuarterLines(
  supabase: Reader,
  market: MarketCode,
  periods: string[],
  symbols: string[] | null,
): Promise<QuarterFiling[]> {
  const window = (from: number) => {
    let built = inQuarters(
      supabase
        .from("quarterly_filings")
        .select(
          "symbol, period_end, is_consolidated, revenue:lines->revenue, operating_profit:lines->operating_profit, net_profit:lines->net_profit, period_days:lines->period_days, half_revenue:lines->cumulative->revenue, half_operating_profit:lines->cumulative->operating_profit, half_net_profit:lines->cumulative->net_profit, half_eps:lines->cumulative->eps",
          { count: "exact" },
        )
        .eq("market", market),
      market,
      periods,
    );
    if (symbols) built = built.in("symbol", symbols);
    return built
      .order("symbol", { ascending: true })
      .order("period_end", { ascending: true })
      .order("is_consolidated", { ascending: true })
      .range(from, from + READ_WINDOW - 1);
  };
  const first = await window(0);
  // Throws rather than returning a short read, so the cache never keeps one.
  if (first.error) throw new Error(first.error.message);
  const rows = ((first.data ?? []) as unknown as LineRow[]).map(toFiling);
  const rest = await Promise.all(
    Array.from({ length: Math.max(0, Math.ceil((first.count ?? 0) / READ_WINDOW) - 1) }, (_, index) => window((index + 1) * READ_WINDOW)),
  );
  for (const page of rest) {
    // A short read would silently drop companies from the result.
    if (page.error) throw new Error(page.error.message);
    rows.push(...((page.data ?? []) as unknown as LineRow[]).map(toFiling));
  }
  return rows;
}
