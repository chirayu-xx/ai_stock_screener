import type { Metadata } from "next";
import { Suspense } from "react";

import { ConcallsSkeleton } from "@/components/concalls/concalls-skeleton";
import { ConcallsView } from "@/components/concalls/concalls-view";
import { ToolsNav } from "@/components/tools-nav";
import { MARKET_SLUGS, marketFromSlug } from "@/lib/markets";

export const metadata: Metadata = { title: "Concalls" };

/* A static page, as app/(static)/[market]/results: built once per market, its data read in the browser (ConcallsView). */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default async function ConcallsPage({ params }: PageProps<"/[market]/concalls">) {
  return (
    <>
      <ToolsNav market={marketFromSlug((await params).market)!} />
      <Suspense fallback={<ConcallsSkeleton />}>
        <ConcallsView />
      </Suspense>
    </>
  );
}
