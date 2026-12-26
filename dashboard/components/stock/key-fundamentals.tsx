"use client";

import { useEffect, useState } from "react";
import { useShellViewer } from "@/components/browser-shell";
import { LiveRatio } from "@/components/live-quote";
import { BLEND_LABEL, BLEND_WEIGHTS } from "@/lib/cupel-blend.mjs";
import { MISSING, formatNumber, formatPercent, formatRatioAsPercent } from "@/lib/format";
import { metricHealth, wedgePath } from "@/lib/key-fundamentals.mjs";
import type { MarketCode } from "@/lib/markets";
import { runScores } from "@/lib/run-scores";
import { useStrictBlend } from "@/lib/strict-blend-reads";
import { blendFigures } from "@/lib/strict-blend.mjs";
import { STAGES } from "@/lib/types";
import { cn } from "@/lib/utils";

export type FactorSlice = {
  key: string;
  label: string;
  caption: string | null;
  percentile: number | null;
  coverage: number | null;
};

/** One scored input of a factor (lib/factor-inputs.mjs). */
export type FactorInput = { key: string; label: string; kind: string; value: number | null };

export type KeyMetric = {
  key: string;
  label: string;
  /** ratio, percent, signed, rating or text: see lib/key-fundamentals.mjs. */
  kind: string;
  value: number | string | null;
};

const CALL = "call";
const RADIUS = 104;
const INNER = 34;
const LABEL_RADIUS = 122;
const RINGS = [0.25, 0.5, 0.75, 1];

/**
 * Cupel's Blend for one stock: the screener's whole-run score, read in the browser after the page
 * draws (lib/run-scores.ts, shared with the screener). undefined while reading, null when absent.
 */
function useBlend(market: MarketCode, runDate: string, rowCount: number | null, symbol: string) {
  const admin = useShellViewer()?.role === "admin";
  const [blend, setBlend] = useState<number | null | undefined>(undefined);
  useEffect(() => {
    let live = true;
    runScores({ run_date: runDate, row_count: rowCount }, market, BLEND_WEIGHTS, admin).then((scores) => {
      if (live) setBlend(scores?.get(symbol) ?? null);
    });
    return () => {
      live = false;
    };
  }, [market, runDate, rowCount, symbol, admin]);
  return blend;
}

/**
 * The factor percentiles as a rose -- equal slices, each as long as its
 * percentile -- around Cupel's Blend, beside the inputs the selected factor is
 * scored on. A slice and its chip are one selection.
 */
export function FactorRose({
  factors: five,
  inputs,
  valueCapped,
  market,
  runDate,
  rowCount,
  symbol,
}: {
  factors: FactorSlice[];
  inputs: Record<string, FactorInput[]>;
  valueCapped: boolean;
  market: MarketCode;
  runDate: string;
  rowCount: number | null;
  symbol: string;
}) {
  const strict = useStrictBlend();
  const added = strict?.rows.get(symbol);
  // The Blend's largest part has no factor of its own, so on NSE the call is a sixth slice: the fifth place,
  // straight to the left, where a longer name would run out of the card.
  const factors: FactorSlice[] = market === "NSE"
    ? [...five.slice(0, -1), { key: CALL, label: "Call", caption: "Tone and outlook of the latest earnings call", percentile: added?.marks.call ?? null, coverage: null }, ...five.slice(-1)]
    : five;
  const [selected, setSelected] = useState(factors[0]?.key ?? "");
  const [hovered, setHovered] = useState<string | null>(null);
  const active = hovered ?? selected;
  const focus = factors.find((factor) => factor.key === selected) ?? factors[0];
  const blend = useBlend(market, runDate, rowCount, symbol);
  const figures = focus ? blendFigures(focus.key, added) : [];

  return (
    <div className="grid items-center gap-6 lg:grid-cols-[17rem_minmax(0,1fr)] lg:gap-10">
      <figure className="mx-auto w-full max-w-[17rem]">
        <svg
          viewBox="-150 -150 300 300"
          className="block w-full overflow-visible"
          role="img"
          aria-label={[
            `${BLEND_LABEL} ${blend == null ? "not available" : Math.round(blend)}`,
            ...factors.map((factor) => `${factor.label} ${factor.percentile === null ? "not available" : factor.key === CALL ? `${Math.round(factor.percentile)} of 100` : `ahead of ${Math.round(factor.percentile)}%`}`),
          ].join(", ")}
        >
          {factors.map((factor, index) => {
            const on = factor.key === active;
            const thin = factor.coverage !== null && factor.coverage < 0.5;
            const angle = ((index + 0.5) / factors.length) * 2 * Math.PI - Math.PI / 2;
            const x = LABEL_RADIUS * Math.cos(angle);
            const y = LABEL_RADIUS * Math.sin(angle);
            return (
              <g
                key={factor.key}
                className="cursor-pointer"
                onPointerEnter={() => setHovered(factor.key)}
                onPointerLeave={() => setHovered(null)}
                onClick={() => setSelected(factor.key)}
              >
                {/* The whole slice is the hit area, so a short one is still easy to point at. */}
                <path d={wedgePath(index, factors.length, 1, RADIUS, INNER)} className="fill-muted/40" />
                {factor.percentile !== null ? (
                  <path
                    d={wedgePath(index, factors.length, factor.percentile / 100, RADIUS, INNER)}
                    className={cn(
                      "transition-[fill-opacity] duration-200 ease-out motion-reduce:transition-none",
                      thin ? "fill-muted-foreground" : "fill-foreground",
                    )}
                    fillOpacity={on ? 0.92 : thin ? 0.22 : 0.32}
                  />
                ) : null}
                <text
                  x={x}
                  y={y}
                  textAnchor={Math.abs(x) < 8 ? "middle" : x > 0 ? "start" : "end"}
                  dominantBaseline={Math.abs(y) < 8 ? "middle" : y > 0 ? "hanging" : "auto"}
                  className={cn(
                    "text-[11px] transition-colors duration-200",
                    on ? "fill-foreground font-medium" : "fill-muted-foreground",
                  )}
                >
                  {factor.label}
                </text>
              </g>
            );
          })}
          {/* Quartile rings over the slices, cut in the panel's own colour, so a slice's length reads against them. */}
          <g className="pointer-events-none fill-none stroke-card">
            {RINGS.map((ring) => (
              <circle key={ring} r={INNER + (RADIUS - INNER) * ring} strokeWidth={ring === 1 ? 0 : 1.25} />
            ))}
          </g>
          {blend === undefined ? (
            <circle r={13} cy={-6} className="animate-pulse fill-muted motion-reduce:animate-none" />
          ) : (
            <text y={2} textAnchor="middle" className="tabular fill-foreground font-mono text-[24px] font-semibold">
              {blend === null ? MISSING : Math.round(blend)}
            </text>
          )}
          <text y={18} textAnchor="middle" className="fill-muted-foreground text-[8px] uppercase tracking-[0.1em]">
            Blend
          </text>
        </svg>
      </figure>

      <div className="min-w-0 space-y-4">
        <div className="flex flex-wrap gap-1.5" role="group" aria-label="Factor">
          {factors.map((factor) => {
            const on = factor.key === selected;
            return (
              <button
                key={factor.key}
                type="button"
                onClick={() => setSelected(factor.key)}
                onPointerEnter={() => setHovered(factor.key)}
                onPointerLeave={() => setHovered(null)}
                aria-pressed={on}
                title={factor.caption ?? undefined}
                className={cn(
                  "inline-flex items-baseline gap-1.5 rounded-full px-3 py-1 text-xs transition-colors duration-200 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                  on ? "bg-foreground text-background" : "bg-muted/60 text-muted-foreground hover:text-foreground",
                )}
              >
                {factor.label}
                <span className="tabular font-mono">{factor.percentile === null ? MISSING : Math.round(factor.percentile)}</span>
              </button>
            );
          })}
        </div>

        {focus ? (
          <div>
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h3 className="text-lead font-semibold tracking-[-0.011em]">{focus.label}</h3>
              <span className="tabular font-mono text-xs text-muted-foreground">
                {focus.percentile === null ? MISSING : focus.key === CALL ? `${strict?.weights.call}% of ${BLEND_LABEL}` : `Ahead of ${Math.round(focus.percentile)}%`}
              </span>
              {focus.key === "value" && valueCapped ? <span className="text-[11px] text-caution">Capped for quality</span> : null}
            </div>
            <dl className="mt-3 grid grid-cols-2 gap-1.5 sm:grid-cols-3 xl:grid-cols-4">
              {(inputs[focus.key] ?? []).map((input) => (
                <div key={input.key} className="rounded-row bg-muted/40 px-3 py-2.5">
                  <dt className="truncate text-[11px] text-muted-foreground" title={input.label}>
                    {input.label}
                  </dt>
                  <dd className={cn("tabular mt-0.5 font-mono text-[15px] font-semibold leading-tight", inputTone(input))}>
                    {inputText(input)}
                  </dd>
                </div>
              ))}
            </dl>
            {figures.length ? (
              <>
                {focus.key === CALL ? null : (
                  <h4 className="mt-4 text-[11px] uppercase tracking-wider text-muted-foreground">Also in {BLEND_LABEL}</h4>
                )}
                <dl className="mt-2 grid grid-cols-2 gap-1.5 sm:grid-cols-3 xl:grid-cols-4">
                  {figures.map((figure) => (
                    <div key={figure.key} className="rounded-row bg-muted/40 px-3 py-2.5" title={figure.mark === null ? undefined : `${figure.mark} of 100 in ${BLEND_LABEL}`}>
                      <dt className="truncate text-[11px] text-muted-foreground" title={figure.label}>
                        {figure.label}
                      </dt>
                      <dd className="tabular mt-0.5 font-mono text-[15px] font-semibold leading-tight">
                        {figure.text}
                        {figure.mark === null ? null : <span className="sr-only">, {figure.mark} of 100 in {BLEND_LABEL}</span>}
                      </dd>
                      {figure.mark === null ? null : (
                        <div className="mt-2 h-1 overflow-hidden rounded-full bg-muted" aria-hidden>
                          <div className="h-full rounded-full bg-brand" style={{ width: `${figure.mark}%` }} />
                        </div>
                      )}
                    </div>
                  ))}
                </dl>
              </>
            ) : null}
          </div>
        ) : null}
      </div>
    </div>
  );
}

/** The owner's eight key figures in one row of tiles. */
export function KeyMetricStrip({ metrics, live }: { metrics: KeyMetric[]; live: { symbol: string; barDate: string | null } }) {
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-row bg-border/60 sm:grid-cols-4 xl:grid-cols-8">
      {metrics.map((metric) => (
        <div key={metric.key} className="bg-card px-4 py-3">
          <dt className="text-[11px] text-muted-foreground">{metric.label}</dt>
          <dd className={cn("tabular mt-1 font-mono text-lg font-semibold leading-tight", metricTone(metric))}>
            {metric.key === "ev_ebitda" && typeof metric.value === "number" ? (
              <LiveRatio {...live} metric="ev_ebitda" close={metric.value} format="times1" />
            ) : (
              metricText(metric)
            )}
          </dd>
        </div>
      ))}
    </dl>
  );
}

function inputText({ kind, value }: FactorInput): string {
  if (value === null) return MISSING;
  if (kind === "ratio") return formatRatioAsPercent(value, 1);
  if (kind === "signed") return formatRatioAsPercent(value, 1, true);
  if (kind === "pct") return formatPercent(value, 1);
  if (kind === "pct_signed") return formatPercent(value, 1, true);
  if (kind === "times") return `${formatNumber(value, 2)}×`;
  return formatNumber(value, 2);
}

function inputTone({ kind, value }: FactorInput): string {
  if (value === null) return "text-muted-foreground";
  if ((kind === "signed" || kind === "pct_signed") && value !== 0) return value > 0 ? "text-positive" : "text-negative";
  return "";
}

function metricText(metric: KeyMetric): string {
  const { value, kind } = metric;
  if (value === null) return MISSING;
  if (typeof value === "string") return value;
  if (kind === "ratio") return `${formatNumber(value, 2)}×`;
  if (kind === "percent") return formatRatioAsPercent(value, 1);
  if (kind === "signed") return formatRatioAsPercent(value, 1, true);
  return String(Math.round(value));
}

function metricTone(metric: KeyMetric): string {
  if (metric.value === null) return "text-muted-foreground";
  const health = metricHealth(metric.key, metric.value);
  if (health) return health === "positive" ? "text-positive" : "text-negative";
  if (metric.key === "stage") {
    const stage = STAGES.find((s) => s.value === metric.value)?.tone;
    return stage === "positive" ? "text-positive" : stage === "negative" ? "text-negative" : stage === "caution" ? "text-caution" : "";
  }
  return "";
}
