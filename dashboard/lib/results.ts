import "server-only";

import { createServerClient } from "@supabase/ssr";
import { createHash } from "node:crypto";

import { unstable_cache } from "next/cache";

import type { MarketCode } from "@/lib/markets";
import { getLatestRun, getSearchIndex } from "@/lib/queries";
import { cachedOr, digest, sharedRead } from "@/lib/home-cache";
import { sharedMemo } from "@/lib/shared-memo.mjs";
import { createClient } from "@/lib/supabase/server";
import {
  readDeclaredSymbols,
  readLatestResultQuarter,
  readQuarterFilings as readFilings,
  readQuarterLines,
  readResultFeed,
  type QuarterFiling,
  type Reader,
  type ResultFeedEntry,
  type ResultFeedQuery,
} from "@/lib/result-reads";
import { halfYearResults } from "@/lib/results.mjs";
import { PUSH_DOWN_MAX } from "@/lib/symbol-scope.mjs";

/**
 * Reads for the Results page.
 *
 * `quarterly_filings` is the exchange's results filings, parsed once by
 * workers/quarterly_filings.py as companies file them through the evening;
 * the page reads it as the signed-in viewer, so a result is here as soon as
 * the worker has stored it. `quarterly_result_feed` is the same table as one
 * row per company and quarter, which is what the page pages through. Both
 * reads degrade to nothing while storage/quarterly_filings_schema.sql has
 * not been re-applied with the read policy and the view.
 */

export type { QuarterFiling, Reader, ResultFeedEntry, ResultFeedQuery } from "@/lib/result-reads";
export { readQuarterLines } from "@/lib/result-reads";

const failed = (name: string, error: unknown) => console.error(`${name} failed`, error instanceof Error ? error.message : error);

/** The newest of `offered` that anyone has filed for, or null (a failed read too, unless `db` is given: then it throws). */
export async function getLatestResultQuarter(market: MarketCode, offered: string[], db?: Reader): Promise<string | null> {
  try {
    return await readLatestResultQuarter(db ?? (await createClient()), market, offered);
  } catch (error) {
    if (db) throw error;
    failed("getLatestResultQuarter", error);
    return null;
  }
}

/** The latest run's company names, by symbol. */
export async function runCompanyNames(market: MarketCode): Promise<Map<string, string>> {
  const names = new Map<string, string>();
  const run = await getLatestRun(market);
  if (!run) return names;
  for (const entry of await getSearchIndex(market, run.run_date, run.row_count)) {
    if (entry.c) names.set(entry.s, entry.c);
  }
  return names;
}

/** One quarter's results (lib/result-reads.ts readResultFeed); nothing on a failed read, unless `db` is given: then it throws. */
export async function getResultFeed(
  market: MarketCode,
  query: ResultFeedQuery,
  db?: Reader,
): Promise<{ entries: ResultFeedEntry[]; total: number | null }> {
  let named: string[] = [];
  if (query.search) {
    const term = query.search.toLowerCase();
    named = [...(await runCompanyNames(market))]
      .filter(([, name]) => name.toLowerCase().includes(term))
      .map(([symbol]) => symbol)
      .slice(0, PUSH_DOWN_MAX);
  }
  try {
    return await readResultFeed(db ?? (await createClient()), market, query, named);
  } catch (error) {
    if (db) throw error;
    failed("getResultFeed", error);
    return { entries: [], total: 0 };
  }
}

/** The companies that have filed for a quarter; null on a failed read, unless `db` is given: then it throws. */
export async function getDeclaredSymbols(market: MarketCode, quarter: string, db?: Reader): Promise<Set<string> | null> {
  try {
    return await readDeclaredSymbols(db ?? (await createClient()), market, quarter);
  } catch (error) {
    if (db) throw error;
    failed("getDeclaredSymbols", error);
    return null;
  }
}

/**
 * The three reads every Results render starts with, shared across viewers and
 * instances for five minutes (the page re-renders itself on that beat):
 * all market-wide, none carrying a rating. Filings land within the quarter
 * hour, so a result may take up to five minutes to reach a cold instance.
 */
const RESULTS_REVALIDATE = 300;
/** One instance keeps these reads a minute (an R2 cache hit costs 0.7-2.2 s on Workers); well inside the five they are shared for. */
const kept = sharedMemo<unknown>(60_000, 100);
// `keep`: an answer that may be a failed read's fallback (null, nothing) is not held for every viewer of the instance.
const memo = <T>(key: string, load: () => Promise<T>, keep: (value: T) => boolean) =>
  kept(key, load, keep as (value: unknown) => boolean) as Promise<T>;

export const getLatestResultQuarterShared = (market: MarketCode, offered: string[]) =>
  memo(`latest-quarter:${market}:${offered.join(",")}`, () =>
    cachedOr("latest-quarter", market, RESULTS_REVALIDATE, (db) => getLatestResultQuarter(market, offered, db), offered),
    (quarter) => quarter !== null,
  );

export async function getDeclaredSymbolsShared(market: MarketCode, quarter: string): Promise<Set<string> | null> {
  const symbols = await memo(`declared:${market}:${quarter}`, () =>
    cachedOr("declared", market, RESULTS_REVALIDATE, async (db) => {
      const set = await getDeclaredSymbols(market, quarter, db);
      return set && [...set];
    }, [quarter]),
    (declared) => declared !== null,
  );
  return symbols && new Set(symbols);
}

/** The feed for one quarter and scope; a search is not cached, it names its own rows. */
export function getResultFeedShared(market: MarketCode, query: ResultFeedQuery) {
  if (query.search) return getResultFeed(market, query);
  const { quarter, symbols = null, limit = 30, byPeriodEnd = false } = query;
  const scope = symbols ? createHash("sha1").update(symbols.join(",")).digest("hex") : "all";
  const key = [quarter, String(limit), String(byPeriodEnd), scope];
  return memo(`feed:${market}:${key.join(":")}`, () =>
    cachedOr("feed", market, RESULTS_REVALIDATE, (db) => getResultFeed(market, query, db), key),
    (feed) => feed.entries.length > 0,
  );
}

/** Every filing of these companies for these quarters, on both bases. */
export async function getQuarterFilings(
  market: MarketCode,
  symbols: string[],
  periods: string[],
): Promise<QuarterFiling[]> {
  if (!symbols.length) return [];
  return sharedRead(
    "filings",
    market,
    QUARTER_FILINGS_REVALIDATE,
    (db) => readQuarterFilings(market, symbols, periods, db),
    [await digest(symbols), periods.join(",")],
    // These symbols come from the feed, so none of their filings means a failed read, not an answer.
    (rows) => rows.length > 0,
  );
}

/** A result is stored minutes after it is filed; the same beat as the feed. */
const QUARTER_FILINGS_REVALIDATE = 300;

async function readQuarterFilings(market: MarketCode, symbols: string[], periods: string[], db?: Reader): Promise<QuarterFiling[]> {
  try {
    return await readFilings(db ?? (await createClient()), market, symbols, periods);
  } catch (error) {
    if (db) throw error;
    failed("getQuarterFilings", error);
    return [];
  }
}

/** Company names from the latest run, for results stored without one. */
export async function getCompanyNames(
  market: MarketCode,
  symbols: string[],
): Promise<Map<string, string>> {
  if (!symbols.length) return new Map();
  const wanted = new Set(symbols);
  const names = await runCompanyNames(market);
  return new Map([...names].filter(([symbol]) => wanted.has(symbol)));
}

/** Tag on the cached whole-market read; `revalidateTag` it to drop it early. */
export const QUARTER_LINES_TAG = "quarterly-filings";
const QUARTER_LINES_REVALIDATE = 600;

/** The whole market's lines, from the cache when it holds them; see `getQuarterLines`. */
async function readWholeMarket(supabase: Reader, market: MarketCode, periods: string[]) {
  const { data: access } = await supabase.from("quarterly_filings").select("symbol").eq("market", market).limit(1);
  const { data: session } = await supabase.auth.getSession();
  const token = session.session?.access_token;
  if (!access?.length || !token) return [];

  const reader = () =>
    createServerClient(process.env.NEXT_PUBLIC_SUPABASE_URL!, process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!, {
      cookies: { getAll: () => [], setAll: () => {} },
      global: { headers: { Authorization: `Bearer ${token}` } },
    });
  // One entry per quarter end: the Data Cache refuses an entry over 2 MB, and
  // a quarter's filings are about 1 MB where several together may not be.
  const quarters = await Promise.all(
    periods.map((period) =>
      unstable_cache(() => readQuarterLines(reader(), market, [period], null), ["quarter-lines", market, period], {
        revalidate: QUARTER_LINES_REVALIDATE,
        tags: [QUARTER_LINES_TAG, `${QUARTER_LINES_TAG}:${market}`],
      })(),
    ),
  );
  return quarters.flat();
}

/**
 * The revenue, operating profit and net profit of every filing for these
 * quarters -- the three lines a growth rate here is worked out from, not the
 * whole `lines` document, since a whole quarter is some thousands of filings.
 *
 * Narrowed to `symbols` when they fit in the request (`PUSH_DOWN_MAX`), and
 * then read as the viewer, uncached. Anything larger is the whole market's
 * filings, the same for every viewer, so it is cached for ten minutes,
 * a quarter end at a time (`QUARTER_LINES_TAG`): the caller keeps its own scope.
 *
 * The cache holds the filings, not the access check. Every call first reads
 * one row as the viewer, so the invite list's row-level security is applied
 * on each request as it is everywhere else; only a viewer who passes it is
 * served the cached read. A miss reads with that viewer's own token, since
 * the cache runs outside the request and has no cookies.
 */
export async function getQuarterLines(
  market: MarketCode,
  periods: string[],
  symbols: string[] | null = null,
): Promise<QuarterFiling[]> {
  if (symbols && symbols.length === 0) return [];
  try {
    const supabase = await createClient();
    return symbols && symbols.length <= PUSH_DOWN_MAX
      ? await readQuarterLines(supabase, market, periods, symbols)
      : await readWholeMarket(supabase, market, periods);
  } catch (error) {
    console.error("getQuarterLines failed", error instanceof Error ? error.message : error);
    return [];
  }
}

export type HalfYear = {
  period_end: string;
  months: number;
  is_consolidated: boolean;
  lines: Record<string, number | null>;
};

/**
 * A company's half-year statements (an SME files six months, not a quarter),
 * read as the viewer from the filings table. Empty on any failure.
 */
export async function getHalfYears(market: MarketCode, symbol: string): Promise<HalfYear[]> {
  try {
    const supabase = await createClient();
    const { data, error } = await supabase
      .from("quarterly_filings")
      .select("period_end, is_consolidated, lines")
      .eq("market", market)
      .eq("symbol", symbol)
      .order("period_end", { ascending: false })
      .limit(40);
    if (error) throw new Error(error.message);
    return halfYearResults(data) as HalfYear[];
  } catch (error) {
    console.error("getHalfYears failed", error instanceof Error ? error.message : error);
    return [];
  }
}
