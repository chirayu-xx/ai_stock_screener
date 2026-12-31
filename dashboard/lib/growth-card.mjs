// The Overview's Growth plans card (NSE): what the last call changed, the plan due next, and whether the company
// keeps its dates. Where a plan stands is commitments.mjs's to say; its short name, whether it is growth and whether
// it was made bigger or smaller are a model's (workers/plan_names.py). A plan with no name yet shows its own words.

import { dueEnd, figure, slip, standing } from "./commitments.mjs";

/** @typedef {import("./commitments.mjs").Commitment & {name?: string | null, growth?: boolean, resized?: "bigger" | "smaller"}} Plan */

const KINDS = new Set(["capacity", "launch"]);
/** A plant told by its cost is filed as spending, as a year's whole budget is: only one judged growth is a plan. */
const isPlan = (plan) => (KINDS.has(plan.type) ? plan.growth !== false : plan.type === "capex" && plan.growth === true);
/** Of 504 companies with three dated plans or more, half had moved a quarter of them later (30 Dec 2026). */
export const USUALLY = "Usually 1 in 4";
const USUAL = 0.25;
/** In the order a reader needs them: what went wrong, what was done, what is new. */
const CHANGES = [
  ["dropped", "dropped", "negative"],
  ["cut", "made smaller", "caution"],
  ["later", "pushed later", "caution"],
  ["kept", "done", "positive"],
  ["sooner", "sooner", "positive"],
  ["raised", "made bigger", "positive"],
  ["new", "new", "neutral"],
];
/** A moved date is told beside the plan and a finished one no longer matters; of the rest, two of one name differ by when they are due. */
const DATED = new Set(["new", "raised", "cut"]);
const LINES = 3;
/** Shares, multiples and lengths of time are not how big a plan is. */
const NO_SIZE = /^(%|x|bps|days|weeks|months|quarters|years)$/i;
const MONEY = /\b(Rs|INR|USD|AED|AUD|CHF|EUR|GBP|SAR)\b|[$€£₹]/;
const METRIC_CHARS = 28;
/** What happens to a plan, not what its money is: "₹45 Cr plant commissioning". */
const EVENT = /commission|complet|commence|execution|start|launch$|\bSOP\b/i;
const span = (due) => /^[QH]|^FY|^9M/.exec(String(due ?? ""))?.[0] ?? null;

/** Its date before the last call's, where both name the same length of time: "FY28" to "Q3 FY27" may be no move at all. */
function before(plan) {
  const [was, is] = plan.checks.slice(-2);
  return is && span(was.due) && span(was.due) === span(is.due) && was.due !== is.due ? was.due : null;
}

const written = (check) => figure(check.value_low, check.value_high, check.unit);

/**
 * How big a plan is, as its calls give it: "80,000 units per month", or "9,557 MW → 8,000 MW" where the last call changed
 * it. Money says what it is of ("₹400 Cr annual revenue"), or it is left out. Null where a name already says the number.
 */
export function sizeText(plan, key) {
  const { value_low: low, value_high: high, unit, metric } = plan;
  const top = high ?? low;
  if (top == null || !unit || NO_SIZE.test(unit) || (low != null && high != null && low > high)) return null;
  if (key === "raised" || key === "cut") return plan.checks.slice(-2).map(written).join(" → ");
  if (!plan.name && plan.title.replaceAll(",", "").includes(String(top))) return null;
  if (!MONEY.test(unit)) return written(plan);
  return metric && metric.length <= METRIC_CHARS && !EVENT.test(metric) ? `${written(plan)} ${metric}` : null;
}

function change(plan, calls) {
  if (calls.length < 2 || plan.last_call !== calls[calls.length - 1]) return null;
  const key = standing(plan, calls);
  if (plan.resized && key !== "kept" && key !== "dropped") return plan.resized === "bigger" ? "raised" : "cut";
  if ((key === "later" || key === "sooner") && !before(plan)) return null;
  return CHANGES.some(([known]) => known === key) ? key : null;
}

/** The end of the period a plan is due in; one with no date comes last. */
const dueBy = (plan) => Number(dueEnd(plan.due, plan.last_call) ?? Infinity);
const sooner = (a, b) => (dueBy(a) === dueBy(b) ? 0 : dueBy(a) - dueBy(b));

/**
 * @param {Plan[]} rows the ledger, @param {string[]} calls its calls, oldest first, @param {number} now
 * @returns {{headline: {text: string, tone: string}[], call: string, lines: {id: string, name: string, detail: string | null, key: string, was: string | null, due: string | null, tone: string}[],
 *   next: {name: string, size: string | null, due: string} | null, moved: {of: number, late: number, tone: string} | null} | null} null where there is nothing to show
 */
export function growthCard(rows, calls, now) {
  const plans = (rows ?? []).filter(isPlan);
  if (!plans.length || !calls?.length) return null;
  const name = (plan) => plan.name ?? plan.title;
  const changed = CHANGES.map(([key, words, tone]) => ({ key, words, tone, plans: plans.filter((plan) => change(plan, calls) === key).sort(sooner) })).filter((one) => one.plans.length);
  const ahead = plans.filter((plan) => !plan.checks.some((check) => check.status === "done" || check.status === "dropped") && Number(dueEnd(plan.due, plan.last_call) ?? 0) >= now);
  const next = ahead.sort(sooner)[0];
  const dated = plans.filter((plan) => plan.due && plan.checks.length > 1);
  const late = dated.filter((plan) => slip(plan) > 0).length;
  if (!changed.length && !next) return null;
  return {
    headline: changed.length ? changed.slice(0, 2).map((one) => ({ text: `${one.plans.length} ${one.words}`, tone: one.tone })) : [{ text: "No change", tone: "neutral" }],
    call: calls[calls.length - 1],
    lines: changed.flatMap((one) => one.plans.map((plan) => ({ id: plan.id, name: name(plan), detail: [sizeText(plan, one.key), DATED.has(one.key) ? plan.due : null].filter(Boolean).join(" · ") || null, key: one.key, was: before(plan), due: plan.due, tone: one.tone }))).slice(0, LINES),
    next: next ? { name: name(next), size: sizeText(next), due: next.due } : null,
    // Two plans say nothing of a habit.
    moved: dated.length > 2 ? { of: dated.length, late, tone: !late ? "positive" : late / dated.length > USUAL * 1.5 ? "caution" : "neutral" } : null,
  };
}

/** What stands beside a changed plan: "Q3 → Q4 FY27", "Done", "New". */
export function changeText({ key, was, due }) {
  if (key === "later" || key === "sooner") {
    const [a, b] = [/^([QH]\d) (FY\d\d)$/.exec(was ?? ""), /^([QH]\d) (FY\d\d)$/.exec(due ?? "")];
    return a && b && a[2] === b[2] ? `${a[1]} → ${due}` : `${was} → ${due}`;
  }
  return { kept: "Done", dropped: "Dropped", raised: "Bigger", cut: "Smaller", new: "New" }[key];
}
