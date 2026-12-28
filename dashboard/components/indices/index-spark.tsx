"use client";

import { useId, useMemo, useState } from "react";

import { levelText, pointTime } from "@/components/indices/index-parts";
import { PercentChange } from "@/components/percent-change";
import { lineGeometry, nearestPoint, thinned, type LinePoint } from "@/lib/index-lines.mjs";
import type { Market } from "@/lib/markets";
import type { BoardIndex } from "@/lib/use-index-board";
import { cn } from "@/lib/utils";

/**
 * One index's line, filling its box: green while it is above the level its change is measured
 * from (the ruled line) and red while below. Plain SVG at a constant line width with nothing
 * to measure, because the page draws some 120 at once. The pointer reads the day, level and
 * change under it, in a chip or, with `onPoint`, wherever the caller prints them.
 */
export function IndexSpark({
  index,
  range,
  market,
  live = false,
  most = 260,
  onPoint,
  className,
}: {
  index: Pick<BoardIndex, "points" | "base" | "domain" | "drawn">;
  range: string;
  market: Market;
  /** The last point is moving now: it beats, as on Home. */
  live?: boolean;
  /** The most points to draw: fewer in a small box. */
  most?: number;
  onPoint?: (point: LinePoint | null) => void;
  className?: string;
}) {
  const id = `spark-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const [point, setPoint] = useState<LinePoint | null>(null);
  const { points, base, domain, drawn } = index;
  const geometry = useMemo(() => lineGeometry(thinned(points, most), { base, domain }), [points, base, domain, most]);
  if (!geometry || !base) return <div className={className} />;

  const baseY = geometry.baseY!;
  const shown = point ?? points.at(-1)!;
  const [x, y] = [geometry.x(shown.t), geometry.y(shown.v)];
  const read = (next: LinePoint | null) => {
    setPoint(next);
    onPoint?.(next);
  };

  return (
    <div
      className={cn("relative", shown.v >= base ? "text-positive" : "text-negative", className)}
      style={{ touchAction: "pan-y" }}
      onPointerMove={(event) => {
        const box = event.currentTarget.getBoundingClientRect();
        read(nearestPoint(points, geometry, (event.clientX - box.left) / box.width));
      }}
      onPointerLeave={() => read(null)}
      onPointerCancel={() => read(null)}
    >
      <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden className="absolute inset-0 h-full w-full overflow-visible">
        <defs>
          <linearGradient id={`${id}-line`} gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="0" y2="100">
            <stop offset={`${baseY}%`} stopColor="var(--positive)" />
            <stop offset={`${baseY}%`} stopColor="var(--negative)" />
          </linearGradient>
          <linearGradient id={`${id}-fill`} gradientUnits="userSpaceOnUse" x1="0" x2="0" y1="0" y2="100">
            <stop offset="0%" stopColor="var(--positive)" stopOpacity={0.4} />
            <stop offset={`${baseY}%`} stopColor="var(--positive)" stopOpacity={0.05} />
            <stop offset={`${baseY}%`} stopColor="var(--negative)" stopOpacity={0.05} />
            <stop offset="100%" stopColor="var(--negative)" stopOpacity={0.4} />
          </linearGradient>
        </defs>
        <polygon points={`${geometry.x(points[0].t)},${baseY} ${geometry.line} ${geometry.last[0]},${baseY}`} fill={`url(#${id}-fill)`} />
        <line x1={0} x2={100} y1={baseY} y2={baseY} vectorEffect="non-scaling-stroke" className="stroke-border-strong" />
        <polyline
          points={geometry.line}
          fill="none"
          stroke={`url(#${id}-line)`}
          strokeWidth={1.5}
          strokeLinejoin="round"
          strokeLinecap="round"
          vectorEffect="non-scaling-stroke"
        />
        {point ? <line x1={x} x2={x} y1={0} y2={100} vectorEffect="non-scaling-stroke" className="stroke-foreground/40" /> : null}
      </svg>
      {drawn === range || point ? null : <span className="absolute top-0 left-1 text-[11px] leading-none text-muted-foreground">{drawn}</span>}
      {point || (live && drawn === range) ? (
        <span aria-hidden className="absolute size-1.5 -translate-x-1/2 -translate-y-1/2 rounded-full bg-current" style={{ left: `${x}%`, top: `${y}%` }}>
          {live && !point ? <span className="absolute inset-0 animate-heartbeat rounded-full bg-current" /> : null}
        </span>
      ) : null}
      {point && !onPoint ? (
        <span
          className="tabular pointer-events-none absolute bottom-full z-20 mb-1 flex gap-2 rounded-row border border-border bg-popover px-2 py-1 text-xs whitespace-nowrap text-foreground shadow-sm"
          style={x > 50 ? { right: `${100 - x}%` } : { left: `${x}%` }}
        >
          <span className="text-muted-foreground">{pointTime(point, drawn, market)}</span>
          {levelText(point.v, market)}
          <PercentChange value={(point.v / base - 1) * 100} />
        </span>
      ) : null}
    </div>
  );
}
