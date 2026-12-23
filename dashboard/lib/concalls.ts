import "server-only";

import type { MarketCode } from "@/lib/markets";
import { sharedRead } from "@/lib/home-cache";
import { createClient } from "@/lib/supabase/server";
import { readCallOutlooks, type LatestCall } from "@/lib/screener-reads";

/** `readCallOutlooks` for the browser's score preview (`/api/live?kind=calls`), one shared read per market and day. */
export async function getCallOutlooks(market: MarketCode, since: string): Promise<Record<string, LatestCall>> {
  return sharedRead("call-outlooks", market, 300, async (db) => readCallOutlooks(db ?? (await createClient()), market, since), [since]);
}
