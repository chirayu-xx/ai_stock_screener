import { digest } from "./announcement-digest.mjs";
import { BLEND_WEIGHTS } from "./cupel-blend.mjs";
import { blockFactor, rankScores, weightedScore } from "./custom-score.mjs";
import { sectorFlows } from "./fpi-flows.mjs";

/**
 * Sample rows for the landing page's product pictures. Every company here is
 * invented and every figure is a placeholder: the pictures show the layout of
 * the screener, not market data, and say so beside them. Nothing on the page
 * reads the database for these.
 */

/** A sample row's invented measures, each 0-100 as the app's are; null is one the company never gave. */
const measures = (quality_score, growth_score, momentum_score, value_score, risk_score, call_signal) => ({
  quality_score, growth_score, momentum_score, value_score, risk_score, call_signal,
});

export const SAMPLE_MARKETS = {
  ind: {
    label: "India",
    money: (v) => `₹${v.toLocaleString("en-IN", { maximumFractionDigits: 2 })}`,
    cap: (v) => `₹${v.toLocaleString("en-IN")} Cr`,
    rows: [
      { symbol: "AARAV", name: "Aarav Industries", price: 1842.5, day: 1.42, cap: 48210, pe: 24.6, stage: 2, ...measures(72, 68, 74, 34, 58, 82) },
      { symbol: "KESARI", name: "Kesari Foods", price: 612.1, day: -0.64, cap: 9320, pe: 31.2, stage: 1, ...measures(93, 55, 38, 29, 90, 70) },
      { symbol: "NAVDEEP", name: "Navdeep Chemicals", price: 2290.0, day: 0.88, cap: 21740, pe: 18.9, stage: 2, ...measures(66, 74, 70, 64, 49, 66) },
      { symbol: "SAGARIKA", name: "Sagarika Logistics", price: 340.75, day: -1.91, cap: 5110, pe: 14.3, stage: 1, ...measures(46, 41, 22, 91, 55, 37) },
      { symbol: "TARANG", name: "Tarang Power", price: 905.3, day: 2.1, cap: 33680, pe: 27.5, stage: 2, ...measures(51, 88, 96, 24, 31, 68) },
      { symbol: "VIHAAN", name: "Vihaan Pharma", price: 1288.9, day: 0.12, cap: 15450, pe: 22.1, stage: 1, ...measures(84, 58, 47, 66, 77, null) },
    ],
  },
  us: {
    label: "US",
    money: (v) => `$${v.toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}`,
    cap: (v) => `$${v.toLocaleString("en-US", { maximumFractionDigits: 1 })}B`,
    rows: [
      { symbol: "NORTHBAY", name: "Northbay Systems", price: 142.38, day: 0.74, cap: 61.2, pe: 28.4, stage: 2, ...measures(83, 71, 86, 27, 64, 41) },
      { symbol: "LUMEN", name: "Lumenfield Energy", price: 48.9, day: -1.12, cap: 8.6, pe: 12.7, stage: 1, ...measures(48, 36, 29, 89, 42, 55) },
      { symbol: "PINEWAY", name: "Pineway Retail", price: 87.15, day: 1.96, cap: 14.3, pe: 19.8, stage: 2, ...measures(61, 66, 84, 52, 57, 76) },
      { symbol: "ORCHID", name: "Orchid Biotech", price: 23.47, day: -0.3, cap: 2.1, pe: null, stage: 1, ...measures(33, 92, 45, null, 18, 68) },
      { symbol: "HALCYON", name: "Halcyon Software", price: 311.02, day: 0.45, cap: 92.7, pe: 41.3, stage: 2, ...measures(92, 80, 72, 14, 61, 66) },
      { symbol: "BRASSLINE", name: "Brassline Industrial", price: 64.8, day: -0.78, cap: 6.9, pe: 16.5, stage: 2, ...measures(70, 52, 58, 80, 83, 64) },
    ],
  },
};

/**
 * The sample's rows as the weights rank them, each with its `score` (null when nothing is weighted):
 * the app's own arithmetic for Your score, over invented measures.
 * @param {string} market
 * @param {Record<string, number>} weights
 */
export function rankSample(market, weights) {
  const rows = new Map((SAMPLE_MARKETS[market]?.rows ?? []).map((row) => [row.symbol, row]));
  const scores = new Map([...rows].map(([symbol, row]) => [symbol, weightedScore(row, weights)]));
  return rankScores(scores, rows.keys()).map(({ symbol, score }) => ({ ...rows.get(symbol), score }));
}

/**
 * Invented rows for the Stage and RS picture. `rs` is a 1-99 percentile within
 * the stock's own market, the same scale the screener prints.
 */
export const STAGES = [
  { stage: 1, name: "Basing", rule: "Price drifting sideways under flat averages." },
  { stage: 2, name: "Advancing", rule: "Price above the 50, 150 and 200-day averages, stacked in that order, with the 200-day rising." },
  { stage: 3, name: "Topping", rule: "Price slips under the 150-day average while the long averages still hold up." },
  { stage: 4, name: "Declining", rule: "Price under a falling 200-day average, and the 150-day below it or falling." },
];

/** The Stage 2 shape pulled back (stage.py's S2 Candidate), shown under the four stages. */
export const S2_CANDIDATE_RULE = "A Stage 2 shape without the full stack, usually a pullback under the 50-day average; price still above the 150 and 200-day.";


/** Plain words for the Stage numbers wherever the landing shows a stage. */
export const STAGE_WORD = { 1: "Basing", 2: "Advancing", 3: "Topping", 4: "Declining" };

/** Deterministic pseudo-random in [0, 1): the pictures must be the same on server and client. */
export function seeded(seed) {
  let x = seed >>> 0 || 1;
  return () => {
    x ^= x << 13; x >>>= 0;
    x ^= x >>> 17;
    x ^= x << 5; x >>>= 0;
    return x / 4294967296;
  };
}

/**
 * An invented price history with its 50, 150 and 200-day averages and the four
 * stage bands, for the Stage picture. The first 200 points only feed the long
 * average; the last `shown` are drawn.
 */
export function stageSeries({ total = 420, shown = 220 } = {}) {
  const rand = seeded(7);
  const phase = (t) => {
    const u = t - (total - shown); // 0..shown over the drawn part
    if (u < 0) return 100 + t * 0.01;
    if (u < 45) return 101;
    if (u < 125) return 101 + ((u - 45) / 80) ** 1.1 * 66;
    if (u < 160) return 167 + Math.sin((u - 125) / 4) * 3;
    return 166 - ((u - 160) / 60) ** 1.2 * 52;
  };
  const price = Array.from({ length: total }, (_, t) => phase(t) + (rand() - 0.5) * 3.2);
  const sma = (n) => price.map((_, t) => (t < n - 1 ? null : price.slice(t - n + 1, t + 1).reduce((a, b) => a + b, 0) / n));
  const cut = total - shown;
  const part = (arr) => arr.slice(cut);
  return {
    price: part(price),
    ma50: part(sma(50)),
    ma150: part(sma(150)),
    ma200: part(sma(200)),
    // Band edges as a share of the drawn width.
    bands: [
      { stage: 1, from: 0, to: 45 / shown },
      { stage: 2, from: 45 / shown, to: 125 / shown },
      { stage: 3, from: 125 / shown, to: 160 / shown },
      { stage: 4, from: 160 / shown, to: 1 },
    ],
  };
}

/**
 * The five blocks the ranking reads, by name and meaning only, in the builder's
 * order. No weights: the model's mix is not published (SEBI).
 */
export const FACTORS = ["quality", "growth", "momentum", "value", "risk"].map((block) => {
  const { label, caption } = blockFactor(block);
  return { key: block, label, caption };
});

/** The evening, in order. Times are an example evening, not a schedule. */
export const EVENING = [
  ["15:30", "Market closes"],
  ["18:10", "A company files results"],
  ["18:25", "Its card is on the Results page"],
  ["20:40", "The call is read, its tone scored"],
  ["21:10", "The bell tells you"],
];
/** How far (same unit) each label must move down so neighbours sit at least `gap` apart; 0 where there is room. */
export function labelShifts(positions, gap) {
  let prev = -Infinity;
  return positions.map((at) => {
    const placed = Math.max(at, prev + gap);
    prev = placed;
    return placed - at;
  });
}
/** The axis the evening is drawn on, in minutes after midnight. */
export const EVENING_AXIS = { from: 15 * 60 + 30, to: 22 * 60 };
/** Where a "HH:MM" time falls along the axis, as 0..1, to scale. */
export function eveningPosition(time) {
  const [h, m] = time.split(":").map(Number);
  return (h * 60 + m - EVENING_AXIS.from) / (EVENING_AXIS.to - EVENING_AXIS.from);
}

/** Management-tone cuts as the app reads them (sentiment.outlook.stance_from_score), and the median call. */
export const TONE = {
  min: 35,
  max: 85,
  median: 59,
  cuts: [
    [45, "Cautious"],
    [53, "Neutral"],
    [62, "Optimistic"],
    [72, "Bullish"],
  ],
  first: "Bearish",
  sample: 66,
};

/** The word a score reads as: the last cut it reaches, as stance_from_score does. */
export const toneName = (score) => TONE.cuts.reduce((name, [cut, word]) => (score >= Number(cut) ? String(word) : name), TONE.first);

/** Invented sectors for the heatmap picture: [name, share of market cap, 1D change in %]. */
export const SAMPLE_SECTORS = [
  ["Financials", 31, 1.39], ["Industrials", 12, -0.31], ["Technology", 11, 0.75], ["Consumer", 10, 0.17],
  ["Energy", 9, 0.23], ["Healthcare", 7, 0.57], ["Materials", 7, -0.06], ["Staples", 5, -0.42],
  ["Utilities", 4, 0.19], ["Telecom", 3, 0.46], ["Real estate", 1.5, -1.2],
];

/** Invented breadth: advancing / declining shares of the day, and 60 sessions of the share above the 200-day average. */
export function sampleBreadth(sessions = 60) {
  const rand = seeded(2026_11_20);
  let level = 41;
  const above200 = Array.from({ length: sessions }, (_, i) => {
    level += (rand() - 0.47) * 3.2 + (i > sessions * 0.6 ? 0.35 : 0);
    return Math.max(20, Math.min(80, level));
  });
  return { up: 58, down: 38, above200 };
}

/** Invented FII and DII net cash flows, ₹ crore, one pair per session. */
export function sampleFlows(sessions = 20) {
  const rand = seeded(1807);
  return Array.from({ length: sessions }, () => {
    const fii = Math.round((rand() - 0.55) * 9000);
    return { fii, dii: Math.round(-fii * (0.5 + rand() * 0.5) + (rand() - 0.3) * 2500) };
  });
}

/** An invented IPO in its bidding window: subscription by category (times), and its unofficial unlisted price. */
export const SAMPLE_IPO = {
  name: "Sahyadri Renewables",
  board: "Mainboard",
  closes: "26 Nov",
  band: "₹212–224",
  book: [["QIB", 12.4], ["NII", 6.1], ["Retail", 3.2], ["Total", 7.8]],
  unlisted: "₹262 · +17%",
};

/** Two invented earnings calls, one per market, as the Concalls page shows a call. */
export const SAMPLE_CALLS = [
  { market: "ind", where: "India · NSE", name: "Aarav Industries", quarter: "Sep 2026", signals: ["Guidance raised", "Order book ₹8,400 Cr", "New capacity producing"], score: 66 },
  { market: "us", where: "US · S&P 500", name: "Northbay Systems", quarter: "Q3 FY26", signals: ["Guided revenue growth 3–5%", "Demand softening", "Margin guidance held"], score: 47 },
];

const filing = (symbol, company, sector, direction, event, title) => ({
  symbol, company, sector, direction, event, title, seq_id: symbol, category: "other", announced_at: "2026-12-11T12:00:00Z",
});
/** Invented NSE filings as the Announcements page shows them; every sector has one of each impact, so no filter comes up empty. */
const SAMPLE_FILINGS = [
  filing("AARAV", "Aarav Industries", "Capital Goods", 1, "order_win", "₹640 Cr order for substations, to be delivered over 18 months."),
  filing("INDRADHANU", "Indradhanu Energy", "Power", -1, "payment_default", "Missed a ₹38 Cr loan instalment due to two banks."),
  filing("VIHAAN", "Vihaan Pharma", "Healthcare", 1, "approval_granted", "US FDA clears its generic blood-pressure tablet."),
  filing("ROHINI", "Rohini Engineering", "Capital Goods", -1, "auditor_resigned", "Auditor leaves mid-term, citing delayed information."),
  filing("TARANG", "Tarang Power", "Power", 1, "capacity_added", "A 250 MW solar plant starts supplying the grid."),
  filing("MADHURA", "Madhura Labs", "Healthcare", -1, "inspection_observations", "US FDA ends a plant inspection with four observations."),
];
export const SAMPLE_FILING_SECTORS = [...new Set(SAMPLE_FILINGS.map((f) => f.sector))].sort();

/** The sample filings a kind ("both", "pos", "neg") and sector ("" for all) keep, by the Announcements page's own rule. */
export function sampleFilings(kind = "both", sector = "") {
  const by = (key) => Object.fromEntries(SAMPLE_FILINGS.map((f) => [f.symbol, f[key]]));
  const sectorOf = by("sector");
  const companyOf = by("company");
  return digest(SAMPLE_FILINGS, { kind, sector, sectorOf, now: new Date("2026-12-12T12:00:00Z") }).map(({ symbol, filings }) => ({
    symbol, company: companyOf[symbol], sector: sectorOf[symbol], ...filings[0],
  }));
}

/** Invented FPI net investment by sector, ₹ crore a fortnight from June to November, through the Flows page's own table rule. */
export function sampleSectorFlows() {
  const rand = seeded(2212);
  // [sector, how large its flows run, where they lean: -1 selling to 1 buying]
  const sectors = [["Financial Services", 9000, 0.1], ["Information Technology", 3200, -0.2], ["Healthcare", 2400, 0.2], ["Capital Goods", 2000, 0.3], ["Automobile", 2600, -0.1], ["Power", 1500, -0.3]];
  const rows = [6, 7, 8, 9, 10, 11].flatMap((month) =>
    [["01", "15"], ["16", "30"]].map(([from, to]) => ({
      period_start: `2026-${String(month).padStart(2, "0")}-${from}`,
      period_end: `2026-${String(month).padStart(2, "0")}-${to}`,
      sectors: sectors.map(([sector, size, lean]) => ({ sector, net: Math.round((rand() * 2 - 1 + Number(lean)) * Number(size)) })),
    })),
  );
  return sectorFlows(rows);
}

/** The background field's companies: invented measures, in no order. */
const FIELD = (() => {
  const rand = seeded(88);
  return Array.from({ length: 84 }, () => measures(...Array.from({ length: 6 }, () => Math.round(rand() * 100))));
})();
/** How many of the first-ranked bars are drawn in the accent. */
export const FIELD_FIRST = 8;
const FIELD_RUNS = 6;

/** Each slot, left to right, as a height (0-1) and a tone, for the fields that show a subject rather than a ranking. */
const FIELD_SHAPES = {
  // A quiet market with a few filings standing out, good and bad, clear of the heading on the left.
  filings: (slot) => {
    const at = [44, 51, 57, 64, 70, 78].indexOf(slot);
    return at < 0 ? [0.07 + (slot % 5) * 0.015, null] : [[0.55, 0.8, 0.45, 1, 0.65, 0.9][at], at % 2 ? "up" : "down"];
  },
  // One ascending run a measure: the same companies, sorted six ways.
  measures: (slot, n) => {
    const size = n / FIELD_RUNS;
    const along = (slot % size) / (size - 1);
    return [0.08 + 0.92 * along ** 2, along === 1 ? "first" : null];
  },
  // The day's movers: the falls, the flat middle, the gains.
  breadth: (slot, n) => {
    const day = (slot / (n - 1) - 0.4) / 0.6;
    return [0.06 + 0.94 * Math.abs(day) ** 1.5, Math.abs(day) < 0.15 ? null : day > 0 ? "up" : "down"];
  },
};

/**
 * The landing page's background: one bar per invented company, always in the same
 * company order, each with its place `x` (0-1 from the left), height `y` (0-1) and tone.
 * "ranked" places them by the weights given, the first-ranked tallest and on the right;
 * with no weights there is no score, so they stand level and in no order.
 * @param {string} shape
 * @param {Record<string, number>} [weights]
 * @returns {{x: number, y: number, tone: string | null}[]}
 */
export function fieldBars(shape, weights = BLEND_WEIGHTS) {
  const n = FIELD.length;
  const bar = (slot, height, tone) => ({ x: Number((slot / n).toFixed(4)), y: Number(height.toFixed(3)), tone });
  const scores = FIELD.map((row) => weightedScore(row, shape === "ranked" ? weights : BLEND_WEIGHTS));
  if (scores.includes(null)) return FIELD.map((_, i) => bar(i, 0.12, null));
  const order = scores.map((_, i) => i).sort((a, b) => scores[a] - scores[b] || a - b);
  const slotOf = new Map(order.map((company, slot) => [company, slot]));
  const low = scores[order[0]];
  const span = scores[order[n - 1]] - low || 1;
  return scores.map((score, i) => {
    const slot = slotOf.get(i);
    if (shape !== "ranked") return bar(slot, ...FIELD_SHAPES[shape](slot, n));
    // Raised to a power so the middle of the market stays low, under the copy, and the first few stand clear.
    return bar(slot, 0.06 + 0.94 * ((score - low) / span) ** 3.4, slot >= n - FIELD_FIRST ? "first" : null);
  });
}
