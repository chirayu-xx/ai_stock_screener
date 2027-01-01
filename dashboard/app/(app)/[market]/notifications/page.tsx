import Link from "next/link";
import type { Metadata } from "next";
import { ArrowLeft } from "lucide-react";

import { EventFilterBar } from "@/components/filters/event-filter-bar";
import { Reveal } from "@/components/motion";
import { EventRow } from "@/components/notifications/event-row";
import { MarkNotificationsSeen } from "@/components/notifications/mark-seen";
import { loadFeedFilters } from "@/lib/feed-filters";
import { marketFromSlug, marketPath } from "@/lib/markets";
import { getAlertEvents, getEvents, getSeenAt } from "@/lib/notifications";
import {
  EVENT_KINDS,
  MARKET_TIME_ZONE,
  eventTime,
  groupByDay,
  isUnread,
  newestFirst,
} from "@/lib/notifications.mjs";

export const metadata: Metadata = { title: "Notifications" };
export const dynamic = "force-dynamic";

const FEED_LIMIT = 200;

const FACETS = [{ param: "kind", label: "Kind", options: EVENT_KINDS }];

/**
 * Everything recorded for this market, newest first, grouped by the exchange's
 * calendar day.
 *
 * Scoped to the viewer's watchlists by default when they have any, for the
 * reason the bell is: in a results season the whole market is hundreds of
 * filings a day, and the reader asked about the companies they follow. The
 * whole market is one click away -- unticking the lists -- and opens above a
 * market-cap floor for the same reason. Every filter is in the URL, so a
 * filtered view can be bookmarked; see `lib/event-filters.mjs`.
 */
export default async function NotificationsPage({
  params,
  searchParams,
}: PageProps<"/[market]/notifications">) {
  const market = marketFromSlug((await params).market)!;
  const query = await searchParams;

  const [feed, seenAt] = await Promise.all([
    loadFeedFilters(market.code, query, { defaultScope: "watchlists", facets: FACETS }),
    getSeenAt(market.code),
  ]);

  const kinds = feed.filters.facets.kind;
  const [recorded, alerts] = await Promise.all([
    getEvents(market.code, { symbols: feed.symbols, kinds, limit: FEED_LIMIT }),
    getAlertEvents(market.code),
  ]);
  // The viewer's own alerts, whatever the feed covers; a kind picked by name is that kind alone.
  const own = kinds.length ? [] : alerts.filter((event) => !feed.symbols || feed.symbols.includes(event.symbol));
  const events = newestFirst([...own, ...recorded]) as typeof recorded;
  const timeZone = MARKET_TIME_ZONE[market.code];
  const base = marketPath(market.slug, "/notifications");
  const groups = groupByDay(events, timeZone);

  return (
    <div className="space-y-4 px-4 py-5 sm:px-6">
      <MarkNotificationsSeen market={market.code} />

      <div>
        <Link
          href={marketPath(market.slug, "/screener")}
          className="inline-flex items-center gap-1 rounded-md text-xs text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          <ArrowLeft className="size-3" aria-hidden />
          Back to screener
        </Link>
        <h1 className="mt-2 text-title font-semibold">Notifications</h1>
      </div>

      <EventFilterBar {...feed.bar} />

      {groups.length ? (
        <Reveal className="space-y-4">
          {groups.map((group) => (
            <section key={group.key} className="panel overflow-hidden">
              <h2 className="flex items-center gap-2 border-b px-4 py-3 text-base font-semibold tracking-[-0.011em]">
                {group.label}
                <span className="tabular ml-auto font-mono text-xs font-normal text-muted-foreground">
                  {group.events.length}
                </span>
              </h2>
              <ul className="divide-y">
                {group.events.map((event) => (
                  <li key={event.id}>
                    <EventRow
                      event={event}
                      market={market}
                      unread={isUnread(event, seenAt)}
                      time={eventTime(event.occurred_at, timeZone)}
                    />
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {recorded.length === FEED_LIMIT ? (
            <p className="text-center text-xs text-muted-foreground">
              Showing the latest {FEED_LIMIT}. Narrow the filters to see further back.
            </p>
          ) : null}
        </Reveal>
      ) : (
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">
            {feed.scoped
              ? "Nothing yet for the companies on your watchlists."
              : feed.isDefault
                ? "Nothing recorded yet."
                : "Nothing matches these filters."}
          </p>
          {feed.scoped || !feed.isDefault ? (
            <Link
              href={feed.scoped ? `${base}?${new URLSearchParams(feed.wholeMarket)}` : base}
              className="mt-3 inline-block rounded text-xs font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              {feed.scoped ? `Show all of ${market.label}` : "Clear filters"}
            </Link>
          ) : null}
        </div>
      )}
    </div>
  );
}
