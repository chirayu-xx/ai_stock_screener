"use client";

import { useState } from "react";
import Link from "next/link";
import { ListFilter } from "lucide-react";

import { EventChip } from "@/components/event-chip";
import { CARD_GROUP, CARD_LINK, HomeCard, HomeCardSkeleton, LoadError } from "@/components/home/home-card";
import { SegmentedControl } from "@/components/segmented-control";
import { StockIdentity } from "@/components/stock-identity";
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
          <Link prefetch={false} href={screener} aria-label={`Screen stocks with ${kindLabel.toLowerCase()}`} className={CARD_LINK}>
            <ListFilter aria-hidden className="size-3.5" />
            Screener
          </Link>
        ) : null
      }
      more={{ href: page, label: `All announcements: ${kindLabel}` }}
    >
      {state === "error" ? (
        <LoadError what="Announcements" />
      ) : (
        <>
          <SegmentedControl label="Announcement kind" value={impact} onChange={setImpact} options={IMPACTS} className="mb-3 self-start" />
          {sections.length ? (
            <div className="-mx-5 -mb-5 sm:-mx-6 sm:-mb-6">
              {sections.map((section) => (
                <section key={section.id} aria-label={section.label ?? undefined}>
                  {section.label ? (
                    <h3 className={cn(CARD_GROUP, "border-t bg-muted/40 px-5 py-1 sm:px-6")}>
                      {section.label}
                    </h3>
                  ) : null}
                  <ul className="divide-y border-t">
                    {section.rows.map((row) => (
                      <li key={`${row.symbol}-${row.seq_id ?? row.url}`}>
                        <Link
                          href={marketPath(market.slug, `/stocks/${encodeURIComponent(row.symbol)}`) + "?tab=announcements"}
                          prefetch={false}
                          className="group flex flex-wrap items-center gap-x-3 gap-y-1 px-5 py-2 hover:bg-muted/50 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring sm:flex-nowrap sm:px-6"
                        >
                          <StockIdentity symbol={row.symbol} link={false} className="min-w-0 flex-1 sm:w-56 sm:flex-none" />
                          <span className="tabular shrink-0 text-[11px] text-muted-foreground sm:order-last">{formatDate(row.announced_at)}</span>
                          <span className="min-w-0 basis-full pl-10 sm:flex-1 sm:basis-0 sm:pl-0">
                            <EventChip tone={impactTone(row.direction)}>{eventLabel(row)}</EventChip>
                            <span className="mt-1 line-clamp-2 text-xs text-muted-foreground">{row.title}</span>
                          </span>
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
