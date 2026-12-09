import type { Metadata } from "next";
import { Suspense } from "react";

import { ResultsSkeleton } from "@/components/results/results-skeleton";
import { ResultsTabs } from "@/components/results/results-tabs";
import { ResultsView } from "@/components/results/results-view";
import { ToolsNav } from "@/components/tools-nav";
import { MARKET_SLUGS, marketFromSlug, marketPath } from "@/lib/markets";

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

export default async function ResultsPage({ params }: PageProps<"/[market]/results">) {
  const market = marketFromSlug((await params).market)!;
  return (
    <>
      {/* The Tools tab's row, as app/(app)/[market]/(tools)/layout.tsx draws it. */}
      <ToolsNav market={market} />
      {/* The US has no results to analyse (app/(app)/[market]/(tools)/results/layout.tsx). */}
      {market.code === "NSE" ? (
        <div className="px-4 pt-4 sm:px-6">
          <ResultsTabs base={marketPath(market.slug, "/results")} />
        </div>
      ) : null}
      <Suspense fallback={<ResultsSkeleton />}>
        <ResultsView />
      </Suspense>
    </>
  );
}
