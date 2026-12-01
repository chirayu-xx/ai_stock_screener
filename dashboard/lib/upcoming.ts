import "server-only";

import { fixtureRows } from "@/lib/upcoming-fixtures.mjs";
import type { MarketCode } from "@/lib/markets";
import { sharedRead } from "@/lib/home-cache";
import { createClient } from "@/lib/supabase/server";
import { runCompanyNames } from "@/lib/results";
import { eventsFromRows } from "@/lib/upcoming.mjs";
import {
  MISSING_TABLE,
  readUpcoming,
  UpcomingTableMissing,
  type UpcomingEvent,
  type UpcomingKind,
  type UpcomingRow,
} from "@/lib/upcoming-reads";

/**
 * Reads for the Upcoming lists on Results and Concalls.
 *
 * `upcoming_events` is one row per stock, filled from the exchange's
 * board-meeting and earnings-call notices (in the US, result dates only, from
 * a calendar): its next result date, and its next
 * call with a time (`next_call_at`) or, when the notice gave none, a date
 * (`next_call_date`). It is read as the signed-in viewer, and reads degrade to
 * nothing while the table does not exist, so the pages simply show no
 * Upcoming button. Company names come from the latest run, as on the Results
 * page. UPCOMING_FIXTURES=1 reads sample rows instead, for
 * developing the UI.
 */

export type { UpcomingEvent, UpcomingKind } from "@/lib/upcoming-reads";

/** Events of one kind from `today` on, soonest first; null when they cannot be read. */
export async function getUpcoming(
  market: MarketCode,
  kind: UpcomingKind,
  today: string,
): Promise<UpcomingEvent[] | null> {
  // The US has result dates (Alpha Vantage's calendar) but no earnings-call notices.
  if (market !== "NSE" && kind !== "results") return null;
  if (market === "NSE" && process.env.UPCOMING_FIXTURES === "1") return eventsFromRows(fixtureRows(today), kind, today);
  // The rows are the same for every viewer: one cross-instance entry. The names are read outside it:
  // they come from the search index, which reads the session (cookies), and that must never run
  // inside a cached loader (the failed read would be remembered for the whole request).
  const [rows, names] = await Promise.all([
    sharedRead("upcoming", market, 300, (db) => readUpcomingRows(market, kind, today, db), [kind, today]),
    runCompanyNames(market),
  ]);
  if (!rows) return null;
  return eventsFromRows(rows.map((row) => ({ ...row, company: names.get(row.symbol) ?? null })), kind, today);
}

async function readUpcomingRows(
  market: MarketCode,
  kind: UpcomingKind,
  today: string,
  db?: Awaited<ReturnType<typeof createClient>>,
): Promise<UpcomingRow[] | null> {
  try {
    return await readUpcoming(db ?? (await createClient()), market, kind, today);
  } catch (error) {
    // A missing table is a stable answer worth keeping; any other failure must not be cached.
    const missing = error instanceof UpcomingTableMissing;
    if (db && !missing) throw error;
    if (!missing) console.error("getUpcoming failed", error instanceof Error ? error.message : error);
    return null;
  }
}

/** The date of this company's coming results, or null. */
export async function getUpcomingResultDate(
  market: MarketCode,
  symbol: string,
  today: string,
): Promise<string | null> {
  if (market === "NSE" && process.env.UPCOMING_FIXTURES === "1") {
    return eventsFromRows(fixtureRows(today), "results", today).find((event: UpcomingEvent) => event.symbol === symbol)?.event_date ?? null;
  }
  const supabase = await createClient();
  const { data, error } = await supabase
    .from("upcoming_events")
    .select("next_result_date")
    .eq("market", market)
    .eq("symbol", symbol)
    .gte("next_result_date", today)
    .maybeSingle();
  if (error) {
    if (!MISSING_TABLE.has(error.code)) console.error("getUpcomingResultDate failed", error.message);
    return null;
  }
  return (data?.next_result_date as string | undefined) ?? null;
}
