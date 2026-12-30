// The Overview's Business card (NSE): the company's own operating figures and where its sales come from, in short. The
// figures, their order and whether a move is good are business.mjs's, as on the Financials tab this card opens.

import { driversView, MISSING, yearEarlier } from "./business.mjs";

const FIGURES = 4;
const SEGMENTS = 3;
/** A part of sales too small to say where they come from, as an unallocated line of a filing is. */
const LEAST_SHARE = 1;

/**
 * @param {Parameters<typeof driversView>[0] | null} file the company's drivers
 * @param {ReturnType<typeof import("./business.mjs").segmentsView>} segments its newest filed table
 * @returns {{title: string, opens: "drivers" | "segments", caption: string | null,
 *   figures: {key: string, label: string, text: string, change: {text: string, tone: "good" | "bad" | "none"} | null}[],
 *   segments: {name: string, share: number}[], period: string | null} | null} null where the company states neither
 */
export function businessCard(file, segments) {
  const view = file?.drivers?.length ? driversView(file) : null;
  // One period only: a figure last given a year ago does not stand beside this quarter's.
  const now = (view?.rows ?? []).filter((row) => row.cells.at(-1) !== MISSING);
  // What can be compared comes first; within that, the industry's own order.
  const figures = [...now.filter((row) => row.change), ...now.filter((row) => !row.change)]
    .slice(0, FIGURES)
    .map((row) => ({ key: row.key, label: row.label, text: row.cells.at(-1), change: row.change }));
  const parts = (segments?.rows ?? []).filter((row) => row.share >= LEAST_SHARE).sort((a, b) => b.share - a.share);
  const split = parts.length > 1;
  if (!figures.length && !split) return null;
  const rest = parts.slice(SEGMENTS);
  const period = view?.columns.at(-1);
  return {
    title: figures.length && split ? "Drivers and segments" : split ? "Segments" : "Drivers",
    opens: figures.length ? "drivers" : "segments",
    caption: figures.length
      ? `${figures[0].label}${view.part ? `, ${view.part}` : ""} · ${period}${figures[0].change ? ` vs ${yearEarlier(period)}` : ""}`
      : null,
    figures,
    segments: split
      ? [
          ...parts.slice(0, SEGMENTS).map(({ name, share }) => ({ name, share })),
          ...(rest.length ? [{ name: rest.length === 1 ? rest[0].name : `${rest.length} others`, share: rest.reduce((sum, row) => sum + row.share, 0) }] : []),
        ]
      : [],
    period: split ? segments.period : null,
  };
}
