"use client";

import { createContext, useContext, useEffect, useState, type ReactNode } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { useMarket } from "@/components/market-provider";
import { keep, pageKey } from "@/lib/page-cache.mjs";
import { createClient } from "@/lib/supabase/client";
import type { Watchlist } from "@/lib/types";
import { usePageData } from "@/lib/use-page-data";
import { sharedWatchlists } from "@/lib/watchlist-reads";

type Lists = {
  lists: Watchlist[] | null;
  failed: boolean;
  /** Apply a write that succeeded to the lists in hand, so nothing is read again for it. */
  edit: (change: (lists: Watchlist[]) => Watchlist[]) => void;
};

const ListsContext = createContext<Lists>({ lists: null, failed: false, edit: () => undefined });
export const useWatchlists = () => useContext(ListsContext);

/** One list changed, the others as they are. */
export const inList = (id: string, change: (list: Watchlist) => Watchlist) => (lists: Watchlist[]) =>
  lists.map((list) => (list.id === id ? change(list) : list));

/** The page's lists: the copy kept from the last visit, then the read the header's bell shares, then the viewer's own edits. */
export function WatchlistsProvider({ children }: { children: ReactNode }) {
  const market = useMarket();
  const viewer = useShellViewer();
  const key = viewer ? pageKey(viewer.id, market.code, "watchlists") : null;
  const [failed, setFailed] = useState(false);
  const read = usePageData<Watchlist[]>(key, () =>
    sharedWatchlists(createClient(), market.code).catch((error: unknown) => {
      console.error(error);
      setFailed(true);
      return null;
    }),
  );
  const [edited, setEdited] = useState<Watchlist[] | null>(null);
  useEffect(() => {
    if (key && edited) void keep(key, edited);
  }, [key, edited]);

  const edit: Lists["edit"] = (change) => setEdited((current) => change(current ?? read ?? []));
  return <ListsContext value={{ lists: edited ?? read, failed, edit }}>{children}</ListsContext>;
}
