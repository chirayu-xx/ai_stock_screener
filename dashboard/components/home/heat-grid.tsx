"use client";

import Link from "next/link";

import { useMarket } from "@/components/market-provider";
import { netByStock } from "@/lib/deals.mjs";
import { formatDate, formatMoneyCompact, formatPercent } from "@/lib/format";
import type { HomeData } from "@/lib/home-data";
import { heatFill, heatInk } from "@/lib/heat.mjs";
import { HEAT_CAP, SMALL_GRID_COLUMNS, heatSpans, homeSignals, signalLabel } from "@/lib/home-signals.mjs";
import { shareholdingMoves } from "@/lib/home-watch.mjs";
import { marketToday } from "@/lib/home.mjs";
import { listing } from "@/lib/listing.mjs";
import { marketPath } from "@/lib/markets";
import { useLiveQuotes } from "@/lib/use-live-quotes";
import { cn } from "@/lib/utils";

/** Tiles on Home; a longer list is on the Watchlists page. */
const SHOWN = 40;

/**
 * The watched stocks as a heat grid: each tile coloured by its day's move (`heatFill`, every heat map's rule), the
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
  // 1-5 tiles fill the card in even rows and read larger; more flow into as many columns as fit.
  const spans = heatSpans(symbols.length);

  return (
    <section aria-label="Watchlist" className={cn("panel flex flex-col p-4 sm:p-5", className)}>
      <header className="mb-3 flex items-baseline justify-between gap-3">
        <h2 className="text-sm font-semibold tracking-[-0.01em]">Watchlist</h2>
        <span className="tabular text-xs text-muted-foreground">1D</span>
      </header>
      <ul
        className={cn("grid gap-1.5", spans ? "auto-rows-[7rem] sm:auto-rows-[8rem]" : "flex-1 auto-rows-fr grid-cols-[repeat(auto-fill,minmax(7.5rem,1fr))]")}
        style={spans ? { gridTemplateColumns: `repeat(${SMALL_GRID_COLUMNS}, minmax(0, 1fr))` } : undefined}
      >
        {symbols.map((symbol, index) => {
          const change = quote(symbol)?.change_pct ?? null;
          const top = bySymbol.get(symbol)?.signals[0];
          return (
            <li key={symbol} style={spans ? { gridColumn: `span ${spans[index]}` } : undefined}>
              <Link
                prefetch={false}
                href={marketPath(market.slug, `/stocks/${encodeURIComponent(symbol)}`)}
                className={cn(
                  "flex h-full flex-col gap-1 rounded-md ring-1 ring-inset transition-[filter] duration-(--duration-fast) hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring dark:hover:brightness-125",
                  top ? "ring-foreground/30" : "ring-foreground/[0.06]",
                  spans ? "p-2.5 sm:p-4" : "p-2.5",
                )}
                style={{ background: heatFill(change ?? 0, HEAT_CAP), color: heatInk(change ?? 0, HEAT_CAP) }}
              >
                <span className={cn("truncate font-semibold", spans ? "text-xs sm:text-sm" : "text-xs")}>{listing(symbol).ticker}</span>
                <span className={cn("tabular font-mono font-semibold", spans ? "text-xl sm:text-2xl" : "text-base lg:text-lg")}>{formatPercent(change, 2, true)}</span>
                <span className={cn("mt-auto truncate pt-1", spans ? "text-xs" : "text-[11px]")}>{top ? signalLabel(top, format) : " "}</span>
              </Link>
            </li>
          );
        })}
      </ul>
    </section>
  );
}
