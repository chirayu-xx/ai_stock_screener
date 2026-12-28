"use client";

import { useSearchParams } from "next/navigation";
import { useMemo, useState } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { DataTable } from "@/components/data-table";
import { SearchInput } from "@/components/filters/live-search";
import { nameColumn, viewColumns, type IndustryDirectory, type IndustryRow } from "@/components/industries/industry-columns";
import { IndustryView } from "@/components/industries/industry-view";
import { useMarket } from "@/components/market-provider";
import { ScrollFade } from "@/components/scroll-fade";
import { SegmentedControl } from "@/components/segmented-control";
import { PageHeadingSkeleton } from "@/components/skeletons";
import { Skeleton } from "@/components/ui/skeleton";
import { readObject } from "@/lib/browser-objects";
import { formatDate } from "@/lib/format";
import {
  levelRows,
  MIN_STOCKS,
  quadrantCounts,
  quadrantLabel,
  QUADRANTS,
  requestedIndustry,
  sortIndustries,
  VIEWS,
  visibleIndustries,
  withLiveDay,
} from "@/lib/industries.mjs";
import { pageKey } from "@/lib/page-cache.mjs";
import { useLiveIndustries } from "@/lib/use-live-sectors";
import { usePageData } from "@/lib/use-page-data";
import { cn } from "@/lib/utils";

type View = keyof typeof VIEWS;
type Level = "detailed" | "nse";
const VIEW_OPTIONS = [
  { value: "overview", label: "Overview" },
  { value: "performance", label: "Performance" },
  { value: "breadth", label: "Breadth" },
] as const;

/**
 * The Industries page: the table, or one industry when the query names it
 * (`?industry=<slug>`, lib/industries.mjs). Both read R2 objects in the browser
 * (workers/industries.py), so the page is static.
 */
export function IndustriesPage() {
  const slug = requestedIndustry(useSearchParams());
  return slug ? <IndustryView slug={slug} /> : <IndustriesTable />;
}

/** Heading, controls, table: the shape of the page while it loads. */
export function IndustriesSkeleton() {
  return (
    <div className="space-y-6 px-4 py-5 sm:px-6" aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading industries…</span>
      <PageHeadingSkeleton />
      <Skeleton className="h-9 w-full max-w-xl rounded-lg" />
      <Skeleton className="h-[640px] w-full rounded-lg" />
    </div>
  );
}

function IndustriesTable() {
  const market = useMarket();
  const viewer = useShellViewer();
  const data = usePageData<IndustryDirectory>(viewer ? pageKey(viewer.id, market.code, "industries") : null, () =>
    readObject<IndustryDirectory>(market.code, "industry-directory"),
  );
  const [view, setView] = useState<View>("overview");
  const [level, setLevel] = useState<Level>("detailed");
  const [signal, setSignal] = useState<string>("all");
  const [query, setQuery] = useState("");
  const [all, setAll] = useState(false);
  // The order is in the URL, as the screener's is.
  const searchParams = useSearchParams();
  const sort = searchParams.get("sort") ?? "count";
  const dir = searchParams.get("dir") === "asc" ? "asc" : "desc";

  // The 1D is the live session's; every other column is at the close the table was built from.
  const live = useLiveIndustries(viewer ? market.code : null);
  const { rows: published, session: liveSession } = useMemo(() => withLiveDay(data?.industries ?? [], data?.last_session, live.values()), [data, live]);
  const rows = useMemo(() => levelRows(published, level) as IndustryRow[], [published, level]);
  const split = published.some((row) => row.parent);
  const sized = useMemo(() => visibleIndustries(rows, { all }), [rows, all]);
  const counts = quadrantCounts(sized);
  const shown = useMemo(
    () =>
      sortIndustries(
        visibleIndustries(sized, {
          all: true,
          signal: signal === "all" ? null : signal,
          query,
        }),
        sort,
        dir,
      ),
    [sized, signal, query, sort, dir],
  );

  if (!data) return <IndustriesSkeleton />;
  if (!published.length) {
    return (
      <div className="space-y-6 px-4 py-5 sm:px-6">
        <h1 className="text-title font-semibold">Industries</h1>
        <div className="panel px-5 py-12 text-center">
          <p className="text-sm font-medium">Industries are not published for {market.label} yet.</p>
          <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">
            They are built each evening with the market breadth charts. Check back after the next run.
          </p>
        </div>
      </div>
    );
  }

  const small = rows.length - visibleIndustries(rows).length;
  return (
    <div className="space-y-5 px-4 py-5 sm:px-6">
      <div className="flex flex-wrap items-baseline justify-between gap-x-4 gap-y-1">
        <h1 className="text-title font-semibold">Industries</h1>
        <p className="tabular text-xs text-muted-foreground">
          {shown.length} of {rows.length} · {formatDate(data.last_session)}
          {liveSession ? ` · 1D ${formatDate(liveSession)}` : null}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        {split ? (
          <SegmentedControl
            label="Level"
            value={level}
            onChange={setLevel}
            options={[
              {
                value: "detailed",
                label: "Detailed",
                title: "Cupel sub-industries, from what each company files it sells",
              },
              { value: "nse", label: "NSE", title: "NSE's basic industries" },
            ]}
          />
        ) : null}
        <SegmentedControl label="Columns" value={view} onChange={setView} options={VIEW_OPTIONS} />
        <ScrollFade className="min-w-0 max-w-full">
          <SegmentedControl
            label="Signal"
            value={signal}
            onChange={setSignal}
            options={[
              { value: "all", label: "All" },
              ...QUADRANTS.map((quadrant) => ({
                value: quadrant,
                label: (
                  <span className="inline-flex items-baseline gap-1">
                    {quadrantLabel(quadrant)!.label}
                    <span className="tabular text-[11px] text-muted-foreground">{counts[quadrant]}</span>
                  </span>
                ),
              })),
            ]}
          />
        </ScrollFade>
        {small ? (
          <button
            type="button"
            aria-pressed={all}
            onClick={() => setAll((value) => !value)}
            title={`Industries with fewer than ${MIN_STOCKS} stocks`}
            className={cn(
              "inline-flex h-9 items-center rounded-lg px-3 text-xs font-medium transition-colors focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
              all
                ? "bg-foreground text-background"
                : "bg-(--control) text-muted-foreground hover:bg-(--control-hover) hover:text-foreground",
            )}
          >
            Under {MIN_STOCKS} stocks · {small}
          </button>
        ) : null}
        <SearchInput
          value={query}
          onChange={setQuery}
          label="Search industries and sectors"
          placeholder="Search"
          className="w-full sm:ml-auto sm:w-56"
        />
      </div>

      <DataTable
        caption={`${market.label} industries`}
        columns={[nameColumn<IndustryRow>(market, "Industry", (row) => row.parentName ?? row.sector), ...viewColumns(view)]}
        rows={shown}
        rowKey={(row) => row.slug}
        sort={{ by: sort, dir, params: new URLSearchParams(searchParams.toString()) }}
        empty={
          <p className="px-5 py-10 text-center text-sm text-muted-foreground">
            No industry matches. Clear the search or the signal.
          </p>
        }
      />
    </div>
  );
}
