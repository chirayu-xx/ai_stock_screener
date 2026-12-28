import { objectOutcome } from "@/lib/announcements.mjs";
import { readObject } from "@/lib/browser-objects";
import { OBJECTS_PATH } from "@/lib/object-gate.mjs";
import type { MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";

/** One row of live/NSE/announcements.json (workers/announcements.py object_row). */
export type RecentAnnouncement = {
  symbol: string;
  /** Left out of a day object where it is the link. */
  seq_id?: string;
  announced_at: string;
  category: string;
  direction: number;
  event?: string | null;
  title: string;
  /** The filing's link; absent in rows written before 12 Dec 2026. */
  url?: string | null;
};

/**
 * Recent announcements from an R2 object through /api/objects (no D1 or Supabase read): the
 * last 90 days of positive and negative ones, or, given an India date (`YYYY-MM-DD`), every
 * kept one filed that day. [] outside NSE and before the worker writes it; a failed read
 * (network, 401, 5xx) throws.
 */
export async function readRecentAnnouncements(market: MarketCode, day?: string): Promise<RecentAnnouncement[]> {
  if (market !== "NSE") return [];
  const { data } = await createClient().auth.getSession();
  const token = data.session?.access_token;
  if (!token) throw new Error("announcements: no session");
  const query = new URLSearchParams(day ? { market, name: "announcements-day", symbol: day } : { market, name: "announcements" });
  const response = await fetch(`${OBJECTS_PATH}?${query}`, { headers: { authorization: `Bearer ${token}` } }).catch(() => null);
  const outcome = objectOutcome(response?.status ?? 0);
  if (outcome === "missing") return [];
  if (outcome === "error" || !response) throw new Error(`announcements: ${response?.status ?? "network"}`);
  return ((await response.json()) as { rows?: RecentAnnouncement[] }).rows ?? [];
}

/**
 * The last week's positive and negative announcements, for a card that draws no more: their own small
 * object, else the 90 days they are cut from. Throws as that read does.
 */
export async function readWeekAnnouncements(market: MarketCode): Promise<RecentAnnouncement[]> {
  const week = market === "NSE" ? await readObject<{ rows?: RecentAnnouncement[] }>(market, "announcements-week") : null;
  return week?.rows ?? readRecentAnnouncements(market);
}
