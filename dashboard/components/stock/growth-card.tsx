"use client";

import { ChartNoAxesGantt } from "lucide-react";
import { useEffect, useMemo, useState, type ReactNode } from "react";
import { Panel } from "@/components/stock/field-list";
import { useOpenStockTab } from "@/components/stock/stock-tabs";
import { TIMELINE_TAB, type Commitment } from "@/lib/commitments.mjs";
import { formatDate } from "@/lib/format";
import { changeText, growthCard, USUALLY } from "@/lib/growth-card.mjs";
import type { Market } from "@/lib/markets";
import { readObject } from "@/lib/browser-objects";
import { cn } from "@/lib/utils";

const TONE: Record<string, string> = { positive: "text-positive", negative: "text-negative", caution: "text-caution", neutral: "text-foreground" };

/** What the last call changed of a company's plants and launches, the one due next and whether it keeps its dates (NSE).
 * Read in the browser after the page is drawn, from the Timeline tab's own object; nothing is shown until there is something to say. */
export function GrowthCard({ symbol, market }: { symbol: string; market: Market }) {
  const [stored, setStored] = useState<{ rows: Commitment[]; call_dates: string[] } | null>(null);
  const [now] = useState(() => Date.now());
  const openTab = useOpenStockTab();
  useEffect(() => {
    let live = true;
    if (market.code === "NSE") {
      readObject<{ rows: Commitment[]; call_dates: string[] }>(market.code, "commitments", symbol).then((object) => {
        if (live) setStored(object ?? null);
      });
    }
    return () => {
      live = false;
    };
  }, [market.code, symbol]);
  const card = useMemo(() => (stored ? growthCard(stored.rows, stored.call_dates, now) : null), [stored, now]);
  if (!card) return null;
  return (
    <GrowthPlans
      card={card}
      action={
        <button
          type="button"
          onClick={() => openTab?.(TIMELINE_TAB)}
          aria-label={`All plans and promises of ${symbol}`}
          title="All plans"
          className="touch-target absolute top-4 right-4 grid size-9 place-items-center rounded-full bg-foreground/10 text-foreground ring-1 ring-border hover:bg-foreground/20 sm:top-5 sm:right-5"
        >
          <ChartNoAxesGantt className="size-4" aria-hidden />
        </button>
      }
    />
  );
}

/** The card as drawn, over plans already read; the landing page's example has no `action`. */
export function GrowthPlans({ card, action }: { card: NonNullable<ReturnType<typeof growthCard>>; action?: ReactNode }) {
  return (
    <Panel title="Growth plans" className="relative">
      {action}
      <p className="mt-3 text-lg font-semibold tracking-tight text-balance">
        {card.headline.map((part, n) => (
          <span key={part.text}>
            {n ? ", " : null}
            <span className={TONE[part.tone]}>{part.text}</span>
          </span>
        ))}
      </p>
      <p className="mt-0.5 text-xs text-muted-foreground">On the {formatDate(card.call)} call</p>
      {card.lines.length ? (
        <ul className="mt-3 space-y-2 text-sm">
          {card.lines.map((line) => (
            <li key={line.id} className="flex items-baseline justify-between gap-3">
              <span className="min-w-0">
                <span className="line-clamp-2" title={line.name}>
                  {line.name}
                </span>
                {line.detail ? <span className="tabular block text-xs text-muted-foreground">{line.detail}</span> : null}
              </span>
              <span className={cn("tabular shrink-0 font-medium", TONE[line.tone])}>{changeText(line)}</span>
            </li>
          ))}
        </ul>
      ) : null}
      <dl className="mt-4 space-y-3 border-t border-border/60 pt-4 text-sm">
        {card.next ? (
          <div className="flex items-baseline justify-between gap-4">
            <dt className="shrink-0 text-muted-foreground">Next due</dt>
            <dd className="min-w-0 text-right font-semibold">
              <span className="line-clamp-2">{card.next.name}</span>
              <span className="tabular block text-xs font-normal text-muted-foreground">
                {card.next.size ? `${card.next.size} · ` : null}
                {card.next.due}
              </span>
            </dd>
          </div>
        ) : null}
        {card.moved ? (
          <div className="flex items-baseline justify-between gap-4">
            <dt className="shrink-0 text-muted-foreground">Dates moved later</dt>
            <dd className="tabular text-right font-semibold">
              {card.moved.late} of {card.moved.of}
              <span className={cn("block text-xs font-medium", card.moved.tone === "neutral" ? "text-muted-foreground" : TONE[card.moved.tone])}>{USUALLY}</span>
            </dd>
          </div>
        ) : null}
      </dl>
    </Panel>
  );
}
