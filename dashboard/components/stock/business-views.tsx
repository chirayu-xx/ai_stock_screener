"use client";

import { useLayoutEffect, useMemo, useRef, useState } from "react";
import { ExternalLink } from "lucide-react";

import { DataTable } from "@/components/data-table";
import { PanelSheet } from "@/components/panel-sheet";
import { SegmentedControl } from "@/components/segmented-control";
import { Button } from "@/components/ui/button";
import { SheetClose } from "@/components/ui/sheet";
import { croreColumn, driversView, MISSING, MOST_BUTTONS, plansView, sourceOf } from "@/lib/business.mjs";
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

const TONE = { good: "text-positive", bad: "text-negative", none: "text-muted-foreground" } as const;

/** Latest period on the right, as in the statements: start scrolled there. */
function useScrolledRight(key: unknown) {
  const scroller = useRef<HTMLDivElement>(null);
  useLayoutEffect(() => {
    const el = scroller.current?.querySelector('[data-slot="table-container"]');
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
          {view.parts.length > MOST_BUTTONS ? (
            <select
              aria-label="Part of the company"
              value={view.part}
              onChange={(event) => setScope(event.target.value)}
              className="h-9 max-w-full rounded-md border bg-card px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:max-w-80"
            >
              {view.parts.map((part) => (
                <option key={part.value} value={part.value}>
                  {part.label}
                </option>
              ))}
            </select>
          ) : view.parts.length > 1 ? (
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
        <div ref={scroller}>
          <DataTable
            caption={`Drivers, ${view.parts.find((part) => part.value === view.part)?.label}`}
            rows={rows}
            rowKey={(row) => `${row.key}-${row.basis ?? ""}`}
            columns={[
              {
                id: "driver",
                label: "Driver",
                className: "min-w-[11rem] whitespace-nowrap",
                cell: (row) => (
                  <button
                    type="button"
                    onClick={() => setShown(row)}
                    aria-label={`${row.label}: where it was stated`}
                    className="-my-2 w-full py-2.5 text-left underline-offset-4 hover:underline focus-visible:outline-2 focus-visible:outline-ring"
                  >
                    {row.label}
                    {row.basis ? <span className="ml-1.5 text-xs font-normal text-muted-foreground">{row.basis}</span> : null}
                  </button>
                ),
              },
              ...view.columns.map((period, index) => ({
                id: period,
                label: period,
                numeric: true,
                className: "whitespace-nowrap",
                cell: (row: DriverRow) => (
                  <span
                    className={cn(
                      row.cells[index] === MISSING && "text-muted-foreground/50",
                      index === view.columns.length - 1 && row.cells[index] !== MISSING && "font-semibold",
                    )}
                  >
                    {row.cells[index]}
                  </span>
                ),
              })),
              {
                id: "yoy",
                label: "YoY",
                numeric: true,
                className: "whitespace-nowrap",
                cell: (row) => (
                  <span className={row.change ? TONE[row.change.tone] : "text-muted-foreground/50"}>{row.change?.text ?? MISSING}</span>
                ),
              },
            ]}
          />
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
                      {item.period ? <span className="text-xs text-muted-foreground">{item.period}</span> : null}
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
      <DataTable
        caption={`Segments, ${segments.period}, ₹ Cr`}
        rows={segments.rows.map((row, index) => ({ ...row, index }))}
        rowKey={(row) => `${row.name}-${row.index}`}
        columns={[
          {
            id: "segment",
            label: "Segment",
            className: "min-w-[11rem] max-w-[16rem]",
            cell: (row) => <span className="block truncate" title={row.name}>{row.name}</span>,
          },
          { id: "revenue", label: "Revenue", numeric: true, cell: (row) => <span className="font-semibold">{columns.revenue[row.index]}</span> },
          {
            id: "share",
            label: "Share",
            numeric: true,
            cell: (row) => (
              <span className="inline-flex items-center gap-2">
                <span aria-hidden className="h-1.5 w-12 overflow-hidden rounded-full bg-muted">
                  <span className="block h-full rounded-full bg-foreground/40" style={{ width: `${Math.min(100, row.share)}%` }} />
                </span>
                {pct(row.share)}
              </span>
            ),
          },
          { id: "result", label: "Result", numeric: true, cell: (row) => columns.profit[row.index] },
          { id: "margin", label: "Margin", numeric: true, cell: (row) => pct(row.margin) },
          { id: "capital", label: "Capital employed", numeric: true, cell: (row) => columns.capital[row.index] },
        ]}
      />
    </div>
  );
}
