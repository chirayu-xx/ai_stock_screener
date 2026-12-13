"use client";

import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";

import { SearchInput } from "@/components/filters/live-search";
import { SegmentedControl } from "@/components/segmented-control";
import { announcementTabs, itemsFor, readOutcome, searchAnnouncements } from "@/lib/announcements.mjs";
import { formatDate } from "@/lib/format";
import { createClient } from "@/lib/supabase/client";
import { cn } from "@/lib/utils";

const SHOWN = 20;
const LINK =
  "inline-flex items-baseline gap-1 rounded hover:underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

type Rows = Parameters<typeof announcementTabs>[0];
type State = { status: "loading" } | { status: "error" } | { status: "ready"; rows: Rows };

/**
 * The Announcements tab: a company's NSE announcements by group, searchable, each
 * naming what happened (green or red by its impact) and linking the filing, read in the browser after the page
 * renders (company_announcements, D1 alone, through /api/d1), so the server render
 * does no extra work. Rules in lib/announcements.mjs.
 */
export function Announcements({ symbol }: { symbol: string }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [tab, setTab] = useState("all");
  const [all, setAll] = useState(false);
  const [query, setQuery] = useState("");
  const [attempt, setAttempt] = useState(0);

  useEffect(() => {
    let live = true;
    createClient()
      .from("company_announcements")
      .select("seq_id, announced_at, category, direction, event, subject, summary, url, detail, value_cr")
      .eq("market", "NSE")
      .eq("symbol", symbol.toUpperCase())
      .order("announced_at", { ascending: false })
      .limit(300)
      .then((result) => {
        if (live) setState(readOutcome(result) as State);
      });
    return () => {
      live = false;
    };
  }, [symbol, attempt]);

  if (state.status === "loading")
    return (
      <p role="status" className="text-sm text-muted-foreground">
        Loading announcements…
      </p>
    );
  if (state.status === "error")
    return (
      <div role="alert" className="flex flex-wrap items-baseline gap-x-3 gap-y-1 text-sm text-muted-foreground">
        <p>Announcements could not be loaded.</p>
        <button
          type="button"
          onClick={() => {
            setState({ status: "loading" });
            setAttempt((value) => value + 1);
          }}
          className="rounded font-medium text-foreground underline-offset-2 hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          Retry
        </button>
      </div>
    );
  const { tabs, items } = announcementTabs(state.rows, symbol);
  if (!tabs.length) return <p className="text-sm text-muted-foreground">No announcements in the last six months.</p>;
  const current = tabs.some((t) => t.id === tab) ? tab : "all";
  const rows = searchAnnouncements(itemsFor(items, current), query);
  const shown = all ? rows : rows.slice(0, SHOWN);
  const pick = (value: string) => {
    setTab(value);
    setAll(false);
  };
  return (
    <div className="flex flex-col gap-4">
      {/* A phone is narrower than the groups' track: a native select there, the track from md up. */}
      <select
        value={current}
        onChange={(event) => pick(event.target.value)}
        aria-label={`${symbol} announcement groups`}
        className="h-9 rounded-md border bg-card px-2 text-sm focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring md:hidden"
      >
        {tabs.map((t) => (
          <option key={t.id} value={t.id}>
            {t.label} ({t.count})
          </option>
        ))}
      </select>
      <div className="-mx-1 hidden overflow-x-auto overflow-y-hidden px-1 pb-1 md:block">
        <SegmentedControl
          label={`${symbol} announcement groups`}
          value={current}
          onChange={pick}
          options={tabs.map((t) => ({
            value: t.id,
            label: (
              <>
                {t.label} <span className="tabular ml-1 text-muted-foreground">{t.count}</span>
              </>
            ),
          }))}
        />
      </div>
      <SearchInput
        value={query}
        onChange={(value) => {
          setQuery(value);
          setAll(false);
        }}
        label={`Search ${symbol} announcements`}
        placeholder="Search announcements"
        className="max-w-sm"
      />
      <p aria-live="polite" className={query.trim() ? "text-sm text-muted-foreground" : "sr-only"}>
        {query.trim()
          ? rows.length
            ? `${rows.length} ${rows.length === 1 ? "announcement" : "announcements"}`
            : `No announcement matches “${query.trim()}”.`
          : ""}
      </p>
      <ul className={rows.length ? "divide-y border-y" : "hidden"}>
        {shown.map((item) => (
          <li key={item.key} className="flex flex-col gap-0.5 py-2 text-sm sm:flex-row sm:items-baseline sm:gap-4">
            <time dateTime={item.date} className="tabular shrink-0 text-xs text-muted-foreground sm:w-24">
              {formatDate(item.date)}
            </time>
            <span className={cn("shrink-0 text-xs font-medium sm:w-44", item.tone === "positive" && "text-positive", item.tone === "negative" && "text-negative")}>
              {item.event}
            </span>
            {item.url ? (
              <a href={item.url} target="_blank" rel="noopener noreferrer" className={`${LINK} min-w-0`}>
                <span className="min-w-0 break-words">{item.title}</span>
                <ExternalLink className="size-3 shrink-0 text-muted-foreground" aria-hidden />
                <span className="sr-only">(opens in a new tab)</span>
              </a>
            ) : (
              <span className="min-w-0 break-words">{item.title}</span>
            )}
          </li>
        ))}
      </ul>
      {rows.length > SHOWN ? (
        <button
          type="button"
          onClick={() => setAll((value) => !value)}
          aria-expanded={all}
          className="self-start rounded text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
        >
          {all ? "Show fewer" : `All ${rows.length}`}
        </button>
      ) : null}
    </div>
  );
}
