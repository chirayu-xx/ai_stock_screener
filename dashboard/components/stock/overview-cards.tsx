import { ListChevronsUpDown } from "lucide-react";

import { PanelSheet } from "@/components/panel-sheet";
import { CallOutlook } from "@/components/stock/call-outlook";
import { CallTabs } from "@/components/stock/call-tabs";
import { ReadCallAction } from "@/components/stock/earnings-calls";
import type { ExpectationsData } from "@/components/stock/expectations-gap";
import { Panel } from "@/components/stock/field-list";
import { Button } from "@/components/ui/button";
import { SheetTrigger } from "@/components/ui/sheet";
import { callOutlook, followThrough } from "@/lib/call-outlook.mjs";
import { previousCallLabels } from "@/lib/concalls.mjs";
import { formatDate, formatMoney, formatPercent, formatScore, MISSING } from "@/lib/format";
import type { Market } from "@/lib/markets";
import { dialPoint, leadingPoints, stageRibbon } from "@/lib/overview-cards.mjs";
import { STAGES, type SnapshotRow } from "@/lib/types";
import { cn } from "@/lib/utils";

const TEXT_TONE: Record<string, string> = {
  positive: "text-positive",
  negative: "text-negative",
  caution: "text-caution",
  neutral: "text-foreground",
  muted: "text-muted-foreground",
};
const FILL_TONE: Record<string, string> = {
  positive: "fill-positive",
  negative: "fill-negative",
  caution: "fill-caution",
  neutral: "fill-foreground",
  muted: "fill-muted-foreground",
};

const stageOf = (value: string | null | undefined) => STAGES.find((stage) => stage.value === value);
const signTone = (value: number | null | undefined) =>
  value === null || value === undefined || value === 0 ? "" : value > 0 ? "text-positive" : "text-negative";

function Figure({ label, value, tone = "" }: { label: string; value: string; tone?: string }) {
  return (
    <div className="min-w-0">
      <dt className="truncate text-[11px] text-muted-foreground">{label}</dt>
      <dd className={cn("tabular mt-0.5 font-mono text-sm font-semibold", tone)}>{value}</dd>
    </div>
  );
}

type TrendRow = Pick<
  SnapshotRow,
  | "stage"
  | "stage_entry_date"
  | "stage2_entry_date"
  | "stage2_exit_date"
  | "return_since_stage_entry_pct"
  | "rs_rating"
  | "rs_rating_change_1m"
  | "price_to_ma150_pct"
  | "pct_from_52w_high"
>;

/** The year's stages as one ribbon, the current stage, and where the price stands. */
export function TrendCard({ row, asOf }: { row: TrendRow; asOf: string | null }) {
  const stage = stageOf(row.stage);
  const ribbon = stageRibbon(row, asOf);
  return (
    <Panel title="Trend">
      {stage ? (
        <>
          <div className="mt-3 flex flex-wrap items-baseline gap-x-2 gap-y-1">
            <span className={cn("font-mono text-lg font-semibold", TEXT_TONE[stage.tone])}>{stage.value}</span>
            {row.stage_entry_date ? (
              <span className="text-xs text-muted-foreground">since {formatDate(row.stage_entry_date)}</span>
            ) : null}
            {row.return_since_stage_entry_pct !== null && row.return_since_stage_entry_pct !== undefined ? (
              <span className={cn("tabular font-mono text-xs", signTone(row.return_since_stage_entry_pct))}>
                {formatPercent(row.return_since_stage_entry_pct, 1, true)}
              </span>
            ) : null}
          </div>
          <svg
            viewBox="0 0 400 22"
            preserveAspectRatio="none"
            className="mt-3 block h-[22px] w-full"
            role="img"
            aria-label={`Past year: ${ribbon.map((s) => s.stage).join(", then ") || stage.value}`}
          >
            <rect x="0" y="6" width="400" height="10" rx="3" className="fill-muted" />
            {ribbon.map((segment) => (
              <rect
                key={segment.stage + segment.start}
                x={segment.start * 400}
                y="6"
                width={Math.max(2, (segment.end - segment.start) * 400 - 2)}
                height="10"
                rx="3"
                className={FILL_TONE[stageOf(segment.stage)?.tone ?? "muted"]}
              />
            ))}
          </svg>
          <div className="relative h-4 text-[10px] text-muted-foreground">
            {ribbon.map((segment) => (
              <span
                key={segment.stage + segment.start}
                className={cn("absolute", TEXT_TONE[stageOf(segment.stage)?.tone ?? "muted"])}
                style={{ left: `${Math.min(segment.start * 100, 85)}%` }}
              >
                {stageOf(segment.stage)?.short}
              </span>
            ))}
            <span className="absolute right-0">1Y</span>
          </div>
          <dl className="mt-3 grid grid-cols-3 gap-3 border-t border-border/60 pt-3">
            <Figure
              label="RS rating"
              value={
                row.rs_rating === null || row.rs_rating === undefined
                  ? MISSING
                  : `${Math.round(row.rs_rating)}${
                      row.rs_rating_change_1m === null || row.rs_rating_change_1m === undefined
                        ? ""
                        : ` (${row.rs_rating_change_1m >= 0 ? "+" : ""}${Math.round(row.rs_rating_change_1m)})`
                    }`
              }
            />
            <Figure label="vs 150 DMA" value={formatPercent(row.price_to_ma150_pct, 1, true)} tone={signTone(row.price_to_ma150_pct)} />
            <Figure label="From 52W high" value={formatPercent(row.pct_from_52w_high, 1, true)} />
          </dl>
        </>
      ) : (
        <p className="mt-3 text-sm text-muted-foreground">No stage yet: under 221 sessions of prices.</p>
      )}
    </Panel>
  );
}

type CallPanel = Parameters<typeof CallOutlook>[0] & { kind: "earnings" | "investor" };

const DIAL = 46;

/**
 * The latest call as a dial (outlook 0-100, the run's median call ticked), the statements that
 * moved it most, and whether it held to the previous call; the full breakdown, with management's
 * words, one click down.
 */
export function CallCard({ symbol, panels }: { symbol: string; panels: CallPanel[] }) {
  const main = panels[0];
  const outlook = main ? callOutlook(main.payload) : null;
  if (!main || !outlook) return null;
  const kept = followThrough(outlook.previous, previousCallLabels(main.kind).against);
  const end = dialPoint(outlook.score, DIAL);
  // The arc's colour says whether the call was above or below the run's median call.
  const tone = outlook.median === null ? "stroke-foreground" : outlook.score >= outlook.median ? "stroke-positive" : "stroke-caution";
  return (
    <Panel title="Latest call" className="relative">
      <p className="mt-0.5 text-[11px] text-muted-foreground">
        {main.kind === "investor" ? "Investor call" : "Earnings call"}
        {outlook.callDate ? ` · ${formatDate(outlook.callDate)}` : ""}
        {main.pending ? <span className="text-caution"> · Not yet scored</span> : null}
      </p>
      <div className="mt-3 flex items-center gap-4">
        <svg
          viewBox="-56 -56 112 62"
          className="w-32 shrink-0"
          role="img"
          aria-label={`Outlook ${formatScore(outlook.score)} of 100${outlook.median === null ? "" : `, median call ${formatScore(outlook.median)}`}`}
        >
          <path d={`M ${-DIAL} 0 A ${DIAL} ${DIAL} 0 0 1 ${DIAL} 0`} className="fill-none stroke-muted" strokeWidth="9" strokeLinecap="round" />
          <path d={`M ${-DIAL} 0 A ${DIAL} ${DIAL} 0 0 1 ${end.x} ${end.y}`} className={cn("fill-none", tone)} strokeWidth="9" strokeLinecap="round" />
          <text y="-6" textAnchor="middle" className="tabular fill-foreground font-mono text-[20px] font-semibold">
            {formatScore(outlook.score)}
          </text>
        </svg>
        <ul className="min-w-0 space-y-1.5">
          {leadingPoints(outlook.points).map((item: { reason: string; points: number }) => (
            <li key={item.reason} className="flex items-center gap-2 text-xs">
              <span className={cn("size-1.5 shrink-0 rounded-full", item.points > 0 ? "bg-positive" : "bg-negative")} aria-hidden />
              <span className="min-w-0 truncate" title={item.reason}>
                {item.reason}
              </span>
            </li>
          ))}
        </ul>
      </div>
      {kept ? <p className={cn("mt-3 text-xs font-medium", TEXT_TONE[kept.tone] ?? "")}>{kept.label}</p> : null}
      {outlook.points.length ? (
        <PanelSheet
          title="Latest call"
          aside={<span className="text-xs text-muted-foreground">{outlook.callDate ? formatDate(outlook.callDate) : null}</span>}
          trigger={
            <SheetTrigger
              render={
                <Button
                  variant="ghost"
                  size="icon"
                  aria-label={`All ${outlook.points.length} items`}
                  title={`All ${outlook.points.length} items`}
                  className="touch-target absolute top-4 right-4 size-9 rounded-full bg-foreground/10 text-foreground ring-1 ring-border hover:bg-foreground/20 sm:top-5 sm:right-5"
                />
              }
            >
              <ListChevronsUpDown className="size-4" aria-hidden />
            </SheetTrigger>
          }
          actions={<ReadCallAction symbol={symbol} callDate={outlook.callDate} />}
        >
          {panels.length > 1 ? (
            <CallTabs panels={panels.map((panel) => ({ kind: panel.kind, body: <CallOutlook {...panel} bare listsOnly /> }))} />
          ) : (
            <CallOutlook {...main} bare listsOnly />
          )}
        </PanelSheet>
      ) : null}
    </Panel>
  );
}

/** Trailing to forward EPS as one arrow, with what the price assumes and what management guided. */
export function ExpectationsCard({ data, market }: { data: ExpectationsData; market: Market }) {
  const earnings = data.changePct !== null && data.trailingEps !== null && data.forwardEps !== null;
  const growth = data.impliedGrowthPct !== null;
  const guidance = Boolean(data.guidanceTransition);
  if (!earnings && !growth && !guidance && !data.warning) return null;
  const up = (data.changePct ?? 0) >= 0;
  return (
    <Panel title="Expectations">
      {data.warning ? <p className="mt-2 text-xs text-caution">{data.warning}</p> : null}
      {earnings ? (
        <div className="mt-3 flex items-center gap-3">
          <Figure label="Trailing EPS" value={formatMoney(data.trailingEps, market)} />
          <svg viewBox="0 0 60 12" className="h-3 min-w-8 flex-1" aria-hidden>
            <line x1="0" y1="6" x2="54" y2="6" className={up ? "stroke-positive" : "stroke-negative"} strokeWidth="1.5" />
            <path d="M 50 2 L 57 6 L 50 10" className={cn("fill-none", up ? "stroke-positive" : "stroke-negative")} strokeWidth="1.5" />
          </svg>
          <Figure label="Forward EPS" value={formatMoney(data.forwardEps, market)} tone={up ? "text-positive" : "text-negative"} />
          <span className={cn("tabular rounded-full bg-muted px-2 py-0.5 font-mono text-xs", up ? "text-positive" : "text-negative")}>
            {formatPercent(data.changePct, 1, true)}
          </span>
        </div>
      ) : null}
      {growth || guidance ? (
        <dl className="mt-3 grid grid-cols-2 gap-3 border-t border-border/60 pt-3">
          {growth ? (
            <Figure
              label="Growth priced in"
              value={`${data.impliedGrowthPct!.toFixed(1)}%`}
              tone={data.growthGapPct !== null && data.growthGapPct >= 0 ? "text-positive" : ""}
            />
          ) : null}
          {guidance ? (
            <Figure label="Guidance" value={data.guidanceTransition} tone={data.guidanceDowngraded ? "text-negative" : ""} />
          ) : null}
        </dl>
      ) : null}
    </Panel>
  );
}
