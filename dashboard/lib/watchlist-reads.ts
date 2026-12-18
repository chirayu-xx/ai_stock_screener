import type { MarketCode } from "@/lib/markets";
import type { Reader } from "@/lib/screener-reads";
import type { Watchlist } from "@/lib/types";

/* The viewer's lists, read by the server (lib/watchlists.ts) and in the browser (the stock page). RLS scopes them to the viewer. */

type WatchlistRow = {
  id: string;
  name: string;
  created_at: string;
  updated_at: string;
  watchlist_items: Array<{ symbol: string; added_at: string }> | null;
};

export async function readWatchlists(supabase: Reader, market: MarketCode): Promise<Watchlist[]> {
  const { data, error } = await supabase
    .from("watchlists")
    .select("id, name, created_at, updated_at, watchlist_items(symbol, added_at)")
    // Lists are scoped to one market: a US list has no meaning on the NSE tab,
    // where its symbols would resolve to different companies or to nothing.
    .eq("market", market)
    .order("created_at", { ascending: true });

  if (error) {
    console.error("getWatchlists failed", error.message);
    return [];
  }

  return ((data ?? []) as unknown as WatchlistRow[]).map((row) => ({
    id: row.id,
    name: row.name,
    created_at: row.created_at,
    updated_at: row.updated_at,
    symbols: (row.watchlist_items ?? [])
      .map((item) => item.symbol)
      .sort((a, b) => a.localeCompare(b)),
    addedAt: Object.fromEntries(
      (row.watchlist_items ?? []).map((item) => [item.symbol, item.added_at]),
    ),
  }));
}

/**
 * Which of the caller's lists contain a given symbol: the Watch control renders its checked
 * state before it is opened. Read through `watchlists` so the ownership policy applies to the parent row.
 */
export async function readWatchlistMembership(supabase: Reader, market: MarketCode, symbol: string): Promise<string[]> {
    const { data, error } = await supabase
      .from("watchlist_items")
      // The embedded filter narrows to lists in this market. Without it the
      // Watch control on the US TCS page would show it already checked on an
      // NSE list holding a different company that shares the ticker.
      .select("watchlist_id, watchlists!inner(market)")
      .eq("watchlists.market", market)
      .eq("symbol", symbol.trim().toUpperCase());

    if (error) {
      console.error("getWatchlistMembership failed", error.message);
      return [];
    }
    return ((data ?? []) as Array<{ watchlist_id: string }>).map(
      (row) => row.watchlist_id,
    );
}
