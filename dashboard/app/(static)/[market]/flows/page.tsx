import type { Metadata } from "next";

import { FlowsView } from "@/components/market/flows-view";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Investor flows" };

/*
 * A static page: built once per market, copied into the assets directory
 * (scripts/static-pages.mjs), and served by Cloudflare without running the Worker.
 * The shell is the (static) layout's; the data is read in the browser (FlowsView).
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function FlowsPage() {
  return <FlowsView />;
}
