import { objectOutcome } from "@/lib/announcements.mjs";
import { OBJECTS_PATH } from "@/lib/object-gate.mjs";
import type { MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";

/** One row of live/NSE/announcements.json (workers/announcements.py object_row). */
export type RecentAnnouncement = {
  symbol: string;
  seq_id: string;
  announced_at: string;
  category: string;
  direction: number;
  event?: string | null;
  title: string;
  /** The filing's link; absent in rows written before 12 Dec 2026. */
  url?: string | null;
};

/**
 * The last 90 days of positive and negative announcements, from the R2 object through
 * /api/objects (no D1 or Supabase read). [] outside NSE and before the worker first writes
 * it; a failed read (network, 401, 5xx) throws.
 */
export async function readRecentAnnouncements(market: MarketCode): Promise<RecentAnnouncement[]> {
  if (market !== "NSE") return [];
  const { data } = await createClient().auth.getSession();
  const token = data.session?.access_token;
  if (!token) throw new Error("announcements: no session");
  const query = new URLSearchParams({ market, name: "announcements" });
  const response = await fetch(`${OBJECTS_PATH}?${query}`, { headers: { authorization: `Bearer ${token}` } }).catch(() => null);
  const outcome = objectOutcome(response?.status ?? 0);
  if (outcome === "missing") return [];
  if (outcome === "error" || !response) throw new Error(`announcements: ${response?.status ?? "network"}`);
  return ((await response.json()) as { rows?: RecentAnnouncement[] }).rows ?? [];
}
