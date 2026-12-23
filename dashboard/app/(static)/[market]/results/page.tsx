import type { Metadata } from "next";
import { Suspense } from "react";

import { ResultsSkeleton } from "@/components/results/results-skeleton";
import { ResultsView } from "@/components/results/results-view";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Results" };

/*
 * A static page: built once per market, copied into the assets directory
 * (scripts/static-pages.mjs), and served without running Next. The shell is the
 * (static) layout's; the data is read in the browser (ResultsView, lib/results-data.ts).
 * The query (quarter, filters, search) is the browser's, so the view waits in Suspense.
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function ResultsPage() {
  return (
    <Suspense fallback={<ResultsSkeleton />}>
      <ResultsView />
    </Suspense>
  );
}
