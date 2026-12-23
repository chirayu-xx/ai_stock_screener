import { quadrantLabel, rotationDomain } from "@/lib/industries.mjs";
import { cn } from "@/lib/utils";

type Point = { d: string; quadrant: string; rs_ratio: number; rs_momentum: number };

const SIZE = 240;
const PAD = 16;
const CORNERS = [
  { quadrant: "improving", x: PAD + 6, y: PAD + 14, anchor: "start" },
  { quadrant: "leading", x: SIZE - PAD - 6, y: PAD + 14, anchor: "end" },
  { quadrant: "lagging", x: PAD + 6, y: SIZE - PAD - 8, anchor: "start" },
  { quadrant: "weakening", x: SIZE - PAD - 6, y: SIZE - PAD - 8, anchor: "end" },
] as const;
const TONE_FILL: Record<string, string> = { positive: "fill-positive", negative: "fill-negative", caution: "fill-caution" };

/**
 * One industry's relative rotation: RS-ratio across, RS-momentum up, both centred on
 * 100 (workers/industries.rotation), the last weeks as a trail ending at this week.
 */
export function RotationChart({ trail, name }: { trail: Point[]; name: string }) {
  const [low, high] = rotationDomain(trail);
  const scale = (value: number) => PAD + ((value - low) / (high - low)) * (SIZE - 2 * PAD);
  const x = (point: Point) => scale(point.rs_ratio);
  const y = (point: Point) => SIZE - scale(point.rs_momentum);
  const mid = scale(100);
  const last = trail.at(-1);
  const tone: string | null | undefined = last ? quadrantLabel(last.quadrant)?.tone : null;
  const summary = last
    ? `${name}: ${quadrantLabel(last.quadrant)?.label ?? ""}, RS-ratio ${last.rs_ratio}, RS-momentum ${last.rs_momentum}, over ${trail.length} weeks`
    : `${name}: no rotation yet`;

  return (
    <svg viewBox={`0 0 ${SIZE} ${SIZE}`} role="img" aria-label={summary} className="mx-auto block aspect-square w-full max-w-[22rem]">
      <rect x={mid} y={PAD} width={SIZE - PAD - mid} height={SIZE - 2 * PAD - (SIZE - PAD - mid)} className="fill-positive/[0.06]" />
      <rect x={PAD} y={SIZE - mid} width={mid - PAD} height={mid - PAD} className="fill-negative/[0.06]" />
      <rect x={PAD} y={PAD} width={SIZE - 2 * PAD} height={SIZE - 2 * PAD} rx={6} className="fill-none stroke-border" />
      <line x1={mid} x2={mid} y1={PAD} y2={SIZE - PAD} className="stroke-border" />
      <line x1={PAD} x2={SIZE - PAD} y1={SIZE - mid} y2={SIZE - mid} className="stroke-border" />
      {CORNERS.map((corner) => (
        <text
          key={corner.quadrant}
          x={corner.x}
          y={corner.y}
          textAnchor={corner.anchor}
          className={cn(
            "text-[9px]",
            last?.quadrant === corner.quadrant ? "fill-foreground font-medium" : "fill-muted-foreground",
          )}
        >
          {quadrantLabel(corner.quadrant)!.label}
        </text>
      ))}
      {trail.length > 1 ? (
        <polyline
          points={trail.map((point) => `${x(point)},${y(point)}`).join(" ")}
          className="fill-none stroke-muted-foreground"
          strokeWidth={1.25}
          strokeLinejoin="round"
          strokeLinecap="round"
        />
      ) : null}
      {trail.slice(0, -1).map((point, index) => (
        <circle
          key={point.d}
          cx={x(point)}
          cy={y(point)}
          r={2}
          className="fill-muted-foreground"
          opacity={0.35 + (0.5 * index) / Math.max(1, trail.length - 1)}
        />
      ))}
      {last ? (
        <circle cx={x(last)} cy={y(last)} r={5} className={cn("stroke-card", tone ? TONE_FILL[tone] : "fill-foreground")} strokeWidth={2} />
      ) : null}
    </svg>
  );
}
