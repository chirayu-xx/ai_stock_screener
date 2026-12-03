import { Bar } from "@/components/home/bar";
import { HomeCard } from "@/components/home/home-card";
import { StockIdentity } from "@/components/stock-identity";
import { netByStock, netSide } from "@/lib/deals.mjs";
import { formatDate, formatMoneyCompact } from "@/lib/format";
import { barScale, marketToday } from "@/lib/home.mjs";
import type { WatchedDeal } from "@/lib/home-data";
import { dealsLag } from "@/lib/home-watch.mjs";
import type { Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

const SHOWN = 6;

const SIDE = {
  buy: { label: "Net buy", ink: "text-positive", tone: "positive" },
  sell: { label: "Net sell", ink: "text-negative", tone: "negative" },
  even: { label: "Even", ink: "text-muted-foreground", tone: "neutral" },
} as const;

/**
 * Bulk and block deals in watched stocks over the last week, one row per
 * stock: what named buyers took less what named sellers let go, and the value
 * that changed hands (lib/deals.mjs). Who dealt is on the stock's Shareholding
 * tab. The exchange's deal history is loaded by a worker and can run behind, so
 * a late feed says so in the note rather than passing as a quiet week. NSE only.
 */
export function DealsCard({ market, deals, newest }: { market: Market; deals: WatchedDeal[]; newest: string | null }) {
  const today = marketToday(market);
  if (!deals.length) return null;
  const lag = dealsLag(newest, today);
  const top = netByStock(deals).slice(0, SHOWN);
  const scale = barScale(top.map((row) => Math.abs(row.net)));

  return (
    <HomeCard
      title="Big trades"
      note={lag ? <span className="text-negative">Feed {lag} days behind · latest {formatDate(newest)}</span> : "last 7 days"}
    >
      <ul className="divide-y divide-border">
        {top.map((row) => {
          const side = SIDE[netSide(row.net) as keyof typeof SIDE];
          return (
            <li key={row.symbol} className="py-2.5">
              <div className="flex items-center gap-3">
                <StockIdentity
                  symbol={row.symbol}
                  subtitle={`${formatMoneyCompact(row.traded, market)} traded · ${formatDate(row.last)}`}
                  className="min-w-0 flex-1"
                />
                <span className="tabular shrink-0 text-right text-xs">
                  <span className={cn("block font-medium", side.ink)}>{side.label}</span>
                  {side.tone === "neutral" ? null : formatMoneyCompact(Math.abs(row.net), market)}
                </span>
              </div>
              <Bar value={Math.abs(row.net)} scale={scale} tone={side.tone} className="mt-1.5" />
            </li>
          );
        })}
      </ul>
    </HomeCard>
  );
}
