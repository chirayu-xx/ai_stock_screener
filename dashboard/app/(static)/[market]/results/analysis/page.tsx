import type { Metadata } from "next";
import { Suspense } from "react";

import { ResultsSkeleton } from "@/components/results/results-skeleton";
import { AnalysisView } from "@/components/results/analysis-view";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Results analysis" };

/* A static page, as app/(static)/[market]/results: built once per market, its data read in the browser (AnalysisView). */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function ResultsAnalysisPage() {
  return (
    <Suspense fallback={<ResultsSkeleton />}>
      <AnalysisView />
    </Suspense>
  );
}
