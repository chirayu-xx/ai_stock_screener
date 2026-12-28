"use client";

import { PercentChange } from "@/components/percent-change";
import type { HomeSignal } from "@/components/home/use-home-signals";
import { StockIdentity } from "@/components/stock-identity";
import { useMarket } from "@/components/market-provider";
import { formatMoney } from "@/lib/format";
import { useLiveQuotes } from "@/lib/use-live-quotes";
import { cn } from "@/lib/utils";

/** Each stock that did something: its signals, the live price and the day's move. */
export function SignalsList({ rows, label }: { rows: HomeSignal[]; label: (signal: HomeSignal["signals"][number]) => string }) {
  const market = useMarket();
  const quote = useLiveQuotes(market.code, rows.map((row) => row.symbol));
  return (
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
                    {label(signal)}
                  </span>
                ))}
              </p>
            </div>
            <span className="tabular shrink-0 text-right text-sm">
              {live ? (
                <>
                  <span className="block">{formatMoney(live.price, market)}</span>
                  <PercentChange value={live.change_pct} className="text-xs" />
                </>
              ) : null}
            </span>
          </li>
        );
      })}
    </ul>
  );
}
