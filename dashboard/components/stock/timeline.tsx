"use client";

import { Check, X } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { useMarket } from "@/components/market-provider";
import { PanelSheet } from "@/components/panel-sheet";
import { Chip } from "@/components/stock/earnings-calls";
import { Button } from "@/components/ui/button";
import { SheetClose } from "@/components/ui/sheet";
import { Skeleton } from "@/components/ui/skeleton";
import { readObject } from "@/lib/browser-objects";
import {
  axis,
  bar,
  dueText,
  figure,
  filterCounts,
  filterRows,
  history,
  proof,
  sections,
  slipText,
  STANDING,
  timelineRows,
} from "@/lib/commitments.mjs";
import { formatDate } from "@/lib/format";
import type { FinancialStatementsRow } from "@/lib/queries";
import { cn } from "@/lib/utils";

type Ledger = Parameters<typeof timelineRows>[0];
type Row = ReturnType<typeof timelineRows>[number];
type Scale = ReturnType<typeof axis>;
type Tone = "positive" | "negative" | "caution" | "neutral";

const TEXT: Record<Tone, string> = {
  positive: "text-positive",
  negative: "text-negative",
  caution: "text-caution",
  neutral: "text-muted-foreground",
};
const FILL: Record<Tone, string> = {
  positive: "bg-positive/25",
  negative: "bg-negative/25",
  caution: "bg-foreground/12",
  neutral: "bg-foreground/12",
};
// Time a promise took beyond its first date. The stripes say it without the colour.
const LATE = {
  backgroundImage:
    "repeating-linear-gradient(135deg, color-mix(in oklab, var(--caution) 60%, transparent) 0 3px, color-mix(in oklab, var(--caution) 14%, transparent) 3px 7px)",
};
const percent = (share: number) => `${(share * 100).toFixed(3)}%`;
// Label, axis, standing: one line from md up; on a phone the axis runs full width under the label.
const GRID = "grid grid-cols-[minmax(0,1fr)_auto] gap-x-4 md:grid-cols-[minmax(0,15rem)_minmax(0,1fr)_7.5rem] lg:grid-cols-[minmax(0,21rem)_minmax(0,1fr)_8rem]";
const TRACK = "max-md:col-span-2 max-md:row-start-2 md:col-start-2 md:row-start-1";

/**
 * The stock page's Timeline tab (NSE): what management promised on its earnings calls, in the order
 * it must be proved, each from the call that first said it to its due date, with the filed quarters
 * beside the few they can check. A promise opens to its own words, call by call.
 */
export function Timeline({
  symbol,
  financials,
  nextResult,
}: {
  symbol: string;
  financials: FinancialStatementsRow | null | undefined;
  /** The date the company gave for its next results, when it has. */
  nextResult: string | null | undefined;
}) {
  const market = useMarket();
  const [stored, setStored] = useState<{ rows: Ledger; call_dates: string[] } | null | undefined>(undefined);
  const [now] = useState(() => Date.now());

  useEffect(() => {
    let live = true;
    readObject<{ rows: Ledger; call_dates: string[] }>(market.code, "commitments", symbol).then((object) => {
      if (live) setStored(object);
    });
    return () => {
      live = false;
    };
  }, [market.code, symbol]);

  const income = financials?.statements?.quarterly?.income;
  const rows = useMemo(() => (stored ? timelineRows(stored.rows, stored.call_dates, income ?? null) : []), [stored, income]);
  const calls = useMemo(() => stored?.call_dates ?? [], [stored]);

  if (stored === undefined) return <Skeleton className="h-96 w-full" />;
  if (!rows.length) {
    return <p className="py-6 text-sm text-muted-foreground">No call of {symbol} has been read for promises yet.</p>;
  }
  return <PromiseBoard rows={rows} calls={calls} now={now} nextResult={nextResult} />;
}

const same = (text: string) => text;
/** How the board says a date: the app's financial quarters, unless a page for strangers says them its own way. */
export type BoardWords = Record<"period" | "due" | "quarter" | "year" | "section", (text: string) => string>;
const AS_WRITTEN: BoardWords = { period: same, due: same, quarter: same, year: same, section: same };

/** The board itself, over promises already read: the Timeline tab's and the landing page's example. */
export function PromiseBoard({
  rows,
  calls,
  now,
  today = "Today",
  nextResult,
  axisClassName = "sticky top-14 z-10 md:top-25 xl:top-14",
  words = AS_WRITTEN,
}: {
  rows: Row[];
  calls: string[];
  now: number;
  /** What the line at `now` is called. */
  today?: string;
  nextResult?: string | null;
  /** Where the years stay while the board scrolls; under the app's header, which is two rows from md to xl. */
  axisClassName?: string;
  words?: BoardWords;
}) {
  const [filter, setFilter] = useState<string | null>(null);
  const [openId, setOpenId] = useState<string | null>(null);
  // Kept while the sheet slides out, so it does not empty on the way.
  const [shown, setShown] = useState<Row | null>(null);
  // Measured on every promise, so a filter never moves the axis under the reader.
  const scale = useMemo(() => axis(rows, calls, now), [rows, calls, now]);

  const board = sections(filterRows(rows, filter), calls, now);
  const open = (row: Row) => {
    setShown(row);
    setOpenId(row.entry.id);
  };
  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center gap-1.5" role="group" aria-label="Filter promises">
        <Chip active={filter === null} onClick={() => setFilter(null)} label="All" count={rows.length} />
        {filterCounts(rows).map(({ key, label, count }) => (
          <Chip key={key} active={filter === key} onClick={() => setFilter(filter === key ? null : key)} label={label} count={count} />
        ))}
      </div>

      <Proofs rows={board.flatMap((section) => section.rows)} onOpen={open} />

      <div>
        <Axis scale={scale} now={now} today={today} className={axisClassName} words={words} />
        {board.map((section) => (
          <section key={section.key} aria-labelledby={`timeline-${section.key}`}>
            <div className={GRID}>
              <h3 id={`timeline-${section.key}`} className="flex items-baseline gap-2 pt-6 pb-2 text-sm font-semibold max-md:col-span-2">
                {words.section(section.title)}
                <span className="tabular font-normal text-muted-foreground">{section.rows.length}</span>
                {section.key === "next" && nextResult ? (
                  <span className="text-xs font-normal text-muted-foreground">Result {formatDate(nextResult)}</span>
                ) : null}
              </h3>
              <Lines scale={scale} now={now} className="max-md:hidden md:col-start-2" />
            </div>
            <ul>
              {section.rows.map((row) => (
                <li key={row.entry.id}>
                  <Promised
                    row={row}
                    calls={calls}
                    scale={scale}
                    now={now}
                    onOpen={open}
                    words={words}
                  />
                </li>
              ))}
            </ul>
          </section>
        ))}
      </div>

      <PanelSheet
        open={openId !== null}
        onOpenChange={(open) => setOpenId(open ? openId : null)}
        title="Promise"
        actions={<SheetClose render={<Button className="h-11 px-5" />}>Done</SheetClose>}
      >
        {shown ? <History row={shown} calls={calls} words={words} /> : null}
      </PanelSheet>
    </div>
  );
}

const GAUGE: Record<Tone, { fill: string; edge: string }> = {
  positive: { fill: "bg-positive/35", edge: "bg-positive" },
  negative: { fill: "bg-negative/35", edge: "bg-negative" },
  caution: { fill: "bg-caution/35", edge: "bg-caution" },
  neutral: { fill: "bg-foreground/20", edge: "bg-foreground/60" },
};

/** The promises the filings can already answer: the filed figure against the one given. */
function Proofs({ rows, onOpen }: { rows: Row[]; onOpen: (row: Row) => void }) {
  const proved = rows.flatMap((row) => {
    const shown = proof(row);
    return shown && row.filed ? [{ row, shown, period: row.filed.period }] : [];
  });
  if (!proved.length) return null;
  return (
    <ul className={cn("grid gap-x-8 gap-y-3 pb-2", proved.length > 1 && "lg:grid-cols-2")}>
      {proved.map(({ row, shown, period }) => (
        <li key={row.entry.id}>
          <button
            type="button"
            onClick={() => onOpen(row)}
            className="-mx-2 block w-[calc(100%+1rem)] cursor-pointer rounded-row p-2 text-left transition-colors hover:bg-foreground/5 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none"
          >
            <span className="block text-[13px] leading-snug text-muted-foreground">{row.entry.title}</span>
            <span className="tabular flex flex-wrap items-baseline gap-x-2.5 text-[13px] text-muted-foreground">
              <strong className="text-[2rem] leading-tight font-semibold tracking-tight text-foreground">{shown.value}</strong>
              <span>{period} filed</span>
              <span className={cn("ml-auto font-medium", TEXT[shown.tone as Tone])}>{shown.words}</span>
            </span>
            <span className="relative mt-2.5 block h-6 rounded-row bg-muted" aria-hidden>
              <span className={cn("absolute inset-y-0 left-0 rounded-l-row", GAUGE[shown.tone as Tone].fill)} style={{ width: percent(shown.reach) }} />
              <span className={cn("absolute inset-y-0 w-0.5 -translate-x-full", GAUGE[shown.tone as Tone].edge)} style={{ left: percent(shown.reach) }} />
              <span
                className="absolute -inset-y-1 rounded-[3px] bg-foreground/20 ring-1 ring-foreground/60 ring-inset"
                style={{ left: percent(shown.from), width: `max(3px, ${percent(shown.to - shown.from)})` }}
              />
            </span>
            {/* Under the promise, leaning inwards towards an end so that it never leaves the gauge. */}
            <span className="tabular mt-2 flex text-xs">
              <span style={{ flexGrow: (shown.from + shown.to) / 2 }} />
              <span className="whitespace-nowrap">Promised {figure(row.entry.value_low, row.entry.value_high, row.entry.unit)}</span>
              <span style={{ flexGrow: 1 - (shown.from + shown.to) / 2 }} />
            </span>
          </button>
        </li>
      ))}
    </ul>
  );
}

/** The years, this one by its quarters, and today. */
function Axis({ scale, now, today, className, words }: { scale: Scale; now: number; today: string; className: string; words: BoardWords }) {
  const years = scale.columns.filter((column, index) => column.group !== scale.columns[index - 1]?.group);
  return (
    <div className={cn(GRID, "bg-card", className)} aria-hidden>
      <div className="relative h-12 text-[11px] text-muted-foreground max-md:col-span-2 md:col-start-2">
        {years.map((column) => (
          <span key={column.group} className="absolute top-1.5 pl-1.5 font-medium text-foreground" style={{ left: percent(column.start) }}>
            {words.year(column.group)}
          </span>
        ))}
        {scale.columns.map((column) =>
          column.label ? (
            <span key={column.start} className="absolute top-6 pl-1.5" style={{ left: percent(column.start) }}>
              {words.quarter(column.label)}
            </span>
          ) : null,
        )}
        <span
          className="absolute bottom-0 -translate-x-1/2 translate-y-1/2 whitespace-nowrap rounded-full bg-foreground px-1.5 py-px text-[10px] leading-3.5 font-medium text-background"
          style={{ left: percent(scale.at(now)) }}
        >
          {today}
        </span>
      </div>
    </div>
  );
}

/** The columns' edges and today, drawn behind one row; stacked rows make them continuous. */
function Lines({ scale, now, className, children }: { scale: Scale; now: number; className?: string; children?: React.ReactNode }) {
  return (
    <div className={cn("relative self-stretch", className)} aria-hidden>
      {scale.columns.map((column) => (
        <span key={column.start} className="absolute inset-y-0 w-px bg-border/70" style={{ left: percent(column.start) }} />
      ))}
      <span className="absolute inset-y-0 w-px -translate-x-1/2 bg-foreground/60" style={{ left: percent(scale.at(now)) }} />
      {children}
    </div>
  );
}

function Promised({ row, calls, scale, now, onOpen, words }: { row: Row; calls: string[]; scale: Scale; now: number; onOpen: (row: Row) => void; words: BoardWords }) {
  const { entry } = row;
  const tone = row.tone as Tone;
  const { word } = STANDING[row.standing as keyof typeof STANDING];
  return (
    <button
      type="button"
      onClick={() => onOpen(row)}
      className={cn(
        GRID,
        "w-full cursor-pointer rounded-row text-left transition-colors hover:bg-foreground/5 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none max-md:pb-3",
      )}
    >
      <span className="min-w-0 self-center py-2 md:pl-2">
        <span className="line-clamp-2 text-[13px] leading-snug font-medium text-pretty">{entry.title}</span>
        <Moves row={row} />
      </span>

      <Lines scale={scale} now={now} className={cn(TRACK, "max-md:h-8")}>
        <Bar row={row} calls={calls} scale={scale} now={now} />
      </Lines>

      <span className="self-center py-2 text-right text-xs max-md:col-start-2 max-md:row-start-1 md:pr-2">
        <span className={cn("block font-medium whitespace-nowrap", tone === "neutral" ? "text-foreground" : TEXT[tone])}>{word}</span>
        <span className="tabular block text-muted-foreground">{words.due(dueText(entry) ?? "")}</span>
      </span>
      <span className="sr-only">Open what was said on each call</span>
    </button>
  );
}

/** How a promise's figure moved, call by call. */
function Moves({ row }: { row: Row }) {
  if (!row.trail.length) return null;
  return (
    <span className="tabular mt-0.5 block text-xs text-muted-foreground">
      {row.trail.slice(0, -1).join(" → ")} → <b className={cn("font-semibold", row.tone === "neutral" ? "text-foreground" : TEXT[row.tone as Tone])}>{row.trail.at(-1)}</b>
    </span>
  );
}

/** How far a bar starts before its first call, so that call's mark sits inside it. */
const LEAD = "0.625rem";

function Bar({ row, calls, scale, now }: { row: Row; calls: string[]; scale: Scale; now: number }) {
  const { entry } = row;
  const drawn = bar(row, calls, scale, now);
  const tone = row.tone as Tone;
  const end = drawn.late ?? drawn.to;
  const inside = (place: number) => (end > drawn.from ? (place - drawn.from) / (end - drawn.from) : 0);
  const along = (place: number) => `calc(${LEAD} + ${inside(place).toFixed(4)} * (100% - ${LEAD}))`;
  const said = figure(entry.value_low, entry.value_high, entry.unit);
  const Settled = row.standing === "kept" ? Check : row.standing === "dropped" ? X : null;
  return (
    <span
      className="absolute inset-y-0 my-auto h-7"
      style={{ left: `calc(${percent(drawn.from)} - ${LEAD})`, width: `max(1.25rem, calc(${percent(end - drawn.from)} + ${LEAD}))` }}
    >
      <span
        className={cn("absolute inset-0 overflow-hidden rounded-row", row.standing === "quiet" ? "bg-foreground/6" : FILL[tone])}
        style={drawn.open ? { maskImage: "linear-gradient(90deg, #000 40%, transparent)" } : undefined}
      >
        {drawn.late === null ? null : <span className="absolute inset-y-0 right-0 bg-card" style={{ left: along(drawn.to) }}><span className="absolute inset-0" style={LATE} /></span>}
      </span>
      {drawn.marks.map((mark) => (
        <span
          key={mark.call}
          title={`${formatDate(mark.call)}${mark.said ? "" : ": not mentioned"}`}
          className={cn(
            "absolute top-1/2 size-[7px] -translate-x-1/2 -translate-y-1/2 rounded-full",
            mark.said ? "bg-foreground" : "bg-card ring-1 ring-foreground/50 ring-inset",
          )}
          style={{ left: along(mark.at) }}
        />
      ))}
      {/* The figure, where it is due. The empty first item sends it to a second, hidden line when it does not fit. */}
      {said && !drawn.open ? (
        <span
          className="tabular absolute inset-y-0 right-1.5 flex flex-wrap justify-end overflow-hidden text-xs leading-7 font-semibold"
          style={{ left: `calc(${along(drawn.marks.at(-1)?.at ?? drawn.from)} + 0.5rem)` }}
        >
          <span className="h-7 w-0" />
          <span className={cn("h-7 whitespace-nowrap", drawn.late === null ? "" : "[text-shadow:0_0_3px_var(--card),0_0_3px_var(--card)]")}>{said}</span>
        </span>
      ) : null}
      {Settled ? <Settled className={cn("absolute top-1/2 left-full ml-1.5 size-4 -translate-y-1/2", TEXT[tone])} aria-hidden /> : null}
    </span>
  );
}

/** One promise call by call, newest first, in management's words. */
function History({ row, calls, words }: { row: Row; calls: string[]; words: BoardWords }) {
  const { entry } = row;
  const tone = row.tone as Tone;
  const moved = slipText(row.slip);
  return (
    <div className="space-y-5 py-5">
      <div className="space-y-2">
        <h3 className="text-lead font-semibold text-balance">{entry.title}</h3>
        <p className="flex flex-wrap gap-x-3 gap-y-1 text-xs text-muted-foreground">
          <span className={cn("font-medium", tone === "neutral" ? "text-foreground" : TEXT[tone])}>
            {STANDING[row.standing as keyof typeof STANDING].word}
          </span>
          <span>{words.due(dueText(entry) ?? "")}</span>
          {moved ? <span>{moved} than first said</span> : null}
        </p>
        {row.filed ? (
          <p className="flex items-baseline justify-between gap-3 rounded-row bg-muted px-4 py-3 text-sm">
            <span className="text-muted-foreground">Filed results, {row.filed.period}</span>
            <span className="tabular text-lead font-semibold">{proof(row)?.value}</span>
          </p>
        ) : null}
      </div>
      <ol className="space-y-5">
        {history(entry, calls).map(({ call, check }) => {
          const said = check ? figure(check.value_low, check.value_high, check.unit) : null;
          return (
            <li key={call} className="space-y-1.5 border-t border-border/70 pt-4">
              <p className="flex flex-wrap items-baseline gap-x-3 text-sm">
                <span className="font-semibold">{formatDate(call)}</span>
                {said ? <span className="tabular">{said}</span> : null}
                {check?.due ? <span className="text-xs text-muted-foreground">Due {words.period(check.due)}</span> : null}
              </p>
              {check?.quote ? (
                <blockquote className="text-sm leading-relaxed text-muted-foreground">&ldquo;{check.quote}&rdquo;</blockquote>
              ) : (
                <p className="text-sm text-muted-foreground">Not mentioned on this call</p>
              )}
            </li>
          );
        })}
      </ol>
    </div>
  );
}
