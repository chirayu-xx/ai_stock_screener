"use client";

import { useState } from "react";

import { useShellViewer } from "@/components/browser-shell";
import { useMarket } from "@/components/market-provider";
import { pageKey } from "@/lib/page-cache.mjs";
import { usePageData } from "@/lib/use-page-data";

/**
 * A static page whose filters are in the URL: `read` gets the query and is kept under it
 * (`usePageData`), and a new query keeps the last page drawn until its own arrives, so a filter or
 * "Show more" never blanks the list. `fresh` is null while the page drawn is the last query's;
 * `failed` says the last read threw. A new `version` reads the same query again.
 */
export function useQueryPage<T>(name: string, query: string, read: (query: string, part: (value: T) => void) => Promise<T>, version = 0) {
  const market = useMarket();
  const viewer = useShellViewer();
  const [failed, setFailed] = useState(false);
  const fresh = usePageData<T>(
    viewer ? pageKey(viewer.id, market.code, query ? `${name}?${query}` : name) : null,
    (part) =>
      read(query, part).then(
        (value) => (setFailed(false), value),
        (error: unknown) => {
          console.error(`${name} failed`, error instanceof Error ? error.message : error);
          setFailed(true);
          return null;
        },
      ),
    version,
  );
  const [last, setLast] = useState<T | null>(null);
  if (fresh && fresh !== last) setLast(fresh);
  return { data: fresh ?? last, fresh, failed };
}
