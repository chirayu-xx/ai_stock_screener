/*
 * The Worker's entry (`main` in wrangler.jsonc and wrangler.preview.jsonc), around the one
 * OpenNext builds. `/api/objects` -- the R2 objects a static page reads in the browser
 * (lib/object-gate.mjs) --, `/api/list-prices` (a list's closes, lib/list-prices.mjs) and `/api/candles` (Yahoo's bars, lib/candle-gate.mjs) are answered here, before the Next server loads, so it costs about
 * a millisecond of the Free plan's 10 ms rather than a Next request's 60-600 ms. Everything
 * else goes to OpenNext unchanged, except a signed-in viewer's landing page (sent into the app) and the static pages (scripts/static-pages.mjs): they run
 * the Worker first so a client navigation's RSC request gets the prerendered payload rather than
 * the HTML (lib/static-pages.mjs); their HTML is read from the assets by its file name.
 */
// @ts-expect-error: written by scripts/static-pages.mjs after the build.
import STATIC_PAGES from "./.open-next/static-pages.json";
import { CANDLES_PATH, serveCandles } from "./lib/candle-gate.mjs";
import { D1_PATH, serveD1, tablesCookie } from "./lib/d1-gate.mjs";
import { LIST_PRICES_PATH, closesReader, serveListPrices } from "./lib/list-prices.mjs";
import { OBJECTS_PATH, serveObject, tokenVerifier } from "./lib/object-gate.mjs";
import { landingRedirect } from "./lib/shell-access.mjs";
import { RSC_VARY, rscAsset, stockShell } from "./lib/static-pages.mjs";

// The Next server is evaluated on the first request that needs it, so a new isolate's first
// static page, object or candle request does not pay for it. Its Durable Object classes are not
// re-exported: none is bound (a binding would need `export * from` it again). LIST_PRICES is
// another Worker's (prices-worker.mjs).
let openNext;
const nextServer = () =>
  // @ts-expect-error: written by `opennextjs-cloudflare build`, resolved by wrangler.
  (openNext ??= import("./.open-next/worker.js").then((module) => module.default));

let verify;

const worker = {
  fetch(request, env, ctx) {
    const { pathname } = new URL(request.url);
    const setting = typeof env.TABLE_BACKEND === "string" ? env.TABLE_BACKEND.trim() : "";
    if (pathname === OBJECTS_PATH || pathname === D1_PATH) {
      verify ??= tokenVerifier(env.NEXT_PUBLIC_SUPABASE_URL, env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
      return pathname === D1_PATH ? serveD1(request, env, verify, setting, globalThis.caches?.default, ctx) : serveObject(request, env.MARKET_DATA, verify, globalThis.caches?.default, ctx);
    }
    if (pathname === LIST_PRICES_PATH) {
      verify ??= tokenVerifier(env.NEXT_PUBLIC_SUPABASE_URL, env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
      return serveListPrices(request, closesReader(env.LIST_PRICES, env.MARKET_DATA), verify);
    }
    if (pathname === CANDLES_PATH) {
      verify ??= tokenVerifier(env.NEXT_PUBLIC_SUPABASE_URL, env.NEXT_PUBLIC_SUPABASE_ANON_KEY);
      return serveCandles(request, verify, globalThis.caches?.default, ctx);
    }
    // A signed-in viewer's load of the landing page goes into the app, decided from the cookie
    // alone (no fetch, well under a millisecond) before the Next server loads. A client
    // navigation's RSC request is left to components/landing/signed-in-redirect.tsx.
    const home = pathname === "/" && !request.headers.has("rsc") && landingRedirect(request.headers.get("cookie"));
    if (home) return new Response(null, { status: 307, headers: { location: home, "cache-control": "private, no-store" } });
    // A stock's URL is its market's shell, as a rewrite (lib/static-pages.mjs stockShell).
    const shell = stockShell(pathname);
    const page = Object.hasOwn(STATIC_PAGES, pathname) ? pathname : shell && Object.hasOwn(STATIC_PAGES, shell) ? shell : null;
    const served = page
      ? serveStatic(request, env.ASSETS, page, STATIC_PAGES[page], page !== pathname)
      : nextServer().then((next) => next.fetch(request, env, ctx));
    // A page load tells the browser where the market tables are (lib/db/browser-tables.mjs).
    const cookie = request.headers.get("sec-fetch-dest") === "document" ? tablesCookie(setting, request.headers.get("cookie")) : null;
    return cookie ? Promise.resolve(served).then((response) => withCookie(response, cookie)) : served;
  },
};

function withCookie(response, cookie) {
  const out = new Response(response.body, response);
  out.headers.append("set-cookie", cookie);
  return out;
}

async function serveStatic(request, assets, page, headers, rewritten) {
  const target = rscAsset(page, request.headers.get("rsc"), request.headers.get("next-router-segment-prefetch"));
  // A Request built over the original keeps its method and conditional headers (If-None-Match).
  const asset = (path) => assets.fetch(new Request(new URL(path, request.url), request));
  if (!target) return asset(`${page}.html`);
  const file = target.asset ? await asset(target.asset) : null;
  if (!file?.ok) return new Response(null, { status: 404, headers: { vary: RSC_VARY } });
  return new Response(file.body, {
    headers: {
      "content-type": "text/x-component",
      "cache-control": file.headers.get("cache-control") ?? "public, max-age=0, must-revalidate",
      vary: RSC_VARY,
      ...headers,
      // The router reads the shell's params from here, and keeps the stock's URL in the address bar.
      ...(rewritten ? { "x-nextjs-rewritten-path": page } : {}),
      // As Next marks a prerendered segment (OpenNext's cache interceptor does the same).
      ...(target.segment ? { "x-nextjs-prerender": "1", "x-nextjs-postponed": "2" } : {}),
    },
  });
}

export default worker;
