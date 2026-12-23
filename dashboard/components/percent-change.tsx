import { formatPercent } from "@/lib/format";
import { cn } from "@/lib/utils";

/** A percent change, green or red with its sign; "—" when there is none. */
export function PercentChange({ value, className }: { value: number | null; className?: string }) {
  return (
    <span className={cn("tabular", value === null ? "text-muted-foreground" : value >= 0 ? "text-positive" : "text-negative", className)}>
      {formatPercent(value, 2, true)}
    </span>
  );
}
