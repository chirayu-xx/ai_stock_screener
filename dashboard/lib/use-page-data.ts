"use client";

import { useEffect, useState } from "react";

import { keep, memoryValue, readKept } from "@/lib/page-cache.mjs";

/**
 * A static page's data, stale-while-revalidate (docs/static_pages_plan.md): the value kept
 * from the last visit is drawn at once -- from memory in the first frame of a client
 * navigation, from IndexedDB a moment after a cold load -- and `read`'s fresh value replaces
 * it. `data` is null only when nothing was ever kept: the one case a page shows its skeleton.
 * A failed read (null) keeps what is drawn. `key` null waits (no viewer yet). A new `version`
 * reads again under the same key, keeping what is drawn meanwhile (a page that refreshes itself).
 * `read` may hand over a `part` before it has everything: drawn only while no whole value is, and
 * never kept.
 */
export function usePageData<T>(key: string | null, read: (part: (value: T) => void) => Promise<T | null>, version = 0): T | null {
  const [state, setState] = useState<{ key: string | null; data: T | null }>(() => ({
    key,
    data: key ? ((memoryValue(key) as T | undefined) ?? null) : null,
  }));
  // A new key draws its own kept value, never the last key's.
  const data = state.key === key ? state.data : key ? ((memoryValue(key) as T | undefined) ?? null) : null;

  useEffect(() => {
    if (!key) return;
    let current = true;
    let fresh = false;
    let whole = memoryValue(key) !== undefined;
    readKept(key).then((kept) => {
      if (!current || fresh || kept === undefined) return;
      whole = true;
      setState({ key, data: kept as T });
    });
    read((value) => {
      if (current && !whole && !fresh) setState({ key, data: value });
    }).then(
      (value) => {
        if (!current || value === null) return;
        fresh = true;
        setState({ key, data: value });
        void keep(key, value);
      },
      () => undefined,
    );
    return () => {
      current = false;
    };
    // `read` is the caller's closure over `key`'s inputs; the key alone decides a re-read.
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [key, version]);

  return data;
}
