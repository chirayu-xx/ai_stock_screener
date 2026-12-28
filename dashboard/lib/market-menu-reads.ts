import { readRecentAnnouncements } from "@/lib/announcement-reads";
import { readObject } from "@/lib/browser-objects";
import { readMarketBreadth } from "@/lib/home-data";
import { LIVE_MOVERS_LIMIT } from "@/lib/live-market";
import { readLiveMovers } from "@/lib/live-movers-reads";
import {
  announcementsEntry,
  breadthEntry,
  flowsEntry,
  INDIA_ONLY,
  indicesEntry,
  industriesEntry,
  moversEntry,
  sectorsEntry,
} from "@/lib/market-menu.mjs";
import type { MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";
import { liveApi } from "@/lib/supabase/lazy-client";
import { readLiveBreadth } from "@/lib/use-live-breadth";
import type { LiveSector } from "@/lib/use-live-sectors";

type Entry = ReturnType<typeof moversEntry>;
/** Each Market page's entry by its path; a page still being read is absent. */
export type MarketMenu = Record<string, Entry>;

/**
 * The Market menu's figures, read in the browser when the menu opens and never before: the
 * objects the pages themselves show, so a figure here is the figure there. `part` is handed
 * the menu as each read lands. null when nothing at all could be read.
 */
export async function loadMarketMenu(market: MarketCode, liveFromR2: boolean, part: (menu: MarketMenu) => void): Promise<MarketMenu | null> {
  const db = createClient();
  const nse = market === "NSE";
  let menu: MarketMenu = nse ? {} : { "/announcements": INDIA_ONLY, "/flows": INDIA_ONLY };
  const add = (entries: MarketMenu) => {
    menu = { ...menu, ...entries };
    part(menu);
  };
  // The prices' own session: a figure from an earlier one says its date.
  const live = readLiveMovers(db, market, LIVE_MOVERS_LIMIT, false).catch(() => null);
  const latest = live.then((read) => read?.session ?? null);

  await Promise.all([
    live.then((read) => add({ "/market": moversEntry(market, read), "/indices": indicesEntry(market, read) })),
    Promise.all([readObject<{ sectors?: object[] }>(market, "sector-directory"), liveApi({ market, kind: "sectors" }), latest]).then(([directory, now, session]) =>
      add({ "/sectors": sectorsEntry(directory?.sectors, (now.data as { rows?: LiveSector[] } | null)?.rows, session) }),
    ),
    Promise.all([readObject(market, "industry-directory"), readObject<{ rows?: LiveSector[] }>(market, "live-industries"), latest]).then(([directory, now, session]) =>
      add({ "/industries": industriesEntry(directory, now?.rows, session) }),
    ),
    Promise.all([readBreadth(market, liveFromR2).catch(() => null), latest]).then(([breadth, session]) => add({ "/breadth": breadthEntry(breadth, session) })),
    ...(nse
      ? [
          Promise.all([readObject<{ rows?: object[] }>(market, "fii-dii-flows"), latest]).then(([flows, session]) => add({ "/flows": flowsEntry(flows?.rows, session) })),
          readRecentAnnouncements(market)
            .catch(() => null)
            .then((rows) => add({ "/announcements": announcementsEntry(rows) })),
        ]
      : []),
  ]);
  return Object.values(menu).some((entry) => entry !== INDIA_ONLY && entry.figure) ? menu : null;
}

/** The whole market's counts: the live ones once a session has traded since the charts, else the last close's. */
async function readBreadth(market: MarketCode, liveFromR2: boolean) {
  // Together: outside a session the live answer has no counts, and asking the second after it cost a second.
  const [{ data }, published] = await Promise.all([
    readLiveBreadth(market, { scope: "market", name: "" }, liveFromR2),
    readMarketBreadth(createClient(), market).catch(() => null),
  ]);
  const live = data as { session: string; counts: Record<string, number> | null } | null;
  if (live?.counts) return { session: live.session, counts: live.counts };
  if (!published) return null;
  const last = published.dates.length - 1;
  return {
    session: published.dates[last],
    counts: Object.fromEntries(Object.entries(published.series).map(([key, values]) => [key, values[last]])),
  };
}
