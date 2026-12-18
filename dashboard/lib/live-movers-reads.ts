import type { SupabaseClient } from "@supabase/supabase-js";

import { readObject } from "@/lib/browser-objects";
import { LIVE_MOVERS_LIMIT, normalizeLiveMarket, type LiveMarket } from "@/lib/live-market";
import type { MarketCode } from "@/lib/markets";
import { storedLiveMarket } from "@/lib/period-movers.mjs";
import { readLatestRun } from "@/lib/screener-reads";

/**
 * The session's movers by index, as live_market() answers, read in the browser. Up to the
 * list length the worker stores, they come from its object (`live-market`,
 * workers/live_quotes.py): one small file, where the function took 1.4-2.3 s from India.
 * The object carries no rating, so an admin's read adds them in one more. A longer list,
 * or no object yet, asks the function.
 */
export async function readLiveMovers(db: SupabaseClient, market: MarketCode, limit: number, admin: boolean): Promise<LiveMarket | null> {
  const [stored, run] = await Promise.all([
    limit <= LIVE_MOVERS_LIMIT ? readObject<unknown>(market, "live-market").then(storedLiveMarket) : null,
    admin ? readLatestRun(db, market) : null,
  ]);
  if (!stored) {
    const { data, error } = await db.rpc("live_market", { p_market: market, p_limit: limit });
    return error ? null : normalizeLiveMarket(data, admin);
  }
  const live = normalizeLiveMarket(stored, admin);
  return live && run ? withRatings(db, market, run.run_date, live) : live;
}

/** `live` with each mover's rating in run `runDate`; unchanged when the read fails. */
async function withRatings(db: SupabaseClient, market: MarketCode, runDate: string, live: LiveMarket): Promise<LiveMarket> {
  const symbols = [...new Set(live.indices.flatMap((index) => [...index.gainers, ...index.losers].map((row) => row.symbol)))];
  if (!symbols.length) return live;
  const { data, error } = await db
    .from("screener_snapshot_visible")
    .select("symbol, rating")
    .eq("market", market)
    .eq("run_date", runDate)
    .in("symbol", symbols);
  if (error) return live;
  const rating = new Map(((data ?? []) as { symbol: string; rating: string | null }[]).map((row) => [row.symbol, row.rating]));
  const rate = <R extends { symbol: string }>(row: R) => ({ ...row, rating: rating.get(row.symbol) ?? null });
  return { ...live, indices: live.indices.map((index) => ({ ...index, gainers: index.gainers.map(rate), losers: index.losers.map(rate) })) };
}
