/**
 * The pure rules of the /admin page: who may use it, how a user row is put
 * together, and what each action changes. No I/O, so `node --test` covers it;
 * lib/admin.ts runs the plans it returns with the service role.
 */
import { DEFAULT_TRIAL_DAYS, isSetUp, isUnknownSubscription } from "./billing.mjs";
import { cleanDisplayName } from "./display-name.mjs";

const DAY_MS = 86_400_000;
export const MAX_TRIAL_DAYS = 365;
/** Statuses a subscriptions row can hold, in the order the filter lists them. */
/** "refunded" is a cancelled row an admin refunded (refunded_subscription_id): it has no access left. */
export const STATUSES = ["trialing", "active", "past_due", "cancelled", "refunded", "expired"];
export const FILTERS = ["all", ...STATUSES, "denied", "complimentary", "admin", "none", "unconfirmed"];

/**
 * The one permission check. `viewer` is what getViewer() returns, built from a
 * verified token (getClaims) on this request; nothing the client sent is read.
 */
export function canAdminister(viewer) {
  return Boolean(viewer && viewer.id && viewer.role === "admin");
}

export function isEmail(value) {
  const email = String(value ?? "").trim();
  return email.length <= 254 && /^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email);
}

/** An address as an ilike pattern that matches only itself: `_` and `%` are wildcards in LIKE, `\\` escapes them. */
export const exactLike = (email) => cleanEmail(email).replace(/[\\%_]/g, "\\$&");

export const cleanEmail = (value) => String(value ?? "").trim().toLowerCase();

/** A whole number of days, 1..MAX_TRIAL_DAYS, or null. */
export function parseDays(raw) {
  const text = String(raw ?? "").trim();
  if (!/^\d+$/.test(text)) return null;
  const days = Number(text);
  return days >= 1 && days <= MAX_TRIAL_DAYS ? days : null;
}

const iso = (ms) => new Date(ms).toISOString();

/**
 * The plan claim the token hook would write for this user
 * (custom_access_token_hook in storage/billing_schema.sql).
 * @param {{role?: string|null}|null} member their dashboard_allowlist row
 */
export function planClaim(member, sub, now = Date.now()) {
  if (member?.role === "admin") return "admin";
  if (member) return "allowlist";
  if (!sub || sub.status === "expired" || isRefunded(sub)) return "none";
  const ends = [sub.current_period_end, sub.trial_ends_at].map((v) => (v ? Date.parse(v) : NaN)).filter(Number.isFinite);
  if (!ends.length || Math.max(...ends) <= now) return "none";
  return sub.status === "trialing" ? "trial" : (sub.plan_id ?? "none");
}

/** When the next charge falls: the period end of a paid subscription, or the trial end of one that has a mandate. */
export function nextCharge(sub) {
  if (!sub) return null;
  if (sub.status === "active" || sub.status === "past_due") return sub.current_period_end ?? null;
  if (sub.status === "trialing" && isSetUp(sub)) return sub.trial_ends_at ?? null;
  return null;
}

/** Refunded and ended by an admin: the token hook gives this row no access, whatever its period end says. */
const isRefunded = (sub) => Boolean(sub?.refunded_subscription_id) && sub.refunded_subscription_id === sub.razorpay_subscription_id;

/**
 * How long a cancelled plan keeps access: the later of its period end and trial end,
 * as the token hook reads it. Null for any other status, and once refunded.
 */
export function accessUntil(sub) {
  if (sub?.status !== "cancelled" || isRefunded(sub)) return null;
  const ends = [sub.current_period_end, sub.trial_ends_at].filter((v) => Number.isFinite(Date.parse(v)));
  return ends.length ? ends.reduce((a, b) => (Date.parse(b) > Date.parse(a) ? b : a)) : null;
}

/** "granted", "denied" (with the reason), or null when the guard never ran for them. */
export function guardResult(signal, sub) {
  if (!signal && !sub?.trial_denied_at) return null;
  const denied = signal ? !signal.granted : true;
  return { result: denied ? "denied" : "granted", reason: signal?.reason ?? null };
}

/**
 * The status as of `now`. The stored row stays "trialing" after the trial ends (nothing
 * rewrites it), so a trial with no mandate whose end has passed reads as expired, as the
 * token hook already treats it. One with a mandate keeps its status: its charge is due.
 * The mandate is isSetUp()'s plan_id, never the Razorpay id: opening checkout stores that id
 * before anything is authorised.
 */
export function statusOn(sub, now = Date.now()) {
  if (!sub) return null;
  if (isRefunded(sub)) return "refunded";
  const lapsed = sub.status === "trialing" && !isSetUp(sub) && !(Date.parse(sub.trial_ends_at) > now);
  return lapsed ? "expired" : sub.status;
}

/** One table row from an auth user and the rows that belong to them. */
export function buildRow(user, sub, signal, member, now = Date.now()) {
  const email = cleanEmail(user.email);
  const name = user.user_metadata?.full_name;
  return {
    id: user.id,
    email,
    name: typeof name === "string" ? name : "",
    // Asking for a sign-in code makes an auth user; a mistyped address is never confirmed.
    confirmed: Boolean(user.email_confirmed_at),
    created_at: user.created_at ?? null,
    last_sign_in_at: user.last_sign_in_at ?? null,
    plan_claim: planClaim(member, sub, now),
    role: member?.role ?? null,
    status: statusOn(sub, now),
    // The end of the trial the row holds, running or run out; null once it is paid, cancelled or denied.
    trial_ends_at: sub?.status === "trialing" ? (sub.trial_ends_at ?? null) : null,
    next_charge: nextCharge(sub),
    access_until: accessUntil(sub),
    razorpay_subscription_id: sub?.razorpay_subscription_id ?? null,
    guard: guardResult(signal, sub),
    complimentary: member?.role === "viewer",
  };
}

/**
 * Search by email or name; filter by status, trial denial, complimentary access, admin or no plan.
 * An address never confirmed is listed under "unconfirmed" only: it is not a user.
 */
export function filterRows(rows, { q = "", status = "all" } = {}) {
  const needle = String(q).trim().toLowerCase();
  return rows.filter((row) => {
    if (needle && !row.email.includes(needle) && !row.name.toLowerCase().includes(needle)) return false;
    if (!row.confirmed) return status === "unconfirmed";
    switch (status) {
      case "unconfirmed":
        return false;
      case "all":
        return true;
      case "denied":
        return row.guard?.result === "denied";
      case "complimentary":
        return row.complimentary;
      case "admin":
        return row.role === "admin";
      case "none":
        return row.plan_claim === "none";
      default:
        return row.status === status;
    }
  });
}

export const asFilter = (value) => (FILTERS.includes(value) ? value : "all");

/** @type {Record<string, string>} */
export const STATE_LABEL = {
  trialing: "Trialing", active: "Active", past_due: "Past due", cancelled: "Cancelled", refunded: "Refunded", expired: "Expired",
  none: "No subscription", unconfirmed: "Not confirmed",
};
/** What a row's status mark says: an address never confirmed first, then the status as of today. */
export const rowState = (row) => (!row.confirmed ? "unconfirmed" : (row.status ?? "none"));

/** The person the detail pane shows: the one picked while still listed, else the first. */
export const selectedRow = (rows, id) => rows.find((row) => row.id === id) ?? rows[0] ?? null;

/** Arrow keys: one step through the list, stopping at either end. */
export function stepSelection(ids, id, step) {
  if (!ids.length) return null;
  const at = ids.indexOf(id);
  return at < 0 ? ids[0] : ids[Math.min(Math.max(at + step, 0), ids.length - 1)];
}

/** "in 3 d", "today", "8 d ago"; "" for a missing date. */
export function relDays(value, now = Date.now()) {
  const ms = Date.parse(value);
  if (!Number.isFinite(ms)) return "";
  const days = Math.round((ms - now) / DAY_MS);
  return days === 0 ? "today" : days > 0 ? `in ${days} d` : `${-days} d ago`;
}

export const lastSeen = (row, now = Date.now()) => (row.last_sign_in_at ? `signed in ${relDays(row.last_sign_in_at, now)}` : "never signed in");

const AXIS_MIN_SPAN = 14 * DAY_MS;
const LABEL_GAP = 24; // % of the axis two labels need side by side on a phone; a closer one drops to the second lane
const at100 = (value) => Math.round(value * 10) / 10;

/**
 * A person's dates on one axis with today marked, positions in % of its width.
 * The window runs from sign-up to the end of what they have: the trial, the paid
 * period up to the next charge, or a cancelled plan's access; a trial that ran out is drawn muted.
 */
export function dateAxis(row, now = Date.now()) {
  const trialing = row.status === "trialing";
  const marks = [
    { key: "signed_up", label: "Signed up", at: row.created_at, tone: "muted" },
    { key: "last_sign_in", label: "Last sign-in", at: row.last_sign_in_at, tone: "muted" },
    { key: "trial_end", label: trialing ? "Trial ends" : "Trial ended", at: row.trial_ends_at,
      tone: !trialing ? "muted" : Date.parse(row.trial_ends_at) - now <= 3 * DAY_MS ? "caution" : "brand" },
    { key: "next_charge", label: row.status === "past_due" ? "Charge due" : "Next charge", at: row.next_charge,
      tone: row.status === "past_due" ? "negative" : "positive" },
    { key: "access_until", label: "Access until", at: row.access_until, tone: "caution" },
  ].filter((mark) => Number.isFinite(Date.parse(mark.at)));
  const times = [...marks.map((mark) => Date.parse(mark.at)), now];
  const lo = Math.min(...times);
  const span = Math.max(Math.max(...times) - lo, AXIS_MIN_SPAN);
  const x = (ms) => at100(2 + ((ms - lo) / span) * 96);
  let laneStart = -Infinity;
  const placed = marks
    .map((mark) => ({ ...mark, x: x(Date.parse(mark.at)) }))
    .sort((a, b) => a.x - b.x)
    .map((mark) => {
      const lane = mark.x - laneStart >= LABEL_GAP ? 0 : 1;
      if (lane === 0) laneStart = mark.x;
      return { ...mark, lane, align: mark.x < 9 ? "start" : mark.x > 91 ? "end" : "center" };
    });
  const end = trialing || row.status === "expired" ? row.trial_ends_at
    : ["active", "past_due"].includes(row.status) ? row.next_charge
    : row.access_until;
  const window = row.confirmed && Number.isFinite(Date.parse(end)) && Number.isFinite(Date.parse(row.created_at))
    ? { from: x(Date.parse(row.created_at)), to: x(Date.parse(end)), tone: { trialing: "brand", active: "positive", past_due: "negative", cancelled: "caution" }[row.status] ?? "muted" }
    : null;
  return { marks: placed, today: x(now), todayLabel: Math.min(Math.max(x(now), 4), 96), window };
}

/** Razorpay dashboard record for a subscription. Test and live share one URL: the mode is a toggle in the dashboard. */
export function razorpayUrl(subscriptionId) {
  if (!subscriptionId || !/^sub_\w+$/.test(subscriptionId)) return null;
  return `https://dashboard.razorpay.com/app/subscriptions/${subscriptionId}`;
}

/** What the link says; a test key's subscription is only visible once the dashboard is switched to Test. */
export function razorpayLinkLabel(keyId = "") {
  return String(keyId).startsWith("rzp_test") ? "Subscription in Razorpay (test mode: switch the dashboard to Test)" : "Subscription in Razorpay";
}

/**
 * Extend adds days to the later of now and the current trial end; restart sets
 * the end to now + days and lifts a denial. A paid (active) subscription is not
 * touched: its trial is over, and a trial row would hide the paid status. Nor is a
 * cancelled one with paid time left: it has access, and buying again from a trial
 * would overwrite that period end (checkoutAction refuses it only while cancelled).
 * A plan that has ended is let go of: plan_id on a trial means a mandate (isSetUp).
 * A refunded subscription is let go of whole: the token hook refuses access while it is
 * the row's, and a late webhook may have put back the end of the period refunded. The
 * refunded_subscription_id stays, so a later event of it that takes the row is refused again.
 * @returns {{ok: boolean, message?: string, patch?: {status: string, trial_ends_at: string, updated_at: string, trial_denied_at?: null, plan_id?: null, razorpay_subscription_id?: null, current_period_end?: null}}}
 */
export function trialPlan(sub, mode, days, now = Date.now()) {
  if (!["extend", "restart"].includes(mode)) return { ok: false, message: "Choose extend or restart." };
  if (!Number.isInteger(days) || days < 1 || days > MAX_TRIAL_DAYS) return { ok: false, message: `Use 1 to ${MAX_TRIAL_DAYS} days.` };
  if (!sub) return { ok: false, message: "This user has no subscription row." };
  if (sub.status === "active") return { ok: false, message: "This user pays already; there is no trial to change." };
  if (sub.status === "cancelled" && !isRefunded(sub) && Date.parse(sub.current_period_end) > now) return { ok: false, message: "This user still has paid access; there is no trial to change until it ends." };
  const current = sub.trial_ends_at ? Date.parse(sub.trial_ends_at) : NaN;
  const from = mode === "extend" && Number.isFinite(current) ? Math.max(current, now) : now;
  const patch = { status: "trialing", trial_ends_at: iso(from + days * DAY_MS), updated_at: iso(now) };
  if (mode === "restart") patch.trial_denied_at = null;
  if (["cancelled", "expired"].includes(sub.status)) patch.plan_id = null;
  if (isRefunded(sub)) Object.assign(patch, { razorpay_subscription_id: null, current_period_end: null });
  return { ok: true, patch };
}

/**
 * Complimentary access is a viewer row in dashboard_allowlist. An admin's row is
 * never written or removed here: the role stays a SQL change.
 */
export function complimentaryPlan(member, grant) {
  if (member?.role === "admin") return { ok: false, message: "Admin access is changed in SQL, not here." };
  if (grant) return member ? { ok: false, message: "Already has complimentary access." } : { ok: true, op: "insert" };
  return member ? { ok: true, op: "delete" } : { ok: false, message: "No complimentary access to remove." };
}

/** The two statements at the bottom of storage/trial_guard_schema.sql, as patches; the trial is the configured length (trial_days()), restarted under trialPlan()'s rules. */
export function undoDenialPlan(sub, signal, now = Date.now(), trialDays = DEFAULT_TRIAL_DAYS) {
  if (!sub?.trial_denied_at && !(signal && !signal.granted)) return { ok: false, message: "No trial denial to undo." };
  const trial = trialPlan(sub, "restart", trialDays, now);
  if (!trial.ok) return { ok: false, message: trial.message };
  return {
    ok: true,
    subscription: trial.patch,
    signal: { granted: false, reason: "overridden" },
  };
}

export function namePlan(raw) {
  return cleanDisplayName(raw);
}

/**
 * Whether Razorpay's answer to a cancel lets the delete go on. An unknown id counts as
 * "nothing to cancel" only in production: elsewhere (Preview, test keys on the shared
 * live database) the same answer is given for a real customer's LIVE subscription,
 * which would keep charging a person we deleted.
 */
export function cancelSettled(ok, status, json, env = process.env) {
  if (ok) return true;
  return env.APP_ENV === "production" && isUnknownSubscription(status, json);
}

/**
 * Deleting: the typed address must match, an admin or yourself cannot be deleted
 * here, and a live Razorpay subscription is cancelled first (at once: there is
 * no one left to serve the rest of the period).
 */
export function deletePlan({ actorId, target, sub, typedEmail }) {
  if (!target) return { ok: false, message: "User not found." };
  if (target.id === actorId) return { ok: false, message: "You cannot delete yourself." };
  if (target.role === "admin") return { ok: false, message: "Admins are removed in SQL, not here." };
  if (cleanEmail(typedEmail) !== cleanEmail(target.email)) return { ok: false, message: "The address typed does not match." };
  const live = Boolean(sub?.razorpay_subscription_id) && !["cancelled", "expired"].includes(sub.status);
  return { ok: true, cancelFirst: live ? sub.razorpay_subscription_id : null };
}

/** Other admin pages (plans, settings) log their own actions: a lower-case word with underscores. */
export const isActionName = (action) => /^[a-z][a-z_]{2,39}$/.test(String(action));

/** The line written to admin_actions. */
export function logEntry(actor, action, target, detail = {}, now = Date.now()) {
  if (!isActionName(action)) throw new Error(`unknown admin action: ${action}`);
  return {
    admin_id: actor.id,
    admin_email: actor.email,
    action,
    target_id: target.id ?? null,
    target_email: target.email ?? null,
    detail,
    created_at: iso(now),
  };
}
