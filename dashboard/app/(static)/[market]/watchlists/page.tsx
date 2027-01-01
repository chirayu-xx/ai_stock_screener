import type { Metadata } from "next";
import { Suspense } from "react";

import { WatchlistsSkeleton } from "@/components/watchlist/watchlists-skeleton";
import { WatchlistsView } from "@/components/watchlist/watchlists-view";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Watchlists" };

/* A static page, as app/(static)/[market]/results: built once per market, the viewer's lists read in the browser under RLS (WatchlistsView). */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function WatchlistsPage() {
  return (
    <Suspense fallback={<WatchlistsSkeleton />}>
      <WatchlistsView />
    </Suspense>
  );
}
