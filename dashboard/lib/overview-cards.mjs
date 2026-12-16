/**
 * Rules for the stock page Overview's three cards: the year's stage ribbon, the latest call's
 * dial and leading points. Drawing lives in components/stock/overview-cards.tsx.
 */

const DAY = 86_400_000;

function time(date) {
  const t = Date.parse(String(date ?? ""));
  return Number.isFinite(t) ? t : null;
}

/**
 * The past `days` up to `asOf` as stage segments, each [start, end] a fraction of the window:
 * the latest Stage 2 advance (entry to exit, or to now while it lasts) and the current stage
 * since it began. What the record does not date stays unmarked, never guessed.
 * @returns {{ stage: string, start: number, end: number }[]}
 */
export function stageRibbon(row, asOf, days = 365) {
  const end = time(asOf);
  if (end === null || !row?.stage) return [];
  const begin = end - days * DAY;
  const at = (t) => Math.min(1, Math.max(0, (t - begin) / (end - begin)));
  const segments = [];
  const add = (stage, from, to) => {
    if (from === null || to === null || to <= begin || from >= end) return;
    const start = at(from);
    const stop = at(to);
    if (stop > start) segments.push({ stage, start, end: stop });
  };
  const current = time(row.stage_entry_date);
  const inAdvance = row.stage === "Stage 2";
  const s2Entry = time(row.stage2_entry_date);
  if (s2Entry !== null && !inAdvance) add("Stage 2", s2Entry, time(row.stage2_exit_date) ?? current);
  add(row.stage, inAdvance ? (s2Entry ?? current) : current, end);
  return segments;
}

/** The `count` statements that moved the outlook most, either way, largest first. */
export function leadingPoints(points, count = 3) {
  return [...(points ?? [])]
    .filter((item) => Number.isFinite(item?.points) && item.points !== 0)
    .sort((a, b) => Math.abs(b.points) - Math.abs(a.points))
    .slice(0, count);
}

/**
 * The end of a 0-100 dial's arc: a half circle of `radius` from 9 o'clock (0) over the top to
 * 3 o'clock (100). Out-of-range scores are held at the ends.
 * @returns {{ x: number, y: number }}
 */
export function dialPoint(score, radius) {
  const share = Math.min(100, Math.max(0, Number(score) || 0)) / 100;
  const angle = Math.PI * (1 - share);
  return { x: Math.round(radius * Math.cos(angle) * 100) / 100, y: Math.round(-radius * Math.sin(angle) * 100) / 100 };
}
