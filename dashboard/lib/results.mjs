/**
 * The Results page's arithmetic: which quarters it offers, and each card's
 * figures from the filings the exchange published.
 *
 * A card compares the quarter with the one before it (QoQ) and the same
 * quarter a year earlier (YoY), on one basis at a time -- consolidated and
 * standalone are different companies' worth of figures, and a growth rate
 * across the two would be meaningless. The rules are the stock page's
 * (`lib/financials.mjs`): a missing figure is a dash, and there is no growth
 * rate off a zero or negative base.
 */

import { GROWTH_METRICS, isGrowthRule } from "./event-filters.mjs";
import { findPeriod, growth, monthsBefore, periodLabel, ratio } from "./financials.mjs";

/** The lines a card shows, in the stock page's words. */
export const RESULT_LINES = [
  { key: "revenue", label: "Revenue" },
  // A bank's; a line no column has is left off, not shown as dashes.
  { key: "net_interest_income", label: "Net interest income", optional: true },
  // Margin rows open under the line they divide, as on the stock page.
  // Banks and insurers have none in this sense.
  { key: "operating_profit", label: "Operating profit", margin: { key: "opm", label: "OPM" }, optional: true },
  { key: "net_profit", label: "Net profit", margin: { key: "npm", label: "NPM" } },
  { key: "eps", label: "EPS", perShare: true },
];

/** How many quarters the picker offers: the exchange's index begins in April 2025. */
export const QUARTERS_OFFERED = 6;

/** The quarter ends on or before `today`, newest first. */
export function quarterEnds(today, count = QUARTERS_OFFERED) {
  const [year, month] = today.split("-").map(Number);
  // The end of the latest month divisible by three that has ended: this
  // month only on its last day.
  let end = monthsBefore(`${year}-${String(month).padStart(2, "0")}-01`, month % 3);
  if (end > today) end = monthsBefore(end, 3);
  const ends = [];
  for (let index = 0; index < count; index += 1) {
    ends.push(end);
    end = monthsBefore(end, 3);
  }
  return ends;
}

/**
 * "Sep 2026", with the Indian fiscal quarter for an Indian market: companies
 * there name a result by it ("Q2 FY27"), and a reader looks for that.
 */
export function quarterLabel(iso, { fiscal = false } = {}) {
  const label = periodLabel(iso);
  if (!fiscal) return label;
  const [year, month] = iso.split("-").map(Number);
  // The fiscal year runs April to March and is named by the year it ends in.
  const quarter = ((Math.floor((month - 1) / 3) + 3) % 4) + 1;
  const fiscalYear = month >= 4 ? year + 1 : year;
  return `${label} · Q${quarter} FY${String(fiscalYear).slice(-2)}`;
}

/** The quarter a URL asks for, if it is one the picker offers. */
export function chosenQuarter(value, offered) {
  const text = Array.isArray(value) ? value[0] : value;
  return typeof text === "string" && offered.includes(text) ? text : null;
}

/** Days either side of a calendar quarter end a US fiscal quarter may end and still belong to it. */
const WINDOW_DAYS = 45;

function shiftDays(iso, days) {
  return new Date(Date.parse(`${iso}T00:00:00Z`) + days * 86_400_000).toISOString().slice(0, 10);
}

/**
 * The fiscal quarter ends a US calendar quarter `end` holds: after `after`,
 * up to and including `through`. US companies' quarters end in any month, so
 * the Sep 2026 quarter is every one ending 15 Aug to 14 Nov. The window opens
 * 45 days after the previous calendar quarter end and closes 45 days after
 * this one, so neighbouring windows meet exactly and every date is in one.
 */
export function quarterWindow(end) {
  return { after: shiftDays(monthsBefore(end, 3), WINDOW_DAYS), through: shiftDays(end, WINDOW_DAYS) };
}

/** The calendar quarter end among `ends` whose window holds `periodEnd`, or null. */
export function bucketOf(periodEnd, ends) {
  return (
    ends.find((end) => {
      const { after, through } = quarterWindow(end);
      return periodEnd > after && periodEnd <= through;
    }) ?? null
  );
}

/** Filings keyed by `period_end`, then by basis. */
function byPeriod(filings) {
  const periods = new Map();
  for (const filing of filings) {
    const key = filing.is_consolidated ? "consolidated" : "standalone";
    if (!periods.has(filing.period_end)) periods.set(filing.period_end, {});
    periods.get(filing.period_end)[key] = filing;
  }
  return periods;
}

/**
 * The basis filings of the quarter ending `target`: that exact date, else the
 * one within a few days of it -- a 52-week year's quarters drift off the
 * month end, and the quarter before is then not exactly three months back.
 */
function near(periods, target) {
  if (periods.has(target)) return { period: target, ...periods.get(target) };
  const keys = [...periods.keys()];
  const index = findPeriod(keys, target);
  return index < 0 ? { period: target } : { period: keys[index], ...periods.get(keys[index]) };
}

function lineValue(filing, key) {
  const value = filing?.lines?.[key];
  return typeof value === "number" && Number.isFinite(value) ? value : null;
}

function marginValue(filing, key) {
  const numerator = key === "opm" ? "operating_profit" : "net_profit";
  return ratio(lineValue(filing, numerator), lineValue(filing, "revenue"));
}

/** Change in a margin, in percentage points; null unless both are known. */
function pointChange(current, base) {
  return current == null || base == null ? null : current - base;
}

/**
 * A half-year filing as a card basis: its one column, as filed, and no change
 * against a quarter -- a six-month figure beside a three-month one would
 * read as growth that is not there.
 */
function halfYearTable(current, quarter, basis) {
  const figures = current.lines.cumulative;
  const rows = RESULT_LINES.map((line) => {
    const value = figures[line.key];
    return {
      key: line.key, label: line.label, perShare: Boolean(line.perShare),
      values: [typeof value === "number" && Number.isFinite(value) ? value : null],
      yoy: null, qoq: null, margin: null,
    };
  }).filter((row, index) => !RESULT_LINES[index].optional || row.values[0] != null);
  return {
    basis,
    months: monthsCovered(current.lines),
    columns: [{ period: quarter, label: periodLabel(quarter) }],
    rows,
    filedAt: current.filed_at ?? null,
    documentUrl: current.viewer_url || current.document_url || null,
  };
}

/**
 * One basis of a card: the three quarters' figures and the two changes for
 * every line, or null when the company did not file this quarter on it.
 */
export function basisTable(filings, quarter, basis) {
  const periods = byPeriod(filings);
  const current = periods.get(quarter)?.[basis];
  if (!current) return null;
  if (isHalfYear(current.lines)) return halfYearTable(current, quarter, basis);
  const matched = [quarter, monthsBefore(quarter, 3), monthsBefore(quarter, 12)].map((target) => near(periods, target));
  const columns = matched.map((entry) => entry.period);
  const filed = matched.map((entry) => entry[basis] ?? null);

  const rows = RESULT_LINES.map((line) => {
    const values = filed.map((filing) => lineValue(filing, line.key));
    const row = {
      key: line.key,
      label: line.label,
      perShare: Boolean(line.perShare),
      values,
      yoy: growth(values[0], values[2]),
      qoq: growth(values[0], values[1]),
      margin: null,
    };
    if (line.margin) {
      const margins = filed.map((filing) => marginValue(filing, line.margin.key));
      row.margin = {
        key: line.margin.key,
        label: line.margin.label,
        values: margins,
        yoy: pointChange(margins[0], margins[2]),
        qoq: pointChange(margins[0], margins[1]),
      };
    }
    return row;
  }).filter((row, index) => !RESULT_LINES[index].optional || row.values.some((value) => value != null));

  return {
    basis,
    columns: columns.map((period) => ({ period, label: periodLabel(period) })),
    rows,
    filedAt: current.filed_at ?? null,
    documentUrl: current.viewer_url || current.document_url || null,
  };
}

/**
 * A company's card: a table per basis it filed this quarter on, consolidated
 * first -- the stock page's rule (`filed_statement` in
 * workers/financial_statements.py), since a group's consolidated figures are
 * the company an investor owns. A company that has only just begun to
 * consolidate opens on standalone, the basis its year-ago quarter is on.
 */
export function resultCard(entry, filings, quarter) {
  const bases = ["consolidated", "standalone"]
    .map((basis) => basisTable(filings, quarter, basis))
    .filter(Boolean);
  const yearAgo = near(byPeriod(filings), monthsBefore(quarter, 12));
  if (bases.length > 1 && !yearAgo.consolidated && yearAgo.standalone) bases.reverse();
  return { ...entry, bases };
}

/** Results grouped by the day, in the market's time, they were announced; order kept. */
/**
 * A US result's filing date for its card, "30 Oct 2026": the 10-Q's (workers/us_results.py),
 * a date alone, read as written so no time zone moves it a day. Null when absent.
 *
 * @param {string | null | undefined} filedAt "2026-10-30" (D1) or "2026-10-30T00:00:00+00:00"
 */
export function filedDate(filedAt) {
  const day = /^\d{4}-\d{2}-\d{2}/.exec(String(filedAt ?? ""))?.[0];
  if (!day) return null;
  return new Date(`${day}T00:00:00Z`).toLocaleDateString("en-IN", { day: "2-digit", month: "short", year: "numeric", timeZone: "UTC" });
}

export function groupByAnnouncedDay(entries, timeZone) {
  const day = new Intl.DateTimeFormat("en-CA", {
    timeZone,
    year: "numeric",
    month: "2-digit",
    day: "2-digit",
  });
  const groups = [];
  for (const entry of entries) {
    const date = entry.announced_at ? day.format(new Date(entry.announced_at)) : "";
    const last = groups[groups.length - 1];
    if (last && last.date === date) last.entries.push(entry);
    else groups.push({ date, entries: [entry] });
  }
  return groups;
}

/** A growth rate or change for a cell: always signed, so direction never rests on colour. */
export function formatChange(value, unit = "%") {
  if (value == null) return null;
  const text = Math.abs(value).toFixed(1);
  // A change that prints as 0.0 has no direction to state.
  const sign = Number(text) === 0 ? "" : value > 0 ? "+" : "-";
  return `${sign}${text}${unit}`;
}

/**
 * Decimals for a row of amounts, from its largest figure: the stock page's
 * rule, so a small company's quarter-to-quarter movement is not rounded away
 * and one row never mixes "42.0" with "1,568".
 */
export function amountDigits(values, divisor) {
  const largest = Math.max(0, ...values.map((value) => (value == null ? 0 : Math.abs(value / divisor))));
  if (largest >= 100) return 0;
  return largest >= 10 ? 1 : 2;
}

/**
 * Whether a card passes the growth rules among `rules`. The rate tested is the
 * one the card prints, on the basis it opens on (`bases[0]`); no rate -- a
 * loss for a base, a line the filing lacks -- passes no rule, as an unreported
 * figure passes none anywhere else on the filter bar.
 */
export function passesGrowth(card, rules) {
  return rules.filter(isGrowthRule).every((rule) => {
    const { line, period } = GROWTH_METRICS.find((item) => item.value === rule.metric).growth;
    const rate = card.bases[0]?.rows.find((row) => row.key === line)?.[period];
    if (typeof rate !== "number" || !Number.isFinite(rate)) return false;
    return rule.op === "gte" ? rate >= rule.value : rate <= rule.value;
  });
}

/** The growth lines the Analysis tab charts, in the card's keys. */
export const ANALYSIS_LINES = [
  { key: "revenue", label: "Revenue" },
  { key: "operating_profit", label: "Operating profit" },
  { key: "net_profit", label: "PAT" },
];

/** How many quarters the Analysis tab offers: 4, 6 or 8, six by default. */
export const ANALYSIS_SPANS = [4, 6, 8];

/** The span a URL asks for, if it is one offered. */
export function chosenSpan(value) {
  const parsed = Number.parseInt(Array.isArray(value) ? (value[0] ?? "") : (value ?? ""), 10);
  return ANALYSIS_SPANS.includes(parsed) ? parsed : 6;
}

/** The middle of the values, or null for none; the mean of the two middle ones when even. */
export function median(values) {
  if (!values.length) return null;
  const sorted = [...values].sort((a, b) => a - b);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/**
 * Whether a basis is a result: it reports revenue or net profit, the rule of the
 * `quarterly_result_feed` view, so "declared" is one count on every page. A filing
 * that reports neither is not a result to show (the bell does not announce it).
 */
export function reportsResult(basis) {
  return ["revenue", "net_profit"].some((key) => basis.rows.find((row) => row.key === key)?.values[0] != null);
}

/** The latest period end of `filings` inside the window of calendar quarter `end`, or null. */
function latestIn(filings, end) {
  const { after, through } = quarterWindow(end);
  let latest = null;
  for (const filing of filings) {
    if (filing.period_end > after && filing.period_end <= through && (!latest || filing.period_end > latest)) {
      latest = filing.period_end;
    }
  }
  return latest;
}

/**
 * Per quarter, how many companies reported and the median year-on-year growth
 * of each analysed line across them, oldest quarter first.
 *
 * Each rate is the one the company's Results card prints (`resultCard`: its
 * opening basis, no rate off a non-positive base), so the chart and the cards
 * cannot disagree. A company with no rate for a line is left out of that
 * line's median but still counts as a result; `n` says how many the median
 * rests on.
 *
 * @param {Array<{ symbol: string, period_end: string }>} filings  every filing read, any basis
 * @param {string[]} quarters  quarter ends, newest first
 * @param {Set<string> | null} [symbols]  restrict to these companies; null for all
 * @param {boolean} [windowed]  find a company's quarter by `quarterWindow`, for a market whose
 *   companies keep their own fiscal calendars (US), not by the exact quarter end (NSE)
 */
export function quarterMedians(filings, quarters, symbols = null, windowed = false) {
  const byCompany = new Map();
  for (const filing of filings) {
    if (symbols && !symbols.has(filing.symbol)) continue;
    const list = byCompany.get(filing.symbol) ?? [];
    list.push(filing);
    byCompany.set(filing.symbol, list);
  }
  return [...quarters].reverse().map((quarter) => {
    const rates = Object.fromEntries(ANALYSIS_LINES.map((line) => [line.key, []]));
    let results = 0;
    for (const [symbol, list] of byCompany) {
      const own = windowed ? latestIn(list, quarter) : quarter;
      if (!own) continue;
      const basis = resultCard({ symbol }, list, own).bases[0];
      if (!basis || !reportsResult(basis)) continue;
      results += 1;
      for (const line of ANALYSIS_LINES) {
        const rate = basis.rows.find((row) => row.key === line.key)?.yoy;
        if (typeof rate === "number" && Number.isFinite(rate)) rates[line.key].push(rate);
      }
    }
    return {
      quarter,
      results,
      series: Object.fromEntries(
        ANALYSIS_LINES.map((line) => [line.key, { median: median(rates[line.key]), n: rates[line.key].length }]),
      ),
    };
  });
}

/** A statement over this many days is a half year, not a quarter (workers store it as `lines.period_days`). */
export const HALF_YEAR_MIN_DAYS = 100;

/**
 * Whether a filing's `lines` are a half year's: its quarter keys are null and
 * the figures as filed sit under `lines.cumulative`. The one rule; a row
 * without `period_days` (a quarter, or a read from before the feed view
 * carried it) is a quarter.
 */
export function isHalfYear(lines) {
  return lines?.period_days > HALF_YEAR_MIN_DAYS && Boolean(lines.cumulative);
}

/** Whole months a half-year statement covers (181/182 days -> 6). */
export function monthsCovered(lines) {
  return Math.round(lines.period_days / 30.4);
}

/**
 * A company's half-year statements, newest first: the figures as filed
 * (`lines.cumulative`), one per period, consolidated in preference to
 * standalone. Never compared with a quarter -- there is no QoQ or YoY across
 * lengths -- so no growth is derived.
 */
export function halfYearResults(filings) {
  const byPeriod = new Map();
  for (const filing of filings ?? []) {
    if (!isHalfYear(filing.lines)) continue;
    const held = byPeriod.get(filing.period_end);
    if (!held || (filing.is_consolidated && !held.is_consolidated)) byPeriod.set(filing.period_end, filing);
  }
  return [...byPeriod.values()]
    .sort((a, b) => b.period_end.localeCompare(a.period_end))
    .map((filing) => ({
      period_end: filing.period_end,
      months: monthsCovered(filing.lines),
      is_consolidated: filing.is_consolidated,
      lines: filing.lines.cumulative,
    }));
}
