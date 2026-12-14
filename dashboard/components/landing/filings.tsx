"use client";

import { useState } from "react";

import { SegmentedControl } from "@/components/segmented-control";
import { DIGEST_KINDS } from "@/lib/announcement-digest.mjs";
import { SAMPLE_FILING_SECTORS, sampleFilings } from "@/lib/landing.mjs";
import { cn } from "@/lib/utils";

// "All" adds the filings with no impact, which the sample has none of.
const KINDS = DIGEST_KINDS.filter((kind) => kind.value !== "all");

/** The Announcements page as a miniature: its own kind control and filter rule over invented filings. */
export function Filings() {
  const [kind, setKind] = useState("both");
  const [sector, setSector] = useState("");
  const rows = sampleFilings(kind, sector);

  return (
    <figure data-reveal>
      <div className="flex flex-wrap items-center gap-2">
        <SegmentedControl label="Kind of announcement" value={kind} onChange={setKind} options={KINDS} />
        <select
          aria-label="Sector"
          value={sector}
          onChange={(e) => setSector(e.target.value)}
          className="h-9 rounded-md border bg-card px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <option value="">All sectors</option>
          {SAMPLE_FILING_SECTORS.map((name) => <option key={name}>{name}</option>)}
        </select>
        <p aria-live="polite" className="sr-only">{rows.length} {rows.length === 1 ? "filing" : "filings"} shown</p>
      </div>
      <ul className="panel mt-3 divide-y">
        {rows.map((row) => (
          <li key={row.symbol} className="grid grid-cols-[minmax(0,1fr)_auto] items-center gap-x-6 gap-y-1.5 px-4 py-3 sm:grid-cols-[12rem_11rem_minmax(0,1fr)]">
            <p className="text-sm font-semibold">
              {row.company}
              <span className="block text-xs font-normal text-muted-foreground">{row.sector}</span>
            </p>
            <p>
              <span className={cn("rounded px-1.5 py-0.5 text-xs font-medium", row.tone === "positive" ? "bg-positive/10 text-positive" : "bg-negative/10 text-negative")}>
                {row.event}
              </span>
            </p>
            <p className="col-span-2 text-sm sm:col-span-1">{row.title}</p>
          </li>
        ))}
      </ul>
      <figcaption className="mt-2 text-xs text-muted-foreground">Invented companies and filings.</figcaption>
    </figure>
  );
}
