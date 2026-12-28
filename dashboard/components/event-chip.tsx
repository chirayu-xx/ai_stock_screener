import { cn } from "@/lib/utils";

const TONE = { positive: "bg-positive/10 text-positive", negative: "bg-negative/10 text-negative", none: "bg-muted text-muted-foreground" };

/** What a filing reports ("Order win", "CFO resigned"), tinted by its impact; no tint for none. */
export function EventChip({ tone, children }: { tone: string | null | undefined; children: React.ReactNode }) {
  return (
    <span className={cn("rounded px-1.5 py-0.5 text-xs font-medium", TONE[tone === "positive" || tone === "negative" ? tone : "none"])}>
      {children}
    </span>
  );
}
