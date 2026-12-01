import { BreadthBody } from "@/components/home/breadth-body";
import type { BreadthNow } from "@/lib/home-data";

/** How much of the market is trending up: a headline pair from the Market page's breadth. */
export function BreadthCard({ now }: { now: BreadthNow | null }) {
  if (!now) return null;
  return (
    <section aria-label="Market breadth" className="panel flex h-full animate-rise flex-col p-4 sm:p-5">
      <h2 className="mb-3 text-sm font-semibold tracking-[-0.01em]">Breadth</h2>
      <BreadthBody now={now} />
    </section>
  );
}
