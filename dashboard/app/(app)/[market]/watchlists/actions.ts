"use server";

import { revalidatePath } from "next/cache";

import { requireAccess } from "@/lib/auth";
import { MARKET_SLUGS, marketFromSlug } from "@/lib/markets";
import { createClient } from "@/lib/supabase/server";
import { WATCHLIST_MAX_LISTS } from "@/lib/types";
import {
  addSymbol,
  cleanSymbol,
  quickAddToWatchlist as quickAdd,
  touchWatchlist,
  type ActionResult,
} from "@/lib/watchlist-writes";

/**
 * Watchlist mutations.
 *
 * Every one of these calls requireAccess() first. RLS already refuses a write
 * from anyone who is not the owner and on the invite list, so this is not the
 * security boundary -- it is what turns "the database silently wrote nothing"
 * into a redirect and an error the caller can show. A route handler or action
 * that forgot it would appear to succeed while doing nothing.
 *
 * `owner_id` is never sent. It defaults to auth.uid() in the schema and the RLS
 * with-check refuses any other value, so ownership is not something this file
 * can get wrong.
 */

/**
 * Both watchlist surfaces read the same rows, so both must be revalidated.
 *
 * Every market's copy of those paths is revalidated rather than only the one
 * the mutation came from. A list belongs to exactly one market, so at most one
 * of these has anything to rebuild -- and revalidating a path with no stale
 * entry is free, while threading the market through five client components
 * purely to narrow this would not be.
 */
function revalidateWatchlistViews(symbol?: string): void {
  for (const slug of MARKET_SLUGS) {
    revalidatePath(`/${slug}/watchlists`);
    if (symbol) revalidatePath(`/${slug}/stocks/${symbol}`);
  }
}

function cleanName(raw: FormDataEntryValue | null): string {
  return String(raw ?? "").trim().replace(/\s+/g, " ").slice(0, 60);
}

export async function createWatchlist(formData: FormData): Promise<ActionResult> {
  await requireAccess();
  const name = cleanName(formData.get("name"));
  if (!name) return { ok: false, error: "Give the list a name." };

  // A list belongs to one market and appears only on that market's tab, so the
  // caller must say which. Defaulting would silently file a US list under NSE.
  const market = marketFromSlug(formData.get("market"));
  if (!market) return { ok: false, error: "Missing market." };

  const supabase = await createClient();

  // Counted rather than left to a constraint: there is no database-level way to
  // express "at most twenty rows per owner" without a trigger, and the limit
  // exists for the selector's layout rather than for storage. Counted per
  // market, so filling the NSE tab does not lock the US one.
  const { count } = await supabase
    .from("watchlists")
    .select("id", { count: "exact", head: true })
    .eq("market", market.code);
  if ((count ?? 0) >= WATCHLIST_MAX_LISTS) {
    return {
      ok: false,
      error: `You already have ${WATCHLIST_MAX_LISTS} ${market.label} lists. Delete one first.`,
    };
  }

  const { error } = await supabase
    .from("watchlists")
    .insert({ name, market: market.code });

  if (error) {
    // 23505 is unique_violation, from watchlists_owner_name_idx. Reported as
    // the human problem rather than the Postgres one.
    if (error.code === "23505") {
      return {
        ok: false,
        error: `You already have a ${market.label} list called “${name}”.`,
      };
    }
    console.error("createWatchlist failed", error.message);
    return { ok: false, error: "Could not create the list." };
  }

  revalidateWatchlistViews();
  return { ok: true };
}

export async function renameWatchlist(formData: FormData): Promise<ActionResult> {
  await requireAccess();
  const id = String(formData.get("id") ?? "");
  const name = cleanName(formData.get("name"));
  if (!id) return { ok: false, error: "Missing list." };
  if (!name) return { ok: false, error: "Give the list a name." };

  const supabase = await createClient();
  const { error } = await supabase
    .from("watchlists")
    .update({ name, updated_at: new Date().toISOString() })
    .eq("id", id);

  if (error) {
    if (error.code === "23505") {
      return { ok: false, error: `You already have a list called “${name}”.` };
    }
    console.error("renameWatchlist failed", error.message);
    return { ok: false, error: "Could not rename the list." };
  }

  revalidateWatchlistViews();
  return { ok: true };
}

export async function deleteWatchlist(formData: FormData): Promise<ActionResult> {
  await requireAccess();
  const id = String(formData.get("id") ?? "");
  if (!id) return { ok: false, error: "Missing list." };

  const supabase = await createClient();
  // Members go with it via `on delete cascade`, so this is one statement rather
  // than a delete of items followed by a delete of the list, which could leave
  // orphans if the second failed.
  const { error } = await supabase.from("watchlists").delete().eq("id", id);

  if (error) {
    console.error("deleteWatchlist failed", error.message);
    return { ok: false, error: "Could not delete the list." };
  }

  revalidateWatchlistViews();
  return { ok: true };
}

export async function addToWatchlist(formData: FormData): Promise<ActionResult> {
  await requireAccess();
  const watchlistId = String(formData.get("watchlistId") ?? "");
  const symbol = cleanSymbol(formData.get("symbol"));
  if (!watchlistId || !symbol) return { ok: false, error: "Missing list or symbol." };

  const result = await addSymbol(await createClient(), watchlistId, symbol);
  if (result.ok) revalidateWatchlistViews(symbol);
  return result;
}

export async function removeFromWatchlist(
  formData: FormData,
): Promise<ActionResult> {
  await requireAccess();
  const watchlistId = String(formData.get("watchlistId") ?? "");
  const symbol = cleanSymbol(formData.get("symbol"));
  if (!watchlistId || !symbol) return { ok: false, error: "Missing list or symbol." };

  const supabase = await createClient();
  const { error } = await supabase
    .from("watchlist_items")
    .delete()
    .eq("watchlist_id", watchlistId)
    .eq("symbol", symbol);

  if (error) {
    console.error("removeFromWatchlist failed", error.message);
    return { ok: false, error: "Could not remove from the list." };
  }

  await touchWatchlist(supabase, watchlistId);
  revalidateWatchlistViews(symbol);
  return { ok: true };
}

/** One tap on the stock page (server-rendered); Home, a static page, calls `quickAdd` from the browser. */
export async function quickAddToWatchlist(formData: FormData): Promise<ActionResult> {
  await requireAccess();
  const market = marketFromSlug(formData.get("market"));
  if (!market) return { ok: false, error: "Missing market or symbol." };
  const symbol = cleanSymbol(formData.get("symbol"));
  const result = await quickAdd(await createClient(), market.code, symbol);
  if (result.ok) revalidateWatchlistViews(symbol);
  return result;
}
