import { LiveTicker } from "@/components/home/live-ticker";
import { PulseTiles } from "@/components/home/pulse-table";
import type { PulseIndex } from "@/lib/home-data";
import type { LiveMarket } from "@/lib/live-market";

/**
 * The market band: headline index levels with today's line and 1D, 1W and 1M
 * change, and the day's movers gliding beneath. The movers are the read the
 * Top movers card makes too.
 */
export function PulseCard({ indices, live }: { indices: PulseIndex[]; live: LiveMarket | null }) {
  if (!indices.length) return null;
  return (
    <section aria-label="Market pulse" className="panel flex animate-rise flex-col p-4 sm:p-5">
      <PulseTiles indices={indices} />
      <LiveTicker initial={live} />
    </section>
  );
}
