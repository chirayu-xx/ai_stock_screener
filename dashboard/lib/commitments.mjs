/**
 * The stock page's Timeline tab's rules: what management promised on its calls (workers/commitments.py
 * publish_ledgers, `live/NSE/commitments/{SYMBOL}.json`), where each promise stands, when it must be
 * proved, and what the filed quarters already show for the few a filing can check.
 */

import { findPeriod, monthsBefore } from "./financials.mjs";

/** @typedef {{call_date: string, status: string, stated_status: string, title_as_said: string | null, value_low: number | null, value_high: number | null, unit: string | null, due: string | null, quote: string | null}} Check */
/** @typedef {{id: string, type: string, title: string, metric: string | null, value_low: number | null, value_high: number | null, unit: string | null, due: string | null, first_due: string | null, first_call: string, last_call: string, status: string, checks: Check[]}} Commitment */

export const TIMELINE_TAB = "timeline";

const DAY = 86_400_000;
const QUARTER = 91.3 * DAY;
const ms = (iso) => Date.parse(`${iso.slice(0, 10)}T00:00:00Z`);
const yearOf = (text) => (text.length === 2 ? 2000 + Number(text) : Number(text));

/** Last day (ms) of the financial year ending in `year`, or of its first `months` months. */
const fiscalEnd = (year, months = 12) => Date.UTC(year - 1, 3 + months, 1) - DAY;

const MONTHS = ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"];
const monthEnd = (year, month) => Date.UTC(year, month, 1) - DAY;

/**
 * The last day of the period a due date names, in ms, or null. The worker's own reading
 * (sentiment/commitments.py due_end): "by 2030" is FY30, "2026" on a call held after its March is that
 * calendar year, and anything vaguer is not guessed.
 * @param {string | null | undefined} due
 * @param {string} [said] the call's date
 */
export function dueEnd(due, said) {
  const text = due ?? "";
  const quarter = /\bQ([1-4])\s*'?\s*FY\s*'?(\d{4}|\d{2})\b/i.exec(text);
  if (quarter) return fiscalEnd(yearOf(quarter[2]), 3 * Number(quarter[1]));
  const year = /(?<![A-Za-z0-9])(?:H([12])\s*[-\s]?)?FY\s*'?(\d{4}|\d{2})(?!-?\d)(?:\s*[-\s]?H([12])\b)?/i.exec(text);
  if (year && !/\b(?:\d{1,2}M|Q[1-4])/i.test(text)) return fiscalEnd(yearOf(year[2]), (year[1] ?? year[3]) === "1" ? 6 : 12);
  if (/FY/i.test(text)) return null;
  const month = new RegExp(`\\b(${MONTHS.join("|")})[a-z]*\\.?\\s*'?(20\\d\\d)\\b`, "i").exec(text);
  if (month) return monthEnd(Number(month[2]), MONTHS.indexOf(month[1].toLowerCase()) + 1);
  const calendar = /(?:\b([QH])([1-4])\s*)?\bCY\s*'?(\d{4}|\d{2})\b/i.exec(text);
  if (calendar) {
    const part = { Q: 3, H: 6 }[calendar[1]?.toUpperCase()];
    return monthEnd(yearOf(calendar[3]), part ? Math.min(12, part * Number(calendar[2])) : 12);
  }
  const bare = /\b[QH][1-4]\b/i.test(text) ? null : /(?<![\d-])(20\d\d)(?!\s*[-–]\s*\d)/.exec(text);
  if (!bare) return null;
  const fiscal = fiscalEnd(Number(bare[1]));
  return said && ms(said) > fiscal ? monthEnd(Number(bare[1]), 12) : fiscal;
}

/** When one call said a promise was due. */
const checkEnd = (check) => dueEnd(check.due, check.call_date);

/** When a promise is due now, or null: one first heard after its own date was misread, so it has none. */
function entryEnd(entry) {
  const end = dueEnd(entry.due, entry.last_call);
  return end !== null && end < ms(entry.first_call) ? null : end;
}

/** The financial year and quarter a moment falls in: {year: 2027, quarter: 3} for December 2026. */
export function fiscalQuarter(at) {
  const date = new Date(at);
  const month = date.getUTCMonth();
  return { year: date.getUTCFullYear() + (month >= 3 ? 1 : 0), quarter: Math.floor(((month + 9) % 12) / 3) + 1 };
}

const fy = (year) => `FY${String(year).slice(2)}`;

/** The quarter the next call reports on: the first to end after the latest call read, or the last already over. */
export function nextCheck(calls, now) {
  const last = calls.length ? ms(calls[calls.length - 1]) : now;
  const after = fiscalQuarter(last);
  const current = fiscalQuarter(now);
  const ended = fiscalEnd(current.year, 3 * (current.quarter - 1));
  return Math.max(fiscalEnd(after.year, 3 * after.quarter), ended);
}

const NUMBER = new Intl.NumberFormat("en-IN", { maximumFractionDigits: 2 });

/** A promised figure as written on the page: "₹1,500-1,600 Cr", "24%", "200-400 bps"; null with no figure. */
export function figure(low, high, unit) {
  if (low == null && high == null) return null;
  const n = (value) => NUMBER.format(value);
  const range = low != null && high != null && low !== high ? `${n(low)}–${n(high)}` : low == null ? `up to ${n(high)}` : n(low);
  const plus = high == null ? "+" : "";
  if (unit === "Rs crore") return `₹${range} Cr${plus}`;
  if (unit === "%") return `${range}%${plus}`;
  if (unit === "x") return `${range}×${plus}`;
  const [, currency, scale] = /^(US\$|[A-Z]{3}) (million|billion)$/.exec(unit ?? "") ?? [];
  if (currency) return `${currency} ${range}${plus} ${scale}`;
  return unit ? `${range}${plus} ${unit}` : `${range}${plus}`;
}

const top = (check) => check.value_high ?? check.value_low;
const middle = (check) => ((check.value_low ?? check.value_high) + top(check)) / 2;

/**
 * Two readings of one figure: the same unit for the same period, and within five times of each other.
 * A call that restates in another unit, or for another year, has not revised anything.
 */
function comparable(before, after) {
  const [a, b] = [top(before), top(after)];
  if (a == null || b == null || a <= 0 || b <= 0 || before.unit !== after.unit) return false;
  if (checkEnd(before) !== checkEnd(after)) return false;
  return Math.max(a, b) / Math.min(a, b) < 5;
}

const ends = (check) => [check.value_low ?? check.value_high, top(check)];

/**
 * 1 raised, -1 cut, 0 neither. One range inside the other is the same figure said more or less closely: "40 GWh",
 * then "35 to 40 GWh"; "24%+", then "24%".
 */
function moved(before, after) {
  if (!comparable(before, after)) return 0;
  const [[a, b], [c, d]] = [ends(before), ends(after)];
  if ((a <= c && d <= b) || (c <= a && b <= d)) return 0;
  return Math.sign(middle(after) - middle(before));
}

/**
 * Whether a promise's figure is a goal that can be raised or cut. A plant's or a project's often is not: one
 * call gives the whole of it and the next the phase being built (Reliance's 168 MW data centre, then "44
 * megawatt ... in the next four to six months", Nov 2026).
 */
const isGoal = (entry) => entry.type === "guidance" || entry.type === "target";

/** The figures as they moved, oldest first and only where they moved: ["60%", "80%"]; empty when they never did. */
export function trail(entry) {
  if (!isGoal(entry)) return [];
  const steps = [];
  for (const check of entry.checks) {
    if (top(check) == null) continue;
    const last = steps[steps.length - 1];
    if (!last || moved(last, check)) steps.push(check);
    else if (!comparable(last, check)) steps.splice(0, steps.length, check);
  }
  return steps.length > 1 ? steps.map((check) => figure(check.value_low, check.value_high, check.unit)) : [];
}

/** Quarters between the date first given and the date given now: 2 is half a year later, -1 a quarter sooner. */
export function slip(entry) {
  const dates = entry.checks.map(checkEnd).filter((end) => end !== null);
  return entryEnd(entry) !== null && dates.length > 1 ? Math.round((dates[dates.length - 1] - dates[0]) / QUARTER) : 0;
}

/** One word for where a promise stands, and whether it is good or bad news; grey where nothing was said either way. */
export const STANDING = {
  kept: { word: "Kept", tone: "positive" },
  dropped: { word: "Dropped", tone: "negative" },
  late: { word: "Past due", tone: "negative" },
  reported: { word: "Reported", tone: "neutral" },
  unanswered: { word: "Unanswered", tone: "caution" },
  raised: { word: "Raised", tone: "positive" },
  cut: { word: "Cut", tone: "negative" },
  later: { word: "Pushed later", tone: "caution" },
  sooner: { word: "Sooner", tone: "positive" },
  track: { word: "On track", tone: "positive" },
  new: { word: "New", tone: "neutral" },
  same: { word: "Unchanged", tone: "neutral" },
  quiet: { word: "Not mentioned", tone: "neutral" },
};

// A higher figure is good news for these; for capex, debt or a tax rate it is neither.
const UP_IS_GOOD = /revenue|growth|margin|ebitda|profit|\bpat\b|order|volume|sales|income|capacity|share/i;
const UP_IS_NOT = /capex|debt|cost|expens|tax|days|capital expenditure/i;

const closing = (entry) => entry.checks.find((check) => check.status === "done" || check.status === "dropped") ?? null;

/** The first that applies wins. A due date counts as missed only once a call after it has been read. */
export function standing(entry, calls) {
  const closed = closing(entry);
  if (closed) return closed.status === "done" ? "kept" : "dropped";
  const now = entry.checks[entry.checks.length - 1];
  const before = entry.checks[entry.checks.length - 2];
  const end = entryEnd(entry);
  const latest = calls[calls.length - 1];
  if (end !== null && ms(latest) > end) {
    if (ms(now.call_date) <= end) return "unanswered";
    // "In Q1 we came in at 625 crore": a figure given once its period is over is the result, not a missed date.
    return isGoal(entry) && now.stated_status === "stated" && top(now) != null ? "reported" : "late";
  }
  if (now.call_date !== latest) return "quiet";
  if (!before) return "new";
  const move = isGoal(entry) ? moved(before, now) : 0;
  if (move) return move > 0 ? "raised" : "cut";
  // Management's word, else the dates as read here: a stored "delayed" may rest on a date the worker once misread.
  if (now.stated_status === "delayed") return "later";
  if (now.stated_status === "ahead") return "sooner";
  const [was, is] = [checkEnd(before), checkEnd(now)];
  if (was !== null && is !== null && was !== is) return is > was ? "later" : "sooner";
  return now.stated_status === "on_track" && now.status !== "mentioned" ? "track" : "same";
}

/** The colour of a standing on one promise: a raised revenue target is good news, a raised capex plan is neither. */
export function standingTone(entry, key) {
  if (key !== "raised" && key !== "cut") return STANDING[key].tone;
  const about = `${entry.metric ?? ""} ${entry.title}`;
  return UP_IS_GOOD.test(about) && !UP_IS_NOT.test(about) ? STANDING[key].tone : "neutral";
}

/** @typedef {{entry: Commitment, standing: string, tone: string, slip: number, trail: string[], filed: {period: string, quarters: number, amount: number} | null, due: number | null, firstDue: number | null}} Row */

/**
 * The filters above the board, in order; a promise can be in more than one, such as slipped and raised.
 * @type {[string, string, (row: Row) => boolean][]}
 */
const FILTERS = [
  ["kept", "Kept", (row) => row.standing === "kept"],
  ["slipped", "Slipped", (row) => row.slip > 0 || row.standing === "late" || row.entry.checks.some((check) => check.stated_status === "delayed")],
  ["raised", "Raised", (row) => row.standing === "raised"],
  ["cut", "Cut", (row) => row.standing === "cut"],
  ["dropped", "Dropped", (row) => row.standing === "dropped"],
  ["unanswered", "Unanswered", (row) => row.standing === "unanswered"],
  ["new", "New", (row) => row.standing === "new"],
];

/** The filters that hold anything, with how many: [{key, label, count}]. */
export function filterCounts(rows) {
  return FILTERS.map(([key, label, holds]) => ({ key, label, count: rows.filter(holds).length })).filter((f) => f.count);
}

export function filterRows(rows, key) {
  const holds = FILTERS.find(([name]) => name === key)?.[2];
  return holds ? rows.filter(holds) : rows;
}

// Words that leave a promise about the whole company. Any other word -- a segment, a product, "excluding" -- and
// the filed total is not its yardstick.
const WHOLE_COMPANY = new Set(
  ("revenue revenues growth grow of in for the to by around about approximately over above at least on year yoy full " +
    "consolidated company overall total top line topline guidance margin margins ebitda rs crore crores cr more than plus and " +
    "between range minimum target sustained maintain maintained achieve exceed upwards near nearly high mid low teens " +
    "double digit single excess inr crossing cross sustain sustainable band operating group revised").split(" "),
);

/** The filed line a promise can be held against, or null: company-wide revenue, its growth or EBITDA margin for one named year. */
export function yardstick(entry) {
  const title = entry.title.toLowerCase();
  const year = /^FY(\d{2})$/.exec(entry.due ?? "");
  if (!year || (entry.value_low == null && entry.value_high == null)) return null;
  // "25-30% over FY27", "FY27-FY28": more than one year is named, so one year's filings do not answer it.
  if ((title.match(/fy\s*'?\d{2,4}/g) ?? []).some((named) => named.replace(/\D/g, "").slice(-2) !== year[1])) return null;
  const words = title.replace(/fy\s*'?\d{2,4}/g, " ").match(/[a-z]+/g) ?? [];
  if (words.some((word) => !WHOLE_COMPANY.has(word))) return null;
  const about = `${title} ${(entry.metric ?? "").toLowerCase()}`;
  const grows = /grow/.test(about);
  if (entry.unit === "%" && /margin/.test(about)) return /ebitda/.test(about) && !grows ? "margin" : null;
  if (!/revenue|top\s?line/.test(about)) return null;
  if (entry.unit === "%") return grows ? "growth" : null;
  return entry.unit === "Rs crore" && !grows ? "revenue" : null;
}

const tenth = (value) => Math.round(value * 10) / 10;
const SO_FAR = ["Q1 ", "H1 ", "9M ", ""];
const sum = (values) => (values.some((value) => value == null) ? null : values.reduce((a, b) => a + b, 0));

/**
 * What the filed quarters of the promised year show so far, or null:
 * {period: "H1 FY27", quarters: 2, amount: 25.1}, the amount in the promise's own unit.
 * The quarters must run from the year's first with none missing, and growth needs the same ones a year
 * before. EBITDA margin leaves other income out, as managements guide it. A bank's revenue line is net
 * interest income, which is not what its guidance means, so banks are not checked.
 * @param {Commitment} entry
 * @param {{periods: string[], rows: Record<string, (number | null)[]>} | null | undefined} income the Financials tab's quarterly income statement
 */
export function filedSoFar(entry, income) {
  const kind = yardstick(entry);
  if (!kind || !income?.periods?.length || income.rows.net_interest_income?.some((value) => value != null)) return null;
  const year = 2000 + Number(entry.due.slice(2));
  const at = (key, iso) => {
    const index = findPeriod(income.periods, iso);
    return index < 0 ? null : (income.rows[key]?.[index] ?? null);
  };
  const quarters = [];
  for (let quarter = 1; quarter <= 4; quarter++) {
    const end = new Date(fiscalEnd(year, 3 * quarter)).toISOString().slice(0, 10);
    if (at("revenue", end) === null) break;
    quarters.push(end);
  }
  if (!quarters.length) return null;
  const total = (key, ends = quarters) => sum(ends.map((end) => at(key, end)));
  const revenue = total("revenue");
  const filed = (amount) => ({ period: `${SO_FAR[quarters.length - 1]}${entry.due}`, quarters: quarters.length, amount });
  if (kind === "revenue") return filed(Math.round(revenue / 1e7));
  if (kind === "growth") {
    const before = total("revenue", quarters.map((end) => monthsBefore(end, 12)));
    return before > 0 ? filed(tenth((revenue / before - 1) * 100)) : null;
  }
  const [operating, other] = [total("operating_profit"), total("other_income")];
  return operating === null || other === null || revenue <= 0 ? null : filed(tenth(((operating - other) / revenue) * 100));
}

/**
 * A promise beside what has been filed of it, for its gauge: places from 0 to 1 along it, and the gap in
 * words. Growth and margin are read against the promise as they stand; revenue adds up through the year, and
 * a year is not earned evenly, so until it is reached it is neither good news nor bad.
 * @param {Row} row
 */
export function proof(row) {
  const { entry, filed } = row;
  if (!filed) return null;
  const low = entry.value_low ?? entry.value_high;
  const high = entry.value_high ?? entry.value_low;
  const { amount } = filed;
  const money = entry.unit === "Rs crore";
  const least = Math.min(0, amount);
  const most = Math.max(high, amount) * (money ? 1.05 : 1.3);
  const at = (value) => (value - least) / (most - least);
  const gap = tenth(amount < low ? low - amount : Math.max(0, amount - high));
  const points = `${gap.toFixed(1)} points`;
  let words = amount < low ? `${points} short` : gap > 0 ? `${points} above` : "In line";
  if (money) words = amount < low ? `${Math.floor((amount / low) * 100)}% of it, ${filed.quarters} of 4 quarters filed` : "Reached";
  return {
    value: figure(amount, amount, entry.unit),
    reach: at(amount),
    from: at(low),
    to: at(high),
    words,
    tone: amount >= low ? "positive" : money ? "neutral" : "caution",
  };
}

/**
 * Every promise with what the board draws of it.
 * @param {Commitment[]} ledger
 * @param {string[]} calls the calls it was read from, oldest first
 * @param {Parameters<typeof filedSoFar>[1]} income
 * @returns {Row[]}
 */
export function timelineRows(ledger, calls, income) {
  return ledger
    .filter((entry) => entry.checks?.length)
    .map((entry) => {
      const key = standing(entry, calls);
      return {
        entry,
        standing: key,
        tone: standingTone(entry, key),
        slip: slip(entry),
        trail: trail(entry),
        filed: filedSoFar(entry, income),
        due: entryEnd(entry),
        firstDue: entry.checks.map(checkEnd).find((end) => end !== null) ?? null,
      };
    });
}

/**
 * The board's sections, in the order a reader would ask: what the next call must answer, then each later
 * year, then what was never answered, what has no date, and what is settled. Empty sections are left out.
 * @param {Row[]} rows
 * @param {string[]} calls
 * @param {number} now
 */
export function sections(rows, calls, now) {
  const next = nextCheck(calls, now);
  const { year } = fiscalQuarter(next);
  const settled = (row) => ["kept", "dropped", "reported"].includes(row.standing);
  const place = (row) => {
    if (settled(row)) return "settled";
    if (row.standing === "unanswered") return "unanswered";
    if (row.due === null) return "undated";
    if (row.due <= next) return "next";
    if (row.due <= fiscalEnd(year)) return "year";
    if (row.due <= fiscalEnd(year + 1)) return "following";
    return "later";
  };
  const titles = {
    next: "Due by the next call",
    year: `Rest of ${fy(year)}`,
    following: fy(year + 1),
    later: `${fy(year + 2)} and later`,
    unanswered: "Date passed, no word since",
    undated: "No date given",
    settled: "Settled",
  };
  return Object.entries(titles)
    .map(([key, title]) => ({
      key,
      title,
      rows: rows
        .filter((row) => place(row) === key)
        .sort((a, b) => (a.due ?? 0) - (b.due ?? 0) || a.entry.first_call.localeCompare(b.entry.first_call)),
    }))
    .filter((section) => section.rows.length);
}

const FULL_YEARS = 3;

/**
 * The board's time axis: a quarter to a column through this financial year, then a year to a column, so
 * the months being lived in get the room and a 2034 target does not squeeze them. `at(ms)` is a moment's
 * place from 0 to 1; a moment off either end is held at it.
 * @returns {{columns: {label: string, group: string, from: number, to: number, start: number, end: number}[], at: (moment: number) => number}}
 */
export function axis(rows, calls, now) {
  const today = fiscalQuarter(now);
  const first = fiscalQuarter(Math.max(calls.length ? ms(calls[0]) : now, fiscalEnd(today.year - 1, 3 * today.quarter)));
  const columns = [];
  const push = (label, group, from, to, weight) => columns.push({ label, group, from, to, weight });
  for (let year = first.year; year <= today.year; year++) {
    for (let quarter = year === first.year ? first.quarter : 1; quarter <= 4; quarter++) {
      push(`Q${quarter}`, fy(year), fiscalEnd(year, 3 * (quarter - 1)), fiscalEnd(year, 3 * quarter), 1);
    }
  }
  const furthest = Math.max(now, ...rows.map((row) => row.due ?? 0));
  const last = Math.max(today.year + 1, fiscalQuarter(furthest).year);
  for (let year = today.year + 1; year <= Math.min(last, today.year + FULL_YEARS); year++) {
    push("", fy(year), fiscalEnd(year - 1), fiscalEnd(year), year === today.year + 1 ? 1.4 : 1);
  }
  if (last > today.year + FULL_YEARS) {
    push("", `${fy(today.year + FULL_YEARS + 1)}+`, fiscalEnd(today.year + FULL_YEARS), fiscalEnd(last), 1);
  }
  const whole = columns.reduce((total, column) => total + column.weight, 0);
  let start = 0;
  for (const column of columns) {
    column.start = start / whole;
    start += column.weight;
    column.end = start / whole;
  }
  const at = (moment) => {
    const column = columns.find((c) => moment <= c.to) ?? columns[columns.length - 1];
    const share = Math.min(1, Math.max(0, (moment - column.from) / (column.to - column.from)));
    return column.start + share * (column.end - column.start);
  };
  return { columns, at };
}

/**
 * What one promise draws, as places on the axis: the solid part it was first given, the stretch it was
 * given after that (a date moved, or passed unmet), where it fades for want of a date, and a mark per call.
 * @param {Row} row
 * @param {string[]} calls
 * @param {ReturnType<typeof axis>} scale
 * @param {number} now
 */
export function bar(row, calls, scale, now) {
  const { entry } = row;
  const from = scale.at(ms(entry.first_call));
  const closed = closing(entry);
  const said = new Map(entry.checks.map((check) => [check.call_date, check]));
  const marks = calls
    .filter((call) => call >= entry.first_call && (!closed || call <= closed.call_date))
    .map((call) => ({ call, at: scale.at(ms(call)), said: said.has(call) }));
  const ended = closed?.call_date ?? (row.standing === "reported" ? entry.last_call : null);
  if (ended) return { from, to: Math.max(from, scale.at(ms(ended))), late: null, open: false, marks };
  if (row.due === null) return { from, to: Math.max(from, scale.at(now)), late: null, open: true, marks };
  const end = scale.at(row.due);
  const promised = scale.at(Math.min(row.firstDue ?? row.due, row.due));
  const overdue = row.standing === "late" || row.standing === "unanswered";
  const reach = overdue ? scale.at(now) : end;
  return { from, to: Math.max(from, promised), late: reach > promised ? reach : null, open: false, marks };
}

/** "Q2 → Q3 FY27", "FY28 → FY29", "FY28", or "No date". */
export function dueText(entry) {
  if (!entry.due) return "No date";
  const said = entry.checks.find((check) => checkEnd(check) !== null);
  if (!said || checkEnd(said) === dueEnd(entry.due, entry.last_call)) return entry.due;
  const first = said.due;
  const [a, b] = [/^([QH]\d) (FY\d\d)$/.exec(first), /^([QH]\d) (FY\d\d)$/.exec(entry.due)];
  return a && b && a[2] === b[2] ? `${a[1]} → ${entry.due}` : `${first} → ${entry.due}`;
}

/** "1 quarter later", "2 quarters sooner"; null when the date never moved. */
export function slipText(quarters) {
  if (!quarters) return null;
  const n = Math.abs(quarters);
  return `${n} quarter${n === 1 ? "" : "s"} ${quarters > 0 ? "later" : "sooner"}`;
}

/**
 * A promise's history for its sheet, newest call first; a call that left it out is there as such.
 * @param {Commitment} entry
 * @param {string[]} calls
 */
export function history(entry, calls) {
  const closed = closing(entry);
  const said = new Map(entry.checks.map((check) => [check.call_date, check]));
  return calls
    .filter((call) => call >= entry.first_call && (!closed || call <= closed.call_date))
    .map((call) => ({ call, check: said.get(call) ?? null }))
    .reverse();
}
