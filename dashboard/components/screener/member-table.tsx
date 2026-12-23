import { LiveSearch } from "@/components/filters/live-search";
import { ClearFiltersLink } from "@/components/screener/clear-filters-link";
import { Pagination } from "@/components/screener/pagination";
import { ScreenerTable } from "@/components/screener/screener-table";
import { ViewOptions } from "@/components/screener/view-options";
import type { parseFilters } from "@/lib/filters";
import { PAGE_SIZE } from "@/lib/screener-reads";
import type { SnapshotRow } from "@/lib/types";

/** Page and search are about the list before a new search or sort. */
const SEARCH_RESETS = ["page"];

export type Member = { symbol: string; company: string | null };
export type MemberRows = {
  filters: ReturnType<typeof parseFilters>;
  params: URLSearchParams;
  page: { rows: SnapshotRow[]; total: number };
  /** The members the run has a row for. */
  rated: ReadonlySet<string>;
  members: Member[];
  factorModel: boolean;
};

/**
 * The screener's grid for a set of stocks, with its search, column picker and
 * pagination, and the members it does not rate listed under it. A server page reads its rows
 * with `readMembers` (lib/member-rows.ts), a static one in the browser (industry-members.tsx).
 */
export function MemberTable({
  id,
  title,
  noun,
  admin,
  data,
}: {
  id: string;
  title: string;
  /** "constituent", "stock": the empty state, search label and unrated list. */
  noun: string;
  admin: boolean;
  data: MemberRows;
}) {
  const { filters, params, page, rated, members, factorModel } = data;
  const sort = filters.sort ?? "market_cap";
  const unrated = members.filter((member) => !rated.has(member.symbol));
  return (
    <section aria-labelledby={id} className="space-y-3">
      <div className="flex flex-wrap items-end justify-between gap-x-4 gap-y-2">
        <h2 id={id} className="text-lead font-semibold tracking-[-0.011em]">
          {title}
        </h2>
        <div className="flex w-full flex-wrap items-center gap-2 sm:w-auto">
          <LiveSearch
            label={`Search ${title}`}
            placeholder="Search ticker or name…"
            resets={SEARCH_RESETS}
            className="min-w-0 flex-1 sm:w-64 sm:flex-none"
          />
          <ViewOptions factorModel={factorModel} />
        </div>
      </div>

      <ScreenerTable
        admin={admin}
        rows={page.rows}
        params={params}
        sort={sort}
        dir={filters.dir ?? (sort.endsWith("rank") ? "asc" : "desc")}
        hiddenColumns={filters.hiddenColumns}
        density={filters.density}
        emptyState={
          <div className="panel py-16 text-center">
            <p className="text-sm font-medium">
              {filters.q ? `No ${noun} matches “${filters.q}”` : `No ${noun} is in the latest run`}
            </p>
            {filters.q ? (
              <ClearFiltersLink drop={["q", ...SEARCH_RESETS]}>Clear search</ClearFiltersLink>
            ) : (
              <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">The screener has not rated any of these stocks yet.</p>
            )}
          </div>
        }
      />
      {page.total > PAGE_SIZE ? (
        <Pagination page={filters.page ?? 1} pageSize={PAGE_SIZE} total={page.total} params={params} />
      ) : null}

      {unrated.length ? (
        <details className="group/unrated text-sm">
          <summary className="w-fit cursor-pointer rounded text-xs font-medium text-muted-foreground marker:content-none hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
            {unrated.length} {unrated.length === 1 ? noun : `${noun}s`} the screener does not rate
            <span className="ml-1 font-normal opacity-70 group-open/unrated:hidden">
              — too new or too thinly traded to score; no stock page
            </span>
          </summary>
          <ul className="mt-2 flex flex-wrap gap-1.5">
            {unrated.map((member) => (
              <li
                key={member.symbol}
                title={member.company ?? undefined}
                className="rounded-md bg-(--control) px-2.5 py-1 text-xs"
              >
                <span className="font-mono font-semibold">{member.symbol}</span>
                {member.company ? <span className="ml-1.5 text-muted-foreground">{member.company}</span> : null}
              </li>
            ))}
          </ul>
        </details>
      ) : null}
    </section>
  );
}
