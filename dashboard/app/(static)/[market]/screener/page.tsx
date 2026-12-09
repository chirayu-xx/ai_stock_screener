import type { Metadata } from "next";
import { Suspense } from "react";

import { ScreenerView } from "@/components/screener/screener-view";
import { TableSkeleton } from "@/components/skeletons";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Screener" };

/*
 * A static page: built once per market, copied into the assets directory
 * (scripts/static-pages.mjs), and served without running Next. The shell is the
 * (static) layout's; the run and the grid are read in the browser (ScreenerView,
 * lib/screener-reads.ts), the filters from the URL, so it sits in Suspense.
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function ScreenerPage() {
  return (
    <Suspense
      fallback={
        <div className="px-4 py-5 sm:px-6" aria-busy="true">
          <TableSkeleton rows={12} />
        </div>
      }
    >
      <ScreenerView />
    </Suspense>
  );
}
