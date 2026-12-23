"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useRouter } from "next/navigation";

import { IndexSpark } from "@/components/indices/index-spark";
import { RangeControl, levelText, pointTime } from "@/components/indices/index-parts";
import { PercentChange } from "@/components/percent-change";
import { SearchInput } from "@/components/filters/live-search";
import { ScrollFade } from "@/components/scroll-fade";
import { SegmentedControl } from "@/components/segmented-control";
import { TickFlash } from "@/components/tick-flash";
import { LINE_RANGES, byChange, shortName, type LinePoint } from "@/lib/index-lines.mjs";
import { HEADLINE, INDEX_GROUPS, rankIndices } from "@/lib/indices.mjs";
import type { Market } from "@/lib/markets";
import type { BoardIndex, IndexBoard } from "@/lib/use-index-board";
import { cn } from "@/lib/utils";

const COLUMNS = LINE_RANGES.filter((range) => range !== "Max");
const ALL = "All";
// A small laptop keeps room for the names; the range control still reaches these two.
const SHOWN = (range: string) => (["3M", "3Y"].includes(range) ? "xl:table-cell" : "lg:table-cell");

/** A cell's tint: the change's direction, as strong as it is beside the range's strongest move. */
const heat = (value: number | null, peak: number) =>
  value === null
    ? undefined
    : `color-mix(in oklab, var(--${value >= 0 ? "positive" : "negative"}) ${(Math.min(1, Math.abs(value) / peak) * 30).toFixed(0)}%, transparent)`;

/** Every index in one ranking: its chart, and its change over every range. A range's heading ranks by it and redraws the charts. */
export function IndexRanking({ board }: { board: IndexBoard }) {
  const { market, rows, range, setRange, open } = board;
  const router = useRouter();
  const [group, setGroup] = useState(ALL);
  const [query, setQuery] = useState("");
  const headline = useMemo(() => rows.filter((row) => row.headline !== null).sort((a, b) => a.headline! - b.headline!), [rows]);
  const groups = [ALL, HEADLINE, ...INDEX_GROUPS.filter((name) => rows.some((row) => row.group === name))];
  const inGroup = group === ALL ? rows : group === HEADLINE ? headline : rows.filter((row) => row.group === group);
  const listed: BoardIndex[] = query.trim() ? rankIndices(rows, query, rows.length) : byChange(inGroup);
  const search = useRef<HTMLFormElement>(null);
  const live = open && range === "1D";
  // The strongest move of each range on show, which its tints are measured against.
  const peak = useMemo(() => Object.fromEntries(COLUMNS.map((name) => [name, Math.max(1, ...rows.map((row) => Math.abs(row.over(name) ?? 0)))])), [rows]);

  // "/" focuses the search, as in the header's, unless a field already has the keys.
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      if (event.key !== "/" || event.metaKey || event.ctrlKey || target?.closest("input, textarea, select, [contenteditable]")) return;
      event.preventDefault();
      search.current?.querySelector("input")?.focus();
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, []);

  return (
    <div className="space-y-5">
      <ul className="-mx-4 flex snap-x scroll-px-4 gap-3 sm:scroll-px-6 overflow-x-auto px-4 [scrollbar-width:none] sm:-mx-6 sm:px-6 lg:mx-0 lg:grid lg:grid-cols-7 lg:px-0">
        {headline.map((row) => (
          <li key={row.slug} className="min-w-40 snap-start lg:min-w-0">
            <HeadlineCard row={row} range={range} market={market} live={live} />
          </li>
        ))}
      </ul>

      <div className="flex flex-wrap items-center justify-between gap-3">
        {groups.length > 2 ? (
          <div className="min-w-0 max-w-full">
            <ScrollFade>
              <SegmentedControl label="Index group" value={group} onChange={setGroup} options={groups.map((name) => ({ value: name, label: name }))} />
            </ScrollFade>
          </div>
        ) : <span />}
        <form
          ref={search}
          role="search"
          className="w-full sm:w-64"
          onSubmit={(event) => {
            event.preventDefault();
            if (query.trim() && listed.length) router.push(listed[0].href);
          }}
        >
          <SearchInput value={query} onChange={setQuery} label="Find an index" placeholder={`Find in ${rows.length} indices`} />
        </form>
        <div className="w-full min-w-0"><RangeControl range={range} onChange={setRange} /></div>
      </div>

      <div className="panel overflow-clip">
        <table className="w-full table-fixed text-sm">
          <thead className="text-xs text-muted-foreground lg:sticky lg:top-[6.3125rem] lg:z-10 lg:bg-card xl:top-[3.5625rem]">
            <tr className="border-b border-border">
              <th scope="col" className="px-3 py-2 text-left font-medium sm:px-4">Index</th>
              <th scope="col" className="w-24 px-2 text-left font-medium sm:w-44 lg:w-48 2xl:w-56">{range}</th>
              <th scope="col" className="hidden w-28 px-3 text-right font-medium sm:table-cell">Level</th>
              <th scope="col" className="w-20 px-3 text-right font-medium lg:hidden">Change</th>
              {COLUMNS.map((name) => (
                <th key={name} scope="col" aria-sort={name === range ? "descending" : undefined} className={cn("hidden w-[4.5rem] px-0.5 py-1 text-right font-medium xl:w-20 2xl:w-24", SHOWN(name))}>
                  <button
                    type="button"
                    onClick={() => setRange(name)}
                    aria-label={`Rank by ${name} change`}
                    className={cn("h-7 w-full rounded-md px-2 text-right transition-colors hover:bg-(--control) hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring", name === range && "bg-muted text-foreground")}
                  >
                    {name}
                  </button>
                </th>
              ))}
            </tr>
          </thead>
          <tbody>
            {listed.map((row) => (
              <tr key={row.slug} onClick={() => router.push(row.href)} className="cursor-pointer border-b border-border/60 last:border-0 hover:bg-(--control)">
                <th scope="row" className="px-3 py-2 text-left font-medium sm:px-4">
                  <Link prefetch={false} href={row.href} title={row.name} onClick={(event) => event.stopPropagation()} className="block truncate rounded focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
                    {shortName(row.name)}
                  </Link>
                  <span className="tabular block text-xs font-normal text-muted-foreground sm:hidden">{levelText(row.level, market)}</span>
                </th>
                <td className="px-2 py-1.5"><IndexSpark index={row} range={range} market={market} most={130} className="h-11" /></td>
                <td className="tabular hidden px-3 text-right text-muted-foreground sm:table-cell">{levelText(row.level, market)}</td>
                <td className="px-3 text-right font-semibold lg:hidden"><PercentChange value={row.change} /></td>
                {COLUMNS.map((name) => {
                  const value = row.over(name);
                  return (
                    <td key={name} className={cn("hidden px-0.5 py-1", SHOWN(name))}>
                      <span
                        className="block rounded-md px-2 py-1.5 text-right text-xs"
                        style={{ background: heat(value, peak[name]) }}
                      >
                        <PercentChange value={value} className={name === range ? "font-semibold" : undefined} />
                      </span>
                    </td>
                  );
                })}
              </tr>
            ))}
          </tbody>
        </table>
        {listed.length ? null : <p className="px-5 py-12 text-center text-sm font-medium">No index matches “{query.trim()}”.</p>}
      </div>
    </div>
  );
}

/** One of the market's main indices; under the pointer, the card's figures are that day's. */
function HeadlineCard({ row, range, market, live }: { row: BoardIndex; range: string; market: Market; live: boolean }) {
  const [point, setPoint] = useState<LinePoint | null>(null);
  return (
    <Link prefetch={false} href={row.href} className="panel flex h-full flex-col overflow-hidden pt-3 transition-colors duration-(--duration-fast) hover:bg-(--control) focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
      <span className="truncate px-3 text-xs font-medium text-muted-foreground">{point ? pointTime(point, row.drawn, market) : row.name}</span>
      <PercentChange value={point && row.base ? (point.v / row.base - 1) * 100 : row.change} className="px-3 text-lg font-semibold" />
      <span className="tabular px-3 text-xs text-muted-foreground">
        <TickFlash tick={row.tick}>{levelText(point?.v ?? row.level, market)}</TickFlash>
      </span>
      <IndexSpark index={row} range={range} market={market} live={live} most={90} onPoint={setPoint} className="mt-3 h-14" />
    </Link>
  );
}
