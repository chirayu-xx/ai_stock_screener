"use client";

import { useEffect, useState } from "react";

import { readObject } from "@/lib/browser-objects";
import { nextPollDelay } from "@/lib/live-quotes.mjs";
import type { MarketCode } from "@/lib/markets";

/** Coming back to the tab reads again only past this; a quick tab flip asks for nothing. */
const REVISIT_MS = 60_000;

/**
 * Today's index lines (`intraday`, lib/intraday.mjs; `index-days`, lib/index-lines.mjs), read in the browser from R2 through
 * /api/objects, which the Worker answers before Next loads (about 1 ms of CPU).
 * Asked again when the worker's next run should have landed, as the live quotes
 * are, and not at all while the tab is hidden. Undefined until the first read answers, null when there is none.
 */
export function useIntraday<T extends { written_at?: string }>(market: MarketCode, name: "intraday" | "index-days" | null = "intraday"): T | null | undefined {
  const [data, setData] = useState<T | null | undefined>(undefined);

  useEffect(() => {
    if (!name) return;
    let timer: ReturnType<typeof setTimeout> | undefined;
    let stopped = false;
    let writtenAt: string | null = null;
    let readAt = 0;

    const load = async () => {
      clearTimeout(timer);
      if (document.visibilityState !== "visible") return;
      readAt = Date.now();
      const next = await readObject<T>(market, name);
      if (stopped) return;
      if (next) {
        writtenAt = next.written_at ?? null;
        setData(next);
      } else setData((kept) => kept ?? null);
      timer = setTimeout(load, nextPollDelay(writtenAt, Date.now()));
    };
    const onVisibility = () => {
      if (document.visibilityState === "visible" && Date.now() - readAt > REVISIT_MS) void load();
    };

    void load();
    document.addEventListener("visibilitychange", onVisibility);
    return () => {
      stopped = true;
      clearTimeout(timer);
      document.removeEventListener("visibilitychange", onVisibility);
    };
  }, [market, name]);

  return data;
}
