import type { Metadata } from "next";
import { Suspense } from "react";

import { IndustriesPage as IndustriesView, IndustriesSkeleton } from "@/components/industries/industries-view";
import { SubNav } from "@/components/sub-nav";
import { MARKET_SLUGS, marketFromSlug } from "@/lib/markets";

export const metadata: Metadata = { title: "Industries" };

/*
 * A static page: built once per market, copied into the assets directory
 * (scripts/static-pages.mjs), and served by Cloudflare without running the Worker.
 * The table, or one industry when the query names it (`?industry=<slug>`), is read
 * in the browser from R2 (workers/industries.py), so the view waits in Suspense.
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default async function IndustriesPage({ params }: PageProps<"/[market]/industries">) {
  const market = marketFromSlug((await params).market)!;
  return (
    <>
      {/* The Market tab's row of pages, as app/(app)/[market]/(market)/layout.tsx draws it. */}
      <div className="px-4 pt-5 sm:px-6">
        <SubNav group="Market" market={market} admin={false} />
      </div>
      <Suspense fallback={<IndustriesSkeleton />}>
        <IndustriesView />
      </Suspense>
    </>
  );
}
