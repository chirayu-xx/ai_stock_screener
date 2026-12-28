"use client";

import Link from "next/link";

import { useMarket } from "@/components/market-provider";
import { formatPercent } from "@/lib/format";
import { heatFill, heatInk } from "@/lib/heat.mjs";
import { HEAT_CAP } from "@/lib/home-signals.mjs";
import { TILES_SHOWN, watchMoves } from "@/lib/home.mjs";
import { listing } from "@/lib/listing.mjs";
import { marketPath } from "@/lib/markets";
import { useLiveQuotes } from "@/lib/use-live-quotes";
import { cn } from "@/lib/utils";

/** On a phone, the largest moves; the rest are a tap away on the Watchlists page. */
const PHONE_SHOWN = 12;

/** Watched stocks as one-line heat tiles, the largest moves first, up to `TILES_SHOWN`. */
export function WatchChips({ symbols }: { symbols: string[] }) {
  const market = useMarket();
  const quote = useLiveQuotes(market.code, symbols);
  const changeOf = (symbol: string) => quote(symbol)?.change_pct ?? null;
  return (
    <ul className="grid grid-cols-2 gap-1.5 sm:grid-cols-[repeat(auto-fill,minmax(9rem,1fr))]">
      {watchMoves(symbols, changeOf).largest.slice(0, TILES_SHOWN).map((symbol, index) => {
        const change = changeOf(symbol);
        return (
          <li key={symbol} className={cn(index >= PHONE_SHOWN && "max-sm:hidden")}>
            <Link
              prefetch={false}
              href={marketPath(market.slug, `/stocks/${encodeURIComponent(symbol)}`)}
              className="flex h-10 sm:h-8 items-center justify-between gap-2 rounded-row px-2.5 text-xs ring-1 ring-inset ring-foreground/[0.06] transition-[filter] duration-(--duration-fast) hover:brightness-95 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring dark:hover:brightness-125"
              style={{ background: heatFill(change ?? 0, HEAT_CAP), color: heatInk(change ?? 0, HEAT_CAP) }}
            >
              <span className="truncate font-medium">{listing(symbol).ticker}</span>
              <span className="tabular shrink-0 font-semibold">{formatPercent(change, 2, true)}</span>
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

/** "12 up · 22 down" over the watched stocks. */
export function WatchCount({ symbols }: { symbols: string[] }) {
  const quote = useLiveQuotes(useMarket().code, symbols);
  const { up, down } = watchMoves(symbols, (symbol) => quote(symbol)?.change_pct);
  return up + down ? <span className="tabular">{`${up} up · ${down} down`}</span> : null;
}
