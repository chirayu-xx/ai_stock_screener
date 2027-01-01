/**
 * A watchlist as an index of its own, to set beside the market's. Pure, so `node --test` runs it.
 *
 * Equal weight: the level is split evenly over the stocks on the list, and split again each time
 * one joins. Between joins nothing is rebalanced, so a list added in one day moves by the plain
 * average of its stocks' returns, and the stocks' contributions add up to the list's change.
 * Only stocks still on the list can be counted: a removed one leaves no record.
 *
 * @typedef {{ time: string, close: number }} Close
 * @typedef {{ symbol: string, points: Close[], addedOn?: string | null }} Member
 */

/** The calendar day, `YYYY-MM-DD`, of an instant in a market's own time. */
export function marketDay(instant, timeZone) {
  return new Intl.DateTimeFormat("en-CA", { timeZone, year: "numeric", month: "2-digit", day: "2-digit" }).format(new Date(instant));
}

/**
 * Where a stock's count starts: the close of the day it was added, or the last one before it. A
 * stock listed later than `from` starts at its own first close. -1 with no closes.
 */
function startAt(points, from) {
  return points.length ? Math.max(0, points.findLastIndex((point) => point.time <= from)) : -1;
}

/** The session a stock is counted from, or null with no closes. */
export function countedFrom(points, from) {
  return points[startAt(points, from)]?.time ?? null;
}

/** A stock's return from the day it was added, percent; null with no close to measure from. */
export function returnSince(points, from) {
  const start = points[startAt(points, from)];
  return start?.close > 0 ? (points.at(-1).close / start.close - 1) * 100 : null;
}

/**
 * The list's level by session (100 at the start) and each stock's share of its change, in
 * percentage points. `from` counts every stock from one day; without it each joins when added.
 *
 * @param {Member[]} members
 * @param {string | null} [from]
 * @returns {{ points: { time: string, value: number }[], contributions: { symbol: string, points: number }[], left: string[] }}
 */
export function listIndex(members, from = null) {
  const left = [];
  const joining = new Map();
  for (const member of members) {
    const day = from ?? member.addedOn;
    const at = day ? startAt(member.points, day) : -1;
    if (!(member.points[at]?.close > 0)) {
      left.push(member.symbol);
      continue;
    }
    const time = member.points[at].time;
    joining.set(time, [...(joining.get(time) ?? []), { symbol: member.symbol, points: member.points, at, value: 0, put: 0, gain: 0 }]);
  }

  const sessions = [...new Set([...joining.values()].flat().flatMap((position) => position.points.slice(position.at).map((point) => point.time)))].sort();
  const held = [];
  const points = [];
  let level = 100;
  for (const time of sessions) {
    for (const position of held) {
      // A session the stock did not trade leaves it at its last close.
      const next = position.points[position.at + 1];
      if (next?.time !== time) continue;
      position.value *= next.close / position.points[position.at].close;
      position.at += 1;
    }
    if (held.length) level = held.reduce((sum, position) => sum + position.value, 0);
    const joiners = joining.get(time);
    if (joiners) {
      for (const position of held) position.gain += position.value - position.put;
      held.push(...joiners);
      for (const position of held) position.value = position.put = level / held.length;
    }
    points.push({ time, value: level });
  }
  const contributions = held
    .map((position) => ({ symbol: position.symbol, points: position.gain + position.value - position.put }))
    .sort((a, b) => b.points - a.points);
  return { points, contributions, left };
}

/** An index's change over the list's own span: from its last level on or before the list's first session. */
export function changeOver(points, from) {
  const last = points.at(-1);
  const start = points.findLast((point) => point.time <= from);
  return last && start && start.value > 0 ? (last.value / start.value - 1) * 100 : null;
}
