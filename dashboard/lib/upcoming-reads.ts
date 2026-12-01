import type { SupabaseClient } from "@supabase/supabase-js";

import type { MarketCode } from "@/lib/markets";

/**
 * The `upcoming_events` read itself, on any Supabase client: the server's (lib/upcoming.ts
 * shares it across viewers) or the browser's on a static page. Throws on a failed read;
 * `UpcomingTableMissing` when the table has not been applied, a stable answer.
 */

export type UpcomingKind = "results" | "call";

export type UpcomingEvent = {
  kind: UpcomingKind;
  symbol: string;
  company: string | null;
  /** The company's own calendar day, YYYY-MM-DD. */
  event_date: string;
  /** ISO with the IST offset; null for a result, and for a call whose notice named no time. */
  event_time: string | null;
};

export type UpcomingRow = {
  symbol: string;
  next_result_date: string | null;
  next_call_at: string | null;
  next_call_date: string | null;
};

export const UPCOMING_COLUMNS = "symbol, next_result_date, next_call_at, next_call_date";
/** PostgREST returns at most this many rows per request; a peak week holds about 900 stocks. */
const READ_WINDOW = 1000;
/** PostgREST and Postgres codes for a table that is not there yet: nothing to log until it is applied. */
export const MISSING_TABLE = new Set(["PGRST205", "42P01"]);

export class UpcomingTableMissing extends Error {}

/** Every row with an event of `kind` from `today` on, narrowed to `symbols` when given. */
export async function readUpcoming(
  db: SupabaseClient,
  market: MarketCode,
  kind: UpcomingKind,
  today: string,
  symbols: string[] | null = null,
): Promise<UpcomingRow[]> {
  const rows: UpcomingRow[] = [];
  for (let from = 0; ; from += READ_WINDOW) {
    let query = db.from("upcoming_events").select(UPCOMING_COLUMNS).eq("market", market);
    if (symbols) query = query.in("symbol", symbols);
    // A call's day is India's: its timestamp is compared from that day's start.
    const { data, error } = await (kind === "results"
      ? query.gte("next_result_date", today)
      : query.or(`next_call_at.gte.${today}T00:00:00+05:30,next_call_date.gte.${today}`)
    )
      .order("symbol", { ascending: true })
      .range(from, from + READ_WINDOW - 1);
    if (error) throw MISSING_TABLE.has(error.code) ? new UpcomingTableMissing(error.message) : new Error(error.message);
    rows.push(...(data as UpcomingRow[]));
    if (data.length < READ_WINDOW) break;
  }
  return rows;
}
