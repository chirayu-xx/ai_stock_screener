"use client";

import { Change } from "@/components/home/change";
import { HomeCard, LoadError } from "@/components/home/home-card";
import { StockIdentity } from "@/components/stock-identity";
import { useMarket } from "@/components/market-provider";
import type { BellState } from "@/lib/bell-reads";
import { netByStock } from "@/lib/deals.mjs";
import { formatDate, formatMoney, formatMoneyCompact } from "@/lib/format";
import type { ShareholdingFiling, SignalRow, WatchedDeal } from "@/lib/home-data";
import { homeSignals, signalLabel } from "@/lib/home-signals.mjs";
import { shareholdingMoves } from "@/lib/home-watch.mjs";
import { marketToday } from "@/lib/home.mjs";
import type { UpcomingEvent } from "@/lib/upcoming-reads";
import { useLiveQuotes } from "@/lib/use-live-quotes";
import { cn } from "@/lib/utils";

const SHOWN = 8;

/**
 * The Home's lead: the viewer's stocks that did something, one row each, the most telling
 * first (lib/home-signals.mjs) -- a Stage 2 entry, a filing, an RS jump, foreign buying, a
 * volume spike, a call or result days away -- with the live price and 1D beside it.
 */
export function SignalsCard({
  bell,
  signals,
  volumes,
  shareholding,
  deals,
  upcoming,
  failed,
  limit = SHOWN,
  className,
}: {
  bell: BellState;
  signals: SignalRow[];
  volumes: Record<string, number[]>;
  shareholding: ShareholdingFiling[];
  deals: WatchedDeal[];
  upcoming: UpcomingEvent[];
  /** One of the reads behind the signals failed, so the list may be short. */
  failed: boolean;
  limit?: number;
  className?: string;
}) {
  const market = useMarket();
  const rows = homeSignals({
    today: marketToday(market),
    snapshot: signals,
    volumes,
    shareholding: shareholdingMoves(shareholding),
    deals: netByStock(deals),
    events: bell.events,
    seenAt: bell.seenAt,
    upcoming,
  }).slice(0, limit);
  const quote = useLiveQuotes(market.code, rows.map((row) => row.symbol));
  if (!rows.length && !failed) return null;
  const format = { date: formatDate, money: (value: number) => formatMoneyCompact(value, market) };
  const fresh = rows.filter((row) => row.fresh).length;

  return (
    <HomeCard title="Your stocks today" note={fresh ? `${fresh} new since your last visit` : undefined} className={className}>
      <ul className="divide-y divide-border">
        {rows.map((row) => {
          const live = quote(row.symbol);
          return (
            <li key={row.symbol} className="flex items-center gap-3 py-2.5">
              <div className="min-w-0 flex-1">
                <StockIdentity symbol={row.symbol} company={row.company} />
                <p className="mt-1.5 flex flex-wrap gap-1.5 pl-10">
                  {row.signals.map((signal, at) => (
                    <span
                      key={`${signal.kind}:${at}`}
                      className={cn(
                        "rounded-full border px-2 py-0.5 text-[11px] font-medium",
                        at === 0 ? "border-primary/40 text-foreground" : "border-border text-muted-foreground",
                      )}
                    >
                      {signalLabel(signal, format)}
                    </span>
                  ))}
                </p>
              </div>
              <span className="tabular shrink-0 text-right text-sm">
                {live ? (
                  <>
                    <span className="block">{formatMoney(live.price, market)}</span>
                    <span className="text-xs"><Change value={live.change_pct} unit="%" /></span>
                  </>
                ) : null}
              </span>
            </li>
          );
        })}
      </ul>
      {failed ? <LoadError what="Some updates" className={rows.length ? "mt-3" : undefined} /> : null}
    </HomeCard>
  );
}
