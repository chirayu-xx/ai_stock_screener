import type { Metadata } from "next";
import { Suspense } from "react";

import { StockPage } from "@/components/stock/stock-page";
import { StockSkeleton } from "@/components/stock/stock-skeleton";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Stock" };

/*
 * A static page: one shell a market, served for every `/{market}/stocks/{symbol}` URL as a
 * rewrite (lib/static-pages.mjs stockShell; worker.mjs, and next.config.ts under `next dev`).
 * The symbol and tab come from the URL and the data is read in the browser
 * (components/stock/stock-page.tsx), so it sits in Suspense.
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function StockShellPage() {
  return (
    <Suspense fallback={<StockSkeleton />}>
      <StockPage />
    </Suspense>
  );
}
