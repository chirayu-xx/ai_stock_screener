"use client";

import { useState } from "react";
import Link from "next/link";
import { ChevronRight, ListFilter } from "lucide-react";

import { HomeCard, HomeCardSkeleton } from "@/components/home/home-card";
import { SegmentedControl } from "@/components/segmented-control";
import {
  ANNOUNCEMENT_IMPACTS,
  announcementScreenerQuery,
  eventLabel,
  homeAnnouncementState,
  homeAnnouncements,
  homeSections,
  impactTone,
} from "@/lib/announcements.mjs";
import { formatDate } from "@/lib/format";
import type { RecentAnnouncement } from "@/lib/announcement-reads";
import { marketPath, type Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

const IMPACTS = ANNOUNCEMENT_IMPACTS.map(({ value, short }) => ({ value, label: short }));
const NOTE_LINK =
  "inline-flex items-center gap-1 rounded font-medium hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

/**
 * The week's announcements of one kind (order wins and upgrades, or defaults and exits),
 * watched stocks first, each naming what happened and opening the stock's Announcements tab.
 * `rows` is undefined while read, null when the read failed (lib/announcements.mjs).
 */
export function AnnouncementsCard({
  market,
  rows,
  watched,
  className,
}: {
  market: Market;
  rows: RecentAnnouncement[] | null | undefined;
  watched: string[];
  className?: string;
}) {
  const [impact, setImpact] = useState("neg");
  if (market.code !== "NSE") return null;
  const state = homeAnnouncementState(rows);
  if (state === "loading") return <HomeCardSkeleton rows={4} className={className} />;
  const sections = homeSections(homeAnnouncements(rows ?? [], impact, watched), watched);
  const screener = `${marketPath(market.slug, "/screener")}?${announcementScreenerQuery(impact)}`;
  const page = `${marketPath(market.slug, "/announcements")}?kind=${impact}`;
  const kindLabel = IMPACTS.find((option) => option.value === impact)?.label ?? "";
  return (
    <HomeCard
      title="Announcements"
      className={className}
      note={
        state === "ready" ? (
          <span className="flex items-center gap-3">
            <Link
              prefetch={false}
              href={screener}
              aria-label={`Screen stocks with ${kindLabel.toLowerCase()}`}
              className={NOTE_LINK}
            >
              <ListFilter aria-hidden className="size-3.5" />
              Screener
            </Link>
            <span aria-hidden className="h-3 w-px bg-border" />
            <Link prefetch={false} href={page} aria-label={`All announcements: ${kindLabel}`} className={NOTE_LINK}>
              All
              <ChevronRight aria-hidden className="-mr-0.5 size-3.5" />
            </Link>
          </span>
        ) : null
      }
    >
      {state === "error" ? (
        <p role="alert" className="text-sm text-muted-foreground">
          Announcements could not be loaded. Reload the page to try again.
        </p>
      ) : (
        <>
          <SegmentedControl label="Announcement kind" value={impact} onChange={setImpact} options={IMPACTS} className="mb-3 self-start" />
          {sections.length ? (
            <div className="-mx-4 -mb-4 sm:-mx-5 sm:-mb-5">
              {sections.map((section) => (
                <section key={section.id} aria-label={section.label ?? undefined}>
                  {section.label ? (
                    <h3 className="border-t bg-muted/40 px-4 py-1 text-[11px] font-medium uppercase tracking-wide text-muted-foreground sm:px-5">
                      {section.label}
                    </h3>
                  ) : null}
                  <ul className="divide-y border-t">
                    {section.rows.map((row) => (
                      <li key={`${row.symbol}-${row.seq_id ?? row.url}`}>
                        <Link
                          href={marketPath(market.slug, `/stocks/${encodeURIComponent(row.symbol)}`) + "?tab=announcements"}
                          prefetch={false}
                          className="group block px-4 py-2 hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:px-5"
                        >
                          <span className="flex items-baseline gap-2">
                            <span className="shrink-0 font-mono text-xs font-medium underline-offset-2 group-hover:underline">{row.symbol}</span>
                            <span
                              className={cn(
                                "min-w-0 flex-1 truncate text-xs font-medium",
                                impactTone(row.direction) === "positive" && "text-positive",
                                impactTone(row.direction) === "negative" && "text-negative",
                              )}
                            >
                              {eventLabel(row)}
                            </span>
                            <span className="tabular shrink-0 font-mono text-[11px] text-muted-foreground">{formatDate(row.announced_at)}</span>
                          </span>
                          <span className="line-clamp-2 text-xs text-muted-foreground">{row.title}</span>
                        </Link>
                      </li>
                    ))}
                  </ul>
                </section>
              ))}
            </div>
          ) : (
            <p className="text-sm text-muted-foreground">None this week.</p>
          )}
        </>
      )}
    </HomeCard>
  );
}
