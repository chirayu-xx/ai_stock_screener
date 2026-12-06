import { trendPoints } from "@/lib/home-watch.mjs";
import { cn } from "@/lib/utils";

const PAD = 2;

/**
 * A line with a soft fill under it that draws itself in once. Plain SVG: no
 * chart library in the page's bundle. The colour follows the direction of the
 * line, and the box it is given sets the size. `stretch` fills a positioned parent of any
 * shape at a constant line width, where scaling the viewBox would thicken the line.
 */
export function Sparkline({
  values,
  width = 120,
  height = 36,
  stretch = false,
  className,
}: {
  values: number[];
  width?: number;
  height?: number;
  stretch?: boolean;
  className?: string;
}) {
  const line = trendPoints(values, width, height - PAD * 2);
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
      viewBox={`0 0 ${width} ${height}`}
      aria-hidden
      preserveAspectRatio={stretch ? "none" : undefined}
      className={cn(stretch ? "absolute inset-0 h-full w-full animate-fade" : "block h-auto w-full", rising ? "text-positive" : "text-negative", className)}
    >
      <polygon points={`0,${height} ${shifted} ${width},${height}`} className="fill-current opacity-10" />
      <polyline
        points={shifted}
        fill="none"
        strokeWidth={1.75}
        strokeLinejoin="round"
        strokeLinecap="round"
        // A non-scaling stroke dashes in screen units, so the stretched line fades in instead of drawing.
        {...(stretch ? { vectorEffect: "non-scaling-stroke" } : { pathLength: 1, strokeDasharray: 1 })}
        className={cn("stroke-current", stretch ? null : "animate-draw")}
      />
    </svg>
  );
}
