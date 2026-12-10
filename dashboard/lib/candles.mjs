import { listing } from "./listing.mjs";
import { isIndexTicker } from "./indices.mjs";
import { isLive } from "./live-quotes.mjs";
import { decodeRow, indexPoints } from "./market-breadth.mjs";

/*
 * The stock page's candles (components/stock/candle-chart.tsx): Yahoo's bars for every
 * interval, read in the browser through /api/candles (lib/candle-gate.mjs), with the
 * live quote moving the last bar. Our own price series holds closes only, so the
 * candles are Yahoo's, as TradingView's BSE candles were TradingView's: neither is
 * restated for demergers or rights issues.
 */

const DAY = 86_400_000;

/**
 * Each interval's Yahoo request. The ranges are the longest Yahoo serves at that
 * granularity (checked 6 Dec 2026): 5m and 15m go back 60 days, 60m two years, and
 * `range=max` turns weekly bars into monthly or quarterly ones, so W and M ask for
 * 20 and 30 years. `ms` is the bar's length (a month at its shortest); `ttl` how
 * long a fetched series is served from the edge cache.
 *
 * @type {Record<"5m" | "15m" | "1h" | "D" | "W" | "M", { yahoo: string, range: string, period: { type: "minute" | "hour" | "day" | "week" | "month", span: number }, ms: number, ttl: number }>}
 */
export const INTERVALS = {
  "5m": { yahoo: "5m", range: "5d", period: { type: "minute", span: 5 }, ms: 5 * 60_000, ttl: 60 },
  "15m": { yahoo: "15m", range: "1mo", period: { type: "minute", span: 15 }, ms: 15 * 60_000, ttl: 60 },
  "1h": { yahoo: "60m", range: "6mo", period: { type: "hour", span: 1 }, ms: 60 * 60_000, ttl: 300 },
  D: { yahoo: "1d", range: "5y", period: { type: "day", span: 1 }, ms: DAY, ttl: 300 },
  W: { yahoo: "1wk", range: "20y", period: { type: "week", span: 1 }, ms: 7 * DAY, ttl: 3600 },
  M: { yahoo: "1mo", range: "30y", period: { type: "month", span: 1 }, ms: 28 * DAY, ttl: 3600 },
};

export const DEFAULT_INTERVAL = "D";

export const TIME_ZONES = { NSE: "Asia/Kolkata", US: "America/New_York" };

/**
 * Yahoo's ticker for a symbol, as `ticker_for` names it (screener/markets.py): an NSE
 * symbol takes `.NS`, a BSE-only name already carries `.BO`, a US ticker is as stored.
 *
 * @param {string} market
 * @param {string} symbol
 */
export function yahooTicker(market, symbol) {
  if (market === "US" || isIndexTicker(market, symbol)) return symbol;
  return listing(symbol).exchange === "BSE" ? symbol : `${symbol}.NS`;
}

/**
 * The Yahoo chart URL and cache lifetime for one request, or null for an unknown
 * market or interval. `symbol` is already checked against the gate's pattern.
 *
 * @param {string | null} market
 * @param {string} symbol
 * @param {string | null} interval
 * @returns {{ url: string, ttl: number } | null}
 */
export function candleRequest(market, symbol, interval) {
  if (!Object.hasOwn(TIME_ZONES, market ?? "") || !Object.hasOwn(INTERVALS, interval ?? "")) return null;
  const spec = INTERVALS[interval];
  const ticker = yahooTicker(market, symbol);
  const query = new URLSearchParams({ interval: spec.yahoo, range: spec.range, includePrePost: "false" });
  return { url: `https://query1.finance.yahoo.com/v8/finance/chart/${encodeURIComponent(ticker)}?${query}`, ttl: spec.ttl };
}

const price = (value) => typeof value === "number" && Number.isFinite(value) && value > 0;

/**
 * Yahoo's chart response as ascending `{ timestamp, open, high, low, close, volume }`
 * bars, timestamps in epoch ms. A bar with a missing price is dropped. Yahoo ends a
 * weekly or monthly series with the day's own bar and an intraday one with the closing
 * print; either is folded into the bar before it, so its close stands and no period is
 * drawn twice.
 *
 * @param {any} json
 * @param {string} interval
 */
export function yahooBars(json, interval) {
  const result = json?.chart?.result?.[0];
  const times = Array.isArray(result?.timestamp) ? result.timestamp : [];
  const quote = result?.indicators?.quote?.[0] ?? {};
  const bars = [];
  times.forEach((seconds, i) => {
    const [open, high, low, close] = [quote.open?.[i], quote.high?.[i], quote.low?.[i], quote.close?.[i]];
    if (![open, high, low, close].every(price)) return;
    const timestamp = seconds * 1000;
    const prev = bars[bars.length - 1];
    if (prev && timestamp <= prev.timestamp) return;
    const volume = typeof quote.volume?.[i] === "number" && quote.volume[i] > 0 ? quote.volume[i] : 0;
    bars.push({ timestamp, open, high, low, close, volume });
  });
  const ms = INTERVALS[interval]?.ms ?? 0;
  const tail = bars.at(-1);
  // The closing print: one price, no volume, a whole interval on in a 5m or 15m series.
  const print = tail && tail.volume === 0 && tail.high === tail.low && ms < DAY;
  if (bars.length >= 2 && (tail.timestamp - bars.at(-2).timestamp < ms || print)) {
    const last = bars.pop();
    const prev = bars.at(-1);
    bars[bars.length - 1] = { ...prev, close: last.close, high: Math.max(prev.high, last.high), low: Math.min(prev.low, last.low) };
  }
  return bars;
}

/** An NSE index's intervals: NSE publishes one bar a session (workers/index_bars.py), so no intraday. */
export const INDEX_INTERVALS = ["D", "W", "M"];

/**
 * An index object (`index-bars/NSE/{slug}.json.gz`: `d` dates, `o h l c v` columns) as
 * ascending daily bars, each stamped at the session's midnight in the exchange's zone so
 * it dates to its own session (withQuote, latestBefore). [] when missing or malformed.
 *
 * @param {{ d?: string[], o?: number[], h?: number[], l?: number[], c?: number[], v?: number[] } | null | undefined} object
 * @param {string} timeZone
 */
export function indexBars(object, timeZone) {
  const { d, o, h, l, c, v } = object ?? {};
  if (!Array.isArray(d) || ![o, h, l, c].every((column) => Array.isArray(column) && column.length === d.length)) return [];
  // shortcut: only NSE publishes index bars; a US source would add its zone's offset here.
  if (timeZone !== TIME_ZONES.NSE) return [];
  const bars = [];
  d.forEach((day, i) => {
    const timestamp = Date.parse(`${day}T00:00:00+05:30`);
    if (!Number.isFinite(timestamp) || ![o[i], h[i], l[i], c[i]].every(price)) return;
    bars.push({ timestamp, open: o[i], high: h[i], low: l[i], close: c[i], volume: Number(v?.[i]) > 0 ? Number(v[i]) : 0 });
  });
  return bars;
}

/**
 * Daily bars folded into weekly (Monday to Friday) or monthly ones, as Yahoo serves a
 * stock's W and M: the first open, highest high, lowest low, last close and summed
 * volume, stamped at the period's first session. Any other interval returns `bars`.
 *
 * @param {{ timestamp: number, open: number, high: number, low: number, close: number, volume: number }[]} bars ascending daily
 * @param {string} interval
 * @param {string} timeZone
 */
export function periodBars(bars, interval, timeZone) {
  if (interval !== "W" && interval !== "M") return bars;
  const period = (ms) => {
    const day = exchangeDate(ms, timeZone);
    if (interval === "M") return day.slice(0, 7);
    const at = new Date(`${day}T00:00:00Z`);
    at.setUTCDate(at.getUTCDate() - ((at.getUTCDay() + 6) % 7));
    return at.toISOString().slice(0, 10);
  };
  const out = [];
  let key = null;
  for (const bar of bars) {
    const next = period(bar.timestamp);
    const last = out.at(-1);
    if (last && next === key) {
      out[out.length - 1] = { ...last, high: Math.max(last.high, bar.high), low: Math.min(last.low, bar.low), close: bar.close, volume: last.volume + bar.volume };
    } else {
      out.push({ ...bar });
      key = next;
    }
  }
  return out;
}

/** Intervals the RS line is drawn at: the sector level is one close a session. */
export const RS_INTERVALS = new Set(["D", "W", "M"]);

/**
 * A sector's published level (`sectors/{MARKET}/{slug}.json` `level`, workers/sectors.py)
 * as ascending `{ date, close }`; [] when missing or malformed.
 *
 * @param {{ sessions: string, series: string } | null | undefined} level
 * @returns {{ date: string, close: number }[]}
 */
export function sectorLevels(level) {
  return indexPoints(decodeRow(level)).map(({ time, value }) => ({ date: time, close: value }));
}

/**
 * How far the stock has beaten (or trailed) its sector since the bar at `from` (the first
 * bar on screen), in percent: 0 there, so the line and its legend read "since the left
 * edge" however much history is loaded. Each daily, weekly or monthly bar is set against
 * the level's last close before the next bar opens -- the bar's own session, or a week's
 * or month's last -- and the last bar against the latest level, so a session one side
 * missed does not break the line. Null before the level begins. When the bar at `from`
 * has no level, the first bar that has one is the base.
 *
 * @param {{ timestamp: number, close: number }[]} bars
 * @param {{ date: string, close: number }[]} levels
 * @param {string} timeZone the exchange's, to date each bar
 * @param {number} [from] epoch ms of the base bar; the first bar when absent
 * @returns {(number | null)[]}
 */
export function relativeStrength(bars, levels, timeZone, from = -Infinity) {
  const ratios = latestBefore(bars, levels, timeZone).map((j, i) => (j < 0 ? null : bars[i].close / levels[j].close));
  const at = bars.findIndex((bar, i) => bar.timestamp >= from && ratios[i] !== null);
  const base = at >= 0 ? ratios[at] : ratios.find((ratio) => ratio !== null);
  return ratios.map((ratio) => (ratio === null || !base ? null : (ratio / base - 1) * 100));
}

/**
 * For each bar, the index of the last dated point before the next bar opens (the bar's own
 * session, or a week's or month's last); the last bar takes the latest point; -1 before
 * the points begin.
 *
 * @param {{ timestamp: number }[]} bars
 * @param {{ date: string }[]} points ascending by date
 * @param {string} timeZone
 * @returns {number[]}
 */
function latestBefore(bars, points, timeZone) {
  const at = [];
  let j = -1;
  bars.forEach((bar, i) => {
    const next = bars[i + 1];
    const before = next ? exchangeDate(next.timestamp, timeZone) : null;
    while (j + 1 < points.length && (before === null || points[j + 1].date < before)) j += 1;
    at.push(j);
  });
  return at;
}

/**
 * The screener's daily RS rating rows (`screener_history` `observed_on`, `rs_rating`) as
 * ascending `{ date, value }`, without the sessions it was not rated.
 *
 * @param {{ observed_on: string, rs_rating: number | string | null }[] | null | undefined} rows
 * @returns {{ date: string, value: number }[]}
 */
export function ratingPoints(rows) {
  return (rows ?? [])
    .filter((row) => row.rs_rating !== null && row.rs_rating !== undefined && Number.isFinite(Number(row.rs_rating)))
    .map((row) => ({ date: row.observed_on, value: Number(row.rs_rating) }))
    .sort((a, b) => (a.date < b.date ? -1 : a.date > b.date ? 1 : 0));
}

/**
 * The RS rating on each bar: the last rating before the next bar opens, so a weekly or
 * monthly bar reads its period's last rating. Null before the ratings begin.
 * shortcut: a rating is carried across sessions the stock was not rated, however many;
 * cap the carry if gaps of weeks show up.
 *
 * @param {{ timestamp: number }[]} bars
 * @param {{ date: string, value: number }[]} ratings
 * @param {string} timeZone
 * @returns {(number | null)[]}
 */
export function ratingSeries(bars, ratings, timeZone) {
  return latestBefore(bars, ratings, timeZone).map((j) => (j < 0 ? null : ratings[j].value));
}

/**
 * "+31.6%", "-4.0%", "0.0%".
 *
 * @param {number} value
 */
export function signedPercent(value) {
  const rounded = Math.round(value * 10) / 10;
  return `${rounded > 0 ? "+" : ""}${(rounded === 0 ? 0 : rounded).toFixed(1)}%`;
}

const dayFormat = new Map();
function exchangeDate(ms, timeZone) {
  if (!dayFormat.has(timeZone)) dayFormat.set(timeZone, new Intl.DateTimeFormat("en-CA", { timeZone }));
  return dayFormat.get(timeZone).format(ms);
}

/**
 * The chart's last bar after a live quote: the same bar moved, a new bar when the
 * quote is from a later period, or null when it changes nothing (an older quote,
 * no price). An intraday bar's grid starts at the open, so a later bar is the last
 * one plus whole intervals; a daily bar is the quote's session.
 *
 * @param {{ timestamp: number, open: number, high: number, low: number, close: number, volume: number } | undefined} last
 * @param {{ price: number, traded_at: string, session: string, volume: number | null, previous_close?: number | null, day_high?: number | null, day_low?: number | null } | null} quote
 * @param {string} interval
 * @param {string} timeZone
 */
export function withQuote(last, quote, interval, timeZone) {
  const spec = INTERVALS[interval];
  if (!last || !quote || !spec || !price(quote.price)) return null;
  const at = Date.parse(quote.traded_at);
  if (!Number.isFinite(at) || at < last.timestamp) return null;
  const p = quote.price;
  const daily = interval === "D";
  const moved = (bar) => ({ ...bar, close: p, high: Math.max(bar.high, p), low: Math.min(bar.low, p) });
  const dayVolume = (bar) => (daily && quote.volume != null && quote.volume > 0 ? { ...bar, volume: quote.volume } : bar);
  let start = last.timestamp;
  if (spec.ms < DAY) {
    start += Math.floor((at - last.timestamp) / spec.ms) * spec.ms;
  } else if (daily) {
    const lastDate = exchangeDate(last.timestamp, timeZone);
    if (quote.session < lastDate) return null;
    start += Math.round((Date.parse(quote.session) - Date.parse(lastDate)) / DAY) * DAY;
  }
  // shortcut: a weekly or monthly quote only moves the last bar; Yahoo's series already holds the current period's.
  if (start === last.timestamp) return dayVolume(moved(last));
  if (!daily) return { timestamp: start, open: p, high: p, low: p, close: p, volume: 0 };
  // A new session's bar (an NSE index's: its bars end at the last close) takes the day's range;
  // shortcut: live_quotes keeps no open, so the previous close stands in; store one if gaps matter.
  const open = price(quote.previous_close) ? Number(quote.previous_close) : p;
  const high = Math.max(open, p, price(quote.day_high) ? Number(quote.day_high) : p);
  const low = Math.min(open, p, price(quote.day_low) ? Number(quote.day_low) : p);
  return dayVolume({ timestamp: start, open, high, low, close: p, volume: 0 });
}

// How far back before the quote's session a session Yahoo has not added yet is looked for.
// shortcut: Yahoo's late bars were days old (8-10 Dec 2026); widen this if an older one shows up.
const RECENT_DAYS = 14;

/** The first date looked at, and the dates the daily bars hold from it. */
function recentDates(days, session, timeZone) {
  const since = new Date(Date.parse(session) - RECENT_DAYS * DAY).toISOString().slice(0, 10);
  const have = new Set();
  for (let i = days.length - 1; i >= 0; i--) {
    const date = exchangeDate(days[i].timestamp, timeZone);
    if (date < since) break;
    have.add(date);
  }
  return { since, have };
}

/**
 * Whether daily bars lack a weekday in the fortnight before the quote's session, from their
 * first bar. During the NSE session Yahoo serves many names without a recent daily bar and
 * adds it later: yesterday's (8-9 Dec 2026), or one three sessions back (MANAKSTEEL lacked
 * 7 Dec on 10 Dec). A holiday or a day the stock did not trade only costs one hourly read
 * that finds nothing to add.
 *
 * @param {{ timestamp: number }[]} days ascending daily
 * @param {Parameters<typeof withQuote>[1] | null} quote
 * @param {string} timeZone
 */
export function lacksSession(days, quote, timeZone) {
  if (!days.length || !Number.isFinite(Date.parse(quote?.session))) return false;
  const { since, have } = recentDates(days, quote.session, timeZone);
  const first = exchangeDate(days[0].timestamp, timeZone);
  for (let t = Date.parse(first > since ? first : since); ; t += DAY) {
    const date = new Date(t).toISOString().slice(0, 10);
    if (date >= quote.session) return false;
    if (new Date(t).getUTCDay() % 6 !== 0 && !have.has(date)) return true;
  }
}

/**
 * Daily bars with the sessions they lack in the fortnight before the quote's session
 * filled from hourly bars, each session folded from its hours. One newer than every earlier
 * daily bar takes the quote's previous close: the exchange's official close (NSE's is the
 * last half hour's average, not the last trade). The same array when nothing is missing.
 *
 * @param {{ timestamp: number, open: number, high: number, low: number, close: number, volume: number }[]} days ascending daily
 * @param {{ timestamp: number, open: number, high: number, low: number, close: number, volume: number }[]} hours ascending hourly
 * @param {Parameters<typeof withQuote>[1]} quote
 * @param {string} timeZone
 */
export function withMissingSessions(days, hours, quote, timeZone) {
  const at = days.findLastIndex((bar) => exchangeDate(bar.timestamp, timeZone) < quote.session);
  if (at < 0) return days;
  const { since, have } = recentDates(days, quote.session, timeZone);
  // From the newest hour back to the fortnight's start: only those hours are read.
  const sessions = [];
  const dates = [];
  for (let i = hours.length - 1; i >= 0; i--) {
    const bar = hours[i];
    const date = exchangeDate(bar.timestamp, timeZone);
    if (date < since) break;
    if (date >= quote.session || have.has(date)) continue;
    const day = dates[0] === date ? sessions[0] : null;
    if (day) {
      sessions[0] = { ...day, timestamp: bar.timestamp, open: bar.open, high: Math.max(day.high, bar.high), low: Math.min(day.low, bar.low), volume: day.volume + bar.volume };
    } else {
      sessions.unshift({ ...bar });
      dates.unshift(date);
    }
  }
  if (!sessions.length) return days;
  const latest = sessions.at(-1);
  if (price(quote.previous_close) && latest.timestamp > days[at].timestamp) {
    const close = Number(quote.previous_close);
    sessions[sessions.length - 1] = { ...latest, close, high: Math.max(latest.high, close), low: Math.min(latest.low, close) };
  }
  // Only the fortnight's bars are re-sorted.
  const cut = days.findLastIndex((bar) => bar.timestamp < sessions[0].timestamp) + 1;
  return [...days.slice(0, cut), ...[...days.slice(cut), ...sessions].sort((a, b) => a.timestamp - b.timestamp)];
}

/**
 * An index's last bar at `interval` after a live quote, from its daily bars: the quote
 * moves or adds the day, and W and M are folded again, so Monday's quote opens a new
 * week rather than moving last week's. Null when the quote changes nothing.
 *
 * @param {{ timestamp: number, open: number, high: number, low: number, close: number, volume: number }[]} days ascending daily
 * @param {Parameters<typeof withQuote>[1]} quote
 * @param {string} interval D, W or M
 * @param {string} timeZone
 */
export function indexWithQuote(days, quote, interval, timeZone) {
  const last = days.at(-1);
  const day = withQuote(last, quote, "D", timeZone);
  if (!day) return null;
  const merged = day.timestamp === last.timestamp ? [...days.slice(0, -1), day] : [...days, day];
  // A month has at most 23 sessions, so the last 31 days hold the whole last period.
  return periodBars(merged.slice(-31), interval, timeZone).at(-1);
}

/**
 * Whether the candle chart's last bar pulses: it is the bar a live quote moved
 * (`movedAt`, that bar's timestamp) and the quote is still live, the line chart's rule.
 *
 * @param {number | null} movedAt
 * @param {number | undefined} lastTimestamp the chart's last bar
 * @param {{ fetched_at?: string | null } | null} quote
 * @param {number} now epoch ms
 */
export function candlePulses(movedAt, lastTimestamp, quote, now) {
  return movedAt !== null && movedAt === lastTimestamp && isLive(quote?.fetched_at, now);
}
