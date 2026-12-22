import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import test from "node:test";

import {
  accessUntil, buildRow, cancelSettled, canAdminister, dateAxis, exactLike, complimentaryPlan, deletePlan, filterRows, isEmail, lastSeen, logEntry,
  nextCharge, parseDays, planClaim, razorpayLinkLabel, razorpayUrl, relDays, rowState, selectedRow, STATE_LABEL, statusOn, stepSelection,
  trialPlan, undoDenialPlan,
} from "./admin.mjs";
import { checkoutAction } from "./billing.mjs";

const NOW = Date.parse("2026-11-06T00:00:00Z");
const DAY = 86_400_000;
const at = (days) => new Date(NOW + days * DAY).toISOString();

test("only a verified admin viewer may administer", () => {
  assert.equal(canAdminister({ id: "u1", role: "admin" }), true);
  assert.equal(canAdminister({ id: "u1", role: "viewer" }), false);
  assert.equal(canAdminister({ role: "admin" }), false);
  assert.equal(canAdminister(null), false);
  assert.equal(canAdminister(undefined), false);
});

test("email and days validation", () => {
  assert.equal(isEmail("a@b.co"), true);
  assert.equal(isEmail("a b@c.com"), false);
  assert.equal(isEmail("nope"), false);
  assert.equal(parseDays("7"), 7);
  for (const bad of ["0", "-1", "1.5", "366", "", "x", null]) assert.equal(parseDays(bad), null);
});

test("plan claim mirrors the token hook", () => {
  assert.equal(planClaim({ role: "admin" }, null, NOW), "admin");
  assert.equal(planClaim({ role: "viewer" }, { status: "expired" }, NOW), "allowlist");
  assert.equal(planClaim(null, null, NOW), "none");
  assert.equal(planClaim(null, { status: "trialing", trial_ends_at: at(2) }, NOW), "trial");
  assert.equal(planClaim(null, { status: "trialing", trial_ends_at: at(-1) }, NOW), "none");
  assert.equal(planClaim(null, { status: "active", plan_id: "yearly", current_period_end: at(30) }, NOW), "yearly");
  assert.equal(planClaim(null, { status: "expired", current_period_end: at(30) }, NOW), "none");
  assert.equal(planClaim(null, { status: "cancelled", plan_id: "yearly", current_period_end: at(30), razorpay_subscription_id: "sub_1", refunded_subscription_id: "sub_1" }, NOW), "none", "refunded");
});

test("next charge", () => {
  assert.equal(nextCharge({ status: "active", current_period_end: at(5) }), at(5));
  assert.equal(nextCharge({ status: "trialing", trial_ends_at: at(3) }), null);
  assert.equal(nextCharge({ status: "trialing", trial_ends_at: at(3), razorpay_subscription_id: "sub_1", plan_id: "pro" }), at(3));
  assert.equal(nextCharge({ status: "trialing", trial_ends_at: at(3), razorpay_subscription_id: "sub_1", plan_id: null }), null, "checkout opened, never paid");
  assert.equal(nextCharge({ status: "cancelled", current_period_end: at(5) }), null);
  assert.equal(nextCharge(null), null);
});

const user = (id, email, extra = {}) => ({ id, email, created_at: at(-9), email_confirmed_at: at(-9), user_metadata: {}, ...extra });
const rows = [
  buildRow(user("1", "Ann@x.com", { user_metadata: { full_name: "Ann Lee" } }), { status: "trialing", trial_ends_at: at(2) }, { granted: true, reason: "ok" }, null, NOW),
  buildRow(user("2", "bob@x.com"), { status: "expired", trial_denied_at: at(-1) }, { granted: false, reason: "same_ip" }, null, NOW),
  buildRow(user("3", "cy@x.com"), { status: "active", plan_id: "yearly", current_period_end: at(20), razorpay_subscription_id: "sub_9" }, null, null, NOW),
  buildRow(user("4", "di@x.com"), null, null, { role: "viewer" }, NOW),
  buildRow(user("5", "ed@x.com"), null, null, { role: "admin" }, NOW),
];

test("rows carry the guard result and lower-cased email", () => {
  assert.equal(rows[0].email, "ann@x.com");
  assert.deepEqual(rows[1].guard, { result: "denied", reason: "same_ip" });
  assert.equal(rows[0].guard.result, "granted");
  assert.equal(rows[2].guard, null);
  assert.equal(rows[2].next_charge, at(20));
});

test("search and filter", () => {
  const ids = (opts) => filterRows(rows, opts).map((r) => r.id);
  assert.deepEqual(ids({ q: "ANN" }), ["1"]);
  assert.deepEqual(ids({ q: "lee" }), ["1"]);
  assert.deepEqual(ids({ status: "trialing" }), ["1"]);
  assert.deepEqual(ids({ status: "denied" }), ["2"]);
  assert.deepEqual(ids({ status: "complimentary" }), ["4"]);
  assert.deepEqual(ids({ status: "admin" }), ["5"]);
  assert.deepEqual(ids({ status: "none" }), ["2"]);
  assert.deepEqual(ids({ status: "active", q: "x.com" }), ["3"]);
  assert.equal(ids({}).length, 5);
});

test("a trial with no mandate reads as expired once its end has passed", () => {
  assert.equal(statusOn({ status: "trialing", trial_ends_at: at(2) }, NOW), "trialing");
  assert.equal(statusOn({ status: "trialing", trial_ends_at: at(-1) }, NOW), "expired");
  assert.equal(statusOn({ status: "trialing", trial_ends_at: null }, NOW), "expired");
  // A mandate's first charge falls at the trial end: until the webhook moves it, it stays trialing.
  assert.equal(statusOn({ status: "trialing", trial_ends_at: at(-1), razorpay_subscription_id: "sub_1", plan_id: "pro" }, NOW), "trialing");
  assert.equal(statusOn({ status: "cancelled", current_period_end: at(-1) }, NOW), "cancelled");
  assert.equal(statusOn(null, NOW), null);
  // 10 Dec 2026: an allowlisted viewer whose trial ended 20 Nov showed "allowlist / trialing".
  const lapsed = buildRow(user("6", "kim@x.com"), { status: "trialing", trial_ends_at: at(-3) }, null, { role: "viewer" }, NOW);
  assert.deepEqual([lapsed.plan_claim, lapsed.status, lapsed.trial_ends_at], ["allowlist", "expired", at(-3)]);
  assert.equal(buildRow(user("7", "lu@x.com"), { status: "cancelled", trial_ends_at: at(9) }, null, null, NOW).trial_ends_at, null);
});

test("opening checkout without paying is not a mandate: the trial still runs out", () => {
  // 22 Dec 2026: checkout stores the Razorpay id before anything is authorised, so a lapsed user
  // who only opened it showed "Trialing" with a next charge two days in the past.
  const opened = { status: "trialing", plan_id: null, trial_ends_at: at(-2), razorpay_subscription_id: "sub_1" };
  const row = buildRow(user("9", "chai@x.com"), opened, { granted: true, reason: "ok" }, null, NOW);
  assert.deepEqual([row.plan_claim, row.status, row.next_charge, row.trial_ends_at], ["none", "expired", null, at(-2)]);
  assert.equal(row.razorpay_subscription_id, "sub_1");
  assert.deepEqual(filterRows([row], { status: "trialing" }), []);
  assert.equal(filterRows([row], { status: "expired" }).length, 1);
  assert.deepEqual(dateAxis(row, NOW).marks.map((m) => m.label), ["Signed up", "Trial ended"]);
  // Opened while the trial still runs: trialing, with no charge due.
  const during = buildRow(user("10", "dee@x.com"), { ...opened, trial_ends_at: at(2) }, null, null, NOW);
  assert.deepEqual([during.plan_claim, during.status, during.next_charge], ["trial", "trialing", null]);
});

test("an address never confirmed is kept out of every list but its own", () => {
  // 10 Dec 2026: two mistyped addresses that asked for a code showed as users on a trial.
  const typo = buildRow(user("8", "ann@x.comn", { email_confirmed_at: null }), { status: "trialing", trial_ends_at: at(5) }, null, null, NOW);
  assert.equal(typo.confirmed, false);
  assert.equal(rows[0].confirmed, true);
  const ids = (opts) => filterRows([...rows, typo], opts).map((r) => r.id);
  assert.equal(ids({}).includes("8"), false);
  assert.deepEqual(ids({ status: "trialing" }), ["1"]);
  assert.deepEqual(ids({ q: "ann" }), ["1"]);
  assert.deepEqual(ids({ status: "unconfirmed" }), ["8"]);
  assert.deepEqual(ids({ status: "unconfirmed", q: "comn" }), ["8"]);
});

test("the trial starts when an address is confirmed, not when a code is asked for", () => {
  const sql = readFileSync(new URL("../../storage/billing_schema.sql", import.meta.url), "utf8");
  const triggers = sql.match(/create trigger billing_start_trial\w*[\s\S]*?execute function billing_start_trial\(\);/g) ?? [];
  assert.equal(triggers.length, 2);
  for (const trigger of triggers) assert.match(trigger, /when \([^)]*new\.email_confirmed_at is not null\)/);
  assert.match(sql, /select id, 'expired' from auth\.users\s+where email_confirmed_at is not null/);
});

test("the detail pane shows the picked row while it is listed, else the first", () => {
  assert.equal(selectedRow(rows, "3").id, "3");
  assert.equal(selectedRow(rows, "gone").id, "1");
  assert.equal(selectedRow(rows, null).id, "1");
  assert.equal(selectedRow([], "1"), null);
});

test("arrow keys step through the list and stop at either end", () => {
  const ids = ["a", "b", "c"];
  assert.equal(stepSelection(ids, "a", 1), "b");
  assert.equal(stepSelection(ids, "b", -1), "a");
  assert.equal(stepSelection(ids, "c", 1), "c");
  assert.equal(stepSelection(ids, "a", -1), "a");
  assert.equal(stepSelection(ids, "gone", 1), "a");
  assert.equal(stepSelection([], "a", 1), null);
});

test("status mark and relative days", () => {
  assert.equal(rowState(rows[0]), "trialing");
  assert.equal(rowState(rows[3]), "none");
  assert.equal(rowState({ ...rows[0], confirmed: false }), "unconfirmed");
  assert.equal(STATE_LABEL[rowState(rows[1])], "Expired");
  assert.equal(relDays(at(3), NOW), "in 3 d");
  assert.equal(relDays(at(-8), NOW), "8 d ago");
  assert.equal(relDays(at(0), NOW), "today");
  assert.equal(relDays(null, NOW), "");
  assert.equal(lastSeen({ last_sign_in_at: at(-2) }, NOW), "signed in 2 d ago");
  assert.equal(lastSeen({ last_sign_in_at: null }, NOW), "never signed in");
});

test("the date axis: marks in order, today inside it, close labels on a second lane", () => {
  const trial = buildRow(user("t", "t@x.com", { created_at: at(-2), last_sign_in_at: at(-1) }), { status: "trialing", trial_ends_at: at(2) }, null, null, NOW);
  const axis = dateAxis(trial, NOW);
  assert.deepEqual(axis.marks.map((m) => m.key), ["signed_up", "last_sign_in", "trial_end"]);
  assert.deepEqual(axis.marks.map((m) => m.label), ["Signed up", "Last sign-in", "Trial ends"]);
  assert.equal(axis.marks[0].x, 2);
  assert.equal(axis.marks[0].align, "start");
  // Three days apart on a 14-day minimum span: too close to sit side by side.
  assert.equal(axis.marks[1].lane, 1);
  assert.equal(axis.marks[2].tone, "caution");
  assert.ok(axis.today > axis.marks[1].x && axis.today < axis.marks[2].x);
  assert.deepEqual(axis.window, { from: 2, to: axis.marks[2].x, tone: "brand" });

  const paid = dateAxis(rows[2], NOW);
  assert.deepEqual(paid.marks.map((m) => [m.label, m.tone]), [["Signed up", "muted"], ["Next charge", "positive"]]);
  assert.equal(paid.marks[1].x, 98);
  assert.equal(paid.marks[1].align, "end");
  assert.equal(paid.window.tone, "positive");

  const lapsed = dateAxis(buildRow(user("l", "l@x.com"), { status: "trialing", trial_ends_at: at(-2) }, null, null, NOW), NOW);
  assert.equal(lapsed.marks.find((m) => m.key === "trial_end").label, "Trial ended");
  assert.equal(lapsed.window.tone, "muted");
  assert.ok(lapsed.today > lapsed.marks.at(-1).x);
  // Nine days of history still get the 14-day minimum span, so the marks do not stretch edge to edge.
  assert.equal(lapsed.today, 63.7);

  const late = dateAxis(buildRow(user("p", "p@x.com"), { status: "past_due", current_period_end: at(-8) }, null, null, NOW), NOW);
  assert.deepEqual(late.marks.at(-1), { ...late.marks.at(-1), label: "Charge due", tone: "negative" });

  const typo = dateAxis(buildRow(user("u", "u@x.comn", { email_confirmed_at: null }), { status: "trialing", trial_ends_at: at(5) }, null, null, NOW), NOW);
  assert.equal(typo.window, null);
  assert.ok(typo.todayLabel >= 4 && typo.todayLabel <= 96);
});

test("a cancelled plan shows how long access runs; a refunded one shows none", () => {
  const cancelled = { status: "cancelled", plan_id: "pro-yearly", current_period_end: at(365), razorpay_subscription_id: "sub_1" };
  assert.equal(accessUntil(cancelled), at(365));
  assert.equal(accessUntil({ status: "cancelled", current_period_end: null, trial_ends_at: at(3) }), at(3), "cancelled in the trial keeps its days");
  assert.equal(accessUntil({ ...cancelled, trial_ends_at: at(400) }), at(400), "the later end, as the token hook reads it");
  assert.equal(accessUntil({ status: "active", current_period_end: at(30) }), null);
  const refunded = { ...cancelled, current_period_end: at(0), refunded_subscription_id: "sub_1" };
  assert.equal(accessUntil(refunded), null);
  assert.equal(statusOn(refunded, NOW), "refunded");
  assert.equal(statusOn({ ...refunded, razorpay_subscription_id: "sub_2" }, NOW), "cancelled", "refund was of an earlier subscription");
  assert.equal(STATE_LABEL.refunded, "Refunded");

  const row = buildRow(user("c", "c@x.com", { created_at: at(-1) }), cancelled, null, null, NOW);
  assert.deepEqual([row.status, row.next_charge, row.access_until, row.plan_claim], ["cancelled", null, at(365), "pro-yearly"]);
  const axis = dateAxis(row, NOW);
  assert.deepEqual(axis.marks.map((m) => [m.label, m.tone]), [["Signed up", "muted"], ["Access until", "caution"]]);
  assert.deepEqual(axis.window, { from: 2, to: 98, tone: "caution" });
  assert.equal(filterRows([row], { status: "cancelled" }).length, 1);

  const gone = buildRow(user("r", "r@x.com", { created_at: at(-1) }), refunded, null, null, NOW);
  assert.deepEqual([gone.status, gone.access_until, gone.plan_claim], ["refunded", null, "none"]);
  assert.equal(filterRows([gone], { status: "refunded" }).length, 1);
  assert.equal(dateAxis(gone, NOW).window, null);
});

test("razorpay link", () => {
  assert.equal(razorpayUrl("sub_9"), "https://dashboard.razorpay.com/app/subscriptions/sub_9");
  assert.equal(razorpayUrl("../evil"), null);
  assert.equal(razorpayLinkLabel("rzp_live_x"), "Subscription in Razorpay");
  assert.match(razorpayLinkLabel("rzp_test_x"), /test mode: switch the dashboard to Test/);
  assert.equal(razorpayUrl(null), null);
});

test("trial extend adds to the later of now and the current end; restart sets from now and lifts a denial", () => {
  const sub = { status: "trialing", trial_ends_at: at(3), trial_denied_at: null };
  assert.equal(trialPlan(sub, "extend", 7, NOW).patch.trial_ends_at, at(10));
  assert.equal(trialPlan({ ...sub, trial_ends_at: at(-5) }, "extend", 7, NOW).patch.trial_ends_at, at(7));
  const restart = trialPlan({ status: "expired", trial_ends_at: at(-5), trial_denied_at: at(-4) }, "restart", 7, NOW);
  assert.equal(restart.patch.trial_ends_at, at(7));
  assert.equal(restart.patch.status, "trialing");
  assert.equal(restart.patch.trial_denied_at, null);
  assert.equal(trialPlan(sub, "extend", 0, NOW).ok, false);
  assert.equal(trialPlan(sub, "bogus", 5, NOW).ok, false);
  assert.equal(trialPlan(null, "extend", 5, NOW).ok, false);
  assert.equal(trialPlan({ status: "active" }, "extend", 5, NOW).ok, false);
});

test("a new trial after a cancelled plan lets go of that plan, so checkout opens again", () => {
  // 22 Dec 2026: the old plan_id stayed on the row, which reads as a mandate: a next charge that
  // would never come, and checkout refused as "already subscribed".
  const ended = { status: "cancelled", plan_id: "pro", current_period_end: at(-3), razorpay_subscription_id: "sub_1" };
  for (const mode of ["extend", "restart"]) {
    const row = { ...ended, ...trialPlan(ended, mode, 7, NOW).patch };
    assert.deepEqual([statusOn(row, NOW), row.plan_id, nextCharge(row)], ["trialing", null, null], mode);
    assert.equal(checkoutAction(row, { status: "cancelled", plan_id: "plan_X" }, "plan_X", NOW), "create", mode);
  }
  assert.equal(trialPlan({ ...ended, status: "expired" }, "restart", 7, NOW).patch.plan_id, null);
  // A mandate that can still charge keeps its plan: checkout must go on refusing a second one.
  for (const status of ["trialing", "past_due"]) {
    assert.equal("plan_id" in trialPlan({ ...ended, status }, "extend", 7, NOW).patch, false, status);
  }
});

test("no trial over paid time that is left: buying again would overwrite it", () => {
  const paid = { status: "cancelled", plan_id: "pro", current_period_end: at(300), razorpay_subscription_id: "sub_1", trial_denied_at: at(-9) };
  assert.equal(trialPlan(paid, "extend", 7, NOW).ok, false);
  assert.equal(trialPlan(paid, "restart", 7, NOW).ok, false);
  assert.equal(undoDenialPlan(paid, { granted: false }, NOW).ok, false);
  assert.equal(undoDenialPlan({ ...paid, status: "active" }, { granted: false }, NOW).ok, false, "a payer's status is never overwritten");
  assert.equal(undoDenialPlan({ ...paid, current_period_end: at(-1) }, { granted: false }, NOW).subscription.plan_id, null);
  // Cancelled during the trial: nothing was paid, so the trial can be changed.
  assert.equal(trialPlan({ ...paid, current_period_end: null, trial_ends_at: at(2) }, "extend", 7, NOW).ok, true);
});

test("a new trial for a refunded user gives access, for the trial's days only", () => {
  // A late webhook can leave the refunded period's end on the row: it is not paid time, and must not come back.
  const refunded = { status: "cancelled", plan_id: "pro", current_period_end: at(300), trial_ends_at: null, razorpay_subscription_id: "sub_1", refunded_subscription_id: "sub_1" };
  for (const mode of ["extend", "restart"]) {
    const row = { ...refunded, ...trialPlan(refunded, mode, 7, NOW).patch };
    assert.deepEqual([statusOn(row, NOW), planClaim(null, row, NOW), nextCharge(row)], ["trialing", "trial", null], mode);
    assert.equal(planClaim(null, row, NOW + 8 * 86_400_000), "none", "ends with the trial, not the refunded period");
    assert.equal(checkoutAction(row, null, "plan_X", NOW), "create");
    // An event of the refunded subscription arriving after this puts its id back: refused again.
    assert.equal(planClaim(null, { ...row, status: "cancelled", razorpay_subscription_id: "sub_1", current_period_end: at(300) }, NOW), "none");
  }
  // Refunded once, then bought again and cancelled: that is paid time.
  assert.equal(trialPlan({ ...refunded, razorpay_subscription_id: "sub_2" }, "restart", 7, NOW).ok, false);
});

test("complimentary access never touches an admin", () => {
  assert.equal(complimentaryPlan(null, true).op, "insert");
  assert.equal(complimentaryPlan({ role: "viewer" }, false).op, "delete");
  assert.equal(complimentaryPlan({ role: "viewer" }, true).ok, false);
  assert.equal(complimentaryPlan(null, false).ok, false);
  assert.equal(complimentaryPlan({ role: "admin" }, true).ok, false);
  assert.equal(complimentaryPlan({ role: "admin" }, false).ok, false);
});

test("undo denial writes the two statements of trial_guard_schema.sql", () => {
  const plan = undoDenialPlan({ trial_denied_at: at(-1) }, { granted: false }, NOW);
  assert.deepEqual(plan.subscription, { status: "trialing", trial_ends_at: at(7), trial_denied_at: null, updated_at: at(0) });
  assert.deepEqual(plan.signal, { granted: false, reason: "overridden" });
  assert.equal(undoDenialPlan({ trial_denied_at: at(-1) }, { granted: false }, NOW, 14).subscription.trial_ends_at, at(14));
  assert.equal(undoDenialPlan({ trial_denied_at: null }, { granted: true }, NOW).ok, false);
});

test("delete: checks the address, refuses self and admins, cancels a live subscription first", () => {
  const target = { id: "9", email: "z@x.com", role: null };
  const live = { status: "active", razorpay_subscription_id: "sub_1" };
  assert.deepEqual(deletePlan({ actorId: "1", target, sub: live, typedEmail: "Z@x.com" }), { ok: true, cancelFirst: "sub_1" });
  assert.deepEqual(deletePlan({ actorId: "1", target, sub: { status: "cancelled", razorpay_subscription_id: "sub_1" }, typedEmail: "z@x.com" }), { ok: true, cancelFirst: null });
  assert.equal(deletePlan({ actorId: "1", target, sub: null, typedEmail: "z@x.com" }).cancelFirst, null);
  assert.equal(deletePlan({ actorId: "1", target, sub: live, typedEmail: "other@x.com" }).ok, false);
  assert.equal(deletePlan({ actorId: "9", target, sub: live, typedEmail: "z@x.com" }).ok, false);
  assert.equal(deletePlan({ actorId: "1", target: { ...target, role: "admin" }, sub: live, typedEmail: "z@x.com" }).ok, false);
  assert.equal(deletePlan({ actorId: "1", target: null, sub: null, typedEmail: "" }).ok, false);
});

test("log entry names who, what, target and when; unknown actions throw", () => {
  const entry = logEntry({ id: "1", email: "a@x.com" }, "delete", { id: "9", email: "z@x.com" }, { cancelled: "sub_1" }, NOW);
  assert.deepEqual(entry, { admin_id: "1", admin_email: "a@x.com", action: "delete", target_id: "9", target_email: "z@x.com", detail: { cancelled: "sub_1" }, created_at: at(0) });
  assert.throws(() => logEntry({ id: "1", email: "a" }, "Bad Action!", {}));
});

test("an address matches only itself in an ilike: _ % and \\ are escaped", () => {
  assert.equal(exactLike("A_b@x.com"), "a\\_b@x.com");
  assert.equal(exactLike("a%b@x.com"), "a\\%b@x.com");
  assert.equal(exactLike("a\\b@x.com"), "a\\\\b@x.com");
  assert.equal(exactLike(" plain@x.com "), "plain@x.com");
});

test("an unknown subscription lets a delete go on only in production", () => {
  const unknown = { error: { code: "BAD_REQUEST_ERROR", description: "The ID provided is invalid or could not be found." } };
  assert.equal(cancelSettled(true, 200, null, { APP_ENV: "preview" }), true);
  assert.equal(cancelSettled(false, 400, unknown, { APP_ENV: "production" }), true);
  // Preview has test keys on the live database: the same answer is given for a real customer's live subscription.
  assert.equal(cancelSettled(false, 400, unknown, { APP_ENV: "preview" }), false);
  assert.equal(cancelSettled(false, 404, null, {}), false);
  assert.equal(cancelSettled(false, 500, null, { APP_ENV: "production" }), false);
});
