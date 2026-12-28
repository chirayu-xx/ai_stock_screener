import { useId } from "react";

import { trendPoints } from "@/lib/home-watch.mjs";
import { cn } from "@/lib/utils";

const PAD = 2;
const WIDTH = 120;
const HEIGHT = 36;

/**
 * A line with a soft fill, filling its positioned parent at a constant line width. Plain SVG: no
 * chart library in the page's bundle. The colour follows the direction of the line.
 */
export function Sparkline({ values }: { values: number[] }) {
  const id = `line-${useId().replace(/[^a-zA-Z0-9_-]/g, "")}`;
  const line = trendPoints(values, WIDTH, HEIGHT - PAD * 2);
  if (!line) return null;
  const shifted = line
    .split(" ")
    .map((pair: string) => {
      const [x, y] = pair.split(",");
      return `${x},${(Number(y) + PAD).toFixed(1)}`;
    })
    .join(" ");
  const rising = values.at(-1)! >= values[0];
  return (
    <svg
      viewBox={`0 0 ${WIDTH} ${HEIGHT}`}
      aria-hidden
      preserveAspectRatio="none"
      className={cn("absolute inset-0 h-full w-full animate-fade", rising ? "text-positive" : "text-negative")}
    >
      <defs>
        <linearGradient id={id} x1="0" x2="0" y1="0" y2="1">
          <stop offset="0%" stopColor="currentColor" stopOpacity={0.4} />
          <stop offset="100%" stopColor="currentColor" stopOpacity={0.05} />
        </linearGradient>
      </defs>
      <polygon points={`0,${HEIGHT} ${shifted} ${WIDTH},${HEIGHT}`} fill={`url(#${id})`} />
      <polyline
        points={shifted}
        fill="none"
        strokeWidth={1.5}
        strokeLinejoin="round"
        strokeLinecap="round"
        vectorEffect="non-scaling-stroke"
        className="stroke-current"
      />
    </svg>
  );
}
