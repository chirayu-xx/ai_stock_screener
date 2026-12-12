"use client";

import { useEffect, useState } from "react";
import { ExternalLink } from "lucide-react";

import { SearchInput } from "@/components/filters/live-search";
import { ImpactTag } from "@/components/stock/impact-tag";
import { SegmentedControl } from "@/components/segmented-control";
import { announcementTabs, itemsFor, searchAnnouncements } from "@/lib/announcements.mjs";
import { formatDate } from "@/lib/format";
import { createClient } from "@/lib/supabase/client";

const SHOWN = 20;
const LINK =
  "inline-flex items-baseline gap-1 rounded hover:underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

type Rows = Parameters<typeof announcementTabs>[0];
type State = { status: "loading" } | { status: "error" } | { status: "ready"; rows: Rows };

/**
 * The Announcements tab: a company's NSE announcements by category, searchable, each
 * with its impact and a link to the filing, read in the
 * browser after the page renders (company_announcements, D1 alone, through /api/d1), so
 * the server render does no extra work. Rules in lib/announcements.mjs.
 */
export function Announcements({ symbol }: { symbol: string }) {
  const [state, setState] = useState<State>({ status: "loading" });
  const [tab, setTab] = useState("all");
  const [all, setAll] = useState(false);
  const [query, setQuery] = useState("");

  useEffect(() => {
    let live = true;
    createClient()
      .from("company_announcements")
      .select("seq_id, announced_at, category, direction, subject, summary, url")
      .eq("market", "NSE")
      .eq("symbol", symbol.toUpperCase())
      .order("announced_at", { ascending: false })
      .limit(300)
      .then(({ data, error }) => {
        if (live) setState(error ? { status: "error" } : { status: "ready", rows: (data ?? []) as Rows });
      });
    return () => {
      live = false;
    };
  }, [symbol]);

  if (state.status === "loading") return <p className="text-sm text-muted-foreground">Loading announcements…</p>;
  if (state.status === "error") return <p className="text-sm text-muted-foreground">Announcements could not be loaded. Try again later.</p>;
  const { tabs, items } = announcementTabs(state.rows);
  if (!tabs.length) return <p className="text-sm text-muted-foreground">No announcements in the last six months.</p>;
  const current = tabs.some((t) => t.id === tab) ? tab : "all";
  const rows = searchAnnouncements(itemsFor(items, current), query);
  const shown = all ? rows : rows.slice(0, SHOWN);
  return (
    <div className="flex flex-col gap-4">
      {/* Scrolls sideways rather than wrapping the track on a phone. */}
      <div className="-mx-1 overflow-x-auto overflow-y-hidden px-1 pb-1">
        <SegmentedControl
          label={`${symbol} announcement categories`}
          value={current}
          onChange={(value) => {
            setTab(value);
            setAll(false);
          }}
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
      {!rows.length ? <p className="text-sm text-muted-foreground">No announcement matches “{query.trim()}”.</p> : null}
      <ul className={rows.length ? "divide-y border-y" : "hidden"}>
        {shown.map((item) => (
          <li key={item.key} className="flex flex-col gap-0.5 py-2 text-sm sm:flex-row sm:items-baseline sm:gap-4">
            <time dateTime={item.date} className="tabular shrink-0 text-xs text-muted-foreground sm:w-24">
              {formatDate(item.date)}
            </time>
            {current === "all" ? <span className="shrink-0 text-xs text-muted-foreground sm:w-36">{item.label}</span> : null}
            <ImpactTag impact={item.impact} className="shrink-0 sm:w-16" />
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
