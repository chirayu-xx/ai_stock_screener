/**
 * What a static page last showed, kept so the next visit draws at once (docs/static_pages_plan.md):
 * in memory for the tab's life and in IndexedDB across visits. A page draws the kept value,
 * then its fresh read replaces it. Keys carry the viewer, so a shared device never shows one
 * account's page to another; signing out clears the store (clearPageCache).
 */

/** Bumped when a kept value's shape changes, so an old one is never drawn. */
export const CACHE_VERSION = 2;
const DB_NAME = "cupel-pages";
const STORE = "pages";

const memory = new Map();

/** A key scoped to the viewer and market, e.g. "u123:NSE:flows". */
export function pageKey(viewer, market, name) {
  return `${viewer}:${market}:${name}`;
}

/** A value as it is kept. */
export function entryFor(value, now = Date.now()) {
  return { version: CACHE_VERSION, savedAt: now, value };
}

/** The kept value, or undefined when there is none of this version. */
export function usable(entry) {
  return entry && entry.version === CACHE_VERSION ? entry.value : undefined;
}

/** Whether a kept figure of a run still stands: of this run, and kept under `maxAgeMs` ago. */
export function keptForRun(kept, runDate, maxAgeMs, now = Date.now()) {
  return Boolean(kept) && kept.runDate === runDate && now - kept.at < maxAgeMs;
}

/** The value kept in memory for `key`, synchronously (a client navigation draws it in its first frame). */
export function memoryValue(key) {
  return usable(memory.get(key));
}

let opening;
function store(indexedDB = globalThis.indexedDB) {
  if (!indexedDB) return Promise.resolve(null);
  opening ??= new Promise((resolve) => {
    const request = indexedDB.open(DB_NAME, 1);
    request.onupgradeneeded = () => request.result.createObjectStore(STORE);
    request.onsuccess = () => resolve(request.result);
    request.onerror = () => resolve(null); // private mode or a refused store: memory alone
  });
  return opening;
}

function run(mode, act) {
  return store().then(
    (db) =>
      db &&
      new Promise((resolve) => {
        const request = act(db.transaction(STORE, mode).objectStore(STORE));
        request.onsuccess = () => resolve(request.result);
        request.onerror = () => resolve(undefined);
      }),
  );
}

/** The kept value for `key`: memory first, then IndexedDB (copied back into memory). */
export async function readKept(key) {
  const hot = memoryValue(key);
  if (hot !== undefined) return hot;
  const entry = await run("readonly", (s) => s.get(key)).catch(() => undefined);
  const value = usable(entry);
  if (value !== undefined) memory.set(key, entry);
  return value;
}

/** Keep `value` for `key`, in memory at once and in IndexedDB when it can. */
export function keep(key, value) {
  const entry = entryFor(value);
  memory.set(key, entry);
  return run("readwrite", (s) => s.put(entry, key)).catch(() => undefined);
}

/** Forget every kept page (sign-out). */
export function clearPageCache() {
  memory.clear();
  return run("readwrite", (s) => s.clear()).catch(() => undefined);
}
