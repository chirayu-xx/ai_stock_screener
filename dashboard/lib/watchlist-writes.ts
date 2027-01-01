import type { SupabaseClient } from "@supabase/supabase-js";

import type { Market, MarketCode } from "@/lib/markets";
import { WATCHLIST_MAX_LISTS, WATCHLIST_MAX_SYMBOLS } from "@/lib/types";

/**
 * Watchlist writes, from the browser: every page that makes one is static and cannot call a
 * server action (lib/static-pages.mjs). `owner_id` is never sent: it defaults to auth.uid()
 * and RLS refuses any other value.
 */

export type ActionResult = { ok: true } | { ok: false; error: string };

export function cleanSymbol(raw: unknown): string {
  return String(raw ?? "").trim().toUpperCase().slice(0, 32);
}

/** Put a symbol on one list, unless the list is full. `size` is the list's, from a caller that holds it: else it is counted. */
export async function addSymbol(db: SupabaseClient, watchlistId: string, symbol: string, size?: number): Promise<ActionResult> {
  const count =
    size ??
    (await db.from("watchlist_items").select("symbol", { count: "exact", head: true }).eq("watchlist_id", watchlistId)).count;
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
  return { ok: true };
}

/** Take a symbol off one list. */
export async function removeSymbol(db: SupabaseClient, watchlistId: string, symbol: string): Promise<ActionResult> {
  const { error } = await db.from("watchlist_items").delete().eq("watchlist_id", watchlistId).eq("symbol", symbol);
  if (error) {
    console.error("removeFromWatchlist failed", error.message);
    return { ok: false, error: "Could not remove from the list." };
  }  return { ok: true };
}

export function cleanName(raw: unknown): string {
  return String(raw ?? "").trim().replace(/\s+/g, " ").slice(0, 60);
}

/** What a unique_violation on watchlists_owner_name_idx means to the viewer. */
function nameError(error: { code?: string; message: string }, name: string, what: string): ActionResult & { ok: false } {
  if (error.code === "23505") return { ok: false, error: `You already have a list called “${name}”.` };
  console.error(`${what} the list failed`, error.message);
  return { ok: false, error: `Could not ${what} the list.` };
}

/**
 * A new list in one market: a list appears only on its market's tab, so the caller says which, and
 * how many lists it has there (`size`; else they are counted). The cap is per market, so filling
 * one tab does not lock the other.
 */
export async function createList(
  db: SupabaseClient,
  market: Market,
  raw: unknown,
  size?: number,
): Promise<{ ok: true; list: { id: string; name: string; created_at: string } } | { ok: false; error: string }> {
  const name = cleanName(raw);
  if (!name) return { ok: false, error: "Give the list a name." };
  const count = size ?? (await db.from("watchlists").select("id", { count: "exact", head: true }).eq("market", market.code)).count;
  if ((count ?? 0) >= WATCHLIST_MAX_LISTS) {
    return { ok: false, error: `You already have ${WATCHLIST_MAX_LISTS} ${market.label} lists. Delete one first.` };
  }
  const { data, error } = await db.from("watchlists").insert({ name, market: market.code }).select("id, name, created_at").single();
  return error ? nameError(error, name, "create") : { ok: true, list: data };
}

export async function renameList(db: SupabaseClient, id: string, raw: unknown): Promise<ActionResult> {
  const name = cleanName(raw);
  if (!name) return { ok: false, error: "Give the list a name." };
  const { error } = await db.from("watchlists").update({ name }).eq("id", id);
  return error ? nameError(error, name, "rename") : { ok: true };
}

/** Delete a list; its stocks go with it (`on delete cascade`). */
export async function deleteList(db: SupabaseClient, id: string): Promise<ActionResult> {
  const { error } = await db.from("watchlists").delete().eq("id", id);
  if (!error) return { ok: true };
  console.error("deleteList failed", error.message);
  return { ok: false, error: "Could not delete the list." };
}

/** Save a stock's note or an alert, one statement for what changed. Null clears it. */
export async function saveMark(
  db: SupabaseClient,
  watchlistId: string,
  symbol: string,
  change: { note?: string | null; above?: number | null; below?: number | null },
): Promise<ActionResult> {
  const columns = { note: "note", above: "alert_above", below: "alert_below" } as const;
  const values = Object.fromEntries(Object.entries(change).map(([key, value]) => [columns[key as keyof typeof columns], value]));
  const { error } = await db.from("watchlist_items").update(values).eq("watchlist_id", watchlistId).eq("symbol", symbol);
  if (!error) return { ok: true };
  console.error("saveMark failed", error.message);
  return { ok: false, error: "note" in change ? "Could not save the note." : "Could not save the alert." };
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
