"use client";

import Link from "next/link";

import { useHomeIndices } from "@/components/home/use-home-indices";
import { levelText } from "@/components/indices/index-parts";
import { IndexSpark } from "@/components/indices/index-spark";
import { PercentChange } from "@/components/percent-change";
import { TickFlash } from "@/components/tick-flash";
import type { PulseIndex } from "@/lib/home-data";

/** The headline indices as one line each: the level, the Indices page's chart, and 1D over 1M. */
export function IndexRows({ indices }: { indices: PulseIndex[] }) {
  const { market, rows, open } = useHomeIndices(indices);
  return (
    <ul className="divide-y divide-border">
      {rows.map((row) => (
        <li key={row.name}>
          <Link
            prefetch={false}
            href={row.href}
            className="group flex items-center gap-4 py-2.5 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
          >
            <span className="w-28 shrink-0">
              <span className="block truncate text-xs font-medium text-muted-foreground group-hover:text-foreground">{row.name}</span>
              <TickFlash tick={row.tick} className="tabular text-lead">{levelText(row.level, market)}</TickFlash>
            </span>
            <IndexSpark index={row} range="1D" market={market} live={open} most={90} className="h-11 min-w-0 flex-1" />
            <span className="w-24 shrink-0 text-right text-[11px] text-muted-foreground">
              <span className="block">1D <PercentChange value={row.change} className="text-sm font-medium" /></span>
              <span className="block">1M <PercentChange value={row.month} /></span>
            </span>
          </Link>
        </li>
      ))}
    </ul>
  );
}
