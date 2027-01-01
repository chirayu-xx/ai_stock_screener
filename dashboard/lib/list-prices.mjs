/**
 * `/api/list-prices?market=NSE&from=2026-08-17&symbols=TCS,INFY`: the closes of a list's stocks in
 * one answer, for the Watchlists chart. A file a stock, read by the browser, took 15 s for 63
 * stocks (1 Jan 2027). Nothing is stored for it: the files are the price series the charts read.
 *
 * The reading is done beside the bucket, in Asia, by a small server that keeps what it read in
 * memory (prices-worker.mjs, its own Worker). India's requests land in Europe, from where 63 files
 * took 3-6 s. Measured there: 63 stocks 0.8-2.7 s the first time and 0.4 s from memory.
 */

import { SYMBOL, refuse, viewerOf } from "./object-gate.mjs";
import { decodeDeltas } from "./price-series.mjs";

export const LIST_PRICES_PATH = "/api/list-prices";
/** As long as a list can be (WATCHLIST_MAX_SYMBOLS). */
export const MOST_SYMBOLS = 200;
/** The series are rebuilt twice a week: an hour-old copy is at most an hour behind. */
const HOLD_MS = 3_600_000;
/** A stock's whole series is ~30 KB decoded; the server has 128 MB. */
const MOST_HELD = 2000;
const MARKETS = new Set(["NSE", "US"]);
const DAY = /^\d{4}-\d{2}-\d{2}$/;

const twice = (read) => read().catch(read);

/**
 * One market's price files, kept in memory as they are read.
 *
 * @param {{ get(key: string): Promise<{ body: ReadableStream } | null> }} bucket
 * @param {string} market
 * @param {() => number} [now]
 */
export function priceShelf(bucket, market, now = Date.now) {
  const held = new Map();
  let since = now();

  const file = async (key) => {
    const object = await bucket.get(`price-series/${market}/${key}.json.gz`);
    return object ? new Response(object.body.pipeThrough(new DecompressionStream("gzip"))).json() : null;
  };
  /** Kept as a promise, so two lists asking at once share a read; a failed one is not kept. */
  const once = (key, read) => {
    if (!held.has(key)) {
      const reading = twice(read);
      reading.catch(() => held.delete(key));
      held.set(key, reading);
    }
    return held.get(key);
  };
  const calendar = () =>
    once("calendar", async () => {
      const body = await file("calendar");
      if (!body?.sessions) throw new Error("no price calendar");
      return JSON.parse(body.sessions);
    });
  const series = (symbol) =>
    once(`symbols/${symbol}`, async () => {
      const row = await file(`symbols/${symbol}`);
      // Typed arrays: a tenth of the memory of a point an object.
      return row && { at: Int32Array.from(decodeDeltas(row.session_deltas)), paise: Int32Array.from(decodeDeltas(row.closes)) };
    });

  /**
   * Each stock's close on every session from `from`, null where it did not trade; null for a stock
   * with no series; `failed` names those whose file could not be read, which is not the same.
   *
   * @param {string[]} symbols
   * @param {string} from
   * @returns {Promise<{ sessions: string[], closes: Record<string, (number | null)[] | null>, failed: string[] }>}
   */
  return async function closes(symbols, from) {
    if (now() - since > HOLD_MS || held.size > MOST_HELD) {
      held.clear();
      since = now();
    }
    const [sessions, ...read] = await Promise.all([calendar(), ...symbols.map((symbol) => series(symbol).then((row) => ({ row }), () => null))]);
    const found = sessions.findIndex((day) => day >= from);
    const start = found === -1 ? sessions.length : found;
    const answer = { sessions: sessions.slice(start), closes: {}, failed: [] };
    symbols.forEach((symbol, index) => {
      if (!read[index]) return void answer.failed.push(symbol);
      const { row } = read[index];
      if (!row) return void (answer.closes[symbol] = null);
      const line = new Array(answer.sessions.length).fill(null);
      for (let i = row.at.length - 1; i >= 0 && row.at[i] >= start; i -= 1) {
        // A position past the calendar: the series is of a newer one than the calendar held.
        if (row.at[i] < sessions.length) line[row.at[i] - start] = row.paise[i] / 100;
      }
      answer.closes[symbol] = line;
    });
    return answer;
  };
}

/**
 * Read here and now, nothing held: `next dev`, and the site's Worker when the price server does not
 * answer. A Worker may not wait on a read another request began, so it cannot share a shelf.
 */
export function localCloses(bucket) {
  return (market, symbols, from) => priceShelf(bucket, market)(symbols, from);
}

/**
 * The price server's answer, or this Worker's own reading of the same files when it has no such
 * server or the server fails: slower, never wrong.
 *
 * @param {any} servers the LIST_PRICES binding
 * @param {any} bucket
 */
export function closesReader(servers, bucket) {
  const local = localCloses(bucket);
  if (!servers) return local;
  return (market, symbols, from) =>
    servers
      .get(servers.idFromName(market), { locationHint: "apac" })
      .closes(market, symbols, from)
      .catch((error) => {
        console.error("price server failed", error instanceof Error ? error.message : error);
        return local(market, symbols, from);
      });
}

/**
 * @param {Request} request
 * @param {(market: string, symbols: string[], from: string) => Promise<{ failed: string[] }>} closes
 * @param {(token: string) => Promise<Record<string, unknown> | null>} verify
 */
export async function serveListPrices(request, closes, verify) {
  const params = new URL(request.url).searchParams;
  const market = params.get("market") ?? "";
  const from = params.get("from") ?? "";
  const symbols = [...new Set((params.get("symbols") ?? "").split(","))];
  if (!MARKETS.has(market) || !DAY.test(from) || symbols.length > MOST_SYMBOLS || !symbols.every((symbol) => SYMBOL.test(symbol))) return refuse(400, "bad request");
  if (!(await viewerOf(request, verify))) return refuse(401, "unauthorized");
  const answer = await closes(market, symbols, from).catch((error) => {
    console.error("list prices failed", error instanceof Error ? error.message : error);
    return null;
  });
  if (!answer) return refuse(503, "prices could not be read");
  return new Response(JSON.stringify(answer), {
    headers: { "content-type": "application/json", "cache-control": answer.failed.length ? "no-store" : "private, max-age=300" },
  });
}
