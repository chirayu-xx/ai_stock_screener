"use client";

import { useEffect, useState } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { useMarket } from "@/components/market-provider";
import { keep, memoryValue, pageKey, readKept } from "@/lib/page-cache.mjs";
import { underWay } from "@/lib/under-way";
import { missingFrom } from "@/lib/watchlist-news.mjs";

type Held<T> = { stamp: string; values: Record<string, T | null> };

/**
 * A value a stock, kept between visits under `stamp` (the run it is of, a slot of time): only the
 * stocks not held under it are read, all in one call. So a return visit, a switch of list or a
 * stock taken off asks for nothing, and a stock added asks for itself.
 *
 * Until the new stamp's values land, the last one's are drawn. A symbol absent from `values` is
 * still being read; null means there is none. `read` leaves out a stock it could not read: it is
 * named in `unread`, and asked for again on the next visit rather than kept as having none.
 */
export function useBySymbol<T>(name: string, stamp: string | null, symbols: string[], read: (symbols: string[]) => Promise<Record<string, T | null>>) {
  const market = useMarket();
  const viewer = useShellViewer();
  const key = viewer ? pageKey(viewer.id, market.code, name) : null;
  const [held, setHeld] = useState<Held<T> | null>(() => (key ? ((memoryValue(key) as Held<T> | undefined) ?? null) : null));
  const [failed, setFailed] = useState(false);
  const [unread, setUnread] = useState<string[]>([]);
  const wanted = symbols.join(",");

  useEffect(() => {
    if (!key) return;
    let current = true;
    (async () => {
      const kept = (await readKept(key)) as Held<T> | undefined;
      if (current && kept) setHeld(kept);
      if (!stamp || !wanted) return;
      const missing = missingFrom(kept, stamp, wanted.split(","));
      if (!missing.length) return;
      const found = await underWay(`${key}:${stamp}:${missing}`, () => read(missing));
      const next = {
        stamp,
        values: { ...(kept?.stamp === stamp ? kept.values : {}), ...found },
      };
      void keep(key, next);
      if (!current) return;
      setFailed(false);
      setUnread(missing.filter((symbol) => !(symbol in found)));
      setHeld(next);
    })().catch((error: unknown) => {
      console.error(`${name} failed`, error);
      if (current) setFailed(true);
    });
    return () => {
      current = false;
    };
    // `read` is the caller's closure; the stamp and the symbols say when its answer changes.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, stamp, wanted]);

  return { values: held?.values ?? null, failed, unread };
}
