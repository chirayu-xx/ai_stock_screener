/**
 * `/api/objects?market=NSE&name=fpi-flows`: one R2 object a static page reads in the
 * browser, passed through unparsed to a viewer with access. Served by worker.ts
 * before the Next server loads (a request costs ~1 ms of CPU, not Next's 60-600 ms);
 * app/api/objects/route.ts answers the same way under `next dev`.
 *
 * Only the objects named here, and only display evidence with no rating: the
 * objects bypass row-level security, so the token (a Bearer header, verified
 * against the project's signing key) is the gate. A token with no plan claim is
 * refused rather than looked up in the allowlist: the shell refreshes it first.
 */

import { createClient } from "@supabase/supabase-js";

import { shellAccess } from "./shell-access.mjs";

export const OBJECTS_PATH = "/api/objects";

/**
 * A token's claims, verified locally against the project's ES256 key (getClaims, as the
 * proxy does) or null. One client per instance, so auth-js keeps the key between requests.
 */
export function tokenVerifier(url, anonKey) {
  const { auth } = createClient(url, anonKey, {
    auth: { persistSession: false, autoRefreshToken: false, detectSessionInUrl: false },
  });
  return async (token) => {
    const { data, error } = await auth.getClaims(token);
    return error ? null : (data?.claims ?? null);
  };
}

const OBJECTS = {
  "fii-dii-flows": (market) => `live/${market}/fii-dii-flows.json`,
  "fpi-flows": (market) => `live/${market}/fpi-flows.json`,
  // Today's five-minute line of each headline index (workers/live_quotes.py publish_intraday).
  intraday: (market) => `live/${market}/intraday.json`,
  // Each index's week, month, year and YTD movers at the close (workers/period_movers.py).
  "period-movers": (market) => `live/${market}/period-movers.json`,
  // NSE's issues (workers/ipos.py): Home's last-day card.
  ipos: (market) => (market === "NSE" ? "live/NSE/ipos.json" : null),
  // The last 90 days of positive and negative announcements (workers/announcements.py): Home and the screener filter.
  announcements: (market) => (market === "NSE" ? "live/NSE/announcements.json" : null),
  // Every kept announcement filed on one India date (workers/announcements.py publish_days): the Market page's "All".
  "announcements-day": (market, day) => (day && market === "NSE" ? `live/NSE/announcements-day/${day}.json` : null),
  // One company's call highlights, newest call first (workers/commitments.py publish_highlights): the call sheet.
  "call-highlights": (market, symbol) => (symbol && market === "NSE" ? `live/NSE/call-highlights/${symbol}.json` : null),
  "sector-directory": (market) => `sectors/${market}/directory.json`,
  // Each stock's sector page (workers/sectors.py) and NSE indices (workers/index_bars.py): the Announcements page's filters.
  "sector-symbols": (market) => `sectors/${market}/symbols.json`,
  "index-symbols": (market) => (market === "NSE" ? "index-members/NSE/symbols.json" : null),
  // The newest run's company facts, no rating (workers/dashboard_publisher.py put_company_facts): Results.
  facts: (market) => `facts/${market}/latest.json`,
  // Gzipped (lib/market-data.ts); passed through as stored, the browser inflates them.
  "price-calendar": (market) => `price-series/${market}/calendar.json.gz`,
  "price-series": (market, symbol) => (symbol ? `price-series/${market}/symbols/${symbol}.json.gz` : null),
  // One NSE index's daily candles, by its page slug (workers/index_bars.py).
  "index-bars": (market, slug) => (slug && market === "NSE" ? `index-bars/${market}/${slug}.json.gz` : null),
};
const MARKETS = new Set(["NSE", "US"]);
// An exchange symbol as the publisher names its file: M&M, BAJAJ-AUTO, 500325.BO.
export const SYMBOL = /^[A-Z0-9][A-Z0-9&._-]{0,29}$/;
// An index's page slug (lib/indices.mjs indexSlug).
const SLUG = /^[a-z0-9][a-z0-9-]{0,79}$/;
// An India date, YYYY-MM-DD.
const DAY = /^\d{4}-\d{2}-\d{2}$/;
const ARGUMENT = { "index-bars": SLUG, "announcements-day": DAY };

/** The R2 key for a named object, or null for anything not on the list. */
export function objectKey(market, name, symbol = null) {
  if (!MARKETS.has(market) || !Object.hasOwn(OBJECTS, name ?? "")) return null;
  const pattern = ARGUMENT[name] ?? SYMBOL;
  return OBJECTS[name](market, symbol && pattern.test(symbol) ? symbol : null);
}

export function refuse(status, error) {
  return new Response(JSON.stringify({ error }), {
    status,
    headers: { "content-type": "application/json", "cache-control": "no-store" },
  });
}

/**
 * Whether the request's Bearer token verifies and grants the dashboard.
 *
 * @param {Request} request
 * @param {(token: string) => Promise<Record<string, unknown> | null>} verify
 */
export async function isViewer(request, verify) {
  const token = /^Bearer (\S+)$/.exec(request.headers.get("authorization") ?? "")?.[1];
  const claims = token ? await verify(token).catch(() => null) : null;
  return shellAccess(claims, "/").kind === "viewer";
}

/**
 * @param {Request} request
 * @param {{ get(key: string): Promise<{ body: ReadableStream } | null> } | undefined} bucket the MARKET_DATA binding
 * @param {(token: string) => Promise<Record<string, unknown> | null>} verify the token's claims, or null when it does not verify
 */
export async function serveObject(request, bucket, verify) {
  const params = new URL(request.url).searchParams;
  const key = objectKey(params.get("market"), params.get("name"), params.get("symbol"));
  if (!key) return refuse(400, "bad request");
  if (!(await isViewer(request, verify))) return refuse(401, "unauthorized");
  if (!bucket) return refuse(503, "no bucket");
  const object = await bucket.get(key);
  if (!object) return refuse(404, "not published");
  // private: per viewer; the objects are rewritten at most every few minutes.
  return new Response(object.body, {
    headers: { "content-type": key.endsWith(".gz") ? "application/gzip" : "application/json", "cache-control": "private, max-age=60" },
  });
}
