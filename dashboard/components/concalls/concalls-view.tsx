"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { ConcallRow } from "@/components/concalls/concall-row";
import { ConcallsSkeleton } from "@/components/concalls/concalls-skeleton";
import { PageTitle } from "@/components/page-title";
import { EventFilterBar } from "@/components/filters/event-filter-bar";
import { LiveSearch } from "@/components/filters/live-search";
import { useMarket } from "@/components/market-provider";
import { Reveal } from "@/components/motion";
import { UpcomingButton, UpcomingProvider } from "@/components/upcoming/upcoming-sheet";
import { NextConcallTile } from "@/components/upcoming/upcoming-tiles";
import { FACETS, FEED_LIMIT, loadConcalls, type ConcallsData } from "@/lib/concalls-data";
import { groupByCallDate } from "@/lib/concalls.mjs";
import { formatDate } from "@/lib/format";
import { marketToday } from "@/lib/home.mjs";
import { marketPath } from "@/lib/markets";
import { queryRecord } from "@/lib/results-page.mjs";
import { createClient } from "@/lib/supabase/client";
import { upcomingSummary } from "@/lib/upcoming.mjs";
import { useQueryPage } from "@/lib/use-query-page";

/**
 * Earnings and investor calls, newest first, grouped by the day each was held,
 * each labelled by its kind (`callKindLabel`).
 *
 * A call appears the evening it is held, read from the recording the company
 * files with the exchange, and says so. When the company files its own
 * transcript, days later, the same row reads from that and keeps its day.
 * What each row shows is what the screener already scores from: the tone of
 * the call and the outlook it stated.
 *
 * Filtered by the bar Notifications uses (`lib/event-filters.mjs`), but opens
 * on every call, with no market-cap floor (`floor: false`): every filter is in
 * the URL, the search included, so a result can be bookmarked.
 *
 * The US feed is S&P 500 calls from Alpha Vantage (workers/us_transcripts.py).
 */
export function ConcallsView() {
  const market = useMarket();
  const params = useSearchParams();
  // Calls are dated by the exchange's calendar.
  const { data, failed } = useQueryPage<ConcallsData>("concalls", params.toString(), (search, part) =>
    loadConcalls(createClient(), market, queryRecord(new URLSearchParams(search)), marketToday(market), part),
  );
  if (!data && failed) {
    return (
      <div className="px-4 py-5 sm:px-6">
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">Concalls could not be read. Reload the page to try again.</p>
        </div>
      </div>
    );
  }
  if (!data) return <ConcallsSkeleton />;

  const { calls, search, upcoming, today, logos } = data;
  const filtered = Boolean(search) || !data.isDefault;
  const next = upcoming ? upcomingSummary(upcoming, today).next : null;
  const groups = groupByCallDate(calls) as { date: string; calls: ConcallsData["calls"] }[];
  const base = marketPath(market.slug, "/concalls");

  const page = (
    <div className="space-y-4 px-4 py-5 sm:px-6">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageTitle
          title="Concalls"
          info={
            <>
                <p>
                  {market.nseEvidence
                    ? "Earnings and investor calls the day they are held. A call is first read from the recording the company files that evening, then from its transcript once that is filed. An investor call is one held away from the company's results; it is shown, not scored. "
                    : "Earnings calls of S&P 500 companies, read from each call's transcript. "}
                  Open a highlight for the sentence it came from.
                </p>
                <p>
                  Outlook starts at 50 and moves only on what the call stated (guidance, order book,
                  capacity, demand, margins), so 50 means nothing was scored, not average; the typical call
                  scores about 59. Management stance is the outlook in a word, against that typical call:
                  Bullish from 72, Optimistic from 62, Neutral from 53, Cautious from 45, Bearish below;
                  hover it for the statement that moved the score most that way. A call whose outlook
                  verified nothing shows a dash.
                  {market.nseEvidence
                    ? " A call read from its recording has no speaker labels and its figures are as the speech model heard them."
                    : null}
                </p>
            </>
          }
        />
        {upcoming ? <UpcomingButton /> : null}
      </div>

      {next ? (
        <div className="flex flex-wrap gap-3">
          <NextConcallTile next={next} today={today} logoDomain={logos[next.symbol]} />
        </div>
      ) : null}

      <LiveSearch
        label="Search calls by company or symbol"
        placeholder="Search a company or symbol"
        className="max-w-sm"
      />

      <EventFilterBar market={market.code} defaultScope="all" facets={FACETS} floor={false} {...data.bar} />

      {groups.length ? (
        <Reveal className="space-y-4">
          {groups.map((group) => (
            <section key={group.date} className="panel overflow-hidden">
              <h2 className="flex items-center gap-2 border-b px-4 py-3 text-base font-semibold tracking-[-0.011em]">
                {formatDate(group.date)}
                <span className="tabular ml-auto font-mono text-xs font-normal text-muted-foreground">
                  {group.calls.length}
                </span>
              </h2>
              <ul className="divide-y">
                {group.calls.map((call) => (
                  <li key={`${call.symbol}:${call.quarter}:${call.kind ?? "earnings"}`}>
                    <ConcallRow call={call} logoDomain={logos[call.symbol]} fiscal={market.code === "NSE"} />
                  </li>
                ))}
              </ul>
            </section>
          ))}
          {calls.length === FEED_LIMIT ? (
            <p className="tabular text-center text-xs text-muted-foreground">Latest {FEED_LIMIT}</p>
          ) : null}
        </Reveal>
      ) : (
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">
            {search
              ? `No calls match \u201c${search}\u201d.`
              : data.scoped
                ? "No recent calls for the companies on your watchlists."
                : data.isDefault
                  ? "No calls yet."
                  : "No calls match these filters."}
          </p>
          {filtered ? (
            <Link
              href={base}
              className="mt-3 inline-block rounded text-xs font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Clear search and filters
            </Link>
          ) : null}
        </div>
      )}
    </div>
  );
  return upcoming ? (
    <UpcomingProvider
      kind="call"
      rows={upcoming}
      today={today}
      lists={data.lists}
      defaultOpen={params.has("upcoming")}
    >
      {page}
    </UpcomingProvider>
  ) : (
    page
  );
}
