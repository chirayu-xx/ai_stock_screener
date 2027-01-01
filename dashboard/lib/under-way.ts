const reads = new Map<string, Promise<unknown>>();

/**
 * `read` shared by everyone who asks while it is under way: the header and the page open together
 * and ask for the same rows (28 Dec 2026: three watchlist reads and two of the bell a Home visit).
 * Nothing is kept once it lands, so a later read is a fresh one. In the browser only: on the
 * server one viewer's answer would reach another's request.
 */
export function underWay<T>(key: string, read: () => Promise<T>): Promise<T> {
  if (typeof window === "undefined") return read();
  const asked = reads.get(key) as Promise<T> | undefined;
  if (asked) return asked;
  const promise = read().finally(() => reads.delete(key));
  reads.set(key, promise);
  return promise;
}
