import "server-only";

import { cache } from "react";

import type { MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/server";
import { readWatchlists } from "@/lib/watchlist-reads";
import type { Watchlist } from "@/lib/types";

/**
 * Reads for the per-user watchlists.
 *
 * Separate from `lib/queries.ts` on purpose. Everything there reads the shared,
 * read-only cross-section a run published; everything here is data the viewer
 * owns and writes. They have different authorization stories -- invite list
 * versus row ownership -- and different failure meanings: a failed snapshot read
 * shows a stale run behind a banner, while a failed watchlist read must never
 * silently look like an empty list.
 *
 * Ownership is enforced by RLS, not here. These queries never filter on
 * `owner_id`; the policy in storage/dashboard_schema.sql does, which means a bug
 * in this file cannot expose another viewer's list.
 */

/**
 * Every list owned by the caller, with its members.
 *
 * One embedded read rather than a query per list. The whole point of the
 * feature is a handful of lists of a couple of hundred symbols at most, so the
 * join is small and paying N+1 round trips at ~175ms each would dominate the
 * page.
 *
 * Wrapped in cache() because the layout renders the selector and the page
 * renders the grid from the same data.
 */
export const getWatchlists = cache(async (market: MarketCode): Promise<Watchlist[]> => readWatchlists(await createClient(), market));

/**
 * Pick the list a request is about.
 *
 * Falls back to the first list rather than erroring on an unknown id, so a
 * stale bookmark or a link to a since-deleted list lands somewhere useful
 * instead of on an error page.
 */
export function resolveWatchlist(
  lists: Watchlist[],
  requestedId: string | undefined,
): Watchlist | null {
  if (!lists.length) return null;
  if (requestedId) {
    const match = lists.find((list) => list.id === requestedId);
    if (match) return match;
  }
  return lists[0];
}
