"use client";

import { ScrollFade } from "@/components/scroll-fade";
import { SegmentedControl } from "@/components/segmented-control";
import { formatPercent } from "@/lib/format";
import { LINE_RANGES, type LinePoint } from "@/lib/index-lines.mjs";
import type { Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

/** A change, green or red; "—" when the index is younger than the range. */
export function IndexChange({ value, className }: { value: number | null; className?: string }) {
  return (
    <span className={cn("tabular", value === null ? "text-muted-foreground" : value >= 0 ? "text-positive" : "text-negative", className)}>
      {formatPercent(value, 2, true)}
    </span>
  );
}

export const levelText = (value: number, market: Market) =>
  value.toLocaleString(market.locale, { minimumFractionDigits: 2, maximumFractionDigits: 2 });

/** When a point is from: the time of day on today's line, else the date. */
export const pointTime = (point: LinePoint, range: string, market: Market) =>
  range === "1D"
    ? new Date(point.t).toLocaleTimeString(market.locale, { hour: "2-digit", minute: "2-digit", hour12: false, timeZone: market.timezone })
    : new Date(point.t).toLocaleDateString("en-GB", { day: "numeric", month: "short", year: "numeric", timeZone: "UTC" });

export function RangeControl({ range, onChange, options = LINE_RANGES }: { range: string; onChange: (range: string) => void; options?: readonly string[] }) {
  return (
    <ScrollFade>
      <SegmentedControl label="Time range" value={range} onChange={onChange} options={options.map((value) => ({ value, label: value }))} />
    </ScrollFade>
  );
}
