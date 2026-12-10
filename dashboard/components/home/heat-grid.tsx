"use client";

import Link from "next/link";

import { useMarket } from "@/components/market-provider";
import { netByStock } from "@/lib/deals.mjs";
import { formatDate, formatMoneyCompact, formatPercent } from "@/lib/format";
import type { HomeData } from "@/lib/home-data";
import { heatShare, homeSignals, signalLabel } from "@/lib/home-signals.mjs";
import { shareholdingMoves } from "@/lib/home-watch.mjs";
import { marketToday } from "@/lib/home.mjs";
import { listing } from "@/lib/listing.mjs";
import { marketPath } from "@/lib/markets";
import { useLiveQuotes } from "@/lib/use-live-quotes";
import { cn } from "@/lib/utils";

/** Tiles on Home; a longer list is on the Watchlists page. */
const SHOWN = 40;

/**
 * The watched stocks as a heat grid: each tile coloured by its day's move (`heatShare`), the
 * stocks with news first and ringed, each with its strongest signal (lib/home-signals.mjs).
 */
export function HeatGrid({ data, volumes, className }: { data: HomeData; volumes: Record<string, number[]>; className?: string }) {
  const market = useMarket();
  const signalled = homeSignals({
    today: marketToday(market),
    snapshot: data.signals ?? [],
    volumes,
    shareholding: shareholdingMoves(data.shareholding),
    deals: netByStock(data.deals.deals),
    events: data.bell.events,
    seenAt: data.bell.seenAt,
    upcoming: data.upcoming,
  });
  const bySymbol = new Map(signalled.map((row) => [row.symbol, row]));
  // The stocks with news in their signal order, then the rest in watchlist order.
  const symbols = [...new Set([...signalled.map((row) => row.symbol).filter((symbol) => data.watched.includes(symbol)), ...data.watched])].slice(0, SHOWN);
  const quote = useLiveQuotes(market.code, symbols);
  const format = { date: formatDate, money: (value: number) => formatMoneyCompact(value, market) };
  if (!symbols.length) return null;

  return (
    <section aria-label="Watchlist" className={cn("panel flex flex-col p-4 sm:p-5", className)}>
      <header className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-sm font-semibold tracking-[-0.01em]">Watchlist</h2>
        <span className="tabular text-xs text-muted-foreground">1D</span>
      </header>
      <ul className="grid flex-1 auto-rows-fr grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))] gap-1.5">
        {symbols.map((symbol) => {
          const change = quote(symbol)?.change_pct ?? null;
          const share = heatShare(change);
          const hue = change != null && change < 0 ? "var(--heat-down)" : "var(--heat-up)";
          const top = bySymbol.get(symbol)?.signals[0];
          return (
            <li key={symbol}>
              <Link
                prefetch={false}
                href={marketPath(market.slug, `/stocks/${encodeURIComponent(symbol)}`)}
                className={cn(
                  "flex h-full flex-col justify-between gap-1 rounded-md p-2.5 transition-[filter] duration-(--duration-fast) hover:brightness-125 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  top ? "ring-1 ring-inset ring-foreground/30" : null,
                )}
                style={{ background: share == null ? "var(--heat-zero)" : `color-mix(in oklab, ${hue} ${share}%, var(--heat-zero))` }}
              >
                <span className="truncate text-xs font-semibold text-(--heat-ink-strong)">{listing(symbol).ticker}</span>
                <span className="tabular font-mono text-sm font-semibold text-(--heat-ink-strong)">{formatPercent(change, 2, true)}</span>
                <span className="truncate text-[11px] text-(--heat-ink-strong)/80">{top ? signalLabel(top, format) : " "}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
