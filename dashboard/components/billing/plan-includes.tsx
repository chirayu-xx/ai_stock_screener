import { ChartNoAxesColumn, ChartNoAxesGantt, ListChecks, MessageSquareQuote, RefreshCw, SlidersHorizontal, type LucideIcon } from "lucide-react";

import { PLAN_ALSO, PLAN_INCLUDES } from "@/lib/billing.mjs";

const ICON: Record<string, LucideIcon> = {
  promises: ListChecks,
  calls: MessageSquareQuote,
  plans: ChartNoAxesGantt,
  drivers: ChartNoAxesColumn,
  industries: RefreshCw,
  score: SlidersHorizontal,
};

const GROUPS = [
  { title: "India", items: PLAN_INCLUDES.filter((f) => f.markets.length === 1) },
  { title: "India and US", items: PLAN_INCLUDES.filter((f) => f.markets.length > 1) },
];

/** What the plan has that others do not, grouped by the markets it covers. */
export function PlanIncludes() {
  return (
    <div className="mt-8 grid gap-6 border-t pt-6 sm:grid-cols-[2fr_1fr] sm:gap-10">
      {GROUPS.map(({ title, items }) => (
        <section key={title}>
          <h3 className="text-sm font-semibold">{title}</h3>
          <ul className={items.length > 2 ? "mt-3 grid gap-x-6 gap-y-2.5 text-sm sm:grid-cols-2" : "mt-3 grid gap-y-2.5 text-sm"}>
            {items.map(({ key, label }) => {
              const Icon = ICON[key];
              return (
                <li key={key} className="flex items-center gap-2.5">
                  {Icon ? <Icon aria-hidden className="size-4 shrink-0 text-brand" /> : null}
                  {label}
                </li>
              );
            })}
          </ul>
        </section>
      ))}
      <p className="text-sm text-muted-foreground sm:col-span-2">{PLAN_ALSO}</p>
    </div>
  );
}
