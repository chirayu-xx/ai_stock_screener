import { LIST_PRICES_PATH } from "@/lib/list-prices.mjs";
import { OBJECTS_PATH } from "@/lib/object-gate.mjs";
import type { MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";

/**
 * One of the R2 objects a static page shows (lib/object-gate.mjs names them), read
 * in the browser with the viewer's token; null when it is absent or the read fails,
 * so a page drops that section rather than failing.
 */
export async function readObject<T>(market: MarketCode, name: string, symbol?: string): Promise<T | null> {
  try {
    const { data } = await createClient().auth.getSession();
    const token = data.session?.access_token;
    if (!token) return null;
    const query = new URLSearchParams({ market, name, ...(symbol ? { symbol } : {}) });
    const response = await fetch(`${OBJECTS_PATH}?${query}`, { headers: { authorization: `Bearer ${token}` } });
    if (!response.ok) return null;
    // The price series are stored gzipped and passed through as stored.
    if (response.headers.get("content-type") !== "application/gzip" || !response.body) return (await response.json()) as T;
    return (await new Response(response.body.pipeThrough(new DecompressionStream("gzip"))).json()) as T;
  } catch {
    return null;
  }
}

export type ListCloses = { sessions: string[]; closes: Record<string, (number | null)[] | null>; failed: string[] };

/** The closes of a list's stocks from a day on, in one request (lib/list-prices.mjs). Throws when it fails. */
export async function readListCloses(market: MarketCode, symbols: string[], from: string): Promise<ListCloses> {
  const { data } = await createClient().auth.getSession();
  const query = new URLSearchParams({ market, from, symbols: symbols.join(",") });
  const response = await fetch(`${LIST_PRICES_PATH}?${query}`, { headers: { authorization: `Bearer ${data.session?.access_token}` } });
  if (!response.ok) throw new Error(`list prices: ${response.status}`);
  return (await response.json()) as ListCloses;
}
