"use client";

import { useEffect, useMemo, useRef, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { ChevronRight, ExternalLink } from "lucide-react";

import { useShellViewer } from "@/components/browser-shell";
import { SearchInput } from "@/components/filters/live-search";
import { useMarket } from "@/components/market-provider";
import { SegmentedControl } from "@/components/segmented-control";
import { PageHeadingSkeleton } from "@/components/skeletons";
import { StockIdentity } from "@/components/stock-identity";
import { Skeleton } from "@/components/ui/skeleton";
import {
  DIGEST_INDICES,
  DIGEST_KINDS,
  DIGEST_SORTS,
  digest,
  digestEvents,
  digestKindFrom,
  digestWindows,
  windowDates,
  eventChip,
  factsBySymbol,
  moveSince,
} from "@/lib/announcement-digest.mjs";
import { readRecentAnnouncements } from "@/lib/announcement-reads";
import { readWatchedSymbols } from "@/lib/bell-reads";
import { readObject } from "@/lib/browser-objects";
import { formatDateTimeIST, formatPercent } from "@/lib/format";
import { askedEvent } from "@/lib/market-menu.mjs";
import { marketPath } from "@/lib/markets";
import { pageKey } from "@/lib/page-cache.mjs";
import { decodeSeries } from "@/lib/price-series.mjs";
import type { PriceSeriesRow } from "@/lib/queries";
import { createClient } from "@/lib/supabase/client";
import { usePageData } from "@/lib/use-page-data";
import { cn } from "@/lib/utils";

const PAGE = 25;
const SELECT =
  "h-9 rounded-md border bg-card px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring disabled:opacity-50";
const LINK =
  "inline-flex items-baseline gap-1 rounded underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
// Green, red, or muted for a filing with no impact (the "All" kind's results, meetings, ...).
const CHIP = { positive: "bg-positive/10 text-positive", negative: "bg-negative/10 text-negative", none: "bg-muted text-muted-foreground" };
const TEXT = { positive: "text-positive", negative: "text-negative", none: "text-muted-foreground" };
const COLUMNS = "lg:grid-cols-[2rem_minmax(12rem,1.4fr)_minmax(8rem,1fr)_4.5rem_minmax(14rem,2.2fr)_6.5rem]";

type Row = Parameters<typeof digest>[0][number];
type Loaded = {
  /** Null when the announcements could not be read (none yet is []). */
  rows: Row[] | null;
  facts: ReturnType<typeof factsBySymbol>;
  sectorOf: Record<string, string> | null;
  sectors: { slug: string; name: string }[];
  indicesOf: Record<string, string[]> | null;
  watched: string[] | null;
};

/** Heading, filter rows, table: the shape of the page while it loads. */
export function AnnouncementsSkeleton() {
  return (
    <div className="space-y-5 px-4 py-5 sm:px-6" aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading announcements…</span>
      <PageHeadingSkeleton />
      <Skeleton className="h-9 w-full max-w-3xl rounded-md" />
      <Skeleton className="h-[520px] w-full rounded-lg" />
    </div>
  );
}

/**
 * The Market tab's Announcements: one row per company with the events it filed in the
 * window, green or red by impact, each row opening its filings. R2 objects read in the
 * browser through /api/objects (announcements, facts, sector and index maps, the sector
 * directory) and the viewer's watchlists under RLS; the move column reads the shown
 * stocks' price series. NSE only. Rules in lib/announcement-digest.mjs.
 */
export function AnnouncementsView() {
  const market = useMarket();
  const viewer = useShellViewer();
  const nse = market.code === "NSE";
  const search = useSearchParams().toString();
  const [attempt, setAttempt] = useState(0);
  const data = usePageData<Loaded>(nse && viewer ? pageKey(viewer.id, market.code, "announcements") : null, async () => {
    const [rows, facts, symbols, directory, indices, watched] = await Promise.all([
      readRecentAnnouncements(market.code).catch(() => null),
      readObject<Parameters<typeof factsBySymbol>[0]>(market.code, "facts"),
      readObject<{ symbols?: Record<string, string> }>(market.code, "sector-symbols"),
      readObject<{ sectors?: { slug: string; name: string }[] }>(market.code, "sector-directory"),
      readObject<Record<string, string[]>>(market.code, "index-symbols"),
      readWatchedSymbols(createClient(), market.code).catch(() => null),
    ]);
    return {
      rows,
      facts: factsBySymbol(facts),
      sectorOf: symbols?.symbols ?? null,
      sectors: [...(directory?.sectors ?? [])].sort((a, b) => a.name.localeCompare(b.name)),
      indicesOf: indices,
      watched,
    };
  }, attempt);

  if (!nse) {
    return (
      <div className="space-y-6 px-4 py-5 sm:px-6">
        <h1 className="text-title font-semibold">Announcements</h1>
        <div className="panel px-5 py-12 text-center">
          <p className="text-sm font-medium">Announcements are read from NSE&apos;s filings; there is no US source yet.</p>
        </div>
      </div>
    );
  }
  if (!data) return <AnnouncementsSkeleton />;
  if (!data.rows)
    return (
      <div className="space-y-6 px-4 py-5 sm:px-6">
        <h1 className="text-title font-semibold">Announcements</h1>
        <div role="alert" className="panel flex flex-col items-center gap-2 px-5 py-12 text-center">
          <p className="text-sm font-medium">Announcements could not be loaded.</p>
          <button
            type="button"
            onClick={() => setAttempt((value) => value + 1)}
            className="rounded text-sm font-medium underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Retry
          </button>
        </div>
      </div>
    );
  // Keyed by the address, so another event picked in the header's menu opens it.
  return <Digest key={search} search={search} data={{ ...data, rows: data.rows }} />;
}

function Digest({ data, search }: { data: Loaded & { rows: Row[] }; search: string }) {
  const market = useMarket();
  const [kind, setKind] = useState(() => digestKindFrom(search));
  const [days, setDays] = useState(() => (kind === "all" ? 1 : 7));
  const [event, setEvent] = useState(() => askedEvent(search));
  const [index, setIndex] = useState("");
  const [sector, setSector] = useState("");
  const [watchedOnly, setWatchedOnly] = useState(false);
  const [sort, setSort] = useState("latest");
  const [query, setQuery] = useState("");
  const [shownCount, setShownCount] = useState(PAGE);
  const [open, setOpen] = useState<Set<string>>(() => new Set());
  const windowed = useMemo(() => digestWindows(kind, days), [kind, days]);
  const shownDays = windowed.days;
  // "All" reads one object per India date: only the dates its window covers, each once a visit.
  const dates = useMemo(() => (kind === "all" ? windowDates(shownDays) : []), [kind, shownDays]);
  const [byDay, setByDay] = useState<Record<string, Row[] | "error">>({});
  const asked = useRef(new Set<string>());
  useEffect(() => {
    for (const day of dates) {
      if (asked.current.has(day)) continue;
      asked.current.add(day);
      readRecentAnnouncements(market.code, day).then(
        (rows) => setByDay((held) => ({ ...held, [day]: rows })),
        () => setByDay((held) => ({ ...held, [day]: "error" })),
      );
    }
  }, [dates, byDay, market.code]);
  const dayFailed = dates.some((day) => byDay[day] === "error");
  const loadingAll = dates.some((day) => !(day in byDay));
  const retryDays = () => {
    for (const day of dates) if (byDay[day] === "error") asked.current.delete(day);
    setByDay((held) => Object.fromEntries(Object.entries(held).filter(([, rows]) => rows !== "error")));
  };
  const rows = useMemo(
    () => (kind === "all" ? dates.flatMap((day) => (Array.isArray(byDay[day]) ? (byDay[day] as Row[]) : [])) : data.rows),
    [kind, dates, byDay, data.rows],
  );

  const list = useMemo(
    () =>
      digest(rows, {
        kind,
        days: shownDays,
        event,
        query,
        sort,
        index,
        sector,
        indicesOf: data.indicesOf,
        sectorOf: data.sectorOf,
        watched: watchedOnly ? (data.watched ?? []) : null,
        factsOf: data.facts,
      }),
    [data, rows, kind, shownDays, event, query, sort, index, sector, watchedOnly],
  );
  const eventKinds = useMemo(() => digestEvents(rows, { days: shownDays, kind }), [rows, shownDays, kind]);
  const shown = list.slice(0, shownCount);
  const closes = useCloses(shown.map((row) => row.symbol));
  const sectorName = useMemo(() => new Map(data.sectors.map((s) => [s.slug, s.name])), [data.sectors]);
  // A narrower list starts again at its first page.
  const narrow =
    <T,>(set: (value: T) => void) =>
    (value: T) => {
      set(value);
      setShownCount(PAGE);
    };
  const toggle = (symbol: string) =>
    setOpen((held) => {
      const next = new Set(held);
      if (next.has(symbol)) next.delete(symbol);
      else next.add(symbol);
      return next;
    });
  const filings = list.reduce((total, row) => total + row.count, 0);

  return (
    <div className="space-y-5 px-4 py-5 sm:px-6">
      <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
        <h1 className="text-title font-semibold">Announcements</h1>
        <p aria-live="polite" className="tabular text-sm text-muted-foreground">
          NSE · {list.length} {list.length === 1 ? "company" : "companies"} · {filings} {filings === 1 ? "filing" : "filings"}
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <div className="-mx-1 max-w-full overflow-x-auto px-1 pb-1">
          <SegmentedControl
            label="Kind of announcement"
            value={kind}
            onChange={narrow((value: string) => {
              setKind(value);
              if (value === "all") setDays(1); // All opens on the latest day: one or two small objects
            })}
            options={DIGEST_KINDS}
          />
        </div>
        <SegmentedControl
          label="Window"
          value={String(shownDays)}
          onChange={narrow((value: string) => setDays(Number(value)))}
          options={windowed.windows.map((w) => ({ value: String(w.value), label: w.label }))}
        />
      </div>

      <div className="flex flex-wrap items-center gap-2">
        <SearchInput value={query} onChange={narrow(setQuery)} label="Search announcements" placeholder="Company or event" className="w-full sm:w-64" />
        <select aria-label="Event" value={event} onChange={(e) => narrow(setEvent)(e.target.value)} className={cn(SELECT, "max-w-56")}>
          <option value="">All events</option>
          {event && !eventKinds.some((k) => k.events.some((e) => e.label === event)) && <option value={event}>{event} · 0</option>}
          {eventKinds.map((k) => (
            <optgroup key={k.tone} label={k.label}>
              {k.events.map((e) => (
                <option key={e.label} value={e.label}>
                  {e.label} · {e.count}
                </option>
              ))}
            </optgroup>
          ))}
        </select>
        <select aria-label="Index" value={index} onChange={(e) => narrow(setIndex)(e.target.value)} className={SELECT} disabled={!data.indicesOf}>
          <option value="">All NSE</option>
          {DIGEST_INDICES.map((i) => (
            <option key={i.value} value={i.value}>
              {i.label}
            </option>
          ))}
        </select>
        <select aria-label="Sector" value={sector} onChange={(e) => narrow(setSector)(e.target.value)} className={cn(SELECT, "max-w-56")} disabled={!data.sectorOf}>
          <option value="">All sectors</option>
          {data.sectors.map((s) => (
            <option key={s.slug} value={s.slug}>
              {s.name}
            </option>
          ))}
        </select>
        <label className={cn("flex h-9 items-center gap-2 rounded-md border bg-card px-3 text-sm", data.watched === null && "opacity-50")}>
          <input
            type="checkbox"
            checked={watchedOnly}
            disabled={data.watched === null}
            onChange={(e) => narrow(setWatchedOnly)(e.target.checked)}
            className="size-4 accent-foreground"
          />
          Watchlist
        </label>
        <select aria-label="Sort" value={sort} onChange={(e) => setSort(e.target.value)} className={cn(SELECT, "sm:ml-auto")}>
          {DIGEST_SORTS.map((s) => (
            <option key={s.value} value={s.value}>
              {s.label}
            </option>
          ))}
        </select>
      </div>

      {dayFailed ? (
        <div role="alert" className="panel flex flex-col items-center gap-2 px-5 py-12 text-center">
          <p className="text-sm font-medium">All announcements could not be loaded.</p>
          <button
            type="button"
            onClick={retryDays}
            className="rounded text-sm font-medium underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Retry
          </button>
        </div>
      ) : loadingAll ? (
        <Skeleton className="h-[520px] w-full rounded-lg" />
      ) : list.length ? (
        <div className="panel overflow-hidden">
          <div className={cn("hidden gap-3 border-b px-3 py-2 text-xs font-medium text-muted-foreground lg:grid", COLUMNS)}>
            <span />
            <span>Stock</span>
            <span>Sector</span>
            <span className="text-right">Filings</span>
            <span>Events</span>
            <span className="text-right">Move since first</span>
          </div>
          <ul className="divide-y">
            {shown.map((row) => {
              const expanded = open.has(row.symbol);
              const points = closes[row.symbol];
              const move = points?.length ? moveSince(points, row.filings.at(-1)!.date) : null;
              const slug = data.sectorOf?.[row.symbol];
              return (
                <li key={row.symbol}>
                  <div className={cn("grid grid-cols-[2rem_minmax(0,1fr)_auto] items-center gap-x-3 gap-y-2 px-3 py-2.5", COLUMNS)}>
                    <button
                      type="button"
                      onClick={() => toggle(row.symbol)}
                      aria-expanded={expanded}
                      aria-label={`${expanded ? "Hide" : "Show"} ${row.symbol}'s ${row.count} ${row.count === 1 ? "filing" : "filings"}`}
                      className="grid size-7 place-items-center rounded text-muted-foreground hover:bg-muted hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                    >
                      <ChevronRight className={cn("size-4 transition-transform duration-150 ease-out", expanded && "rotate-90")} aria-hidden />
                    </button>
                    <StockIdentity symbol={row.symbol} company={row.company} logoDomain={row.logo} />
                    <span className="hidden truncate text-sm text-muted-foreground lg:block">
                      {slug ? (
                        <Link href={marketPath(market.slug, `/sectors/${slug}`)} className={LINK}>
                          {sectorName.get(slug) ?? slug}
                        </Link>
                      ) : (
                        "—"
                      )}
                    </span>
                    <span className="tabular hidden text-right text-sm lg:block">{row.count}</span>
                    <span className="col-span-2 col-start-2 flex flex-wrap gap-1.5 lg:col-span-1 lg:col-start-auto">
                      {row.events.map((event) => (
                        <span
                          key={event.label}
                          className={cn(
                            "rounded px-1.5 py-0.5 text-xs font-medium",
                            CHIP[event.tone ?? "none"],
                          )}
                        >
                          {eventChip(event)}
                        </span>
                      ))}
                    </span>
                    <span
                      className={cn(
                        "tabular col-start-3 row-start-1 text-right text-sm lg:col-start-auto lg:row-start-auto",
                        move === null ? "text-muted-foreground" : move >= 0 ? "text-positive" : "text-negative",
                      )}
                    >
                      {move === null ? "—" : formatPercent(move, 1, true)}
                    </span>
                  </div>
                  {expanded ? (
                    <ul className="border-t bg-muted/30 px-3 py-1.5 lg:pl-14">
                      {row.filings.map((filing) => (
                        <li key={filing.key} className="flex flex-col gap-0.5 py-1.5 text-sm sm:flex-row sm:items-baseline sm:gap-4">
                          <time dateTime={filing.date} className="tabular shrink-0 text-xs text-muted-foreground sm:w-36">
                            {formatDateTimeIST(filing.date)}
                          </time>
                          <span className={cn("shrink-0 text-xs font-medium sm:w-40", TEXT[filing.tone ?? "none"])}>
                            {filing.event}
                          </span>
                          {filing.url ? (
                            <a href={filing.url} target="_blank" rel="noopener noreferrer" className={cn(LINK, "min-w-0")}>
                              <span className="min-w-0 break-words">{filing.title}</span>
                              <ExternalLink className="size-3 shrink-0 text-muted-foreground" aria-hidden />
                              <span className="sr-only">(opens in a new tab)</span>
                            </a>
                          ) : (
                            <span className="min-w-0 break-words">{filing.title}</span>
                          )}
                        </li>
                      ))}
                    </ul>
                  ) : null}
                </li>
              );
            })}
          </ul>
          {list.length > shown.length ? (
            <div className="border-t px-3 py-2">
              <button
                type="button"
                onClick={() => setShownCount((count) => count + PAGE)}
                className="rounded text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
              >
                Show {Math.min(PAGE, list.length - shown.length)} more of {list.length - shown.length}
              </button>
            </div>
          ) : null}
        </div>
      ) : (
        <div className="panel px-5 py-12 text-center">
          <p className="text-sm font-medium">{rows.length ? "No announcements match these filters." : "No announcements yet."}</p>
          <p className="mt-1 text-xs text-muted-foreground">
            {rows.length ? "Widen the window or clear a filter." : "They appear after the next filings run. Reload later."}
          </p>
        </div>
      )}
    </div>
  );
}

/** Each shown stock's daily closes, read once per symbol as it comes into view. */
function useCloses(symbols: string[]) {
  const market = useMarket();
  const [closes, setCloses] = useState<Record<string, { time: string; close: number }[]>>({});
  const [sessions, setSessions] = useState<string[] | null>(null);
  const wanted = symbols.filter((symbol) => !(symbol in closes)).join(",");

  useEffect(() => {
    let live = true;
    readObject<{ sessions?: string }>(market.code, "price-calendar").then((calendar) => {
      if (live) setSessions(calendar?.sessions ? (JSON.parse(calendar.sessions) as string[]) : []);
    });
    return () => {
      live = false;
    };
  }, [market.code]);

  useEffect(() => {
    if (!sessions || !wanted) return;
    let live = true;
    const batch = wanted.split(",");
    Promise.all(batch.map((symbol) => readObject<PriceSeriesRow>(market.code, "price-series", symbol))).then((series) => {
      if (!live) return;
      setCloses((held) => ({
        ...held,
        ...Object.fromEntries(batch.map((symbol, at) => [symbol, decodeSeries(series[at], sessions).points])),
      }));
    });
    return () => {
      live = false;
    };
  }, [market.code, sessions, wanted]);

  return closes;
}
