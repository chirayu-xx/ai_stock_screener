"use client";

import { ChevronRight } from "lucide-react";
import { useEffect, useState } from "react";

import { useMarket } from "@/components/market-provider";
import { SegmentedControl } from "@/components/segmented-control";
import { useOpenStockTab, useStockTabParams } from "@/components/stock/stock-tabs";
import { Button } from "@/components/ui/button";
import { SheetClose } from "@/components/ui/sheet";
import { readObject } from "@/lib/browser-objects";
import {
  CALLS_TAB,
  callMoves,
  dayLabel,
  headline,
  linkedCall,
  openCall,
  readableCall,
  topicCounts,
  topicThread,
  toneCounts,
} from "@/lib/call-highlights.mjs";
import { formatPercent } from "@/lib/format";
import { decodeSeries } from "@/lib/price-series.mjs";
import { cn } from "@/lib/utils";

type Highlight = { quote: string; caption: string; tag: string; tone?: "positive" | "negative" | "neutral" };
type CallRow = { call_date: string; result_at: string | null; highlights: Highlight[] };
type Point = { time: string; close: number };
type SeriesRow = Parameters<typeof decodeSeries>[0];

const toneText = (value: number | null) => (value === null ? "" : value >= 0 ? "text-positive" : "text-negative");
const signed = (value: number | null) => formatPercent(value, 1, true);

/**
 * The stock page's Earnings calls tab (NSE): the move since each call's result, the call's lead
 * statement, then the rest by topic, each opening to management's own words. Read in the browser
 * when the tab is first shown; a Concalls row's link (`?call=`) opens it on that call.
 */
export function EarningsCalls({ symbol }: { symbol: string }) {
  const market = useMarket();
  // A link's ?call= when the page loads; then whatever the Latest call sheet asks for.
  const [linked] = useState(() => (typeof window === "undefined" ? null : linkedCall(window.location.search)));
  const callDate = useStockTabParams().call ?? linked;
  const [rows, setRows] = useState<CallRow[] | null | undefined>(undefined);
  const [points, setPoints] = useState<Point[]>([]);
  // A pick holds only for the call the page was asked to open; a new ?call= starts over.
  const [picked, setPicked] = useState<{ call: string | null; at: number } | null>(null);
  const [scope, setScope] = useState<"call" | "all">("call");
  const [topic, setTopic] = useState<string | null>(null);

  useEffect(() => {
    let live = true;
    Promise.all([
      readObject<{ rows: CallRow[] }>(market.code, "call-highlights", symbol),
      readObject<{ sessions?: string }>(market.code, "price-calendar"),
      readObject<SeriesRow>(market.code, "price-series", symbol),
    ]).then(([object, calendar, series]) => {
      if (!live) return;
      const sessions = calendar?.sessions ? (JSON.parse(calendar.sessions) as string[]) : [];
      setPoints(series ? decodeSeries(series, sessions).points : []);
      setRows(object?.rows?.length ? object.rows : null);
    });
    return () => {
      live = false;
    };
  }, [market.code, symbol]);

  if (rows === undefined) return <p className="py-6 text-sm text-muted-foreground">Loading calls…</p>;
  const calls = rows ?? [];
  const at = picked && picked.call === callDate ? picked.at : openCall(calls, callDate);
  const call = calls[at];
  if (!call) return <p className="py-6 text-sm text-muted-foreground">No call of {symbol} has been read for highlights yet.</p>;
  const pick = (next: number) => {
    setPicked({ call: callDate, at: next });
    setTopic(null);
  };

  return (
    <div className="space-y-5">
      <CallPicker rows={calls} points={points} at={at} onPick={pick} />
      <CallBody
        rows={calls}
        call={call}
        points={points}
        scope={scope}
        onScope={(next) => {
          setScope(next);
          setTopic(null);
        }}
        topic={topic}
        onTopic={setTopic}
      />
    </div>
  );
}

/** The Latest call sheet's action: the same call in the Earnings calls tab, or Done where it has not been read. */
export function ReadCallAction({ symbol, callDate }: { symbol: string; callDate: string | null }) {
  const market = useMarket();
  const openTab = useOpenStockTab();
  const [rows, setRows] = useState<CallRow[] | null>(null);
  useEffect(() => {
    let live = true;
    if (market.code === "NSE") {
      readObject<{ rows: CallRow[] }>(market.code, "call-highlights", symbol).then((object) => {
        if (live) setRows(object?.rows ?? null);
      });
    }
    return () => {
      live = false;
    };
  }, [market.code, symbol]);
  const call = openTab ? readableCall(rows, callDate) : null;
  return (
    <SheetClose
      render={<Button className="h-11 px-5" />}
      onClick={call && openTab ? () => openTab(CALLS_TAB, { call }) : undefined}
    >
      {call ? "Read the call" : "Done"}
    </SheetClose>
  );
}

function CallPicker({ rows, points, at, onPick }: { rows: CallRow[]; points: Point[]; at: number; onPick: (at: number) => void }) {
  const key = headline(rows[at], callMoves(points, rows[at]));
  return (
    <div className="space-y-3">
      <div className="flex items-baseline gap-2">
        <span className={cn("tabular font-mono text-3xl font-bold tracking-tight", toneText(key.value))}>{signed(key.value)}</span>
        <span className="text-xs text-muted-foreground">{key.label}</span>
      </div>
      {rows.length > 1 ? (
        <SegmentedControl
          label="Call"
          value={String(at)}
          onChange={(value) => onPick(Number(value))}
          options={rows.slice(0, Math.max(4, at + 1)).map((row, index) => {
            const move = headline(row, callMoves(points, row)).value;
            return {
              value: String(index),
              label: (
                <span className="flex items-baseline gap-1.5">
                  {dayLabel(row.call_date)}
                  <span className={cn("tabular text-[11px]", toneText(move))}>{signed(move)}</span>
                </span>
              ),
            };
          })}
        />
      ) : null}
    </div>
  );
}

function CallBody({
  rows,
  call,
  points,
  scope,
  onScope,
  topic,
  onTopic,
}: {
  rows: CallRow[];
  call: CallRow;
  points: Point[];
  scope: "call" | "all";
  onScope: (scope: "call" | "all") => void;
  topic: string | null;
  onTopic: (topic: string | null) => void;
}) {
  const moves = callMoves(points, call);
  const tones = toneCounts(call.highlights);
  const [lead, ...rest] = call.highlights;
  const pool = scope === "call" ? rest : rows.flatMap((row) => row.highlights);
  const shown = rest.filter((item) => topic === null || item.tag === topic);

  return (
    <div className="space-y-6">
      <p className="flex flex-wrap gap-x-5 gap-y-1 text-xs text-muted-foreground">
        {call.result_at ? (
          <span>
            Result day{" "}
            <b className={cn("tabular font-semibold", toneText(moves.resultDay) || "text-foreground")}>{signed(moves.resultDay)}</b>
          </span>
        ) : null}
        <span>
          Call <b className="font-semibold text-foreground">{dayLabel(call.call_date)}</b>
        </span>
        <span>{call.highlights.length} highlights</span>
        {tones.positive || tones.negative ? (
          <span className="flex gap-2.5 font-medium">
            <span className="text-positive">{tones.positive} positive</span>
            <span className="text-negative">{tones.negative} negative</span>
          </span>
        ) : null}
      </p>

      {lead ? <LeadHighlight item={lead} /> : null}

      {pool.length ? (
        <section className="space-y-3">
          <div className="flex items-center justify-between gap-3">
            <h3 className="text-sm font-semibold">{scope === "call" ? "Also said" : "Every call"}</h3>
            {rows.length > 1 ? (
              <SegmentedControl
                label="Which calls"
                value={scope}
                onChange={onScope}
                options={[
                  { value: "call", label: "This call" },
                  { value: "all", label: "All calls" },
                ]}
              />
            ) : null}
          </div>
          <div className="flex flex-wrap gap-1.5" role="group" aria-label="Filter highlights by topic">
            <Chip active={topic === null} onClick={() => onTopic(null)} label="All" count={pool.length} />
            {topicCounts(pool).map(({ tag, count }) => (
              <Chip key={tag} active={topic === tag} onClick={() => onTopic(topic === tag ? null : tag)} label={tag} count={count} />
            ))}
          </div>
          {scope === "call" ? (
            <HighlightList items={shown} tagged={topic === null} />
          ) : (
            topicThread(rows, topic).map((row: CallRow) => (
              <div key={row.call_date} className="space-y-1.5">
                <h4 className="flex flex-wrap items-baseline gap-x-2 text-xs text-muted-foreground">
                  {dayLabel(row.call_date)} call
                  <ThreadMove points={points} row={row} />
                </h4>
                <HighlightList items={row.highlights} tagged={topic === null} />
              </div>
            ))
          )}
        </section>
      ) : null}
    </div>
  );
}

function ThreadMove({ points, row }: { points: Point[]; row: CallRow }) {
  const key = headline(row, callMoves(points, row));
  if (key.value === null) return null;
  return (
    <span className={cn("tabular font-medium", toneText(key.value))}>
      {signed(key.value)} <span className="font-normal text-muted-foreground">{key.label}</span>
    </span>
  );
}

/** A filter with its count; the Timeline tab's too. */
export function Chip({ active, onClick, label, count }: { active: boolean; onClick: () => void; label: string; count: number }) {
  return (
    <button
      type="button"
      aria-pressed={active}
      onClick={onClick}
      className={cn(
        "shrink-0 rounded-full px-3 py-1 text-xs whitespace-nowrap ring-1 ring-border transition-colors",
        active ? "bg-foreground/10 text-foreground" : "text-muted-foreground hover:text-foreground",
      )}
    >
      {label} <span className="tabular text-muted-foreground">{count}</span>
    </button>
  );
}

function ToneDot({ tone }: { tone?: Highlight["tone"] }) {
  const word = tone === "positive" ? "Positive: " : tone === "negative" ? "Negative: " : null;
  return (
    <>
      <span
        aria-hidden
        className={cn(
          "mr-2 mb-0.5 inline-block size-1.5 rounded-full align-middle",
          tone === "positive" ? "bg-positive" : tone === "negative" ? "bg-negative" : "bg-muted-foreground/40",
        )}
      />
      {word ? <span className="sr-only">{word}</span> : null}
    </>
  );
}

/** The statement a call leads with, and its words. */
export function LeadHighlight({ item }: { item: Highlight }) {
  return (
    <article className="space-y-2">
      <span className="text-xs text-muted-foreground">{item.tag}</span>
      <h3 className="text-lg leading-snug font-semibold tracking-tight text-balance">
        <ToneDot tone={item.tone} />
        {item.caption}
      </h3>
      <blockquote className="text-sm leading-relaxed text-muted-foreground">&ldquo;{item.quote}&rdquo;</blockquote>
    </article>
  );
}

/** A list's rows; `tagged` false when one topic is filtered, so no row repeats it. */
export function HighlightList({ items, tagged }: { items: Highlight[]; tagged: boolean }) {
  return (
    <ul className="divide-y divide-border/70 overflow-hidden rounded-lg ring-1 ring-border">
      {items.map((item, index) => (
        <li key={index}>
          <details className="group/item">
            <summary
              className={cn(
                "grid cursor-pointer grid-cols-[minmax(0,1fr)_auto] items-start gap-x-3 gap-y-0.5 px-3 py-2.5 text-sm marker:content-none hover:bg-foreground/5 focus-visible:ring-2 focus-visible:ring-ring focus-visible:outline-none [&::-webkit-details-marker]:hidden",
                tagged && "sm:grid-cols-[7rem_minmax(0,1fr)_auto]",
              )}
            >
              {tagged ? <span className="text-xs text-muted-foreground max-sm:col-span-2 sm:pt-0.5">{item.tag}</span> : null}
              <span className="min-w-0 break-words">
                <ToneDot tone={item.tone} />
                {item.caption}
              </span>
              <ChevronRight className="mt-0.5 size-3.5 text-muted-foreground transition-transform group-open/item:rotate-90" aria-hidden />
            </summary>
            <blockquote className={cn("px-3 pb-3 text-[13px] leading-relaxed text-muted-foreground", tagged && "sm:pl-[8.5rem]")}>
              &ldquo;{item.quote}&rdquo;
            </blockquote>
          </details>
        </li>
      ))}
    </ul>
  );
}
