"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { useCallback, useState } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { EventFilterBar } from "@/components/filters/event-filter-bar";
import { LiveSearch } from "@/components/filters/live-search";
import { useMarket } from "@/components/market-provider";
import { Reveal } from "@/components/motion";
import { PageTitle } from "@/components/page-title";
import { AutoRefresh } from "@/components/results/auto-refresh";
import { QuarterPicker } from "@/components/results/quarter-picker";
import { ResultCard } from "@/components/results/result-card";
import { ResultsSkeleton } from "@/components/results/results-skeleton";
import { ResultsLinedUpTile } from "@/components/upcoming/upcoming-tiles";
import { UpcomingButton, UpcomingProvider } from "@/components/upcoming/upcoming-sheet";
import { formatDate, formatInteger } from "@/lib/format";
import { marketToday } from "@/lib/home.mjs";
import { marketPath } from "@/lib/markets";
import { pageKey } from "@/lib/page-cache.mjs";
import { loadResults, type ResultsData } from "@/lib/results-data";
import { GROWTH_SCAN, MAX_SHOWN, moreQuery, queryRecord } from "@/lib/results-page.mjs";
import { quarterLabel } from "@/lib/results.mjs";
import { createClient } from "@/lib/supabase/client";
import { usePageData } from "@/lib/use-page-data";

const SEARCH_RESETS = ["shown"];

function ResultsInfo({ us }: { us: boolean }) {
  return us ? (
    <>
      <p>
        Quarterly results as the data vendor reports them, each set against the quarter before it and the same
        quarter a year earlier, listed by quarter end.
      </p>
      <p>
        Figures are in US dollars. A company&rsquo;s fiscal quarter sits under the calendar quarter it ends within 45
        days of. Operating profit is profit before tax with interest and depreciation added back. There is no growth
        rate off a loss, and a figure not reported is a dash.
      </p>
    </>
  ) : (
    <>
      <p>
        Quarterly results as each company files them with the exchange, within a quarter of an hour. Each card sets
        the quarter against the one before it and the same quarter a year earlier.
      </p>
      <p>
        Figures are the company&rsquo;s own, as filed. A company that files on both bases opens on its consolidated
        results, unless only its standalone results reach back a year; changes are only taken within one basis.
        Operating profit is profit before tax with interest and depreciation added back. A bank&rsquo;s revenue is net
        interest income plus other income, an insurer&rsquo;s its net premium. There is no growth rate off a loss, and
        a figure the filing did not report is a dash.
      </p>
    </>
  );
}

/**
 * Quarterly results as the companies file them, newest first, one card per company: the quarter
 * against the one before and the year-ago quarter. A static page (docs/static_pages_plan.md): the
 * quarter, filters and search are in the URL, and the data is read in the browser
 * (lib/results-data.ts) and kept, so a return visit draws the last page at once. The newest
 * quarter's page reads itself again every few minutes, so a result filed this evening appears.
 *
 * In the US there is no filing index: the figures are the quarters the vendor reports, listed by
 * quarter end, not day by day.
 */
export function ResultsView() {
  const market = useMarket();
  const viewer = useShellViewer();
  const params = useSearchParams();
  const search = params.toString();
  const [version, setVersion] = useState(0);
  const [failed, setFailed] = useState(false);
  const refresh = useCallback(() => setVersion((at) => at + 1), []);
  const fresh = usePageData<ResultsData>(
    viewer ? pageKey(viewer.id, market.code, `results?${search}`) : null,
    () =>
      loadResults(createClient(), market, queryRecord(new URLSearchParams(search)), marketToday(market)).then(
        (value) => (setFailed(false), value),
        (error: unknown) => {
          console.error("results failed", error instanceof Error ? error.message : error);
          setFailed(true);
          return null;
        },
      ),
    version,
  );
  // A new query keeps the last page drawn until its own arrives ("Show more" must not blank the list).
  const [last, setLast] = useState<ResultsData | null>(null);
  if (fresh && fresh !== last) setLast(fresh);
  const data = fresh ?? last;
  if (!data && failed) {
    return (
      <div className="px-4 py-5 sm:px-6">
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">Results could not be read. Reload the page to try again.</p>
        </div>
      </div>
    );
  }
  if (!data) return <ResultsSkeleton />;

  const us = market.code === "US";
  const base = marketPath(market.slug, "/results");
  const byAnnouncement = !us;
  const { quarter, newest, groups, total, shown } = data;
  const cards = groups.reduce((sum, group) => sum + group.entries.length, 0);
  const more = data.entries === shown && shown < MAX_SHOWN && (total === null || total > shown);

  const page = (
    <div className="space-y-4 px-4 py-5 sm:px-6" aria-busy={fresh ? undefined : true}>
      {/* Only this season's results are still arriving. */}
      {quarter === newest ? <AutoRefresh onRefresh={refresh} /> : null}

      <div className="flex flex-wrap items-start justify-between gap-3">
        <PageTitle title="Results" info={<ResultsInfo us={us} />} />
        <div className="flex items-center gap-2">
          {data.upcoming ? <UpcomingButton /> : null}
          <QuarterPicker value={quarter} options={data.quarters} />
        </div>
      </div>

      {data.lined.length ? (
        <div className="flex flex-wrap gap-3">
          <ResultsLinedUpTile
            lined={data.lined.length}
            declared={data.declared}
            soonest={data.lined}
            logos={new Map(Object.entries(data.logos))}
          />
        </div>
      ) : null}

      <LiveSearch
        label="Search results by company or symbol"
        placeholder="Search a company or symbol"
        // A longer page of the old list means nothing for a new search.
        resets={SEARCH_RESETS}
        className="max-w-sm"
      />

      <EventFilterBar market={market.code} defaultScope="all" growth {...data.bar} />

      {cards ? (
        <Reveal className="space-y-6">
          {data.scanCapped ? (
            <p className="tabular text-xs text-muted-foreground">Latest {formatInteger(GROWTH_SCAN)} scanned</p>
          ) : null}
          {groups.map((group) => (
            <section
              key={group.date}
              aria-labelledby={byAnnouncement ? `results-${group.date}` : undefined}
              className="space-y-3"
            >
              {byAnnouncement ? (
                <h2 id={`results-${group.date}`} className="flex items-center gap-2 text-base font-semibold tracking-[-0.011em]">
                  {group.date ? formatDate(group.date) : "Date not given"}
                  <span className="tabular font-mono text-xs font-normal text-muted-foreground">{group.entries.length}</span>
                </h2>
              ) : null}
              <div className="grid gap-4 xl:grid-cols-2">
                {group.entries.map((card) => (
                  <ResultCard key={card.symbol} card={card} />
                ))}
              </div>
            </section>
          ))}
          {more ? (
            <div className="text-center">
              <Link
                href={`${base}?${moreQuery(params, shown)}`}
                scroll={false}
                className="inline-flex items-center rounded-md border px-4 py-2 text-sm font-medium hover:bg-muted focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                Show more{total === null ? "" : ` · ${formatInteger(cards)} of ${formatInteger(total)}`}
              </Link>
            </div>
          ) : total !== null ? (
            <p className="tabular text-center text-xs text-muted-foreground">{formatInteger(total)} results</p>
          ) : null}
        </Reveal>
      ) : (
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">
            {data.search
              ? `No results match “${data.search}” for ${quarterLabel(quarter)}.`
              : data.scoped
                ? `None of the companies on your watchlists has filed for ${quarterLabel(quarter)} yet.`
                : data.isDefault
                  ? `No results filed for ${quarterLabel(quarter)} yet.`
                  : "No results match these filters."}
          </p>
          {data.filtered ? (
            <Link
              href={quarter === newest ? base : `${base}?quarter=${quarter}`}
              className="mt-3 inline-block rounded text-xs font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              Clear search and filters
            </Link>
          ) : null}
        </div>
      )}
    </div>
  );
  return data.upcoming ? (
    <UpcomingProvider
      kind="results"
      rows={data.upcoming}
      today={data.today}
      lists={data.lists}
      defaultOpen={params.has("upcoming")}
    >
      {page}
    </UpcomingProvider>
  ) : (
    page
  );
}
