"use client";

import { useState } from "react";

import { Bar } from "@/components/home/bar";
import { flowFormat } from "@/components/market/flow-format";
import { SegmentedControl } from "@/components/segmented-control";
import { StockIdentity } from "@/components/stock-identity";
import { formatDate } from "@/lib/format";
import { barScale } from "@/lib/home.mjs";
import type { Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

type Deal = { symbol: string; company?: string | null; net: number; deals?: number };
type DealWindow = { since: string | null; until: string | null; bought: Deal[]; sold: Deal[] };
type WindowName = "day" | "week" | "month";

const WINDOWS: readonly { value: WindowName; label: string }[] = [
  { value: "day", label: "1D" },
  { value: "week", label: "1W" },
  { value: "month", label: "1M" },
];

/** "2 Dec 2026", or "26 Nov 2026 – 2 Dec 2026" for a window of more than one day. */
function span(since: string | null, until: string | null) {
  if (!since) return "";
  return !until || since === until ? formatDate(since) : `${formatDate(since)} – ${formatDate(until)}`;
}

/**
 * Foreign investors' bulk and block deals netted per stock (workers/fpi_flows.py
 * `deal_windows`): the newest deal session, the week to it and the last 30 days,
 * the five largest net bought and sold. Who dealt is on the stock's Shareholding tab.
 */
export function ForeignDeals({ market, windows }: { market: Market; windows: Record<WindowName, DealWindow> }) {
  const [chosen, setChosen] = useState<WindowName>("day");
  const { signed, tone } = flowFormat(market);
  const active = windows[chosen];
  const scale = barScale([...active.bought, ...active.sold].map((deal) => Math.abs(deal.net)));

  const side = (title: string, rows: Deal[], empty: string) => (
    <div className="panel p-4 sm:p-5">
      <h3 className="text-sm font-semibold">{title}</h3>
      {rows.length ? (
        <ol className="mt-2 divide-y divide-border/60">
          {rows.map((deal) => (
            <li key={deal.symbol} className="py-2.5">
              <div className="flex items-center gap-3">
                <StockIdentity symbol={deal.symbol} company={deal.company} emphasis="company" className="min-w-0 flex-1" />
                <span className="tabular shrink-0 text-right text-xs">
                  <span className={cn("block font-mono font-semibold", tone(deal.net))}>{signed(deal.net)}</span>
                  {deal.deals ? (
                    <span className="text-muted-foreground">
                      {deal.deals} {deal.deals === 1 ? "deal" : "deals"}
                    </span>
                  ) : null}
                </span>
              </div>
              <Bar value={Math.abs(deal.net)} scale={scale} tone={deal.net >= 0 ? "positive" : "negative"} className="mt-1.5" />
            </li>
          ))}
        </ol>
      ) : (
        <p className="mt-3 text-sm text-muted-foreground">{empty}</p>
      )}
    </div>
  );

  return (
    <section aria-labelledby="foreign-deals-title" className="space-y-3">
      <div className="flex flex-wrap items-center justify-between gap-x-4 gap-y-2">
        <div className="flex min-w-0 flex-wrap items-baseline gap-x-3 gap-y-1">
          <h2 id="foreign-deals-title" className="text-lead font-semibold tracking-[-0.011em]">
            Largest foreign deals
          </h2>
          <p className="tabular text-xs text-muted-foreground">
            Bulk &amp; block{active.since ? ` · ${span(active.since, active.until)}` : ""}
          </p>
        </div>
        <SegmentedControl<WindowName> label="Deals period" value={chosen} onChange={setChosen} options={WINDOWS} />
      </div>
      <div className="grid grid-cols-1 gap-4 lg:grid-cols-2">
        {side("Net bought", active.bought, "No net foreign buying in bulk or block deals in this period.")}
        {side("Net sold", active.sold, "No net foreign selling in bulk or block deals in this period.")}
      </div>
    </section>
  );
}
