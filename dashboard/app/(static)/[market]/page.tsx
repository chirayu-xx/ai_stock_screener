import type { Metadata } from "next";

import { HomeView } from "@/components/home/home-view";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Home" };

/*
 * A static page: built once per market, copied into the assets directory
 * (scripts/static-pages.mjs), and served without running Next. The shell is the
 * (static) layout's; the data is read in the browser (HomeView, lib/home-data.ts).
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function HomePage() {
  return <HomeView />;
}
