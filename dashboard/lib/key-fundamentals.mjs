/**
 * Key fundamentals for the stock page's Overview, worked out from the annual
 * statements the page already reads (workers/financial_statements.py) and the
 * snapshot row. Display evidence only: nothing here feeds a score.
 *
 * Every rule returns null rather than a number it cannot stand behind: a line
 * the vendor did not report, a growth rate on a zero or negative base, a
 * ratio whose denominator is not positive. Null renders as the missing mark.
 */

const num = (value) => (typeof value === "number" && Number.isFinite(value) ? value : null);

/** The value of `line` in `statement` for `period`, or null. */
function at(statement, line, period) {
  const index = statement?.periods?.indexOf(period) ?? -1;
  return index < 0 ? null : num(statement.rows?.[line]?.[index]);
}

/** A statement's periods, newest first. */
const newestFirst = (statement) => [...(statement?.periods ?? [])].reverse();

/** Growth from `before` to `after`; none on a base that is not positive. */
export function growth(after, before) {
  return after === null || before === null || before <= 0 ? null : after / before - 1;
}

/**
 * A bank or insurer files net interest income, and its interest is its cost
 * of goods: EBIT, capital employed and EV/EBITDA mean nothing there.
 */
export function isLender(income) {
  return (income?.rows?.net_interest_income ?? []).some((value) => num(value) !== null);
}

/** EBIT for a period: profit before tax plus interest paid. */
function ebit(income, period) {
  const pbt = at(income, "pbt", period);
  const interest = at(income, "interest", period);
  return pbt === null || interest === null ? null : pbt + interest;
}

/** Equity plus borrowings at a balance-sheet date. */
function capitalEmployed(balance, period) {
  const equity = at(balance, "shareholders_equity", period);
  const debt = at(balance, "borrowings", period);
  return equity === null || debt === null ? null : equity + debt;
}

/**
 * EBITDA for a period, Yahoo's rule as the US results use it: profit before
 * tax plus interest plus depreciation; the reported EBITDA line when
 * depreciation is not reported.
 */
function ebitda(income, period) {
  const base = ebit(income, period);
  const depreciation = at(income, "depreciation", period);
  return base !== null && depreciation !== null ? base + depreciation : at(income, "operating_profit", period);
}

/** Operating cash flow over EBITDA, for the latest year both statements report. */
export function cfoToEbitda(annual) {
  if (isLender(annual?.income)) return null;
  const period = newestFirst(annual?.cashflow).find((p) => at(annual?.cashflow, "cfo", p) !== null);
  if (!period) return null;
  const base = ebitda(annual?.income, period);
  return base === null || base <= 0 ? null : at(annual.cashflow, "cfo", period) / base;
}

/**
 * EBIT over the year's average capital employed (equity plus borrowings),
 * the closing figure alone when the opening year is not reported.
 */
export function roce(annual) {
  const income = annual?.income;
  const balance = annual?.balance;
  if (isLender(income)) return null;
  const periods = newestFirst(balance);
  const period = periods.find((p) => ebit(income, p) !== null && capitalEmployed(balance, p) !== null);
  if (!period) return null;
  const closing = capitalEmployed(balance, period);
  const opening = capitalEmployed(balance, periods[periods.indexOf(period) + 1]);
  const average = opening === null ? closing : (opening + closing) / 2;
  return average <= 0 ? null : ebit(income, period) / average;
}

/** A line's growth over the latest year against the year before. */
export function yearGrowth(statement, line) {
  const values = newestFirst(statement).map((p) => at(statement, line, p));
  return values.length < 2 ? null : growth(values[0], values[1]);
}

/**
 * The line a share's profit growth is read from: EPS, or net profit where the vendor
 * reports no EPS for the two latest years (4,330 of 4,990 NSE companies, 25 Dec 2026).
 */
export function profitLine(income) {
  const [latest, before] = newestFirst(income);
  const reported = (line) => at(income, line, latest) !== null && at(income, line, before) !== null;
  return reported("eps") || !reported("net_profit") ? "eps" : "net_profit";
}

/**
 * Compound annual profit growth (`profitLine`) over up to three years: the longest span the
 * statements reach, at least one year. Null on a base that is not positive.
 */
export function profitCagr(income) {
  const line = profitLine(income);
  const all = newestFirst(income).map((p) => at(income, line, p));
  // A year not reported ends the span: past it, the years between would be miscounted.
  const values = all.slice(0, all.includes(null) ? all.indexOf(null) : undefined);
  const span = Math.min(3, values.length - 1);
  if (span < 1) return null;
  const total = growth(values[0], values[span]);
  return total === null || total <= -1 ? null : (1 + total) ** (1 / span) - 1;
}

/** P/E over EPS growth in percent; none when either is not positive. */
export function peg(pe, epsGrowth) {
  const ratio = num(pe);
  const rate = num(epsGrowth);
  return ratio === null || rate === null || ratio <= 0 || rate <= 0 ? null : ratio / (rate * 100);
}

/** ", FY26": the year a yearly figure is for; nothing where no year is reported. */
function latestYear(income) {
  const [latest] = newestFirst(income);
  return latest ? `, FY${latest.slice(2, 4)}` : "";
}

/** The latest year's profit growth, or what there is instead of a rate on a loss. */
function profitGrowth(income) {
  const line = profitLine(income);
  const rate = yearGrowth(income, line);
  if (rate !== null) return rate;
  const [latest, before] = newestFirst(income).map((p) => at(income, line, p));
  if (latest === undefined || latest === null || before === undefined || before === null) return null;
  return latest > 0 ? "Back in profit" : "Loss";
}

/** Whether profit is reported for the latest year and the one its growth is measured from, and that one was a loss. */
function beganInLoss(income) {
  const values = newestFirst(income).slice(0, 4).map((p) => at(income, profitLine(income), p));
  return values.length > 1 && !values.includes(null) && values.at(-1) <= 0;
}

/** P/E over past profit growth, or why there is none. */
function pastPeg(peRatio, income) {
  const rate = profitCagr(income);
  const ratio = num(peRatio);
  if (ratio !== null && ratio <= 0) return "Loss";
  if (ratio === null) return null;
  if (rate !== null) return peg(ratio, rate) ?? "Profit falling";
  // In profit now, with no rate: the first year it would be measured from was a loss.
  return beganInLoss(income) ? "Past loss" : null;
}

/**
 * PEG and profit growth: on the next years where Cupel's Blend works them out (an admin's
 * row, lib/strict-blend.mjs), else on the past. The label always says which.
 */
function growthMetrics(annual, peRatio, future) {
  const ahead = num(future?.peg);
  const rate = num(future?.profit_growth);
  return {
    // 99 is the Blend's mark for profit that is not growing, not a PEG.
    peg: ahead !== null && ahead < 99
      ? { key: "peg", label: "Future PEG", kind: "ratio", value: ahead }
      : { key: "peg", label: "PEG", kind: "ratio", value: pastPeg(peRatio, annual?.income) },
    growth: rate !== null
      ? { key: "eps_growth", label: "Future profit growth", kind: "signed", value: rate / 100 }
      : { key: "eps_growth", label: `${profitLine(annual?.income) === "eps" ? "EPS growth" : "Profit growth"}${latestYear(annual?.income)}`, kind: "signed", value: profitGrowth(annual?.income) },
  };
}

/**
 * The owner's eight key fundamentals, in the strip's order. None is a factor
 * input (screener/factors.py): they are figures to read, not the score's parts.
 * `kind` picks the formatting: ratio (x), percent (of 1), signed (percent
 * with a sign), rating (1-99), text.
 * @param {{ annual?: any, peRatio?: any, evEbitda?: any, rsRating?: any, stage?: any,
 *   future?: { peg?: number | null, profit_growth?: number | null } | null }} figures
 */
export function keyFundamentals({ annual, peRatio, evEbitda, rsRating, stage, future = null }) {
  const lender = isLender(annual?.income);
  const { peg: pegMetric, growth: growthMetric } = growthMetrics(annual, peRatio, future);
  return [
    { key: "roce", label: "ROCE", kind: "percent", value: roce(annual) },
    { key: "cfo_ebitda", label: "CFO / EBITDA", kind: "percent", value: cfoToEbitda(annual) },
    { key: "ev_ebitda", label: "EV / EBITDA", kind: "ratio", value: lender ? null : num(evEbitda) },
    pegMetric,
    { key: "rs", label: "RS rating", kind: "rating", value: num(rsRating) },
    { key: "stage", label: "Stage", kind: "text", value: stage || null },
    growthMetric,
    { key: "cfo_growth", label: "Cash flow growth", kind: "signed", value: yearGrowth(annual?.cashflow, "cfo") },
  ];
}

/**
 * Where a key figure is healthy (green) or not (red), the owner's bands (16 Dec
 * 2026). Between the two is neutral. Fractions where the figure is a percent.
 * EV/EBITDA: under 10 is the common "cheap" rule of thumb; 20 and over, twice
 * that, is read as expensive (sector norms differ; this is a general band).
 */
export const HEALTH_BANDS = Object.freeze({
  roce: { good: (v) => v >= 0.2, bad: (v) => v < 0.1 },
  cfo_ebitda: { good: (v) => v >= 0.75, bad: (v) => v < 0.45 },
  ev_ebitda: { good: (v) => v > 0 && v <= 10, bad: (v) => v >= 20 },
  peg: { good: (v) => v < 1.5, bad: (v) => v > 2 },
  rs: { good: (v) => v >= 80, bad: (v) => v < 50 },
  eps_growth: { good: (v) => v > 0, bad: (v) => v < 0 },
  cfo_growth: { good: (v) => v > 0, bad: (v) => v < 0 },
});

/** "positive", "negative" or null for a key figure, by HEALTH_BANDS. */
export function metricHealth(key, value) {
  const band = HEALTH_BANDS[key];
  const v = num(value);
  if (!band || v === null) return null;
  return band.good(v) ? "positive" : band.bad(v) ? "negative" : null;
}

/**
 * One slice of the rose chart as an SVG path, centred on the origin: equal
 * slices from 12 o'clock, clockwise, each reaching `fraction` of the way
 * from `inner` to `radius`.
 */
export function wedgePath(index, count, fraction, radius, inner = 0) {
  const r = inner + (radius - inner) * Math.max(0, Math.min(1, fraction));
  const gap = 0.04; // radians kept clear between slices
  const start = (index / count) * 2 * Math.PI - Math.PI / 2 + gap / 2;
  const end = ((index + 1) / count) * 2 * Math.PI - Math.PI / 2 - gap / 2;
  const point = (at_, angle) => `${(at_ * Math.cos(angle)).toFixed(2)} ${(at_ * Math.sin(angle)).toFixed(2)}`;
  return [
    `M ${point(inner, start)}`,
    `L ${point(r, start)}`,
    `A ${r} ${r} 0 0 1 ${point(r, end)}`,
    `L ${point(inner, end)}`,
    inner > 0 ? `A ${inner} ${inner} 0 0 0 ${point(inner, start)}` : "",
    "Z",
  ].filter(Boolean).join(" ");
}
