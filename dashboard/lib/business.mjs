/**
 * The Financials tab's Segments and Drivers: which rows and periods show, how a figure and its change are worded,
 * and whether a rise is good. Segments are `filing_details` rows (screener/filing_details.py); drivers are
 * `business/NSE/{SYMBOL}.json` (screener/business_figures.py).
 */

/** @typedef {{period: string | null, low: number, high: number, figure: string, source: number, page: number | null, quote: string, currency?: string}} Point */
/** @typedef {{key: string, label: string, unit: string, better: "up" | "down" | "none", parts: {scope: string, basis: string | null, points: Point[]}[]}} Driver */
/** @typedef {{drivers: Driver[], planned: (Point & {driver: string, label: string, unit: string, scope: string})[], sources: {kind: string, id: string | number, filed_on: string}[]}} BusinessFile */

export const MISSING = "—";
/** More parts than this do not fit a row of buttons. */
export const MOST_BUTTONS = 6;
const COLUMNS = 5;
const QUARTER_DAYS = 100;

const num = (value, most = 0, least = 0) =>
  value.toLocaleString("en-IN", { minimumFractionDigits: least, maximumFractionDigits: most });

/** "Q2 FY27" of a quarter, "H1 FY27" of a half year, by the India fiscal year the period ends in. */
export function filedPeriod(periodEnd, days) {
  const [year, month] = periodEnd.split("-").map(Number);
  const fiscal = String((year + (month > 3 ? 1 : 0)) % 100).padStart(2, "0");
  const quarter = Math.ceil((((month + 8) % 12) + 1) / 3);
  if (days == null || days <= QUARTER_DAYS) return `Q${quarter} FY${fiscal}`;
  if (days <= 190) return `H${quarter <= 2 ? 1 : 2} FY${fiscal}`;
  return days <= 290 ? `9M FY${fiscal}` : `FY${fiscal}`;
}

/**
 * The newest filing's segment table, consolidated where it has one, or null where the company files one segment.
 * @param {{period_end: string, is_consolidated: boolean, period_days: number | null, segments: string | null}[]} rows
 */
export function segmentsView(rows) {
  const newest = rows.reduce((last, row) => (row.period_end > last ? row.period_end : last), "");
  const filed = rows
    .filter((row) => row.period_end === newest && row.segments)
    .sort((a, b) => Number(b.is_consolidated) - Number(a.is_consolidated));
  // The consolidated table decides: a group that files one segment is one, whatever its parent splits.
  // A D1 read through /api/d1 gives the column parsed; Supabase-style reads give text.
  const segments = filed[0]?.segments;
  const table = typeof segments === "string" ? JSON.parse(segments) : (segments ?? null);
  const shown = (table?.rows ?? []).filter((row) => row.revenue || row.result);
  const total = shown.reduce((sum, row) => sum + Math.max(0, row.revenue ?? 0), 0);
  if (shown.length < 2 || !total) return null;
  return {
    period: filedPeriod(newest, filed[0].period_days),
    basis: filed[0].is_consolidated ? "Consolidated" : "Standalone",
    // Reliance's segments include GST, United Spirits' leave out excise duty.
    differs: table.reconciled === false,
    rows: shown.map((row) => ({
      name: row.name || "Unnamed",
      revenue: row.revenue ?? null,
      share: row.revenue > 0 ? (row.revenue / total) * 100 : 0,
      profit: row.result ?? null,
      margin: row.revenue > 0 && row.result != null ? (row.result / row.revenue) * 100 : null,
      capital: row.assets != null && row.liabilities != null ? row.assets - row.liabilities : null,
    })),
  };
}

/** Rupees in crore for the segment table, a decimal where the whole column is small. */
export function croreColumn(values) {
  const largest = Math.max(0, ...values.map((value) => Math.abs(value ?? 0) / 1e7));
  const digits = largest >= 100 ? 0 : largest >= 10 ? 1 : 2;
  return values.map((value) => (value == null ? MISSING : num(value / 1e7, digits, digits)));
}

/** @type {Record<string, (value: number) => [string, string, string]>} what stands before, the number, and after */
const UNITS = {
  "%": (v) => ["", num(v, 2, 1), "%"],
  x: (v) => ["", num(v, 2, 1), "×"],
  days: (v) => ["", num(v, 2), " days"],
  beds: (v) => ["", num(v), ""],
  count: (v) => (Math.abs(v) >= 1e7 ? ["", num(v / 1e7, 2), " Cr"] : ["", num(v, 1), ""]),
  INR: (v) => (Math.abs(v) >= 1e7 ? ["₹", num(v / 1e7, Math.abs(v) >= 1e9 ? 0 : 1), " Cr"] : ["₹", num(v, Math.abs(v) < 1000 ? 2 : 0), ""]),
  USD: (v) => (Math.abs(v) >= 1e6 ? ["$", num(v / 1e6, Math.abs(v) >= 1e8 ? 0 : 1), " mn"] : ["$", num(v), ""]),
  "INR/tonnes": (v) => ["₹", num(v), " a tonne"],
  tonnes: (v) => (Math.abs(v) >= 1e5 ? ["", num(v / 1e6, 2), " Mt"] : ["", num(v), " t"]),
  "tonnes/annum": (v) => (Math.abs(v) >= 1e5 ? ["", num(v / 1e6, 2), " MTPA"] : ["", num(v), " TPA"]),
  watts: (v) => (Math.abs(v) >= 1e9 ? ["", num(v / 1e9, 2), " GW"] : ["", num(v / 1e6), " MW"]),
  "sq ft": (v) => (Math.abs(v) >= 1e6 ? ["", num(v / 1e6, 2), " mn sq ft"] : ["", num(v), " sq ft"]),
};

/** A stated figure in its driver's unit: "54.3%", "₹42,364 Cr", "10-11%" of a range. */
export function figureText(point, unit) {
  if (!point) return MISSING;
  const worded = UNITS[unit === "any money" ? point.currency : unit];
  // A unit this page does not know yet is shown as the document prints it.
  if (!worded) return point.figure;
  const one = (value) => {
    const [before, number, after] = worded(Math.abs(value));
    return [`${value < 0 ? "-" : ""}${before}${number}`, after];
  };
  const [low, lowUnit] = one(point.low);
  if (point.low === point.high) return low + lowUnit;
  const [high, highUnit] = one(point.high);
  return `${low}${lowUnit === highUnit ? "" : lowUnit} to ${high}${highUnit}`;
}

/** The same quarter, half or year one year earlier: "Q2 FY27" -> "Q2 FY26". */
export function yearEarlier(period) {
  return period.replace(/(\d\d)$/, (year) => String((Number(year) + 99) % 100).padStart(2, "0"));
}

/**
 * The change from a year earlier, or null where the two cannot be compared: points of a share, the difference of a
 * ratio or days, a percentage of anything else. `tone` says whether the move is good for this driver.
 */
export function yearChange(now, then, driver) {
  if (!now || !then || now.low !== now.high || then.low !== then.high || now.currency !== then.currency) return null;
  const plain = driver.unit === "x" || driver.unit === "days";
  const difference = driver.unit === "%" || plain;
  if (!difference && then.low <= 0) return null;
  // Past tenfold it is a different measure read under one name (Muthoot Microfin's borrowers), or a start from nothing.
  if (!difference && (now.low > then.low * 10 || now.low * 10 < then.low)) return null;
  const change = difference ? now.low - then.low : (now.low / then.low - 1) * 100;
  const digits = difference && Math.abs(change) < 1 ? 2 : 1;
  const size = num(Math.abs(change), digits, plain ? 0 : 1);
  const none = Number(size) === 0;
  return {
    text: `${none ? "" : change > 0 ? "+" : "-"}${size}${driver.unit === "%" ? " pt" : plain ? "" : "%"}`,
    tone: none || driver.better === "none" ? "none" : change > 0 === (driver.better === "up") ? "good" : "bad",
  };
}

const KINDS = [["quarter", "Quarter", /^Q/], ["half", "Half year", /^H/], ["nine", "9 months", /^9M/], ["year", "Year", /^FY/]];
const ORDER = { Q1: 0, H1: 1, Q2: 1, "9M": 2, Q3: 2, H2: 3, Q4: 3, "": 3 };
const when = (period) => Number(period.slice(-2)) * 4 + ORDER[period.replace(/\s*FY\d\d$/, "")];

/**
 * One part of the company's drivers over one length of period, with the choices there are. A part or length the
 * company does not state falls back to the first it does.
 * @param {BusinessFile} file
 */
export function driversView(file, scope, kind) {
  const parts = [...new Set(file.drivers.flatMap((driver) => driver.parts.map((part) => part.scope)))];
  const series = (name) =>
    file.drivers.flatMap((driver) => driver.parts.filter((part) => part.scope === name).map((part) => ({ driver, ...part })));
  // The company first, then the part most is said of.
  const said = new Map(parts.map((name) => [name, series(name).length]));
  parts.sort((a, b) => Number(b === "") - Number(a === "") || said.get(b) - said.get(a));
  const part = parts.includes(scope) ? scope : (parts[0] ?? "");
  const own = series(part);
  const kinds = KINDS.filter(([, , shape]) => own.some((row) => row.points.some((point) => shape.test(point.period))));
  const chosen = kinds.find(([key]) => key === kind) ?? kinds[0];
  const of = (row) => row.points.filter((point) => chosen[2].test(point.period));
  const columns = [...new Set(chosen ? own.flatMap((row) => of(row).map((point) => point.period)) : [])]
    .sort((a, b) => when(a) - when(b))
    .slice(-COLUMNS);
  const latest = columns.at(-1);
  const rows = own
    .map(({ driver, basis, points }) => {
      const at = new Map(points.map((point) => [point.period, point]));
      const cells = columns.map((period) => at.get(period) ?? null);
      return {
        key: driver.key,
        label: driver.label,
        basis,
        cells: cells.map((point) => figureText(point, driver.unit)),
        point: cells.findLast((point) => point) ?? null,
        unit: driver.unit,
        change: latest ? yearChange(at.get(latest), at.get(yearEarlier(latest)), driver) : null,
      };
    })
    .filter((row) => row.point);
  return {
    parts: parts.map((name) => ({ value: name, label: name || "Company" })),
    part,
    kinds: kinds.map(([value, label]) => ({ value, label })),
    kind: chosen?.[0] ?? null,
    columns,
    rows,
  };
}

/** The last day of "Q2 FY27", "H1 FY27", "9M FY27" or "FY27", as milliseconds; null of anything else. */
export function periodEnd(period) {
  const [, part = "", year] = /^(?:(Q[1-4]|H[12]|9M) )?FY(\d\d)$/.exec(period ?? "") ?? [];
  if (!year) return null;
  const quarters = { Q1: 1, Q2: 2, H1: 2, Q3: 3, "9M": 3 }[part] ?? 4;
  return Date.UTC(1999 + Number(year), 3 + quarters * 3, 1) - 1;
}

const wordsOf = (name) => new Set((name ?? "").toLowerCase().match(/[a-z0-9]+/g)?.map((word) => (word.length > 3 ? word.replace(/s$/, "").slice(0, 5) : word)) ?? []);

/** Whether two parts are one told in more words: "seamless pipes" and "stainless steel seamless pipe plant". A number or
 * a letter more is another part ("Phase 2"), and the company is not one of its parts. */
function onePart(a, b) {
  const [few, many] = [wordsOf(a), wordsOf(b)].sort((one, other) => one.size - other.size);
  if (!few.size) return !many.size;
  return [...few].every((word) => many.has(word)) && [...many].every((word) => few.has(word) || (word.length > 2 && !/\d/.test(word)));
}

/**
 * What management plans and has still to come, each plan once: not one whose period is over, not one said again in other
 * words or without its date, and not a figure too small for its unit's words, which has lost its scale ("0 TPA").
 */
export function plansAhead(file, now = Date.now()) {
  // The fold writes a plan with its driver's key alone: its label and unit are the driver's.
  const drivers = new Map((file.drivers ?? []).map((driver) => [driver.key, driver]));
  const plans = [];
  for (const plan of file.planned ?? []) {
    const driver = drivers.get(plan.driver);
    const unit = plan.unit ?? driver?.unit;
    const text = figureText(plan, unit);
    const end = periodEnd(plan.period);
    if ((end !== null && end < now) || (plan.high !== 0 && !/[1-9]/.test(text))) continue;
    const label = plan.label ?? driver?.label ?? String(plan.driver ?? "").replace(/_/g, " ").replace(/^./, (letter) => letter.toUpperCase());
    const at = plans.findIndex((other) => other.driver === plan.driver && other.text === text && (other.period === plan.period || !other.period || !plan.period) && onePart(other.scope, plan.scope));
    const one = { driver: plan.driver, label, unit, scope: plan.scope || "", period: plan.period, end, text, source: sourceOf(file, plan) };
    if (at < 0) plans.push(one);
    else if (!plans[at].period && plan.period) plans[at] = one;
  }
  return plans;
}

/** What management plans, by driver: "Planned beds" -> each place, when, and how much. */
export function plansView(file, now) {
  const groups = new Map();
  for (const { label, scope, period, text, source } of plansAhead(file, now)) {
    const name = /^planned /i.test(label) ? label : `Planned ${label.replace(/^[A-Z](?=[a-z])/, (letter) => letter.toLowerCase())}`;
    if (!groups.has(name)) groups.set(name, []);
    groups.get(name).push({ name: partName(scope), period, text, source });
  }
  return [...groups].map(([label, rows]) => ({ label, rows }));
}

/** A part as a row names it: its first letter a capital, whatever the document's; the company where there is no part. */
export const partName = (scope) => (scope ? scope.replace(/^[a-z](?=[a-z ])/, (letter) => letter.toUpperCase()) : "Company");

/** Where a figure was read: the deck's page with its address, or the call's date and the sentence said. */
export function sourceOf(file, point) {
  const source = file.sources[point.source];
  if (!source) return null;
  const deck = source.kind === "presentation";
  const open = deck && /^https:\/\//.test(String(source.id));
  return {
    kind: deck ? "deck" : "call",
    page: point.page,
    filedOn: source.filed_on,
    href: open ? `${source.id}${point.page ? `#page=${point.page}` : ""}` : null,
    // A slide's quote is a row of its table; a call's is a sentence.
    quote: deck ? null : point.quote,
  };
}

/** Whether the file has anything for the Drivers view. */
export function hasDrivers(file) {
  return Boolean(file && (file.drivers?.length || (file.planned?.length && plansAhead(file).length)));
}

/** The Financials tab's statement switch: Drivers and Segments after Quarterly results, each only where it has rows. */
export function financialsViews(statementViews, file, segments) {
  const extra = [...(hasDrivers(file) ? ["drivers"] : []), ...(segments ? ["segments"] : [])];
  const at = statementViews.indexOf("quarterly") + 1;
  return [...statementViews.slice(0, at), ...extra, ...statementViews.slice(at)];
}
