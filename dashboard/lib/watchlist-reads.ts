import type { SupabaseClient } from "@supabase/supabase-js";

import type { MarketCode } from "@/lib/markets";
import type { Watchlist } from "@/lib/types";
import { underWay } from "@/lib/under-way";
import { markOf, type Mark } from "@/lib/watchlist-news.mjs";

/* The viewer's lists, read by the server (lib/watchlists.ts) and in the browser. RLS scopes them to the viewer. */

type WatchlistRow = {
  id: string;
  name: string;
  created_at: string;
  watchlist_items: Array<{ symbol: string; added_at: string } & Record<string, unknown>> | null;
};

/** Every list with its stocks, notes and alerts, in one read. Throws when it fails. */
export async function queryWatchlists(supabase: Pick<SupabaseClient, "from">, market: MarketCode): Promise<Watchlist[]> {
  const { data, error } = await supabase
    .from("watchlists")
    // Every column of an item: the alerts' are there once their schema is applied, and naming them before would fail the read.
    .select("id, name, created_at, watchlist_items(*)")
    // Lists are scoped to one market: a US list has no meaning on the NSE tab,
    // where its symbols would resolve to different companies or to nothing.
    .eq("market", market)
    .order("created_at", { ascending: true });
  if (error) throw new Error(`watchlists: ${error.message}`);

  return ((data ?? []) as unknown as WatchlistRow[]).map((row) => {
    const items = row.watchlist_items ?? [];
    return {
      id: row.id,
      name: row.name,
      created_at: row.created_at,
      symbols: items.map((item) => item.symbol).sort((a, b) => a.localeCompare(b)),
      addedAt: Object.fromEntries(items.map((item) => [item.symbol, item.added_at])),
      marks: Object.fromEntries(items.flatMap((item): [string, Mark][] => {
        const mark = markOf(item);
        return mark ? [[item.symbol, mark]] : [];
      })),
    };
  });
}

/** The lists, or none when the read fails, for a page that is not about them. */
export async function readWatchlists(supabase: Pick<SupabaseClient, "from">, market: MarketCode): Promise<Watchlist[]> {
  return queryWatchlists(supabase, market).catch((error: unknown) => {
    console.error("readWatchlists failed", error instanceof Error ? error.message : error);
    return [];
  });
}

/** `queryWatchlists`, one read for the header's bell and the page that open together. */
export function sharedWatchlists(supabase: Pick<SupabaseClient, "from">, market: MarketCode): Promise<Watchlist[]> {
  return underWay(`watchlists:${market}`, () => queryWatchlists(supabase, market));
}

/** The ids of the lists holding a symbol: the Watch control's checked state. */
export function listsHolding(lists: Watchlist[], symbol: string): string[] {
  return lists.filter((list) => list.symbols.includes(symbol)).map((list) => list.id);
}

/**
 * Pick the list a request is about: the first when none is named, or when the named one is gone,
 * so a stale bookmark lands somewhere useful.
 */
export function resolveWatchlist(lists: Watchlist[], requestedId: string | null | undefined): Watchlist | null {
  return lists.find((list) => list.id === requestedId) ?? lists[0] ?? null;
}
