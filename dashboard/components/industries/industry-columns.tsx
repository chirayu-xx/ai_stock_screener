import Link from "next/link";

import type { DataColumn } from "@/components/data-table";
import { PercentChange } from "@/components/percent-change";
import { breadthBand, industryPath, quadrantLabel, VIEWS } from "@/lib/industries.mjs";
import { marketPath, type Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

export type Rotation = { quadrant: string; rs_ratio: number; rs_momentum: number };
/** One row of `industries/{MARKET}/directory.json` (workers/industries.py). */
export type IndustryRow = {
  slug: string;
  name: string;
  sector: string | null;
  /** The basic industry's slug, on a Cupel sub-industry's row. */
  parent: string | null;
  parentName?: string | null;
  count: number;
  stage: string | null;
  dominant_stage: string | null;
  rs: number | null;
  rotation: Rotation | null;
  /** Its stocks' symbols, largest first; absent from a directory published before 23 Dec 2026. */
  m?: string[];
} & Record<"d1" | "w1" | "m1" | "m3" | "m6" | "y1" | "ytd", number | null> &
  Record<"e4w" | "e4w_w" | "e20w" | "e20w_w" | "e40w" | "e40w_w" | "s2" | "s2_w", number | null>;
/** `industries/{MARKET}/directory.json`, the table. */
export type IndustryDirectory = { run_date: string | null; last_session: string | null; industries: IndustryRow[] };
/** What a sub-industry carries on its parent's page (workers/industries.SUB_FIELDS). */
export type SubIndustryRow = Pick<IndustryRow, "slug" | "name" | "count" | "d1" | "m1" | "y1" | "rs" | "rotation">;

/** The quadrant in a word, coloured by its direction. */
export function Signal({ rotation }: { rotation: Rotation | null }) {
  const signal = quadrantLabel(rotation?.quadrant);
  return (
    <span
      className={cn(
        "text-xs font-medium",
        !signal && "text-muted-foreground",
        signal?.tone === "positive" && "text-positive",
        signal?.tone === "negative" && "text-negative",
        signal?.tone === "caution" && "text-caution",
      )}
    >
      {signal?.label ?? "—"}
    </span>
  );
}

/** A share of members, tinted by its band; `week` is its change in points since last week. */
function Share({ value, week }: { value: number | null; week?: number | null }) {
  const band = breadthBand(value);
  return (
    <span
      className={cn(
        "inline-flex min-w-14 items-baseline justify-end gap-1.5 rounded-md px-2 py-1",
        value === null && "text-muted-foreground",
        band?.tone === "positive" && (band.strength === 2 ? "bg-positive/20 text-positive" : "bg-positive/10 text-positive"),
        band?.tone === "negative" && (band.strength === 2 ? "bg-negative/20 text-negative" : "bg-negative/10 text-negative"),
      )}
    >
      {value === null ? "—" : `${value}%`}
      {week !== null && week !== undefined && value !== null ? (
        <span className={cn("text-[11px]", week > 0 ? "text-positive" : week < 0 ? "text-negative" : "text-muted-foreground")}>
          {week > 0 ? `+${week}` : week}
        </span>
      ) : null}
    </span>
  );
}

/** The name, linked to its page, over what it sits in. First in every table of industries. */
export function nameColumn<Row extends { slug: string; name: string }>(
  market: Market,
  label: string,
  under?: (row: Row) => string | null | undefined,
): DataColumn<Row> {
  return {
    id: "name",
    label,
    sortable: true,
    defaultDir: "asc",
    className: "w-36 max-w-36 sm:w-auto sm:max-w-[16rem]",
    cell: (row) => {
      const parent = under?.(row);
      return (
        <>
          <Link
            prefetch={false}
            href={marketPath(market.slug, industryPath(row.slug))}
            className="line-clamp-2 whitespace-normal rounded hover:underline focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            {row.name}
          </Link>
          {parent ? <span className="block truncate text-xs font-normal text-muted-foreground">{parent}</span> : null}
        </>
      );
    },
  };
}

type Changed = "d1" | "w1" | "m1" | "m3" | "m6" | "y1" | "ytd";
const change = (id: Changed, label: string) => ({
  id, label, numeric: true, sortable: true,
  cell: (row: Record<Changed, number | null>) => <PercentChange value={row[id]} />,
});
const share = (id: "e4w" | "e20w" | "e40w" | "s2", label: string, title: string, withWeek: boolean): DataColumn<IndustryRow> => ({
  id, label, title, numeric: true, sortable: true,
  cell: (row) => <Share value={row[id]} week={withWeek ? row[`${id}_w`] : null} />,
});

const count = { id: "count", label: "Stocks", numeric: true, sortable: true, cell: (row: { count: number }) => row.count };
const rs = {
  id: "rs", label: "RS rating", title: "Relative strength rating, 1 to 99, across industries", numeric: true, sortable: true,
  cell: (row: { rs: number | null }) => row.rs ?? "—",
};
const rotation = {
  id: "rotation", label: "Signal", title: "Relative rotation against the benchmark", sortable: true,
  cell: (row: { rotation: Rotation | null }) => <Signal rotation={row.rotation} />,
};

/** The table's columns for one of its views (lib/industries.mjs VIEWS), after the name. */
export function viewColumns(view: "overview" | "performance" | "breadth"): DataColumn<IndustryRow>[] {
  const week = view === "breadth";
  const all: Record<string, DataColumn<IndustryRow>> = {
    rotation,
    rs,
    e4w: share("e4w", "4w EMA", "Share of stocks above their 4-week EMA", week),
    e20w: share("e20w", "20w EMA", "Share of stocks above their 20-week EMA", week),
    e40w: share("e40w", "40w EMA", "Share of stocks above their 40-week EMA", week),
    s2: share("s2", "Stage 2", "Share of stocks in Stage 2", week),
    dominant_stage: {
      id: "dominant_stage", label: "Most in", title: "The stage most of its stocks are in",
      cell: (row) => <span className="text-xs text-muted-foreground">{row.dominant_stage ?? "—"}</span>,
    },
    d1: change("d1", "1D"),
    w1: change("w1", "1W"),
    m1: change("m1", "1M"),
    m3: change("m3", "3M"),
    m6: change("m6", "6M"),
    y1: change("y1", "1Y"),
    ytd: change("ytd", "YTD"),
  };
  return [count, ...VIEWS[view].map((id) => all[id])];
}

/** A split industry's list of its sub-industries. */
export function subColumns(market: Market): DataColumn<SubIndustryRow>[] {
  const changes = (["d1", "m1", "y1"] as const).map((id) => ({
    id, label: { d1: "1D", m1: "1M", y1: "1Y" }[id], numeric: true, cell: (row: SubIndustryRow) => <PercentChange value={row[id]} />,
  }));
  return [nameColumn<SubIndustryRow>(market, "Sub-industry"), count, ...changes, rs, rotation];
}
