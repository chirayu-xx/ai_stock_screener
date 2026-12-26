"use client";

import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ExternalLink } from "lucide-react";

import { PanelSheet } from "@/components/panel-sheet";
import { SegmentedControl } from "@/components/segmented-control";
import { Button } from "@/components/ui/button";
import { SheetClose } from "@/components/ui/sheet";
import { croreColumn, driversView, MISSING, plansView, sourceOf } from "@/lib/business.mjs";
import { formatDate } from "@/lib/format";
import { cn } from "@/lib/utils";

type Point = { period: string | null; figure: string; source: number; page: number | null; quote: string };
type BusinessFile = Parameters<typeof driversView>[0];
type DriverRow = {
  key: string;
  label: string;
  basis: string | null;
  cells: string[];
  point: Point | null;
  change: { text: string; tone: "good" | "bad" | "none" } | null;
};
type Choice = { value: string; label: string };
type Drivers = { parts: Choice[]; part: string; kinds: Choice[]; kind: string | null; columns: string[]; rows: DriverRow[] };
type Plans = { label: string; rows: { name: string; period: string | null; text: string }[] }[];
export type Segments = {
  period: string;
  basis: string;
  differs: boolean;
  rows: { name: string; revenue: number | null; share: number; profit: number | null; margin: number | null; capital: number | null }[];
};

const HEAD = "border-b border-border bg-[color-mix(in_oklab,var(--muted)_55%,var(--card))] px-4 py-2.5 text-xs whitespace-nowrap";
const CELL = "tabular border-b border-border/60 px-4 py-2.5 text-right whitespace-nowrap";
const HOVER = "transition-colors group-hover:bg-[color-mix(in_oklab,var(--muted)_40%,var(--card))]";
const TONE = { good: "text-positive", bad: "text-negative", none: "text-muted-foreground" } as const;

/** Latest period on the right, as in the statements: start scrolled there. */
function useScrolledRight(key: unknown) {
  const scroller = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = scroller.current;
    if (el) el.scrollLeft = el.scrollWidth;
  }, [key]);
  return scroller;
}

/** A company's operating figures (business/NSE/{SYMBOL}.json): one part of it, one length of period, each opening its source. */
export function DriversView({ file }: { file: BusinessFile }) {
  const [scope, setScope] = useState<string | null>(null);
  const [kind, setKind] = useState<string | null>(null);
  const [shown, setShown] = useState<DriverRow | null>(null);
  const view = useMemo(() => driversView(file, scope, kind) as Drivers, [file, scope, kind]);
  const plans = useMemo(() => plansView(file) as Plans, [file]);
  const scroller = useScrolledRight(view);
  const rows = view.rows;
  const source = shown?.point ? sourceOf(file, shown.point) : null;

  return (
    <div className="space-y-4">
      {view.parts.length > 1 || view.kinds.length > 1 ? (
        <div className="flex flex-wrap items-center gap-2">
          {view.parts.length > 1 ? (
            <div className="max-w-full overflow-x-auto overflow-y-hidden [scrollbar-width:none] [&::-webkit-scrollbar]:hidden">
              <SegmentedControl<string> label="Part of the company" value={view.part} onChange={setScope} options={view.parts} />
            </div>
          ) : null}
          {view.kinds.length > 1 ? (
            <SegmentedControl<string> label="Period" value={view.kind ?? ""} onChange={setKind} options={view.kinds} />
          ) : null}
        </div>
      ) : null}

      {rows.length ? (
        <div ref={scroller} className="overflow-x-auto rounded-row border border-(--panel-edge)">
          <table className="w-full min-w-max border-separate border-spacing-0 text-sm">
            <caption className="sr-only">Drivers, {view.parts.find((part) => part.value === view.part)?.label}</caption>
            <thead>
              <tr>
                <th scope="col" className={cn(HEAD, "sticky left-0 z-10 min-w-[11rem] text-left font-medium text-muted-foreground")}>
                  Driver
                </th>
                {view.columns.map((period, index) => (
                  <th
                    key={period}
                    scope="col"
                    className={cn(HEAD, "text-right", index === view.columns.length - 1 ? "font-semibold text-foreground" : "font-medium text-muted-foreground")}
                  >
                    {period}
                  </th>
                ))}
                <th scope="col" className={cn(HEAD, "text-right font-medium text-muted-foreground")}>
                  YoY
                </th>
              </tr>
            </thead>
            <tbody>
              {rows.map((row) => (
                <tr key={`${row.key}-${row.basis ?? ""}`} className="group">
                  <th scope="row" className={cn("sticky left-0 z-10 border-b border-border/60 bg-card p-0 text-left font-medium whitespace-nowrap", HOVER)}>
                    <button
                      type="button"
                      onClick={() => setShown(row)}
                      aria-label={`${row.label}: where it was stated`}
                      className="w-full px-4 py-2.5 text-left underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-ring"
                    >
                      {row.label}
                      {row.basis ? <span className="ml-1.5 text-xs font-normal text-muted-foreground">{row.basis}</span> : null}
                    </button>
                  </th>
                  {row.cells.map((text, index) => (
                    <td
                      key={view.columns[index]}
                      className={cn(
                        CELL,
                        HOVER,
                        text === MISSING && "text-muted-foreground/50",
                        index === row.cells.length - 1 && text !== MISSING && "font-semibold",
                      )}
                    >
                      {text}
                    </td>
                  ))}
                  <td className={cn(CELL, HOVER, "text-xs", row.change ? TONE[row.change.tone] : "text-muted-foreground/50")}>
                    {row.change?.text ?? MISSING}
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ) : null}

      {plans.length ? (
        <section aria-label="Planned" className="space-y-3">
          {plans.map((plan) => (
            <div key={plan.label}>
              <h4 className="mb-1.5 text-[11px] font-medium tracking-wider text-muted-foreground uppercase">{plan.label}</h4>
              <ul className="divide-y divide-border/60 rounded-row border border-(--panel-edge)">
                {plan.rows.map((item, index) => (
                  <li key={index} className="flex items-baseline justify-between gap-3 px-4 py-2 text-sm">
                    <span className="min-w-0 truncate">{item.name}</span>
                    <span className="flex shrink-0 items-baseline gap-3">
                      <span className="text-xs text-muted-foreground">{item.period ?? MISSING}</span>
                      <span className="tabular font-semibold">{item.text}</span>
                    </span>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </section>
      ) : null}

      <PanelSheet
        open={shown !== null}
        onOpenChange={(open) => !open && setShown(null)}
        title={shown?.label ?? "Driver"}
        actions={<SheetClose render={<Button className="h-11 px-5" />}>Done</SheetClose>}
      >
        {shown?.point ? (
          <div className="space-y-4 text-sm">
            <p>
              <span className="tabular text-lead font-semibold">{shown.cells.findLast((text) => text !== MISSING)}</span>
              <span className="ml-2 text-xs text-muted-foreground">{shown.point.period}</span>
            </p>
            {source ? (
              <p className="text-xs text-muted-foreground">
                {source.kind === "deck" ? "Investor presentation" : "Earnings call"} · {formatDate(source.filedOn)}
                {source.page ? ` · page ${source.page}` : ""}
              </p>
            ) : null}
            {shown.point.quote ? (
              <blockquote className="rounded-row bg-muted/40 px-3 py-2 text-sm">{shown.point.quote}</blockquote>
            ) : null}
            {source?.href ? (
              <a
                href={source.href}
                target="_blank"
                rel="noreferrer"
                className="inline-flex items-center gap-1.5 text-sm font-medium underline-offset-4 hover:underline"
              >
                Open the deck
                <ExternalLink className="size-3.5" aria-hidden />
              </a>
            ) : null}
          </div>
        ) : null}
      </PanelSheet>
    </div>
  );
}

/** The newest filing's segment table: revenue, its share, result, margin and capital employed. */
export function SegmentsView({ segments }: { segments: Segments }) {
  const columns = useMemo(
    () => ({
      revenue: croreColumn(segments.rows.map((row) => row.revenue)),
      profit: croreColumn(segments.rows.map((row) => row.profit)),
      capital: croreColumn(segments.rows.map((row) => row.capital)),
    }),
    [segments],
  );
  const pct = (value: number | null) => (value == null ? MISSING : `${value.toFixed(1)}%`);
  return (
    <div className="space-y-3">
      <p className="text-xs text-muted-foreground">
        <span className="font-medium text-foreground">{segments.period}</span> · {segments.basis}
        {segments.differs ? " · does not add up to filed revenue" : ""}
      </p>
      <div className="overflow-x-auto rounded-row border border-(--panel-edge)">
        <table className="w-full min-w-max border-separate border-spacing-0 text-sm">
          <caption className="sr-only">Segments, {segments.period}, ₹ Cr</caption>
          <thead>
            <tr>
              <th scope="col" className={cn(HEAD, "sticky left-0 z-10 min-w-[11rem] text-left font-medium text-muted-foreground")}>
                Segment
              </th>
              {["Revenue", "Share", "Result", "Margin", "Capital employed"].map((label) => (
                <th key={label} scope="col" className={cn(HEAD, "text-right font-medium text-muted-foreground")}>
                  {label}
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {segments.rows.map((row, index) => (
              <tr key={`${row.name}-${index}`} className="group">
                <th scope="row" className={cn("sticky left-0 z-10 max-w-[16rem] truncate border-b border-border/60 bg-card px-4 py-2.5 text-left font-medium", HOVER)} title={row.name}>
                  {row.name}
                </th>
                <td className={cn(CELL, HOVER, "font-semibold")}>{columns.revenue[index]}</td>
                <td className={cn(CELL, HOVER)}>
                  <span className="inline-flex items-center gap-2">
                    <span aria-hidden className="h-1.5 w-12 overflow-hidden rounded-full bg-muted">
                      <span className="block h-full rounded-full bg-foreground/40" style={{ width: `${Math.min(100, row.share)}%` }} />
                    </span>
                    {pct(row.share)}
                  </span>
                </td>
                <td className={cn(CELL, HOVER)}>{columns.profit[index]}</td>
                <td className={cn(CELL, HOVER)}>{pct(row.margin)}</td>
                <td className={cn(CELL, HOVER)}>{columns.capital[index]}</td>
              </tr>
            ))}
          </tbody>
        </table>
      </div>
    </div>
  );
}
