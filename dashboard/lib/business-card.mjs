// The Overview's Business card (NSE): the company's own operating figures and where its sales come from, in short. The
// figures, their order and whether a move is good are business.mjs's, as on the Financials tab this card opens.

import { driversView, MISSING, partName, plansAhead, yearEarlier } from "./business.mjs";

const FIGURES = 4;
const PLANS = 3;
/** Shares, times and days: how well it runs. What it builds, sells or lends is a number of something, and comes first. */
const RATES = new Set(["%", "x", "days", "bps"]);
const isRate = (unit) => RATES.has(unit) || /\//.test(String(unit).replace(/\/(annum|day)$/, ""));
const SEGMENTS = 3;
/** A part of sales too small to say where they come from, as an unallocated line of a filing is. */
const LEAST_SHARE = 1;

/** "Planned capacity", "Capacity" and "Capacity planned" are one subject under the heading Planned. */
const subject = (label) => label.replace(/^planned | planned$/i, "").replace(/^[a-z]/, (letter) => letter.toUpperCase());

/** One plan a subject, so three lines are three subjects: the company's own before a part's, then the soonest due. */
function plansOf(file, now) {
  const due = (plan) => plan.end ?? Infinity;
  const first = (a, b) => Number(Boolean(a.scope)) - Number(Boolean(b.scope)) || (due(a) === due(b) ? 0 : due(a) - due(b));
  const bySubject = new Map();
  for (const plan of plansAhead(file, now).sort(first)) if (!bySubject.has(subject(plan.label))) bySubject.set(subject(plan.label), plan);
  return [...bySubject.values()]
    .sort((a, b) => Number(isRate(a.unit)) - Number(isRate(b.unit)) || (due(a) === due(b) ? 0 : due(a) - due(b)))
    .slice(0, PLANS)
    .map(({ label, scope, period, text }) => ({ key: subject(label), name: subject(label), part: scope ? partName(scope) : null, period, text }));
}

/**
 * @param {Parameters<typeof driversView>[0] | null} file the company's drivers
 * @param {ReturnType<typeof import("./business.mjs").segmentsView>} segments its newest filed table
 * @returns {{title: string, opens: "drivers" | "segments", caption: string | null,
 *   figures: {key: string, label: string, text: string, change: {text: string, tone: "good" | "bad" | "none"} | null}[],
 *   planned: {key: string, name: string, part: string | null, period: string | null, text: string}[],
 *   segments: {name: string, share: number}[], period: string | null} | null} null where the company states none of them
 */
export function businessCard(file, segments, now = Date.now()) {
  const planned = file ? plansOf(file, now) : [];
  const view = file?.drivers?.length ? driversView(file) : null;
  // One period only: a figure last given a year ago does not stand beside this quarter's.
  const latest = (view?.rows ?? []).filter((row) => row.cells.at(-1) !== MISSING);
  // What can be compared comes first; within that, the industry's own order.
  const figures = [...latest.filter((row) => row.change), ...latest.filter((row) => !row.change)]
    .slice(0, planned.length ? FIGURES - 1 : FIGURES)
    .map((row) => ({ key: row.key, label: row.label, text: row.cells.at(-1), change: row.change }));
  const parts = (segments?.rows ?? []).filter((row) => row.share >= LEAST_SHARE).sort((a, b) => b.share - a.share);
  const split = parts.length > 1;
  if (!figures.length && !planned.length && !split) return null;
  const rest = parts.slice(SEGMENTS);
  const period = view?.columns.at(-1);
  return {
    title: (figures.length || planned.length) && split ? "Drivers and segments" : split ? "Segments" : "Drivers",
    opens: figures.length || planned.length ? "drivers" : "segments",
    caption: figures.length
      ? `${figures[0].label}${view.part ? `, ${view.part}` : ""} · ${period}${figures[0].change ? ` vs ${yearEarlier(period)}` : ""}`
      : null,
    figures,
    planned,
    segments: split
      ? [
          ...parts.slice(0, SEGMENTS).map(({ name, share }) => ({ name, share })),
          ...(rest.length ? [{ name: rest.length === 1 ? rest[0].name : `${rest.length} others`, share: rest.reduce((sum, row) => sum + row.share, 0) }] : []),
        ]
      : [],
    period: split ? segments.period : null,
  };
}
