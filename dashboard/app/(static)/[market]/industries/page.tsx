import type { Metadata } from "next";
import { Suspense } from "react";

import { IndustriesPage as IndustriesView, IndustriesSkeleton } from "@/components/industries/industries-view";
import { MARKET_SLUGS } from "@/lib/markets";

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

export default function IndustriesPage() {
  return (
    <Suspense fallback={<IndustriesSkeleton />}>
      <IndustriesView />
    </Suspense>
  );
}
