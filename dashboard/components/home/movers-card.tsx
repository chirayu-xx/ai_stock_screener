import { HomeCard, LoadError } from "@/components/home/home-card";
import { MoversBody } from "@/components/home/movers-body";
import type { MonthlyMovers } from "@/lib/home-data";
import type { LiveMarket } from "@/lib/live-market";
import { marketPath, type Market } from "@/lib/markets";

/**
 * Top movers by index: today's from the live quotes, the month's from the
 * run. `read` is false until the read lands, when the card waits; landed with neither, it failed.
 */
export function MoversCard({ market, live, monthly, read }: { market: Market; live: LiveMarket | null; monthly: MonthlyMovers; read: boolean }) {
  const some = live || Object.keys(monthly).length > 0;
  if (!some && !read) return null;
  return (
    <HomeCard title="Top movers" more={{ href: marketPath(market.slug, "/market"), label: "All movers" }}>
      {some ? <MoversBody market={market} initial={live} monthly={monthly} /> : <LoadError what="Top movers" />}
    </HomeCard>
  );
}
