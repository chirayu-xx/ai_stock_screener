import type { Metadata } from "next";
import { Suspense } from "react";

import { IposSkeleton } from "@/components/ipos/ipos-skeleton";
import { IposView } from "@/components/ipos/ipos-view";
import { ToolsNav } from "@/components/tools-nav";
import { MARKET_SLUGS, marketFromSlug } from "@/lib/markets";

export const metadata: Metadata = { title: "IPOs" };

/* A static page, as app/(static)/[market]/results: built once per market, its data read in the browser (IposView). */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default async function IposPage({ params }: PageProps<"/[market]/ipos">) {
  return (
    <>
      <ToolsNav market={marketFromSlug((await params).market)!} />
      <Suspense fallback={<IposSkeleton />}>
        <IposView />
      </Suspense>
    </>
  );
}
