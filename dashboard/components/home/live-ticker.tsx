"use client";

import Link from "next/link";

import { useLiveMarket } from "@/components/market/live-movers";
import { useMarket } from "@/components/market-provider";
import { TickFlash } from "@/components/tick-flash";
import { formatDate, formatPercent } from "@/lib/format";
import { tickerRows } from "@/lib/home.mjs";
import { marketDate } from "@/lib/intraday.mjs";
import { listing } from "@/lib/listing.mjs";
import { LIVE_MOVERS_LIMIT, type LiveMarket, type LiveMover } from "@/lib/live-market";
import { marketPath } from "@/lib/markets";
import { useNow } from "@/lib/use-live-quotes";
import { cn } from "@/lib/utils";

function Item({ row, copy }: { row: LiveMover; copy: boolean }) {
  const market = useMarket();
  const up = row.change_pct >= 0;
  const body = (
    <>
      <span className="font-medium text-foreground">{listing(row.symbol).ticker}</span>
      <TickFlash tick={row.tick} className="tabular font-mono text-muted-foreground">
        {row.price.toLocaleString(market.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 })}
      </TickFlash>
      <span className={cn("tabular font-mono", up ? "text-positive" : "text-negative")}>
        {up ? "▲" : "▼"} {formatPercent(row.change_pct, 2, true)}
      </span>
    </>
  );
  const className = "flex items-baseline gap-1.5 whitespace-nowrap rounded text-xs";
  // An index member the screener does not rate has no stock page.
  return row.rated ? (
    <Link
      prefetch={false}
      href={marketPath(market.slug, `/stocks/${encodeURIComponent(row.symbol)}`)}
      tabIndex={copy ? -1 : undefined}
      className={cn(className, "hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring")}
    >
      {body}
    </Link>
  ) : (
    <span className={className}>{body}</span>
  );
}

/**
 * The day's biggest movers in the first index, gliding past under the index
 * tiles: the live movers the Top movers card already polls, gainers then
 * losers. It pauses under the pointer, and stands still (scrolled by hand) for
 * a reader who asks for reduced motion. Nothing before the session's first
 * quotes, so it never shows yesterday's moves as today's.
 */
export function LiveTicker({ initial, className }: { initial: LiveMarket | null; className?: string }) {
  const market = useMarket();
  const now = useNow();
  const { data } = useLiveMarket(market, initial, LIVE_MOVERS_LIMIT);
  const { index, rows, session, closed } = tickerRows(data, marketDate(now, market.timezone));
  if (!rows.length) return null;

  const list = (copy: boolean) => (
    <ul aria-hidden={copy || undefined} className={cn("flex shrink-0 gap-6 pr-6", copy && "motion-reduce:hidden")}>
      {rows.map((row) => (
        <li key={row.symbol}>
          <Item row={row} copy={copy} />
        </li>
      ))}
    </ul>
  );

  return (
    <div className={cn("mt-4 flex items-center gap-3 border-t border-border pt-3", className)}>
      {closed && session ? (
        <span className="shrink-0 text-[11px] font-medium text-muted-foreground">Close · {formatDate(session)}</span>
      ) : null}
    <div
      role="region"
      aria-label={closed && session ? `${index} movers at the ${formatDate(session)} close` : `${index} movers today`}
      // contain:inline-size: the strip is both lists side by side; without it that width sizes the
      // panel and the home grid's auto column on a phone (6,000 px, 26 Nov 2026).
      className="group min-w-0 flex-1 overflow-hidden [contain:inline-size] [mask-image:linear-gradient(to_right,transparent,black_2rem,black_calc(100%-2rem),transparent)] motion-reduce:overflow-x-auto"
    >
      <div className="flex w-max animate-marquee group-hover:[animation-play-state:paused] group-focus-within:[animation-play-state:paused] motion-reduce:animate-none">
        {list(false)}
        {list(true)}
      </div>
    </div>
    </div>
  );
}

/** The ticker as a strip across the page, on its own panel. */
export function MarketTape({ live }: { live: LiveMarket | null }) {
  return (
    <section aria-label="Movers tape" className="panel px-4 py-2.5 sm:px-5">
      <LiveTicker initial={live} className="mt-0 border-t-0 pt-0" />
    </section>
  );
}
