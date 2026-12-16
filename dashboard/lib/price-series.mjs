/**
 * Reader for the encoded daily price series.
 *
 * The writer is `workers/price_series.py`; this is the other half of that
 * contract and the two must agree exactly. Three delta-encoded JSON arrays per
 * symbol -- positions in the shared trading calendar, adjusted close in minor currency units (paise or cents),
 * and volume -- chosen because a price series is smooth, so successive
 * differences are one or two digits where absolute values are six.
 *
 * A gap in `sessionDeltas` is a session the symbol did not trade. It is left as
 * a gap rather than forward-filled: a thin stock that traded eleven times in a
 * year should look like eleven observations, not a flat line.
 */

/** Paise per rupee. Prices are stored as integers to avoid float drift. */
const PAISE = 100;

/**
 * Undo delta encoding.
 *
 * @param {string | number[] | null | undefined} text JSON text (Supabase, R2), or the array D1's reads already parsed
 * @returns {number[]}
 */
export function decodeDeltas(text) {
  if (!text) return [];
  const numbers = typeof text === "string" ? JSON.parse(text) : text;
  if (!Array.isArray(numbers) || numbers.length === 0) return [];
  const out = new Array(numbers.length);
  out[0] = numbers[0];
  for (let index = 1; index < numbers.length; index += 1) {
    out[index] = out[index - 1] + numbers[index];
  }
  return out;
}

/**
 * Expand an encoded row into ascending `{ time, close, volume }` points.
 *
 * `time` is a plain `YYYY-MM-DD` string, which is what lightweight-charts wants
 * for a daily series -- passing epoch seconds would re-introduce the timezone
 * question that a daily bar does not have.
 *
 * Returns `[]` rather than throwing on a malformed row, because a broken chart
 * must not take the rest of the stock page down with it. Misalignment is
 * reported through `ok` so a caller can surface it.
 *
 * @param {{session_deltas: string, closes: string, volumes: string} | null | undefined} row
 * @param {string[]} sessions ISO dates, ascending
 * @returns {{ok: boolean, points: {time: string, close: number, volume: number}[]}}
 */
export function decodeSeries(row, sessions) {
  if (!row || !sessions?.length) return { ok: false, points: [] };

  const indices = decodeDeltas(row.session_deltas);
  const closes = decodeDeltas(row.closes);
  const volumes = decodeDeltas(row.volumes);

  if (indices.length !== closes.length || indices.length !== volumes.length) {
    return { ok: false, points: [] };
  }

  const points = [];
  for (let index = 0; index < indices.length; index += 1) {
    const day = sessions[indices[index]];
    // A position past the end of the calendar means the series was published
    // against a newer calendar than the one read. Skip rather than plotting the
    // point at `undefined`, which lightweight-charts renders at the epoch.
    if (day === undefined) continue;
    points.push({
      time: day,
      close: closes[index] / PAISE,
      volume: volumes[index],
    });
  }
  return { ok: true, points };
}

/**
 * Simple moving average over `close`, aligned to the same points.
 *
 * Emits nothing until the window is full. A 200-day average computed from 30
 * observations is not a 200-day average, and drawing it would put a confident
 * line in exactly the region where there is least information.
 *
 * @param {{time: string, close: number}[]} points
 * @param {number} window
 * @returns {{time: string, value: number}[]}
 */
export function movingAverage(points, window) {
  if (!points?.length || window < 1) return [];
  const out = [];
  let sum = 0;
  for (let index = 0; index < points.length; index += 1) {
    sum += points[index].close;
    if (index >= window) sum -= points[index - window].close;
    if (index >= window - 1) {
      out.push({ time: points[index].time, value: sum / window });
    }
  }
  return out;
}

/** Range buttons, in trading sessions. `null` means the whole series. */
export const RANGES = [
  { label: "1M", sessions: 21 },
  { label: "6M", sessions: 126 },
  { label: "1Y", sessions: 252 },
  { label: "3Y", sessions: 756 },
  { label: "5Y", sessions: 1260 },
  { label: "Max", sessions: null },
];

/**
 * The trailing slice a range button selects.
 *
 * Moving averages are computed on the *full* series and sliced afterwards, so
 * a 1M view still shows a true 200-day average rather than one restarted from
 * the left edge of the window. That is the difference between an average and a
 * line that merely looks like one.
 *
 * @template {{time: string}} T
 * @param {T[]} points
 * @param {number | null} sessions
 * @returns {T[]}
 */
export function sliceRange(points, sessions) {
  if (!points?.length) return [];
  if (!sessions || sessions >= points.length) return points;
  return points.slice(points.length - sessions);
}

/**
 * Append the daily tail to the published base series.
 *
 * The base is rebuilt from the archive only periodically because it is
 * back-adjusted, and an append cannot restate history across a new split. In
 * between, `screener_history` supplies one point per session.
 *
 * A tail point on or before the base's last session is dropped rather than
 * appended: the two sources can both cover a day around a rebuild, and a
 * duplicate timestamp makes lightweight-charts throw on an unordered series.
 * The base wins that overlap because it is the adjusted one.
 *
 * Only `time` is read, so any point shape passes through -- the Returns page
 * merges closes without volumes.
 *
 * @template {{time: string}} T
 * @param {T[]} base
 * @param {T[]} tail
 * @returns {T[]}
 */
export function withTail(base, tail) {
  if (!tail?.length) return base ?? [];
  if (!base?.length) return [...tail].sort((a, b) => (a.time < b.time ? -1 : 1));
  const lastBase = base[base.length - 1].time;
  const seen = new Set();
  const extra = [];
  for (const point of tail) {
    if (point.time <= lastBase || seen.has(point.time)) continue;
    seen.add(point.time);
    extra.push(point);
  }
  extra.sort((a, b) => (a.time < b.time ? -1 : 1));
  return base.concat(extra);
}

/**
 * The daily tail, read from the rank history the stock page already holds.
 *
 * Both come from `screener_history`: the page reads its newest `limit` rows
 * for the rank chart, and the tail is the rows after the base series' last
 * session. Reading the tail separately cost a round trip that could only start
 * once the base series had arrived, because the cutoff is the base's own last
 * session -- the longest chain on the page.
 *
 * The history covers the tail when it is not a full window (it is then every
 * row there is) or when its oldest row is on or before the cutoff. Otherwise
 * the base is older than the window and this returns null, and the caller
 * reads the tail itself. Rows without a positive price are dropped, as the
 * dedicated read does.
 *
 * @param {{observed_on: string, current_price: number | null, volume?: number | null}[]} history ascending
 * @param {string} after the base series' last session
 * @param {number} limit the window the history was read with
 * @returns {{time: string, close: number, volume: number}[] | null}
 */
export function tailFromHistory(history, after, limit) {
  const rows = history ?? [];
  const complete = rows.length < limit || (rows.length > 0 && rows[0].observed_on <= after);
  if (!complete) return null;
  return rows
    .filter((row) => row.observed_on > after && row.current_price !== null && Number(row.current_price) > 0)
    .map((row) => ({
      time: row.observed_on,
      close: Number(row.current_price),
      volume: row.volume === null || row.volume === undefined ? 0 : Number(row.volume),
    }));
}

/**
 * Trim a series to the visible window, keeping only what overlaps it.
 *
 * @template {{time: string}} T
 * @param {T[]} series
 * @param {string | undefined} from ISO date of the first visible point
 * @returns {T[]}
 */
export function clipFrom(series, from) {
  if (!from) return series;
  return series.filter((point) => point.time >= from);
}

/**
 * The return between two sessions the viewer picks on the chart, earlier first
 * whichever was clicked first. A time between sessions (an untraded day) takes
 * the next traded session. Null when either end is off the series or the start
 * close is not positive: a return on nothing is not a number.
 *
 * @param {{ time: string, close: number }[]} points sorted by time
 * @param {string} a
 * @param {string} b
 */
export function measureReturn(points, a, b) {
  const [first, last] = a <= b ? [a, b] : [b, a];
  const from = points.findIndex((point) => point.time >= first);
  let to = -1;
  for (let i = points.length - 1; i >= 0; i -= 1) {
    if (points[i].time <= last) {
      to = i;
      break;
    }
  }
  if (from < 0 || to < 0 || to < from || !(points[from].close > 0)) return null;
  const start = points[from];
  const end = points[to];
  return {
    from: start,
    to: end,
    change: end.close - start.close,
    pct: (end.close / start.close - 1) * 100,
    sessions: to - from,
  };
}

/**
 * Each range button's return: the last close against the close the range's
 * window starts from (Max: the first close). Null where the series is shorter
 * than the range, the same rule that hides that button.
 *
 * @param {{ time: string, close: number }[]} points
 * @param {{ label: string, sessions: number | null }[]} ranges
 * @returns {Record<string, number | null>}
 */
export function rangeReturns(points, ranges = RANGES) {
  const out = {};
  const last = points[points.length - 1];
  for (const range of ranges) {
    const base =
      range.sessions === null ? points[0] : points.length > range.sessions ? points[points.length - 1 - range.sessions] : null;
    out[range.label] = last && base && base.close > 0 ? (last.close / base.close - 1) * 100 : null;
  }
  return out;
}
