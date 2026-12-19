import { initOpenNextCloudflareForDev } from "@opennextjs/cloudflare";
import type { NextConfig } from "next";

// `next dev` only: the Worker's bindings through wrangler, MARKET_DATA read from the real
// bucket (`remote` in wrangler.jsonc, wrangler's own login), so R2-backed pages work locally.
if (process.env.NODE_ENV === "development") initOpenNextCloudflareForDev();

const nextConfig: NextConfig = {
  images: {
    remotePatterns: [
      {
        protocol: "https",
        hostname: "cdn.brandfetch.io",
        port: "",
        pathname: "/domain/**",
      },
    ],
  },
  /*
   * India's segment was `/nse` until the market took in the companies listed
   * on BSE alone. Bookmarks, shared links and the `next` of a sign-in link
   * still name it, so it is redirected permanently, destination kept. These
   * run before proxy.ts, so the sign-in check sees only the new address.
   */
  async redirects() {
    return [
      { source: "/nse", destination: "/ind", permanent: true },
      { source: "/nse/:path*", destination: "/ind/:path*", permanent: true },
    ];
  },
  /*
   * Every stock's URL is its market's static shell (lib/static-pages.mjs stockShell). In
   * production worker.mjs answers first; this is the same rewrite for `next dev`.
   */
  async rewrites() {
    return [{ source: "/:market/stocks/:symbol", destination: "/:market/stock" }];
  },
  experimental: {
    /*
     * Client Router Cache retention.
     *
     * `dynamic` has defaulted to 0 since Next 15, meaning a segment is dropped
     * the instant you navigate away from it: going Screener -> Movers ->
     * Screener re-runs the whole query chain, and every one of those round
     * trips costs ~250ms against this Supabase origin. That is the single
     * biggest contributor to navigation feeling slow.
     *
     * 60s is safe here specifically because the underlying data is a daily
     * batch published once at 16:30 IST -- it is not a live feed, so a minute
     * of staleness cannot show a stale price that a fresh read would not also
     * show. Back/forward and repeat navigation inside that window are served
     * from memory and are effectively instant.
     *
     * This does not weaken authorization: the Client Router Cache is per-tab
     * in-memory only, and requireAccess() still runs on the server for any
     * request that actually reaches it.
     */
    staleTimes: {
      dynamic: 60,
      static: 300,
    },
  },
};

export default nextConfig;
