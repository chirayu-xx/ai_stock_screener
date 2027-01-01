/**
 * `/api/objects?market=NSE&name=fpi-flows`: one R2 object a static page reads in the
 * browser, passed through unparsed to a viewer with access. Served by worker.ts
 * before the Next server loads (a request costs ~1 ms of CPU, not Next's 60-600 ms);
 * app/api/objects/route.ts answers the same way under `next dev`.
 *
 * Only the objects named here, and only display evidence with no rating (an admin's own, ADMIN_OBJECTS, apart): the
 * objects bypass row-level security, so the token (a Bearer header, verified
 * against the project's signing key) is the gate. A token with no plan claim is
 * refused rather than looked up in the allowlist: the shell refreshes it first.
 */

import { createClient } from "@supabase/supabase-js";

import { rowForViewer } from "./ratings.mjs";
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
  // The session's movers by index, live_market()'s answer stored each quote run (workers/live_quotes.py).
  "live-market": (market) => `live/${market}/market.json`,
  // The whole market's live breadth counts, stored each quote run (workers/live_quotes.py publish_live_breadth).
  "live-breadth": (market) => `live/${market}/breadth.json`,
  // The breadth and headline-index rows Home draws, cut to 40 sessions (workers/market_breadth.py home_rows).
  "home-market": (market) => `live/${market}/home-market.json`,
  // Each index's week, month, year and YTD movers at the close (workers/period_movers.py).
  "period-movers": (market) => `live/${market}/period-movers.json`,
  // NSE's issues (workers/ipos.py): Home's last-day card.
  ipos: (market) => (market === "NSE" ? "live/NSE/ipos.json" : null),
  // The last 90 days of positive and negative announcements (workers/announcements.py): Home and the screener filter.
  announcements: (market) => (market === "NSE" ? "live/NSE/announcements.json" : null),
  // Their last eight days: Home's card and the header menu.
  "announcements-week": (market) => (market === "NSE" ? "live/NSE/announcements-week.json" : null),
  // Every kept announcement filed on one India date (workers/announcements.py publish_days): the Market page's "All".
  "announcements-day": (market, day) => (day && market === "NSE" ? `live/NSE/announcements-day/${day}.json` : null),
  // One company's call highlights, newest call first (workers/commitments.py publish_highlights): the call sheet.
  "call-highlights": (market, symbol) => (symbol && market === "NSE" ? `live/NSE/call-highlights/${symbol}.json` : null),
  // [symbol, call date] of every call with highlights (workers/commitments.py publish): which Concalls rows link to theirs.
  "call-highlights-index": (market) => (market === "NSE" ? "live/NSE/call-highlights-index.json" : null),
  // One company's promises, call by call (workers/commitments.py publish_ledgers): the stock page's Timeline.
  commitments: (market, symbol) => (symbol && market === "NSE" ? `live/NSE/commitments/${symbol}.json` : null),
  // One company's operating figures over time (workers/company_facts.py publish): the Financials tab's Drivers.
  business: (market, symbol) => (symbol && market === "NSE" ? `business/NSE/${symbol}.json` : null),
  "sector-directory": (market) => `sectors/${market}/directory.json`,
  // One sector's page (workers/sectors.py): the stock page's peers.
  sector: (market, slug) => (slug && !SECTOR_FILES.has(slug) ? `sectors/${market}/${slug}.json` : null),
  // The Industries table and one industry's detail, by its slug (workers/industries.py).
  "industry-directory": (market) => `industries/${market}/directory.json`,
  // Each industry's change in the live session (workers/live_quotes.py): the 1D of the menu and the Industries pages.
  "live-industries": (market) => `live/${market}/industries.json`,
  industry: (market, slug) => (slug ? `industries/${market}/${slug}.json` : null),
  // Each stock's sector page (workers/sectors.py) and NSE indices (workers/index_bars.py): the Announcements page's filters.
  "sector-symbols": (market) => `sectors/${market}/symbols.json`,
  "index-symbols": (market) => (market === "NSE" ? "index-members/NSE/symbols.json" : null),
  // NSE's indices with candles, by group (workers/index_bars.py): the stock page's index links.
  "index-bar-directory": (market) => (market === "NSE" ? "index-bars/NSE/directory.json" : null),
  // Every index's closes in one object (workers/index_bars.py put_lines): the Indices page's charts;
  // `-long` is each week's last close since the first one, for its ranges past a year.
  "index-lines": (market) => `index-bars/${market}/lines.json.gz`,
  "index-lines-long": (market) => `index-bars/${market}/lines-long.json.gz`,
  // Today's line of every NSE index, one level a quote run (workers/live_quotes.py publish_index_days).
  "index-days": (market) => (market === "NSE" ? "live/NSE/index-days.json" : null),
  // One company's full record on one run, "{run date}/{symbol}" (lib/market-data.ts snapshotPayloadPath).
  // It holds the ratings, so it is redacted for the viewer here (TRANSFORM), never passed through.
  "snapshot-payload": (market, runSymbol) => (runSymbol ? `snapshot-payload/${market}/${runSymbol}.json.gz` : null),
  // The newest run's company facts, no rating (workers/dashboard_publisher.py put_company_facts): Results.
  facts: (market) => `facts/${market}/latest.json`,
  // Who reported the quarter ending on a date, and every filing's figures for it (workers/result_objects.py): Results.
  results: (market, end) => (end ? `live/${market}/results/${end}.json` : null),
  "results-lines": (market, end) => (end ? `live/${market}/results-lines/${end}.json` : null),
  // Each stock's next result and call date (put_upcoming_object): Results and Concalls.
  upcoming: (market) => `live/${market}/upcoming.json`,
  // The newest calls, and every call of the window, which a filter or a search reads (_put_concalls_objects): Concalls.
  concalls: (market) => `live/${market}/concalls.json`,
  "concalls-all": (market) => `live/${market}/concalls-all.json`,
  // The constituents of the market's own indices (workers/live_quotes.py): Results analysis.
  "index-members": (market) => `live/${market}/index-members.json`,
  // Gzipped (lib/market-data.ts); passed through as stored, the browser inflates them.
  "price-calendar": (market) => `price-series/${market}/calendar.json.gz`,
  "price-series": (market, symbol) => (symbol ? `price-series/${market}/symbols/${symbol}.json.gz` : null),
  // Every rated company by the stricter Cupel's Blend (workers/cupel_blend.py): ADMIN_OBJECTS.
  "cupel-blend": (market) => (market === "NSE" ? "live/NSE/cupel-blend.json" : null),
  // The same ranking without our estimates, for every viewer.
  "cupel-blend-viewers": (market) => (market === "NSE" ? "live/NSE/cupel-blend-viewers.json" : null),
  // One NSE index's daily candles, by its page slug (workers/index_bars.py).
  "index-bars": (market, slug) => (slug && market === "NSE" ? `index-bars/${market}/${slug}.json.gz` : null),
};
/** Objects only an admin may read: our own estimates, shown to no viewer before SEBI registration. */
const ADMIN_OBJECTS = new Set(["cupel-blend"]);
const MARKETS = new Set(["NSE", "US"]);
// An exchange symbol as the publisher names its file: M&M, BAJAJ-AUTO, 500325.BO.
export const SYMBOL = /^[A-Z0-9][A-Z0-9&._-]{0,29}$/;
// An index or industry page slug (lib/indices.mjs indexSlug); a sub-industry is `{basic}--{sub}`.
const SLUG = /^[a-z0-9][a-z0-9-]{0,119}$/;
// An India date, YYYY-MM-DD.
const DAY = /^\d{4}-\d{2}-\d{2}$/;
// A run date and a symbol.
const RUN_SYMBOL = new RegExp(`^\\d{4}-\\d{2}-\\d{2}/${SYMBOL.source.slice(1, -1)}$`);
const ARGUMENT = { "index-bars": SLUG, sector: SLUG, industry: SLUG, "announcements-day": DAY, results: DAY, "results-lines": DAY, "snapshot-payload": RUN_SYMBOL };
// Files in sectors/{MARKET}/ that are not a sector page.
const SECTOR_FILES = new Set(["directory", "weights", "symbols"]);

/** Objects that are not passed through: the body, inflated and rewritten for this viewer. */
const TRANSFORM = {
  "snapshot-payload": async (body, admin) => {
    const payload = await new Response(body.pipeThrough(new DecompressionStream("gzip"))).json();
    return JSON.stringify(rowForViewer(admin, { payload }).payload);
  },
};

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
  return (await viewerOf(request, verify)) !== null;
}

/** The token's viewer (`shellAccess`), or null when it does not verify or grant the dashboard. */
export async function viewerOf(request, verify) {
  const token = /^Bearer (\S+)$/.exec(request.headers.get("authorization") ?? "")?.[1];
  const claims = token ? await verify(token).catch(() => null) : null;
  const access = shellAccess(claims, "/");
  return access.kind === "viewer" ? access.viewer : null;
}

/**
 * Seconds an object may be served from the edge cache (and the browser's) after it was read
 * from R2. The bucket is in APAC and India's requests land in Europe, so a miss is a second
 * long trip; every viewer gets the same bytes, so after one miss per location they are hits.
 * Each is at most its writer's cadence: a five-minute quote run, a 15-minute filings run, the
 * evening close. The weekly index lines are held an hour: the daily ones end every chart. Those
 * are not, or the Indices page shows the last quote for an hour after Home has the official
 * close (Nifty 500, 23 Dec 2026: 23,876.05 against 23,878.25). Polls tolerate a minute's lag (lib/live-quotes.mjs nextPollDelay).
 */
export const OBJECT_TTL = { "index-lines-long": 3600, intraday: 60, "index-days": 60, "live-market": 60, "live-breadth": 60, "live-industries": 60, announcements: 120, "announcements-week": 120, "announcements-day": 120, results: 120, "results-lines": 120 };
const DEFAULT_TTL = 300;

/**
 * Objects whose edge copy is still served for up to an hour past its TTL, while a new one is read
 * behind it (owner, 23 Dec 2026): on a quiet site the copy had nearly always expired, and the first
 * viewer waited 0.6-1 s for the bucket. The Tools pages' own, and Home's that change once an evening
 * or are filings (28 Dec 2026): never quotes, today's lines or index closes (see OBJECT_TTL).
 */
export const STALE_OBJECTS = new Set(["results", "results-lines", "upcoming", "concalls", "concalls-all", "call-highlights-index", "facts",
  "ipos", "index-members", "index-bar-directory", "index-symbols", "announcements", "announcements-week", "period-movers", "price-calendar", "price-series"]);
const STALE_SECONDS = 3600;
/** When a kept copy's TTL runs out, in ms; the edge itself keeps a stale one longer. */
const FRESH_UNTIL = "x-fresh-until";

/**
 * @param {Request} request
 * @param {{ get(key: string): Promise<{ body: ReadableStream } | null> } | undefined} bucket the MARKET_DATA binding
 * @param {(token: string) => Promise<Record<string, unknown> | null>} verify the token's claims, or null when it does not verify
 * @param {{ match(key: Request): Promise<Response | undefined>, put(key: Request, value: Response): Promise<void> }} [cache] the edge cache (caches.default)
 * @param {{ waitUntil(promise: Promise<unknown>): void }} [ctx]
 */
export async function serveObject(request, bucket, verify, cache, ctx) {
  const params = new URL(request.url).searchParams;
  const name = params.get("name");
  const key = objectKey(params.get("market"), name, params.get("symbol"));
  if (!key) return refuse(400, "bad request");
  // The token first, always: the cache is shared by every viewer.
  const viewer = await viewerOf(request, verify);
  if (!viewer) return refuse(401, "unauthorized");
  if (ADMIN_OBJECTS.has(name) && viewer.role !== "admin") return refuse(403, "forbidden");
  const ttl = OBJECT_TTL[name] ?? DEFAULT_TTL;
  const type = key.endsWith(".gz") ? "application/gzip" : "application/json";
  const cacheKey = new Request(new URL(`/__objects/${key}`, request.url));
  const keep = (body) =>
    cache.put(cacheKey, new Response(body, { headers: {
      "content-type": type,
      "cache-control": `public, max-age=${ttl + (STALE_OBJECTS.has(name) ? STALE_SECONDS : 0)}`,
      [FRESH_UNTIL]: String(Date.now() + ttl * 1000),
    } }));
  const hit = cache ? await cache.match(cacheKey).catch(() => undefined) : undefined;
  let body = hit?.body;
  const stale = Boolean(body) && Date.now() > Number(hit.headers.get(FRESH_UNTIL));
  if (stale && bucket) {
    // A failed read leaves the copy as it is; the next viewer's request tries again.
    ctx?.waitUntil(bucket.get(key).then((object) => object && keep(object.body)).catch(() => undefined));
  }
  if (!body) {
    if (!bucket) return refuse(503, "no bucket");
    const object = await bucket.get(key);
    if (!object) return refuse(404, "not published");
    if (cache) {
      const [served, kept] = object.body.tee();
      body = served;
      ctx?.waitUntil(keep(kept).catch(() => undefined));
    } else body = object.body;
  }
  // The browser never keeps a stale copy: its next read gets the one fetched behind this.
  const browserTtl = stale ? 0 : ttl;
  // private: the browser's copy is the viewer's alone.
  const transform = TRANSFORM[name];
  if (transform) {
    const text = await transform(body, viewer.role === "admin").catch(() => null);
    if (text === null) return refuse(502, "unreadable object");
    return new Response(text, { headers: { "content-type": "application/json", "cache-control": `private, max-age=${browserTtl}` } });
  }
  return new Response(body, { headers: { "content-type": type, "cache-control": `private, max-age=${browserTtl}` } });
}
