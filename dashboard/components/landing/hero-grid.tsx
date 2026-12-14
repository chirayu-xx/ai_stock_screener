"use client";

import { useEffect, useLayoutEffect, useRef, useState } from "react";
import type gsapType from "gsap";
import type { Flip as FlipPlugin } from "gsap/Flip";

import { useLandingMarket } from "@/components/landing/landing-market";
import { ScoreField } from "@/components/landing/score-field";
import { BLEND_LABEL, BLEND_WEIGHTS } from "@/lib/cupel-blend.mjs";
import { SCORE_FACTORS, formatWeights, mixShares } from "@/lib/custom-score.mjs";
import { formatScore } from "@/lib/format";
import { SAMPLE_MARKETS, STAGE_WORD, rankSample } from "@/lib/landing.mjs";
import { cn } from "@/lib/utils";

// gsap and Flip load after first paint (see the effect in HeroGrid); until then a change simply happens.
type Motion = { gsap: typeof gsapType; Flip: typeof FlipPlugin };

type MarketKey = keyof typeof SAMPLE_MARKETS;

const BLEND: Record<string, number> = BLEND_WEIGHTS;
// The measures the Blend weighs: the five blocks and the earnings call, the same six the app's builder opens with.
const FACTORS = SCORE_FACTORS.filter((factor) => factor.key in BLEND);
const MAX_WEIGHT = 50;
// Every weight of the Blend is a multiple of 5, so each slider can come back to it exactly.
const STEP = 5;

const head = "px-2 py-2.5 text-right font-medium sm:px-3";
const num = "px-2 py-2.5 text-right sm:px-3";

/**
 * Your score, working: six weights, opened on Cupel's Blend, and the rows they
 * rank (lib/landing.mjs rankSample, the app's own arithmetic). The companies and
 * their measures are invented and the caption says so; the order is the
 * visitor's, and no rating of ours is drawn.
 */
export function HeroGrid() {
  const { market, setMarket } = useLandingMarket();
  const [weights, setWeights] = useState(BLEND);
  const sample = SAMPLE_MARKETS[market];
  const rows = rankSample(market, weights);
  const shares = new Map(mixShares(weights, FACTORS).map((entry) => [entry.key, entry.share]));
  const onBlend = formatWeights(weights) === formatWeights(BLEND);

  const body = useRef<HTMLTableSectionElement>(null);
  const motion = useRef<Motion | null>(null);
  useEffect(() => {
    let live = true;
    Promise.all([import("gsap"), import("gsap/Flip")]).then(([g, f]) => {
      if (!live) return;
      g.default.registerPlugin(f.Flip);
      motion.current = { gsap: g.default, Flip: f.Flip };
    });
    return () => {
      live = false;
    };
  }, []);
  // What the next layout effect should play: rows sliding to their new places (a weight) or arriving fresh (market switch).
  const pending = useRef<{ kind: "flip"; state: ReturnType<typeof FlipPlugin.getState> } | { kind: "arrive" } | null>(null);

  const change = (kind: "flip" | "arrive", update: () => void) => {
    const reduced = window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!reduced && body.current && motion.current) {
      const trs = body.current.querySelectorAll("tr");
      if (kind === "flip") {
        pending.current = { kind, state: motion.current.Flip.getState(trs) };
        // A drag changes the order again mid-slide: start from where the rows are seen, and end the old slide.
        motion.current.Flip.killFlipsOf(trs, true);
      } else pending.current = { kind };
    }
    update();
  };

  useLayoutEffect(() => {
    const todo = pending.current;
    pending.current = null;
    if (!todo || !body.current || !motion.current) return;
    const { gsap, Flip } = motion.current;
    const trs = body.current.querySelectorAll("tr");
    if (todo.kind === "flip") Flip.from(todo.state, { targets: trs, duration: 0.55, ease: "expo.out" });
    else gsap.from(trs, { opacity: 0, y: 12, duration: 0.5, ease: "expo.out", stagger: 0.05, clearProps: "transform,opacity" });
  }, [market, weights]);

  return (
    <div className="relative">
    {/* The whole market behind the copy, standing on the grid and ranked by the same weights. */}
    <ScoreField weights={weights} onScroll={false} className="bottom-full left-1/2 h-44 w-screen -translate-x-1/2 sm:h-80 lg:h-[26rem]" />
    <figure className="panel overflow-hidden">
      <div className="flex flex-wrap items-center justify-between gap-2 border-b p-3">
        <div role="group" aria-label="Sample market" className="flex gap-1 rounded-md bg-(--glass) p-0.5">
          {(Object.keys(SAMPLE_MARKETS) as MarketKey[]).map((key) => (
            <button
              key={key}
              type="button"
              aria-pressed={market === key}
              onClick={() => market !== key && change("arrive", () => setMarket(key))}
              className={cn(
                "h-8 rounded px-3 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                market === key ? "bg-(--lens) text-foreground shadow-(--lens-shadow)" : "text-muted-foreground hover:text-foreground",
              )}
            >
              {SAMPLE_MARKETS[key].label}
            </button>
          ))}
        </div>
        <button
          type="button"
          aria-pressed={onBlend}
          onClick={() => !onBlend && change("flip", () => setWeights(BLEND))}
          className={cn(
            "inline-flex h-8 items-center rounded-md border px-3 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
            onBlend ? "border-brand bg-brand-soft text-brand" : "border-border text-muted-foreground hover:text-foreground",
          )}
        >
          {BLEND_LABEL}
        </button>
      </div>

      <div className="grid lg:grid-cols-[17rem_minmax(0,1fr)]">
        <div
          role="group"
          aria-label="How much each measure counts"
          className="grid grid-cols-2 gap-x-5 border-b px-3 pt-3 pb-1 sm:grid-cols-3 lg:grid-cols-1 lg:content-between lg:border-r lg:border-b-0 lg:px-4"
        >
          {FACTORS.map(({ key, label }) => {
            const share = shares.get(key) ?? 0;
            return (
              <div key={key}>
                <div className="flex items-baseline justify-between gap-2 text-sm">
                  <label htmlFor={`sample-${key}`} className="font-medium">{label}</label>
                  <span className="text-xs text-muted-foreground tabular-nums">{share}%</span>
                </div>
                <input
                  id={`sample-${key}`}
                  type="range"
                  min={0}
                  max={MAX_WEIGHT}
                  step={STEP}
                  value={weights[key] ?? 0}
                  aria-valuetext={`${share}% of your mix`}
                  onChange={(event) => {
                    const value = Number(event.target.value);
                    change("flip", () => setWeights((current) => ({ ...current, [key]: value })));
                  }}
                  className="score-range h-9 w-full"
                  style={{ "--fill": (weights[key] ?? 0) / MAX_WEIGHT } as React.CSSProperties}
                />
              </div>
            );
          })}
        </div>

        <div className="overflow-x-auto">
          <table className="w-full text-sm">
            <thead>
              <tr className="border-b text-left text-xs text-muted-foreground">
                <th scope="col" className="py-2.5 pl-3 font-medium"><span className="sr-only">Rank</span></th>
                <th scope="col" className="px-2 py-2.5 font-medium sm:px-3">Stock</th>
                <th scope="col" className={cn(head, "text-foreground")}>Your score</th>
                <th scope="col" className={cn(head, "hidden sm:table-cell")}>Price</th>
                <th scope="col" className={cn(head, "hidden sm:table-cell")}>1D</th>
                <th scope="col" className={cn(head, "hidden md:table-cell")}>Mkt cap</th>
                <th scope="col" className={cn(head, "hidden md:table-cell")}>P/E</th>
                <th scope="col" className={head}>Stage</th>
              </tr>
            </thead>
            <tbody ref={body} className="tabular-nums">
              {rows.map((row, at) => (
                <tr key={`${market}-${row.symbol}`} className="border-b bg-card transition-colors last:border-0 hover:bg-(--control)">
                  <td className="w-7 py-2.5 pl-3 text-xs text-muted-foreground">{at + 1}</td>
                  <td className="px-2 py-2.5 sm:px-3">
                    <span className="font-semibold">{row.symbol}</span>
                    <span className="block max-w-[9rem] truncate text-xs text-muted-foreground">{row.name}</span>
                  </td>
                  <td className={cn(num, "text-base font-semibold")}>{formatScore(row.score)}</td>
                  <td className={cn(num, "hidden sm:table-cell")}>{sample.money(row.price)}</td>
                  <td className={cn(num, "hidden sm:table-cell")}>
                    {row.day >= 0 ? "+" : "−"}
                    {Math.abs(row.day).toFixed(2)}%
                  </td>
                  <td className={cn(num, "hidden md:table-cell")}>{sample.cap(row.cap)}</td>
                  <td className={cn(num, "hidden md:table-cell")}>{row.pe === null ? "—" : row.pe.toFixed(1)}</td>
                  <td className={num}>
                    <span className="rounded bg-(--control) px-1.5 py-0.5 text-xs font-medium text-muted-foreground">
                      {STAGE_WORD[row.stage as 1 | 2 | 3 | 4]}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>
      <p className="sr-only" aria-live="polite">Order: {rows.map((row) => row.name).join(", ")}</p>
      <figcaption className="border-t px-3 py-2 text-xs text-muted-foreground">Invented companies and figures, not live data.</figcaption>
    </figure>
    </div>
  );
}
