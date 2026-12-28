import { HomeCard, LoadError } from "@/components/home/home-card";
import { PulseTiles } from "@/components/home/pulse-table";
import type { PulseIndex } from "@/lib/home-data";

/** The headline indices: level, today's line and 1D, 1W and 1M change. The movers tape is its own strip (MarketTape). */
export function PulseCard({ indices, failed }: { indices: PulseIndex[]; failed: boolean }) {
  if (failed) return <HomeCard title="Indices"><LoadError what="Indices" /></HomeCard>;
  if (!indices.length) return null;
  return (
    <section aria-label="Market pulse" className="panel flex animate-rise flex-col p-4 sm:p-5">
      <PulseTiles indices={indices} />
    </section>
  );
}
