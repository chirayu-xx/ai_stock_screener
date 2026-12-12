"use client";

import { useState } from "react";
import Link from "next/link";

import { HomeCard } from "@/components/home/home-card";
import { SegmentedControl } from "@/components/segmented-control";
import { ANNOUNCEMENT_IMPACTS, categoryLabel, homeAnnouncements } from "@/lib/announcements.mjs";
import { formatDate } from "@/lib/format";
import type { HomeAnnouncement } from "@/lib/home-data";
import { marketPath, type Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

const IMPACTS = ANNOUNCEMENT_IMPACTS.map(({ value, label }) => ({ value, label }));

/** The market's latest positive or negative announcements, each opening the stock's Announcements tab. */
export function AnnouncementsCard({
  market,
  rows,
  watched,
  className,
}: {
  market: Market;
  rows: HomeAnnouncement[] | undefined;
  watched: string[];
  className?: string;
}) {
  const [impact, setImpact] = useState("pos");
  if (!rows?.length) return null;
  const shown = homeAnnouncements(rows, impact, watched);
  return (
    <HomeCard
      title="Announcements"
      className={className}
      note={<SegmentedControl label="Announcement impact" value={impact} onChange={setImpact} options={IMPACTS} />}
    >
      {shown.length ? (
        <ul className="-mx-4 -mb-4 divide-y border-t sm:-mx-5 sm:-mb-5">
          {shown.map((row) => (
            <li key={`${row.symbol}-${row.seq_id}`}>
              <Link
                href={marketPath(market.slug, `/stocks/${encodeURIComponent(row.symbol)}`) + "?tab=announcements"}
                prefetch={false}
                className="flex items-baseline gap-3 px-4 py-2 hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:px-5"
              >
                <span className={cn("w-24 shrink-0 truncate text-sm font-medium", watched.includes(row.symbol) && "font-semibold")}>
                  {row.symbol}
                </span>
                <span className="min-w-0 flex-1 truncate text-sm" title={row.summary || row.subject}>
                  <span className="text-muted-foreground">{categoryLabel(row.category)} · </span>
                  {row.summary || row.subject}
                </span>
                <span className="tabular shrink-0 text-xs text-muted-foreground">{formatDate(row.announced_at)}</span>
              </Link>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted-foreground">No {impact === "pos" ? "positive" : "negative"} announcements this week.</p>
      )}
    </HomeCard>
  );
}
