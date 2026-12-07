/**
 * `/api/candles?market=NSE&symbol=CUPID&interval=5m`: Yahoo's bars for the
 * stock page's candles (lib/candles.mjs), passed through unparsed to a viewer with access.
 * Served by worker.mjs before the Next server loads, as /api/objects is: the fetch is I/O,
 * so a request costs about a millisecond of CPU. app/api/candles/route.ts answers the
 * same way under `next dev`. Read once per chart opened, never on a timer: the live
 * quote moves the last bar in the browser.
 *
 * A fetched series is kept in the edge cache for its interval's `ttl`, so viewers of
 * one stock share one Yahoo request.
 */

import { candleRequest } from "./candles.mjs";
import { isIndexTicker } from "./indices.mjs";
import { isViewer, refuse, SYMBOL } from "./object-gate.mjs";

export const CANDLES_PATH = "/api/candles";

// Yahoo refuses a request with no browser-like agent.
const HEADERS = { "user-agent": "Mozilla/5.0 (compatible; cupel)", accept: "application/json" };

/**
 * @param {Request} request
 * @param {(token: string) => Promise<Record<string, unknown> | null>} verify the token's claims, or null
 * @param {{ match(key: Request): Promise<Response | undefined>, put(key: Request, value: Response): Promise<void> } | undefined} cache the edge cache (caches.default)
 * @param {{ waitUntil(promise: Promise<unknown>): void } | undefined} ctx
 * @param {typeof fetch} fetcher
 */
export async function serveCandles(request, verify, cache, ctx, fetcher = fetch) {
  const params = new URL(request.url).searchParams;
  const symbol = params.get("symbol") ?? "";
  const market = params.get("market");
  const known = SYMBOL.test(symbol) || isIndexTicker(market, symbol);
  const target = known ? candleRequest(market, symbol, params.get("interval")) : null;
  if (!target) return refuse(400, "bad request");
  if (!(await isViewer(request, verify))) return refuse(401, "unauthorized");
  const key = new Request(target.url);
  let body = cache ? await cache.match(key) : undefined;
  if (!body) {
    const upstream = await fetcher(target.url, { headers: HEADERS }).catch(() => null);
    if (!upstream?.ok) return refuse(502, `upstream ${upstream?.status ?? "unreachable"}`);
    body = new Response(upstream.body, {
      headers: { "content-type": "application/json", "cache-control": `public, max-age=${target.ttl}` },
    });
    if (cache) {
      const stored = cache.put(key, body.clone()).catch(() => undefined);
      if (ctx) ctx.waitUntil(stored);
    }
  }
  return new Response(body.body, {
    headers: { "content-type": "application/json", "cache-control": `private, max-age=${target.ttl}` },
  });
}
