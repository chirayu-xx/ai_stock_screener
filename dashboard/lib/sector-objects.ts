import "server-only";

import { getCloudflareContext } from "@opennextjs/cloudflare";

import { getViewer } from "@/lib/auth";
import type { MarketCode } from "@/lib/markets";
import { sharedMemo } from "@/lib/shared-memo.mjs";

/**
 * The sector pages' data: R2 objects only, written once an evening by
 * tools/publish_market_breadth.py (workers/sectors.py). No table, no
 * Supabase read. `sectors/{MARKET}/directory.json` lists every sector;
 * `sectors/{MARKET}/{slug}.json` holds one sector's level, valuation and
 * members.
 *
 * The objects bypass row-level security, so the viewer's access is checked
 * here before anything is read. They carry no rating, rank or score.
 */

/** A sector as the directory lists it. Changes are percent; null where the level does not reach back. */
export type SectorEntry = {
  name: string;
  slug: string;
  last_session: string | null;
  d1: number | null;
  m1: number | null;
  y1: number | null;
  count: number;
  total_cap: number | null;
  advancing: number;
  declining: number;
  traded: number;
};

export type SectorDirectory = { market: MarketCode; run_date: string; sectors: SectorEntry[] };

/** One member. `pct` fields (d1, m3, y1, dy) are percent; roe and rg are ratios. */
export type SectorMember = {
  s: string;
  c: string | null;
  mc: number | null;
  pe: number | null;
  pb: number | null;
  roe: number | null;
  dy: number | null;
  rg: number | null;
  d1: number | null;
  m3: number | null;
  y1: number | null;
  tv: number | null;
};

export type SectorObject = SectorEntry & {
  market: MarketCode;
  run_date: string;
  summary: {
    count: number;
    total_cap: number | null;
    cap_weighted_pe: number | null;
    median_pe: number | null;
    median_pb: number | null;
    median_roe: number | null;
    median_yield: number | null;
    no_positive_pe: number;
    advancing: number;
    declining: number;
    traded: number;
  };
  pe_buckets: { label: string; count: number }[];
  /** The cap-weighted level as `market_breadth` encodes an index row (metric `c`, hundredths). */
  level: { sessions: string; series: string } | null;
  members: SectorMember[];
};

type R2Bucket = { get(key: string): Promise<{ text(): Promise<string> } | null> };

/** Written once an evening; five minutes keeps every viewer on one parse per instance. */
const memo = sharedMemo<unknown>(300_000, 40);

const SLUG = /^[a-z0-9-]{1,80}$/;

async function load<T>(path: string): Promise<T | null> {
  let bucket: R2Bucket | undefined;
  try {
    bucket = (getCloudflareContext().env as Record<string, unknown>).MARKET_DATA as R2Bucket | undefined;
  } catch {
    bucket = undefined;
  }
  if (!bucket) {
    console.warn(`sector objects: no MARKET_DATA binding for ${path}`);
    return null;
  }
  const object = await bucket.get(path);
  return object ? (JSON.parse(await object.text()) as T) : null;
}

async function read<T>(market: MarketCode, name: string, folder = "sectors"): Promise<T | null> {
  if (!(await getViewer())) return null;
  const path = `${folder}/${market}/${name}.json`;
  return memo(path, () => load<T>(path), (value) => value !== null) as Promise<T | null>;
}

/** NSE's equity indices with candles, and NSE's group for each (workers/index_bars.py `directory.json`). */
export type IndexBarDirectory = {
  last_session: string | null;
  indices: {
    name: string;
    slug: string;
    group: string;
    members?: number | null;
    last_session?: string;
    close?: number | null;
    d1?: number | null;
    m1?: number | null;
    y1?: number | null;
  }[];
};

/** The index candles' directory, or null where none is published (every market but NSE). */
export function readIndexBarDirectory(market: MarketCode): Promise<IndexBarDirectory | null> {
  return market === "NSE" ? read<IndexBarDirectory>(market, "directory", "index-bars") : Promise.resolve(null);
}

/** `{symbol: [index slug, ...]}`: the NSE indices each stock is listed in (workers/index_bars.py), or null. */
export function readIndexSymbols(market: MarketCode): Promise<Record<string, string[]> | null> {
  return market === "NSE" ? read<Record<string, string[]>>(market, "symbols", "index-members") : Promise.resolve(null);
}

/** One NSE index's constituents (`index-members/NSE/{slug}.json`, workers/index_bars.py), or null. */
export async function readIndexMembers(market: MarketCode, slug: string): Promise<{ symbol: string; company: string | null }[] | null> {
  if (market !== "NSE" || !SLUG.test(slug)) return null;
  const object = await read<{ members: { symbol: string; company: string | null }[] }>(market, slug, "index-members");
  return object?.members ?? null;
}

/** Every sector of the market, or null when the directory has not been published. */
export function readSectorDirectory(market: MarketCode): Promise<SectorDirectory | null> {
  return read<SectorDirectory>(market, "directory");
}

/** `symbols.json`: each member's page slug and, for NSE, its NSE industry; null when not published. */
export type SectorSymbols = { symbols?: Record<string, string>; industries?: Record<string, string> };
export function readSectorSymbols(market: MarketCode): Promise<SectorSymbols | null> {
  return read<SectorSymbols>(market, "symbols");
}

/** One sector by its slug, or null when there is none. */
export function readSector(market: MarketCode, slug: string): Promise<SectorObject | null> {
  if (!SLUG.test(slug) || ["directory", "weights", "symbols"].includes(slug)) return Promise.resolve(null);
  return read<SectorObject>(market, slug);
}
