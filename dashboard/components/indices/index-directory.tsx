"use client";

import { useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";
import { ArrowDown } from "lucide-react";

import { SearchInput } from "@/components/filters/live-search";
import { IndexLevel } from "@/components/indices/index-overview";
import { Tabs, TabsContent, TabsList, TabsTrigger } from "@/components/ui/tabs";
import { formatDate, formatNumber, formatPercent } from "@/lib/format";
import { HEADLINE, rankIndices, sortIndices } from "@/lib/indices.mjs";
import { marketPath, type Market } from "@/lib/markets";
import type { IndexInfo } from "@/lib/types";
import { cn } from "@/lib/utils";

type Section = { group: string; indices: IndexInfo[] };

type Sort = "name" | "d1" | "m1" | "y1";
const COLUMNS: { key: Exclude<Sort, "name">; label: string; className?: string }[] = [
  { key: "d1", label: "1D" },
  { key: "m1", label: "1M", className: "hidden sm:table-cell" },
  { key: "y1", label: "1Y" },
];

/**
 * The Indices page's list: one tab a section (lib/indices.mjs groupIndices), the headline
 * indices with their live level first, then NSE's by group, and a filter over all of them. The filter runs in the browser on the
 * list the page already has (lib/indices.mjs `rankIndices`, the header search's own
 * ranking, every match), so typing costs the Worker nothing; Enter opens the first match.
 */
export function IndexDirectory({ market, sections }: { market: Market; sections: Section[] }) {
  const router = useRouter();
  const [query, setQuery] = useState("");
  const [sort, setSort] = useState<Sort>("name");
  const form = useRef<HTMLFormElement>(null);
  const all = useMemo(() => sections.flatMap((section) => section.indices), [sections]);
  const matches = useMemo(() => (query.trim() ? rankIndices(all, query, all.length) : null), [all, query]);
  const tracked = sections.find((section) => section.group === HEADLINE)?.indices ?? [];
  // Only the tracked indices have a live level; asking for the rest would only lengthen the read.
  const names = tracked.map((index) => index.name);
  const href = (index: IndexInfo) => marketPath(market.slug, `/indices/${index.slug}`);

  const session = useMemo(() => all.map((index) => index.level?.session ?? "").sort().at(-1) || null, [all]);
  const nse = all.filter((index) => index.group).length;

  // "/" focuses the filter, as in the header's search, unless a field already has the keys.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.key !== "/" || event.metaKey || event.ctrlKey || target?.closest("input, textarea, select, [contenteditable]")) return;
      event.preventDefault();
      form.current?.querySelector("input")?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  const open = (event: FormEvent) => {
    event.preventDefault();
    if (matches?.length) router.push(href(matches[0]));
  };

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-baseline gap-x-4 gap-y-1">
          <h1 className="text-title font-semibold">Indices</h1>
          {session ? (
            <p className="tabular text-xs text-muted-foreground">
              {nse} NSE indices · {formatDate(session)}
            </p>
          ) : null}
        </div>
        <form ref={form} role="search" onSubmit={open} className="w-full sm:w-72">
          <SearchInput value={query} onChange={setQuery} label="Filter indices" placeholder={`Filter ${all.length} indices`} />
        </form>
      </div>

      {matches ? (
        matches.length ? (
          <IndexTable label="Matching indices" indices={matches} href={href} sort={null} withGroup />
        ) : (
          <div className="panel px-5 py-12 text-center">
            <p className="text-sm font-medium">No index matches “{query.trim()}”.</p>
          </div>
        )
      ) : sections.length ? (
        <Tabs defaultValue={sections[0].group} className="gap-3">
          <TabsList aria-label="Index groups" className="max-w-full justify-start overflow-x-auto overflow-y-hidden">
            {sections.map((section) => (
              <TabsTrigger key={section.group} value={section.group} className="flex-none">
                {section.group}
                <span className="tabular font-mono text-xs font-normal opacity-70">{section.indices.length}</span>
              </TabsTrigger>
            ))}
          </TabsList>
          {sections.map((section) => (
            <TabsContent key={section.group} value={section.group}>
              {section.group === HEADLINE ? (
                <ul aria-label="Headline indices" className="panel overflow-hidden">
                  {section.indices.map((index) => (
                    <li key={index.slug} className="border-b border-border/60 last:border-0">
                      <Link
                        href={href(index)}
                        className="flex flex-wrap items-center justify-between gap-x-6 gap-y-1 px-4 py-3 transition-colors hover:bg-(--control) focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-inset focus-visible:ring-ring"
                      >
                        <span className="text-sm font-medium">{index.name}</span>
                        <IndexLevel market={market} name={index.name} batch={names} compact />
                      </Link>
                    </li>
                  ))}
                </ul>
              ) : (
                <IndexTable
                  label={section.group}
                  indices={sortIndices(section.indices, sort)}
                  href={href}
                  sort={{ key: sort, onChange: setSort }}
                />
              )}
            </TabsContent>
          ))}
        </Tabs>
      ) : null}
    </div>
  );
}

/**
 * One group of indices, or the filter's matches: the name, NSE's close and its 1D, 1M and
 * 1Y change. With `sort`, a change heading sorts every group by it (highest first) and a
 * second press goes back to names.
 */
function IndexTable({
  label,
  indices,
  href,
  sort,
  withGroup = false,
}: {
  label: string;
  indices: IndexInfo[];
  href: (index: IndexInfo) => string;
  sort: { key: Sort; onChange: (key: Sort) => void } | null;
  withGroup?: boolean;
}) {
  return (
    <div className="panel overflow-hidden">
      <table aria-label={label} className="w-full table-fixed text-sm">
        <thead className="border-b border-border text-xs text-muted-foreground">
          <tr>
            <th scope="col" className="px-3 py-2 text-left font-medium">
              Index
            </th>
            {withGroup ? (
              <th scope="col" className="hidden w-28 px-3 py-2 text-left font-medium md:table-cell">
                Group
              </th>
            ) : null}
            <th scope="col" className="hidden w-28 px-3 py-2 text-right font-medium sm:table-cell">
              Close
            </th>
            {COLUMNS.map((column) => (
              <th
                key={column.key}
                scope="col"
                aria-sort={sort?.key === column.key ? "descending" : undefined}
                className={cn("w-[4.5rem] px-1 py-1 text-right font-medium sm:w-20", column.className)}
              >
                {sort ? (
                  <button
                    type="button"
                    onClick={() => sort.onChange(sort.key === column.key ? "name" : column.key)}
                    aria-label={`Sort by ${column.label} change`}
                    className={cn(
                      "inline-flex h-7 items-center gap-0.5 rounded-md px-2 transition-colors hover:bg-(--control) hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring",
                      sort.key === column.key && "text-foreground",
                    )}
                  >
                    {sort.key === column.key ? <ArrowDown aria-hidden className="size-3" /> : null}
                    {column.label}
                  </button>
                ) : (
                  <span className="inline-block px-2 py-1">{column.label}</span>
                )}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {indices.map((index) => (
            <tr key={index.slug} className="border-b border-border/60 last:border-0 hover:bg-(--control)">
              <th scope="row" className="px-3 py-2 text-left font-medium">
                <Link
                  href={href(index)}
                  title={index.name}
                  className="block truncate rounded hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {index.name}
                </Link>
              </th>
              {withGroup ? (
                <td className="hidden truncate px-3 py-2 text-xs text-muted-foreground md:table-cell">
                  {index.group ?? HEADLINE}
                </td>
              ) : null}
              <td className="tabular hidden px-3 py-2 text-right font-mono text-xs sm:table-cell">
                {formatNumber(index.level?.close)}
              </td>
              {COLUMNS.map((column) => (
                <Change key={column.key} value={index.level?.[column.key] ?? null} className={column.className} />
              ))}
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function Change({ value, className }: { value: number | null; className?: string }) {
  return (
    <td
      className={cn(
        "tabular px-3 py-2 text-right font-mono text-xs",
        value === null ? "text-muted-foreground" : value >= 0 ? "text-positive" : "text-negative",
        className,
      )}
    >
      {formatPercent(value, 2, true)}
    </td>
  );
}
