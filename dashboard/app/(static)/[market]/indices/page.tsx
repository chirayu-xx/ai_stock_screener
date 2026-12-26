import type { Metadata } from "next";

import { IndicesView } from "@/components/indices/indices-view";
import { MARKET_SLUGS } from "@/lib/markets";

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

export default function IndicesPage() {
  return <IndicesView />;
}
