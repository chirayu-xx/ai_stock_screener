/*
 * The candle chart's controls and the arithmetic behind its measuring tools
 * (components/stock/candle-chart.tsx, components/stock/chart-overlays.ts). Kept free of
 * the chart library so `node --test` runs it.
 */

const DAY = 86_400_000;

/**
 * Chart types. `type` is the library's candle type; Heikin Ashi is solid candles over
 * recomputed bars; Line is the area type with no fill.
 */
export const CHART_TYPES = [
  { value: "candles", label: "Candles", type: "candle_solid" },
  { value: "hollow", label: "Hollow candles", type: "candle_stroke" },
  { value: "heikin_ashi", label: "Heikin Ashi", type: "candle_solid" },
  { value: "bars", label: "Bars", type: "ohlc" },
  { value: "line", label: "Line", type: "area" },
  { value: "area", label: "Area", type: "area" },
];

/**
 * Heikin Ashi bars: close is the bar's average price, open the midpoint of the previous
 * Heikin Ashi bar's body, high and low widened to take both in. Volume and time as given.
 *
 * @template {{ timestamp: number, open: number, high: number, low: number, close: number, volume: number }} B
 * @param {B[]} bars
 * @returns {B[]}
 */
export function heikinAshi(bars) {
  const out = [];
  for (const bar of bars) {
    const prev = out[out.length - 1];
    const close = (bar.open + bar.high + bar.low + bar.close) / 4;
    const open = prev ? (prev.open + prev.close) / 2 : (bar.open + bar.close) / 2;
    out.push({ ...bar, open, close, high: Math.max(bar.high, open, close), low: Math.min(bar.low, open, close) });
  }
  return out;
}

/** The range buttons: how far back the chart opens. `months: null` is every bar. */
export const RANGES = [
  { value: "3M", months: 3 },
  { value: "6M", months: 6 },
  { value: "1Y", months: 12 },
  { value: "3Y", months: 36 },
  { value: "Max", months: null },
];

/**
 * How many of the bars fall in a range ending at the last bar; at least one.
 *
 * @param {{ timestamp: number }[]} bars
 * @param {number | null} months
 */
export function barsInRange(bars, months) {
  if (!bars.length) return 0;
  if (months === null) return bars.length;
  const end = new Date(bars[bars.length - 1].timestamp);
  const start = Date.UTC(end.getUTCFullYear(), end.getUTCMonth() - months, end.getUTCDate());
  return Math.max(1, bars.filter((bar) => bar.timestamp > start).length);
}

/** Price scales, by the library's y-axis names. */
export const SCALES = [
  { value: "normal", label: "Regular" },
  { value: "logarithm", label: "Logarithmic" },
  { value: "percentage", label: "Percent" },
];

/**
 * The indicators a viewer can add. `name` is the library's (MA is its simple average;
 * RS is ours, against the sector, and RSR the screener's daily RS rating); `main` draws on
 * the candles, the rest in a pane.
 */
export const INDICATORS = [
  { name: "MA", label: "Simple moving average", short: "SMA", main: true, calcParams: [50, 200] },
  { name: "EMA", label: "Exponential moving average", short: "EMA", main: true, calcParams: [21] },
  { name: "BOLL", label: "Bollinger Bands", short: "BOLL", main: true },
  { name: "SAR", label: "Parabolic SAR", short: "SAR", main: true },
  { name: "VOL", label: "Volume", short: "VOL", main: false, calcParams: [] },
  { name: "RS", label: "RS line vs sector", short: "RS", main: false },
  { name: "RSR", label: "RS rating", short: "RS Rating", main: false },
  { name: "RSI", label: "Relative Strength Index", short: "RSI", main: false, calcParams: [14] },
  { name: "MACD", label: "MACD", short: "MACD", main: false },
  { name: "DMI", label: "Directional Movement (with ADX)", short: "DMI", main: false },
  { name: "CCI", label: "Commodity Channel Index", short: "CCI", main: false },
  { name: "ROC", label: "Rate of change", short: "ROC", main: false },
  { name: "OBV", label: "On Balance Volume", short: "OBV", main: false },
];

export const DEFAULT_INDICATORS = ["MA", "VOL", "RS", "RSR"];

/**
 * The indicators stored for this browser, in catalogue order, or the defaults when the
 * text is absent or not ours.
 *
 * @param {string | null} text
 * @returns {string[]}
 */
export function readIndicators(text) {
  try {
    const stored = JSON.parse(text ?? "null");
    if (!Array.isArray(stored)) return DEFAULT_INDICATORS;
    return INDICATORS.map((indicator) => indicator.name).filter((name) => stored.includes(name));
  } catch {
    return DEFAULT_INDICATORS;
  }
}

const signed = (value, digits = 2) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(digits)}`;

/**
 * A measurer's reading between two points: price change, percent, bars and calendar days.
 *
 * @param {{ value: number, dataIndex: number, timestamp: number }} from
 * @param {{ value: number, dataIndex: number, timestamp: number }} to
 * @param {{ price?: boolean, time?: boolean }} [show]
 */
export function rangeLabel(from, to, { price = true, time = true } = {}) {
  const parts = [];
  if (price) {
    const change = to.value - from.value;
    const pct = from.value ? (change / from.value) * 100 : 0;
    parts.push(`${signed(change)} (${signed(pct)}%)`);
  }
  if (time) {
    const bars = Math.abs(to.dataIndex - from.dataIndex);
    const days = Math.round(Math.abs(to.timestamp - from.timestamp) / DAY);
    parts.push(`${bars} bar${bars === 1 ? "" : "s"}, ${days}d`);
  }
  return parts.join(" · ");
}

/**
 * A long or short position's target and stop as percentages of the entry, and the
 * reward-to-risk ratio; null ratio when the stop is at the entry.
 *
 * @param {number} entry
 * @param {number} target
 * @param {number} stop
 */
export function positionStats(entry, target, stop) {
  const reward = Math.abs(target - entry);
  const risk = Math.abs(entry - stop);
  return {
    targetPct: entry ? ((target - entry) / entry) * 100 : 0,
    stopPct: entry ? ((stop - entry) / entry) * 100 : 0,
    ratio: risk ? reward / risk : null,
  };
}

/**
 * "Target +8.20%" and "Stop −3.10% · R:R 2.65".
 *
 * @param {number} entry
 * @param {number} target
 * @param {number} stop
 */
export function positionLabels(entry, target, stop) {
  const { targetPct, stopPct, ratio } = positionStats(entry, target, stop);
  return {
    target: `Target ${signed(targetPct)}%`,
    stop: `Stop ${signed(stopPct)}%${ratio === null ? "" : ` · R:R ${ratio.toFixed(2)}`}`,
  };
}

/** Trend-based Fibonacci extension ratios. */
export const FIB_EXTENSIONS = [0, 0.618, 1, 1.618, 2.618];

/**
 * The extension's prices: the move from `a` to `b`, projected from `c` at each ratio.
 *
 * @param {number} a
 * @param {number} b
 * @param {number} c
 */
export function fibExtensionLevels(a, b, c) {
  return FIB_EXTENSIONS.map((ratio) => ({ ratio, value: c + (b - a) * ratio }));
}

/** Fibonacci time zones, in multiples of the distance between the two points. */
export const FIB_TIME_ZONES = [0, 1, 2, 3, 5, 8, 13, 21, 34, 55, 89];

/** Speed resistance fan: lines from the start through these fractions of the move. */
export const FIB_FAN = [1, 0.618, 0.5, 0.382];

/**
 * The volume-weighted average price from the bar at `from` to each later bar, on the
 * bar's typical price (high + low + close) / 3; null before `from` or while no volume
 * has traded.
 *
 * @param {{ high: number, low: number, close: number, volume?: number }[]} bars
 * @param {number} from
 * @returns {(number | null)[]}
 */
export function anchoredVwap(bars, from) {
  let priced = 0;
  let volume = 0;
  return bars.map((bar, index) => {
    if (index < from) return null;
    priced += ((bar.high + bar.low + bar.close) / 3) * (bar.volume ?? 0);
    volume += bar.volume ?? 0;
    return volume ? priced / volume : null;
  });
}

/**
 * The index of the first bar at or after `timestamp` (bars ascending); the bar count when
 * every bar is earlier. A drawing restored from storage keeps only times, not indexes.
 *
 * @param {{ timestamp: number }[]} bars
 * @param {number} timestamp
 */
export function barIndexAt(bars, timestamp) {
  let low = 0;
  let high = bars.length;
  while (low < high) {
    const mid = (low + high) >> 1;
    if (bars[mid].timestamp < timestamp) low = mid + 1;
    else high = mid;
  }
  return low;
}
