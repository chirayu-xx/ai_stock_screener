import { formatPercent } from "@/lib/format";
import { moveTone } from "@/lib/home.mjs";
import { cn } from "@/lib/utils";

const TONE = { positive: "text-positive", negative: "text-negative" };

/**
 * A price move: signed, two decimals, coloured by direction. Every move on Home is this, so one
 * stock never reads -0.45% in one card and -0.4% in the next. The sign carries the direction too.
 */
export function Change({ value, className }: { value: number | null | undefined; className?: string }) {
  const tone = moveTone(value);
  return (
    <span className={cn("tabular", tone ? TONE[tone] : "text-muted-foreground", className)}>
      {formatPercent(value != null && !tone ? 0 : value, 2, true)}
    </span>
  );
}
