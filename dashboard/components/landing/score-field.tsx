"use client";

import { fieldBars } from "@/lib/landing.mjs";
import { cn } from "@/lib/utils";

/**
 * The landing page's background: one invented company per bar, the rounded bar of
 * the brand mark, standing on whatever the field is placed above. Every section draws
 * the same companies in the order its subject puts them in; in the hero that order is
 * the visitor's weights. The sort itself is CSS (.score-field in app/globals.css), so
 * the bars are there without JS and still with reduced motion. Decorative: hidden from
 * screen readers, never in the way of a click.
 */
export function ScoreField({ shape = "ranked", weights, onScroll = true, className }: {
  shape?: "ranked" | "filings" | "measures" | "breadth";
  weights?: Record<string, number>;
  /** Sort as the section scrolls in; the hero, on screen at load, sorts once instead. */
  onScroll?: boolean;
  className?: string;
}) {
  const bars = fieldBars(shape, weights);
  return (
    <div
      aria-hidden
      data-scroll={onScroll || undefined}
      className={cn("score-field absolute -z-10", className)}
      style={{ "--n": bars.length } as React.CSSProperties}
    >
      {bars.map((bar, i) => (
        <span key={i} data-tone={bar.tone ?? undefined} style={{ "--from": +(i / bars.length).toFixed(4), "--x": bar.x, "--y": bar.y } as React.CSSProperties} />
      ))}
    </div>
  );
}
