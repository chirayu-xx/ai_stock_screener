import type { Metadata } from "next";
import { Suspense } from "react";

import { AnnouncementsSkeleton, AnnouncementsView } from "@/components/market/announcements-view";
import { MARKET_SLUGS } from "@/lib/markets";

export const metadata: Metadata = { title: "Announcements" };

/*
 * A static page: built once per market, copied into the assets directory
 * (scripts/static-pages.mjs), and served by Cloudflare without running the Worker.
 * The shell is the (static) layout's; the data is read in the browser (AnnouncementsView).
 * The query (kind, event) is the browser's, so the view waits in Suspense.
 */
export const dynamic = "force-static";
export const dynamicParams = false;

export function generateStaticParams() {
  return MARKET_SLUGS.map((market) => ({ market }));
}

export default function AnnouncementsPage() {
  return (
    <Suspense fallback={<AnnouncementsSkeleton />}>
      <AnnouncementsView />
    </Suspense>
  );
}
