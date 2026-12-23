import type { Metadata } from "next";

import { IndicesView } from "@/components/indices/indices-view";
import { SubNav } from "@/components/sub-nav";
import { MARKET_SLUGS, marketFromSlug } from "@/lib/markets";

export const metadata: Metadata = { title: "Indices" };

/*
 * A static page: built once per market, served from the assets without running the Worker
 * (scripts/static-pages.mjs). Its charts are read in the browser (IndicesView).
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default async function IndicesPage({ params }: PageProps<"/[market]/indices">) {
  const market = marketFromSlug((await params).market)!;
  return (
    <>
      <div className="px-4 pt-5 sm:px-6">
        <SubNav group="Market" market={market} admin={false} />
      </div>
      <IndicesView />
    </>
  );
}
