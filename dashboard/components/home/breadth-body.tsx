"use client";

import Link from "next/link";

import { Sparkline } from "@/components/home/sparkline";
import { TickFlash } from "@/components/tick-flash";
import { useMarket } from "@/components/market-provider";
import type { BreadthNow } from "@/lib/home-data";
import { marketPath } from "@/lib/markets";
import { LIVE_DENOMINATORS, useLiveBreadth } from "@/lib/use-live-breadth";

const MEASURES = [
  { key: "e50", label: "Above 50-day average", short: "above 50-day" },
  { key: "e200", label: "Above 200-day average", short: "above 200-day" },
] as const;

/**
 * Share of the market above its 50- and 200-day averages: the last published
 * close, replaced by the live count (`live_breadth`) once quotes land.
 */
export function BreadthBody({ now }: { now: BreadthNow }) {
  const market = useMarket();
  const live = useLiveBreadth(market.code, { scope: "market", name: "" });

  return (
    <>
      <ul className="space-y-4">
        {MEASURES.map(({ key, label, short }) => {
          const total = live?.counts?.[LIVE_DENOMINATORS[key]];
          const count = live?.counts?.[key];
          const percent = total && count !== undefined ? (count / total) * 100 : now[key];
          return (
            <li key={key} aria-label={percent === null ? `${label}: not measured` : `${percent.toFixed(0)}% ${label.toLowerCase()}`}>
              <p className="flex items-baseline justify-between gap-2">
                <span className="text-xs text-muted-foreground">{short}</span>
                <TickFlash tick={live?.ticks[key]} className="tabular font-mono text-xl font-semibold">
                  {percent === null ? "—" : `${percent.toFixed(0)}%`}
                </TickFlash>
              </p>
              {/* A share, not a verdict: one ink, with the halfway mark for reference. */}
              <span aria-hidden className="relative mt-1.5 block h-1.5 rounded-full bg-muted">
                <span className="absolute inset-y-0 left-0 origin-left animate-grow rounded-full bg-foreground/70" style={{ width: `${percent ?? 0}%` }} />
                <span className="absolute -inset-y-0.5 left-1/2 w-px bg-muted-foreground/60" />
              </span>
            </li>
          );
        })}
      </ul>
      {now.trend50.length > 1 ? (
        <div className="flex min-h-0 flex-1 flex-col pt-4">
          <p className="mb-1 text-[11px] text-muted-foreground">Above 50-day, last month</p>
          <div className="relative min-h-20 flex-1">
            <Sparkline values={now.trend50} stretch />
          </div>
        </div>
      ) : null}
      <Link prefetch={false}
        href={marketPath(market.slug, "/breadth")}
        className="mt-4 text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
      >
        Breadth charts
      </Link>
    </>
  );
}
