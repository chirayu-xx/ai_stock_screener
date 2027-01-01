/**
 * The pure rules of self-serve billing: who has access, and what a Razorpay
 * subscription event changes.
 *
 * Plain .mjs so `node --test` covers it without a build step. The access rule
 * is kept equal to dashboard_has_access() in storage/billing_schema.sql by
 * its test; the price is never here (it is plans.amount_paise).
 */

/** Plans that never expire: invited users and admins. */
const PERMANENT_PLANS = ["admin", "allowlist"];

/**
 * Whether a token's claims grant access, read the way the database reads them.
 * `plan` is absent on a token issued before the hook was enabled; that case is
 * the caller's (it falls back to the invite list).
 */
export function hasAccess(claims, nowSeconds) {
  const plan = claims?.plan;
  if (typeof plan !== "string") return false;
  if (PERMANENT_PLANS.includes(plan)) return true;
  if (plan === "none") return false;
  const until = claims.access_until;
  return Number.isInteger(until) && until > Math.floor(nowSeconds);
}

/** Razorpay subscription status -> ours; a missing one leaves the stored status alone. */
const STATUS = {
  active: "active",
  pending: "past_due",
  halted: "past_due",
  paused: "past_due",
  cancelled: "cancelled",
  completed: "expired",
  expired: "expired",
};

/**
 * What a webhook event changes, or null when it changes nothing we store
 * (not a subscription event, or a plain `created`); `authenticated` carries no status.
 * `eventId` is Razorpay's X-Razorpay-Event-Id header.
 */
export function subscriptionChange(event, eventId) {
  const entity = event?.payload?.subscription?.entity;
  if (!String(event?.event ?? "").startsWith("subscription.") || !entity?.id) return null;
  // A mandate authorised during the trial changes no status, only the plan.
  const status = entity.status === "authenticated" ? null : STATUS[entity.status];
  if (entity.status !== "authenticated" && !status) return null;
  const end = Number.isFinite(entity.current_end) ? new Date(entity.current_end * 1000).toISOString() : null;
  return {
    razorpaySubscriptionId: String(entity.id),
    userId: entity.notes?.user_id ? String(entity.notes.user_id) : null,
    planId: entity.notes?.plan_id ? String(entity.notes.plan_id) : null,
    status,
    currentPeriodEnd: end,
    eventId: String(eventId ?? ""),
    eventAt: Number.isFinite(event.created_at) ? new Date(event.created_at * 1000).toISOString() : null,
  };
}

/**
 * THE rule for a stored subscription id Razorpay does not know (an id from the
 * other mode, e.g. test mode before go-live, or one that was removed): a 404, or
 * a 400 BAD_REQUEST_ERROR whose description says the id is invalid or could not be found (what Razorpay answers, seen 7 Nov 2026). Not "stale" for any other
 * 400 (a bad request is a bad request). Every route that looks up a stored id
 * asks this and never shows the user a dead end.
 */
export function isUnknownSubscription(status, json) {
  if (status === 404) return true;
  return status === 400 && json?.error?.code === "BAD_REQUEST_ERROR" && /invalid or could not be found|does not exist/i.test(String(json.error.description ?? ""));
}

/**
 * The stored subscription as Razorpay answered the lookup. An unknown id
 * (isUnknownSubscription) means no subscription, so checkout can start a new
 * one. Any other failure stays an error.
 * @returns {{error: true} | {stale: true} | {existing: object}}
 */
export function lookupResult(ok, status, json) {
  if (isUnknownSubscription(status, json)) return { stale: true };
  return ok && json?.status ? { existing: json } : { error: true };
}

/**
 * What checkout does for a user, given their subscriptions row and, when the row
 * holds a Razorpay subscription, that subscription as Razorpay reports it.
 * Two authorised subscriptions would both charge, so: refuse when one is set up
 * (the mandate is authorised, or it is paid), reuse one still awaiting
 * authorisation, create only otherwise. A cancelled plan with paid time left is
 * refused too: a new subscription would charge now and overwrite that period end.
 * Returns "refuse" | "reuse" | "create".
 */
export function checkoutAction(row, remote, razorpayPlanId, now = Date.now()) {
  if (!row) return "create";
  if (row.status === "active" || (row.plan_id && ["trialing", "past_due"].includes(row.status))) return "refuse";
  if (row.status === "cancelled" && Date.parse(row.current_period_end) > now) return "refuse";
  if (!remote) return "create";
  if (["authenticated", "active"].includes(remote.status)) return "refuse";
  // A legacy subscription scheduled to start at the trial end would charge late: start afresh.
  const waits = Number.isFinite(remote.start_at) && remote.start_at * 1000 > Date.now();
  return remote.status === "created" && remote.plan_id === razorpayPlanId && !waits ? "reuse" : "create";
}

/**
 * What restricts Razorpay Checkout to UPI. The early-bird offer is attached to
 * UPI only, so a card payer would be charged the full price: while the offer is
 * applied, checkout offers UPI alone. `method` switches the plain methods off;
 * a subscription still lists eMandate unless `config` shows only a UPI block
 * (seen in test mode). Without the offer, {} leaves every method on.
 */
export function checkoutRestriction(offerApplied) {
  if (!offerApplied) return {};
  return {
    method: { upi: true, card: false, netbanking: false, wallet: false, emi: false, paylater: false, emandate: false },
    config: {
      display: {
        blocks: { upi: { name: "Pay with UPI", instruments: [{ method: "upi" }] } },
        sequence: ["block.upi"],
        preferences: { show_default_blocks: false },
      },
    },
  };
}

/** Subscriptions are charged until cancelled; Razorpay needs a finite count. */
const TOTAL_COUNT = { monthly: 120, yearly: 10 };

/**
 * The body for Razorpay's create-subscription call. No start_at: buying ends
 * the trial, so the first charge is made now, in or out of the trial.
 */
export function newSubscriptionBody({ plan, userId, offerId, customerId }) {
  /** @type {{plan_id: string, total_count: number, customer_notify: number, notes: {user_id: string, plan_id: string}, offer_id?: string, customer_id?: string}} */
  const body = {
    plan_id: plan.razorpay_plan_id,
    total_count: TOTAL_COUNT[plan.period],
    customer_notify: 1,
    notes: { user_id: userId, plan_id: plan.id },
  };
  if (offerId) body.offer_id = offerId;
  if (customerId) body.customer_id = customerId; // names the buyer on every invoice
  return body;
}

/** Razorpay's customer name limit. */
const NAME_MAX = 50;

/** The name the buyer is known by at Razorpay: their display name, else their email. */
export function buyerName(fullName, email) {
  const name = typeof fullName === "string" ? fullName.trim() : "";
  return (name || String(email ?? "")).slice(0, NAME_MAX);
}

/** POST /v1/customers: fail_existing "0" returns the customer already holding this email. It must be the string: the number 0 is ignored and an existing email is refused (400, TEST mode 16 Nov 2026), so the subscription had no customer and its receipt no "Issued to". */
export function customerBody({ name, email }) {
  return { name, email, fail_existing: "0" };
}

/** Razorpay refused the create because of the offer: a 400 whose description names it. */
export function isOfferRejection(status, failure) {
  return status === 400 && /offer/i.test(String(failure?.error?.description ?? ""));
}

/**
 * Creates the subscription with the offer; if Razorpay rejects the offer itself
 * (a mistyped or expired id), once more without it, so a bad offer never blocks
 * a sale. `post(body)` resolves {ok, status, json} and never throws. Any other
 * failure is returned as it came.
 * @returns {Promise<{response: {ok: boolean, status: number, json: any}, offered: boolean, rejection: string | null}>}
 */
export async function startSubscription(post, { plan, userId, offerId, customerId }) {
  const first = await post(newSubscriptionBody({ plan, userId, offerId, customerId }));
  if (!offerId || first.ok || !isOfferRejection(first.status, first.json)) {
    return { response: first, offered: Boolean(offerId), rejection: null };
  }
  const retry = await post(newSubscriptionBody({ plan, userId, offerId: null, customerId }));
  return { response: retry, offered: false, rejection: String(first.json.error.description) };
}

/**
 * The viewer a token's claims describe, or null. Admin keeps the admin role;
 * everyone else (invited, trial, paid) is a viewer.
 */
export function viewerFromClaims(claims, nowSeconds) {
  if (!hasAccess(claims, nowSeconds)) return null;
  return {
    role: claims.plan === "admin" ? "admin" : "viewer",
    plan: String(claims.plan),
    accessUntil: Number.isInteger(claims.access_until) ? claims.access_until : null,
  };
}

// --- Pages: what the plan allows, in words (used by lib/auth.ts and the billing pages) ---

const DAY_SECONDS = 24 * 60 * 60;

/**
 * What a token's claims allow, in the words the pages use. The yes/no is main's
 * hasAccess() above (so the same integer access_until rule); this adds why not,
 * and how long is left.
 * @returns {{kind: "legacy"|"admin"|"allowlist"|"trial"|"paid"|"lapsed", plan: string|null, until: number|null, daysLeft: number|null}}
 */
export function accessFromClaims(claims, nowSeconds = Date.now() / 1000) {
  const plan = typeof claims?.plan === "string" ? claims.plan : null;
  const until = Number.isInteger(claims?.access_until) ? claims.access_until : null;
  if (plan === null) return { kind: "legacy", plan, until, daysLeft: null };
  if (PERMANENT_PLANS.includes(plan)) return { kind: plan, plan, until: null, daysLeft: null };
  if (!hasAccess(claims, nowSeconds)) return { kind: "lapsed", plan, until, daysLeft: 0 };
  // Whole days, rounded up: 2 hours left reads "1 day left", never "0 days".
  const daysLeft = Math.ceil((until - nowSeconds) / DAY_SECONDS);
  return { kind: plan === "trial" ? "trial" : "paid", plan, until, daysLeft };
}

/** Whether an accessFromClaims() result lets the person in. */
export function isEntitled(access) {
  return access.kind !== "lapsed";
}

/** "1 day left", "5 days left". */
export function daysLeftLabel(days) {
  return `${days} ${days === 1 ? "day" : "days"} left`;
}

/**
 * A plan's price as stored: paise in, rupees out, shown exactly as held.
 * Whole rupees print without decimals; anything else keeps two.
 */
export function priceLabel(amountPaise) {
  const rupees = Number(amountPaise) / 100;
  if (!Number.isFinite(rupees)) return "";
  const text = new Intl.NumberFormat("en-IN", {
    minimumFractionDigits: Number.isInteger(rupees) ? 0 : 2,
    maximumFractionDigits: 2,
  }).format(rupees);
  return `₹${text}`;
}

export const PERIOD_LABEL = { monthly: "month", yearly: "year" };

export const TRIAL_UNAVAILABLE =
  "A free trial was already used from this device, network or email address, so this account has none. Subscribe to get access.";

/**
 * Why a lapsed person is on the pricing page, from their subscription row.
 * No row, or a trial that ran out, is the trial ending; a refused trial is its own reason.
 * @param {string|undefined} status
 * @param {string|null|undefined} [trialDeniedAt]
 */
export function lapseReason(status, trialDeniedAt) {
  if (trialDeniedAt) return "trial_unavailable";
  if (status === "cancelled") return "cancelled";
  if (status === "past_due") return "past_due";
  return "trial_ended";
}

/** The subscription is set up: paid now, or authorised and waiting for the trial to end. */
export function isSetUp(row) {
  return row?.status === "active" || (row?.status === "trialing" && Boolean(row?.plan_id));
}

/** A plan's monthly equivalent in paise: a yearly price over twelve. */
export function perMonthPaise(plan) {
  const amount = Number(plan?.amount_paise);
  if (!Number.isFinite(amount)) return null;
  return plan.period === "yearly" ? amount / 12 : amount;
}

/**
 * How much less per month the yearly plan costs than the monthly one, as a
 * whole percent; null unless there are both and the yearly really is cheaper.
 */
export function savingPercent(yearly, monthly) {
  const year = perMonthPaise(yearly);
  const month = perMonthPaise(monthly);
  if (year === null || month === null || year >= month) return null;
  return Math.round((1 - year / month) * 100);
}

/**
 * What a year costs when it is paid month by month, in paise: the figure the yearly price is set against.
 * Null where the yearly plan saves nothing, or has an offer open: its own regular price is struck then.
 */
export function yearPaidMonthly(yearly, monthly) {
  return yearly?.period === "yearly" && !yearly.offer && savingPercent(yearly, monthly) ? 12 * Number(monthly.amount_paise) : null;
}

/** The monthly equivalent for display: "about" is the caller's word, rounded to whole rupees. */
export function perMonthLabel(plan) {
  const paise = perMonthPaise(plan);
  return paise === null ? "" : priceLabel(Math.round(paise / 100) * 100);
}

/**
 * What the trial banner adds once a plan is set up: "Cupel Monthly starts 12 Nov,
 * first charge ₹129" (a yearly plan: its offer price if offer_applied, its price if not, none if unrecorded). The price is the plan's own. Null
 * when nothing is set up, or the plan or the date is unknown.
 */
export function trialStartLine(subscription, plan) {
  if (!isSetUp(subscription) || subscription.status !== "trialing" || !plan) return null;
  if (!subscription.trial_ends_at) return null;
  const when = new Date(subscription.trial_ends_at);
  if (Number.isNaN(when.getTime())) return null;
  const day = when.toLocaleDateString("en-IN", { day: "numeric", month: "short", timeZone: "Asia/Kolkata" });
  const paise = firstChargePaise(subscription, plan);
  return paise == null ? `${plan.name} starts ${day}` : `${plan.name} starts ${day}, first charge ${priceLabel(paise)}`;
}

/** What this subscriber pays: the price recorded when they took the plan, else the plan's current price. */
export function ownPricePaise(subscription, plan) {
  return subscription?.plan_amount_paise ?? plan?.amount_paise ?? null;
}

/**
 * The first charge. A yearly plan may have been taken at its introductory price;
 * the row says which (offer_applied null: not recorded, so no amount).
 */
export function firstChargePaise(subscription, plan) {
  const price = ownPricePaise(subscription, plan);
  if (plan.period !== "yearly") return price;
  if (subscription.offer_applied === true) return plan.offer_amount_paise ?? null;
  return subscription.offer_applied === false ? price : null;
}

// --- The pricing and account pages' wording ---

/**
 * The pricing card's autopay sentence, from the plan's own period and regular
 * price (the early-bird applies to the first period only; renewals are at this price).
 * `plan.offer` is set only while the offer is open.
 */
export function autopayLine(plan) {
  const period = PERIOD_LABEL[plan?.period] ?? "period";
  // While the early-bird is open checkout offers UPI alone (checkoutRestriction), so only UPI is promised.
  const method = plan?.offer ? "UPI AutoPay" : "autopay (UPI AutoPay, card or eMandate)";
  return `Renews every ${period} by ${method} at ${priceLabel(plan?.amount_paise ?? 0)} until you cancel. Cancel anytime in your account.`;
}

/** Both launch plans share one name, so the page names a plan by its period. */
export function planTitle(plan) {
  return plan?.period === "yearly" ? "Yearly plan" : plan?.period === "monthly" ? "Monthly plan" : "Your plan";
}

/** The plan a person has set up (paid, or authorised and waiting out the trial), else null. */
export function currentPlanId(subscription) {
  return isSetUp(subscription) ? (subscription.plan_id ?? null) : null;
}

/**
 * The account page's plan card as words. `fmtDate` and `fmtMoney` are the page's
 * formatters, so this stays plain and testable. `nextCharge` is null when no
 * charge is coming. The first charge follows the row's offer_applied, never today's offer.
 * @returns {{title: string, status: string, detail: string, nextCharge: {date: string|null, paise: number}|null}}
 */
export function planSummary({ kind, subscription, plan }, fmtDate, fmtMoney = priceLabel) {
  if (kind === "admin") return { title: "Administrator", status: "Full access", detail: "Your account has full access, with no end date.", nextCharge: null };
  if (kind === "allowlist") return { title: "Invited account", status: "Full access", detail: "Your account was invited and has full access, with no end date.", nextCharge: null };

  const title = planTitle(plan);
  const lapsed = kind === "lapsed";
  switch (subscription?.status) {
    case "active": {
      const paise = ownPricePaise(subscription, plan);
      const date = subscription.current_period_end;
      return {
        title,
        status: "Active",
        detail: `Autopay is on: renews on ${fmtDate(date)}${paise != null ? ` for ${fmtMoney(paise)}` : ""}. Cancel anytime, access stays until then.`,
        nextCharge: paise != null ? { date, paise } : null,
      };
    }
    case "trialing": {
      const date = subscription.trial_ends_at;
      if (!subscription.plan_id) {
        return lapsed
          ? { title: "No plan", status: "Free trial ended", detail: "Subscribe to get access back.", nextCharge: null }
          : { title: "Free trial", status: "Free trial", detail: `Your trial ends on ${fmtDate(date)}. Pick a plan before then to keep access. Subscribing charges you at once and ends the trial.`, nextCharge: null };
      }
      const line = plan ? trialStartLine(subscription, plan) : null;
      const paise = plan ? firstChargePaise(subscription, plan) : null;
      return {
        title,
        status: "Free trial",
        detail: line ? `Free trial, ${line}.` : "Free trial. Your plan starts when the trial ends.",
        nextCharge: paise != null ? { date, paise } : null,
      };
    }
    case "past_due":
      return { title, status: "Payment failed", detail: "Your last payment did not go through, so access has paused.", nextCharge: null };
    case "cancelled":
      return lapsed
        ? { title, status: "Cancelled", detail: "Your plan has ended. Subscribe to get access back.", nextCharge: null }
        : { title, status: "Cancelled", detail: `Access until ${fmtDate(subscription.current_period_end ?? subscription.trial_ends_at)}. You will not be charged again.`, nextCharge: null };
    default:
      if (subscription?.trial_denied_at) return { title: "No plan", status: "No free trial", detail: TRIAL_UNAVAILABLE, nextCharge: null };
      return { title: "No plan", status: lapsed ? "Free trial ended" : "No plan", detail: lapsed ? "Subscribe to get access back." : "Pick a plan to get started.", nextCharge: null };
  }
}

// --- The trial's length, in words (the length itself is app_settings.trial_days) ---

export const DEFAULT_TRIAL_DAYS = 7;

/** "7-day free trial" / "1-day free trial". */
export function trialName(days) {
  return `${days}-day free trial`;
}

/** "7 days" / "1 day". */
export function daysPhrase(days) {
  return `${days} ${days === 1 ? "day" : "days"}`;
}

/** The one label of every button that starts the trial. */
export const TRIAL_CTA = "Start free";

/** What stands under that button. */
export function trialTerms(days) {
  return `${daysPhrase(days)}, every feature. No card, no charge after.`;
}

/**
 * A charge that arrives for a subscription we hold as cancelled, after the period
 * paid for has ended: the customer left, so it must be undone, not applied.
 * (A cycle-end cancel that Razorpay did not honour looks exactly like this.)
 * Pure: `row` is our subscriptions row for the event's subscription, `nowMs` the clock.
 * @returns {{act: true, subscriptionId: string, paymentId: string, paise: number|null} | {act: false}}
 */
export function lateCharge(event, row, nowMs) {
  if (event?.event !== "subscription.charged" || row?.status !== "cancelled") return { act: false };
  const subscriptionId = event?.payload?.subscription?.entity?.id;
  const payment = event?.payload?.payment?.entity;
  if (typeof subscriptionId !== "string" || typeof payment?.id !== "string") return { act: false };
  // Only a renewal: a returning customer's FIRST payment on a new subscription (paid_count 1) lands on the old cancelled row
  // until activation is applied. A missing paid_count is not proof of a renewal either.
  const paidCount = event.payload.subscription.entity.paid_count;
  if (!Number.isFinite(paidCount) || paidCount < 2) return { act: false };
  const chargedMs = Number.isFinite(payment.created_at) ? payment.created_at * 1000 : Number.isFinite(event.created_at) ? event.created_at * 1000 : nowMs;
  const paidUntil = row.current_period_end ? Date.parse(row.current_period_end) : NaN;
  // Inside the paid period it is not late (and cannot be a new charge); with no end recorded, a cancelled row has no paid time.
  if (Number.isFinite(paidUntil) && chargedMs < paidUntil) return { act: false };
  return { act: true, subscriptionId, paymentId: payment.id, paise: Number.isFinite(payment.amount) ? payment.amount : null };
}

/** A charge on a cancelled row that carries no numeric paid_count: lateCharge cannot act on it, so the webhook logs it. */
export function chargeLacksPaidCount(event, row) {
  return event?.event === "subscription.charged" && row?.status === "cancelled" && !Number.isFinite(event?.payload?.subscription?.entity?.paid_count);
}

/**
 * Undo a late charge: stop the subscription for good, then refund the payment in full.
 * deps: cancel() -> boolean, refund(paymentId) -> boolean, alert(detail) -> void.
 * Cancel comes first so no further charge follows the refund. Always alerts; nothing throws.
 */
export async function undoLateCharge(deps, decision) {
  const cancelled = await deps.cancel(decision.subscriptionId).catch(() => false);
  const refunded = await deps.refund(decision.paymentId).catch(() => false);
  await deps.alert({ ...decision, cancelled, refunded });
  return { cancelled, refunded };
}

/** A reused Razorpay customer with no name gets the one we now have; never overwrites a name, never sets the email as a name. */
export function customerNeedsName(customer, name, email) {
  const has = typeof customer?.name === "string" && customer.name.trim() !== "";
  return !has && typeof name === "string" && name.trim() !== "" && name !== email;
}

/**
 * What the pricing card lists (components/billing/plan-includes.tsx): what other screeners do not
 * have, by the markets the data exists in; one plan covers both. The rest is one line, PLAN_ALSO.
 */
export const PLAN_INCLUDES = [
  { key: "promises", label: "Promise tracking", markets: ["ind"] },
  { key: "calls", label: "Call highlights with quotes", markets: ["ind"] },
  { key: "plans", label: "Growth plans", markets: ["ind"] },
  { key: "drivers", label: "Drivers & segments", markets: ["ind"] },
  { key: "industries", label: "Industry rotation", markets: ["ind", "us"] },
  { key: "score", label: "Cupel's Blend, or your own weights", markets: ["ind", "us"] },
];
export const PLAN_ALSO = "Also included: foreign flows by sector, announcements, stage analysis, relative strength, results, IPOs, shareholding, charts, live prices, watchlists and alerts.";
