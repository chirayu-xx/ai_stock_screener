import type { Metadata } from "next";
import { Suspense } from "react";

import { IposSkeleton } from "@/components/ipos/ipos-skeleton";
import { IposView } from "@/components/ipos/ipos-view";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "IPOs" };

/* A static page, as app/(static)/[market]/results: built once per market, its data read in the browser (IposView). */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function IposPage() {
  return (
    <Suspense fallback={<IposSkeleton />}>
      <IposView />
    </Suspense>
  );
}
