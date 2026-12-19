"use server";

import { revalidatePath } from "next/cache";

import { requireAccess } from "@/lib/auth";
import { MARKET_SLUGS, marketFromSlug } from "@/lib/markets";
import { createClient } from "@/lib/supabase/server";
import {
  addSymbol,
  cleanName,
  cleanSymbol,
  createList,
  quickAddToWatchlist as quickAdd,
  removeSymbol,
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

export async function createWatchlist(formData: FormData): Promise<ActionResult> {
  await requireAccess();
  const market = marketFromSlug(formData.get("market"));
  if (!market) return { ok: false, error: "Missing market." };
  const result = await createList(await createClient(), market, formData.get("name"));
  if (result.ok) revalidateWatchlistViews();
  return result;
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

export async function removeFromWatchlist(formData: FormData): Promise<ActionResult> {
  await requireAccess();
  const watchlistId = String(formData.get("watchlistId") ?? "");
  const symbol = cleanSymbol(formData.get("symbol"));
  if (!watchlistId || !symbol) return { ok: false, error: "Missing list or symbol." };
  const result = await removeSymbol(await createClient(), watchlistId, symbol);
  if (result.ok) revalidateWatchlistViews(symbol);
  return result;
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
