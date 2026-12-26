/**
 * The stricter Cupel's Blend (screener/cupel_blend.py): every rated NSE company marked on fourteen
 * measures and ranked by the evening job. Every NSE viewer reads the ranking; the estimates behind it (our
 * own future PEG, growth and return) are in an admin's object alone until the service is SEBI-registered
 * (lib/object-gate.mjs ADMIN_OBJECTS). The US keeps the mix in lib/cupel-blend.mjs under the same button.
 */

import { BLEND_WEIGHTS } from "./cupel-blend.mjs";
import { formatWeights } from "./custom-score.mjs";

const ADMIN_OBJECT = "cupel-blend";
const VIEWER_OBJECT = "cupel-blend-viewers";

/** Each mark's name and the group it is shown under; the keys are screener/cupel_blend.py WEIGHTS'. */
export const STRICT_MEASURES = [
  { key: "call", label: "Latest call", group: "Earnings call" },
  { key: "momentum", label: "Share price", group: "Momentum" },
  { key: "average", label: "200-day average", group: "Momentum" },
  { key: "stage", label: "Price stage", group: "Momentum" },
  { key: "industry", label: "Sub-industry", group: "Momentum" },
  { key: "quality", label: "Business quality", group: "Quality" },
  { key: "capital", label: "Return on new capital", group: "Quality" },
  { key: "future_growth", label: "Future growth", group: "Growth" },
  { key: "growth", label: "Past growth", group: "Growth" },
  { key: "pace", label: "Pace against guidance", group: "Growth" },
  { key: "peg", label: "Future PEG", group: "Value" },
  { key: "return", label: "DCF return", group: "Value" },
  { key: "value", label: "Cheapness today", group: "Value" },
  { key: "steadiness", label: "Steadiness", group: "Steadiness" },
];

/** The object this viewer reads the stricter Blend from; null in a market that has none. */
export function strictObject(market, admin) {
  if (market !== "NSE") return null;
  return admin ? ADMIN_OBJECT : VIEWER_OBJECT;
}

/** Whether a mix is Cupel's Blend itself, not one the viewer built. */
export function isBlend(weights) {
  return formatWeights(weights) === formatWeights(BLEND_WEIGHTS);
}

/** The object's rows by symbol. */
export function strictRows(object) {
  return new Map((object?.rows ?? []).map((row) => [row.symbol, row]));
}

/** Each company's place in the ranking, 0-100, by symbol: what the grid shows and sorts by. */
export function strictScores(object) {
  return new Map([...strictRows(object)].map(([symbol, row]) => [symbol, row.percentile]));
}

/**
 * The groups, largest first, each with the measures inside it: [{ key, label, share, parts: [{ label, share }] }].
 * A group of one measure has no parts, so blendMix's entries draw the same way.
 */
export function strictMix(weights) {
  const groups = new Map();
  for (const { key, label, group } of STRICT_MEASURES) {
    groups.set(group, [...(groups.get(group) ?? []), { label, share: weights[key] ?? 0 }]);
  }
  return [...groups]
    .map(([label, inside]) => ({
      key: label,
      label,
      share: inside.reduce((sum, part) => sum + part.share, 0),
      parts: inside.length > 1 ? inside.sort((a, b) => b.share - a.share) : [],
    }))
    .sort((a, b) => b.share - a.share);
}

/**
 * What lifts and holds back a company, by points gained or lost against the middle:
 * "Helped by Latest call (93) and Future PEG (88). Held back by Price stage (0)." A viewer's row has no
 * mark made from our estimates, so none is named.
 */
export function strictText(row, weights) {
  const moved = STRICT_MEASURES.filter(({ key }) => typeof row.marks[key] === "number")
    .map(({ key, label }) => ({ text: `${label} (${Math.round(row.marks[key])})`, points: (weights[key] ?? 0) * (row.marks[key] - 50) }))
    .sort((a, b) => b.points - a.points);
  const up = moved.filter((entry) => entry.points > 0).slice(0, 3).map((entry) => entry.text);
  const down = moved.filter((entry) => entry.points < 0).slice(-2).reverse().map((entry) => entry.text);
  return [
    row.rank ? `Rank ${row.rank}.` : null,
    up.length ? `Helped by ${listed(up)}.` : null,
    down.length ? `Held back by ${listed(down)}.` : null,
  ].filter(Boolean).join(" ");
}

const ROTATION = { leading: "Leading", improving: "Improving", weakening: "Weakening", lagging: "Lagging" };
const signed = (value) => `${value > 0 ? "+" : value < 0 ? "−" : ""}${Math.abs(value).toFixed(1)}%`;
const percent = (value) => `${value.toFixed(1)}%`;

/** 99 is the worker's mark for profit that does not grow (screener/forecast.py peg_of): falling, or flat within half a percent. */
function futurePeg(row) {
  if (row.peg < 99) return `${row.peg.toFixed(2)}×`;
  return row.profit_growth < -0.5 ? "Profit falling" : "Profit not growing";
}

/**
 * What the Blend adds to each factor (lib/types.ts FACTOR_BLOCKS keys): the figure behind each mark. Future
 * growth, the PEG, the return and the margin they rest on are our own estimates, in an admin's row alone.
 */
const ADDED = {
  call: [{ mark: "call", label: "Tone and outlook", from: "marks", text: (row) => `${Math.round(row.marks.call)} of 100` }],
  momentum: [
    { mark: "industry", label: "Sub-industry strength", text: (row) => [row.industry_rs, ROTATION[row.industry_rotation]].filter((part) => part != null).join(" · ") },
    { mark: "average", label: "vs 200-day average", from: "average_gap", text: (row) => signed(row.average_gap) },
    { mark: "stage", label: "Price stage", from: "stage", text: (row) => (row.stage === "S2 Candidate" ? "Nearing Stage 2" : row.stage) },
  ],
  quality: [
    { mark: "capital", label: "Return on new capital", from: "incremental_roce", text: (row) => percent(row.incremental_roce) },
    { mark: "capital", label: "Return on equity", from: "roe", text: (row) => percent(row.roe) },
  ],
  growth: [
    { mark: "pace", label: "Sales this year / guided", from: "guided", text: (row) => `${signed(row.so_far)} / ${percent(row.guided)}` },
    { mark: "future_growth", label: "Future sales growth", from: "growth", text: (row) => signed(row.growth) },
  ],
  value: [
    { mark: "peg", label: "Future PEG", from: "peg", text: futurePeg },
    { mark: "return", label: "DCF return", from: "return", text: (row) => percent(row.return) },
    {
      // No mark of its own: what the two above rest on.
      label: (row) => `FY${row.margin_year} margin, ${row.margin_guided ? "guided" : "as today"}`,
      from: "margin_used",
      text: (row) => (row.margin_used === row.margin_now ? percent(row.margin_used) : `${percent(row.margin_now)} → ${percent(row.margin_used)}`),
    },
  ],
};

/**
 * A factor's Blend figures for one company, those its row holds; `mark` null for one that is not marked itself.
 * @returns {{ key: string, label: string, text: string, mark: number | null }[]}
 */
export function blendFigures(block, row) {
  return (ADDED[block] ?? [])
    .filter(({ mark, from }) => row && (!mark || typeof row.marks[mark] === "number") && (from ? row[from] != null : row.industry_rs != null))
    .map(({ mark, label, text }) => {
      const name = typeof label === "string" ? label : label(row);
      return { key: name, label: name, text: text(row), mark: mark ? Math.round(row.marks[mark]) : null };
    });
}

function listed(words) {
  return words.length > 1 ? `${words.slice(0, -1).join(", ")} and ${words.at(-1)}` : words[0];
}
