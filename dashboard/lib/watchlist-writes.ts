import type { SupabaseClient } from "@supabase/supabase-js";

import type { Market, MarketCode } from "@/lib/markets";
import { WATCHLIST_MAX_LISTS, WATCHLIST_MAX_SYMBOLS } from "@/lib/types";

/**
 * Watchlist writes on whichever client the caller has: the server actions'
 * (app/(app)/[market]/watchlists/actions.ts) or the browser's, for Home, a static page
 * that cannot call a server action (lib/static-pages.mjs). `owner_id` is never sent: it
 * defaults to auth.uid() and RLS refuses any other value.
 */

export type ActionResult = { ok: true } | { ok: false; error: string };

export function cleanSymbol(raw: unknown): string {
  return String(raw ?? "").trim().toUpperCase().slice(0, 32);
}

/**
 * Bump `updated_at` after a membership change.
 *
 * Deliberately fire-and-forget: the selector orders by this, so a failure means
 * lists appear in a slightly stale order. Failing the whole add because the
 * timestamp did not move would be the wrong trade.
 */
export async function touchWatchlist(db: SupabaseClient, watchlistId: string): Promise<void> {
  const { error } = await db
    .from("watchlists")
    .update({ updated_at: new Date().toISOString() })
    .eq("id", watchlistId);
  if (error) console.error("watchlist touch failed", error.message);
}

/** Put a symbol on one list, unless the list is full. */
export async function addSymbol(db: SupabaseClient, watchlistId: string, symbol: string): Promise<ActionResult> {
  const { count } = await db
    .from("watchlist_items")
    .select("symbol", { count: "exact", head: true })
    .eq("watchlist_id", watchlistId);
  if ((count ?? 0) >= WATCHLIST_MAX_SYMBOLS) {
    return { ok: false, error: `That list is full at ${WATCHLIST_MAX_SYMBOLS} symbols.` };
  }

  // upsert, not insert: adding a symbol that is already on the list is what a
  // double click looks like, and it should be a no-op rather than an error.
  const { error } = await db
    .from("watchlist_items")
    .upsert({ watchlist_id: watchlistId, symbol }, { onConflict: "watchlist_id,symbol" });
  if (error) {
    console.error("addToWatchlist failed", error.message);
    return { ok: false, error: "Could not add to the list." };
  }

  await touchWatchlist(db, watchlistId);
  return { ok: true };
}

/** Take a symbol off one list. */
export async function removeSymbol(db: SupabaseClient, watchlistId: string, symbol: string): Promise<ActionResult> {
  const { error } = await db.from("watchlist_items").delete().eq("watchlist_id", watchlistId).eq("symbol", symbol);
  if (error) {
    console.error("removeFromWatchlist failed", error.message);
    return { ok: false, error: "Could not remove from the list." };
  }
  await touchWatchlist(db, watchlistId);
  return { ok: true };
}

export function cleanName(raw: unknown): string {
  return String(raw ?? "").trim().replace(/\s+/g, " ").slice(0, 60);
}

/**
 * A new list in one market: a list appears only on its market's tab, so the caller says which.
 * Counted rather than left to a constraint, per market, so filling one tab does not lock the other.
 */
export async function createList(db: SupabaseClient, market: Market, raw: unknown): Promise<ActionResult> {
  const name = cleanName(raw);
  if (!name) return { ok: false, error: "Give the list a name." };
  const { count } = await db.from("watchlists").select("id", { count: "exact", head: true }).eq("market", market.code);
  if ((count ?? 0) >= WATCHLIST_MAX_LISTS) {
    return { ok: false, error: `You already have ${WATCHLIST_MAX_LISTS} ${market.label} lists. Delete one first.` };
  }
  const { error } = await db.from("watchlists").insert({ name, market: market.code });
  if (error) {
    // 23505 is unique_violation, from watchlists_owner_name_idx: said as the human problem.
    if (error.code === "23505") return { ok: false, error: `You already have a ${market.label} list called “${name}”.` };
    console.error("createWatchlist failed", error.message);
    return { ok: false, error: "Could not create the list." };
  }
  return { ok: true };
}

/**
 * One tap from Home: put a symbol on the viewer's first list in this market,
 * making a list called "Watchlist" if they have none.
 */
export async function quickAddToWatchlist(db: SupabaseClient, market: MarketCode, raw: string): Promise<ActionResult> {
  const symbol = cleanSymbol(raw);
  if (!symbol) return { ok: false, error: "Missing symbol." };

  const { data: first } = await db
    .from("watchlists")
    .select("id")
    .eq("market", market)
    .order("created_at", { ascending: true })
    .limit(1)
    .maybeSingle();
  let listId = (first as { id: string } | null)?.id ?? null;

  if (!listId) {
    const { data: created, error } = await db
      .from("watchlists")
      .insert({ name: "Watchlist", market })
      .select("id")
      .single();
    if (error || !created) {
      console.error("quickAddToWatchlist create failed", error?.message);
      return { ok: false, error: "Could not create a list." };
    }
    listId = (created as { id: string }).id;
  }

  return addSymbol(db, listId, symbol);
}

/** Undo of `quickAddToWatchlist`: take the symbol off every list of the viewer's in this market. */
export async function quickRemoveFromWatchlist(db: SupabaseClient, market: MarketCode, raw: string): Promise<ActionResult> {
  const symbol = cleanSymbol(raw);
  if (!symbol) return { ok: false, error: "Missing symbol." };

  const { data: lists } = await db.from("watchlists").select("id").eq("market", market);
  const ids = ((lists ?? []) as { id: string }[]).map((list) => list.id);
  if (!ids.length) return { ok: true };
  // One statement for every list in this market (never another market's: the
  // same symbol can be a different company there).
  const { error } = await db.from("watchlist_items").delete().in("watchlist_id", ids).eq("symbol", symbol);
  if (error) {
    console.error("quickRemoveFromWatchlist failed", error.message);
    return { ok: false, error: "Could not remove from your lists." };
  }
  return { ok: true };
}
