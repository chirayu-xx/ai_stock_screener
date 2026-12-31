"use client";

import { useMemo, type ReactNode } from "react";
import { ChartNoAxesColumn } from "lucide-react";

import { Panel } from "@/components/stock/field-list";
import { useOpenStockTab } from "@/components/stock/stock-tabs";
import { useBusiness } from "@/components/stock/use-business";
import { businessCard } from "@/lib/business-card.mjs";
import type { Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

const TONE = { good: "text-positive", bad: "text-negative", none: "text-muted-foreground" } as const;

/** The company's own operating figures, what it plans for them and where its sales come from (NSE), from what the Financials tab's Drivers and
 * Segments read. Nothing is shown until there is something to say. */
export function BusinessCard({ symbol, market }: { symbol: string; market: Market }) {
  const { file, segments } = useBusiness(market, symbol);
  const openTab = useOpenStockTab();
  const card = useMemo(() => businessCard(file, segments), [file, segments]);
  if (!card) return null;
  return (
    <Drivers
      card={card}
      action={
        <button
          type="button"
          onClick={() => openTab?.("financials", { view: card.opens })}
          aria-label={`All ${card.title.toLowerCase()} of ${symbol}`}
          title={`All ${card.title.toLowerCase()}`}
          className="touch-target absolute top-4 right-4 grid size-9 place-items-center rounded-full bg-foreground/10 text-foreground ring-1 ring-border hover:bg-foreground/20 sm:top-5 sm:right-5"
        >
          <ChartNoAxesColumn className="size-4" aria-hidden />
        </button>
      }
    />
  );
}

/** The card as drawn, over figures already read; the landing page's example has no `action`. */
export function Drivers({ card, action }: { card: Omit<NonNullable<ReturnType<typeof businessCard>>, "opens">; action?: ReactNode }) {
  const [lead, ...others] = card.figures;
  return (
    <Panel title={card.title} className="relative">
      {action}
      {lead ? (
        <>
          <p className="tabular mt-3 flex flex-wrap items-baseline gap-x-2 text-lg font-semibold tracking-tight">
            {lead.text}
            {lead.change ? <span className={cn("text-sm font-medium", TONE[lead.change.tone])}>{lead.change.text}</span> : null}
          </p>
          <p className="mt-0.5 text-xs text-muted-foreground">{card.caption}</p>
        </>
      ) : null}
      {others.length ? (
        <dl className="mt-3 space-y-2 text-sm">
          {others.map((figure) => (
            <div key={figure.key} className="flex items-baseline justify-between gap-3">
              <dt className="min-w-0">{figure.label}</dt>
              <dd className="tabular shrink-0 text-right font-medium">
                {figure.text}
                {figure.change ? <span className={cn("ml-2", TONE[figure.change.tone])}>{figure.change.text}</span> : null}
              </dd>
            </div>
          ))}
        </dl>
      ) : null}
      {card.planned.length ? (
        <div className={cn("mt-4 text-sm", lead && "border-t border-border/60 pt-4")}>
          <p className="text-xs text-muted-foreground">Planned</p>
          <dl className="mt-2 space-y-2">
            {card.planned.map((plan) => (
              <div key={plan.key} className="flex items-baseline justify-between gap-3">
                <dt className="min-w-0">
                  {plan.name}
                  {plan.part ? <span className="line-clamp-1 text-xs text-muted-foreground" title={plan.part}>{plan.part}</span> : null}
                </dt>
                <dd className="tabular shrink-0 text-right font-medium">
                  {plan.text}
                  {plan.period ? <span className="block text-xs font-normal text-muted-foreground">{plan.period}</span> : null}
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}
      {card.segments.length ? (
        <div className={cn("mt-4 text-sm", (lead || card.planned.length > 0) && "border-t border-border/60 pt-4")}>
          <p className="flex items-baseline justify-between gap-3 text-xs text-muted-foreground">
            Sales by segment <span className="tabular">{card.period}</span>
          </p>
          <dl className="mt-2 space-y-2">
            {card.segments.map((segment) => (
              <div key={segment.name} className="flex items-center justify-between gap-3">
                <dt className="line-clamp-2 min-w-0" title={segment.name}>
                  {segment.name}
                </dt>
                <dd className="tabular flex shrink-0 items-center gap-2 font-medium">
                  <span aria-hidden className="h-1.5 w-12 overflow-hidden rounded-full bg-muted">
                    <span className="block h-full rounded-full bg-foreground/40" style={{ width: `${Math.min(100, segment.share)}%` }} />
                  </span>
                  <span className="w-9 text-right">{Math.round(segment.share)}%</span>
                </dd>
              </div>
            ))}
          </dl>
        </div>
      ) : null}
    </Panel>
  );
}
