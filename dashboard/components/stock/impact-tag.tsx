import { ANNOUNCEMENT_IMPACTS } from "@/lib/announcements.mjs";
import { cn } from "@/lib/utils";

/** An announcement's impact as a word in its colour; a neutral one shows nothing. */
export function ImpactTag({ impact, className }: { impact: string | null; className?: string }) {
  const found = ANNOUNCEMENT_IMPACTS.find((item) => item.value === impact);
  if (!found) return className ? <span className={className} aria-hidden /> : null;
  return (
    <span className={cn("text-xs font-medium", found.direction > 0 ? "text-positive" : "text-negative", className)}>
      {found.label}
    </span>
  );
}
