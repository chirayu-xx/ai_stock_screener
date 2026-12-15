import assert from "node:assert/strict";
import test from "node:test";

import { audienceSegment, moveContact } from "./audience.mjs";

const NOW = Date.parse("2026-12-15T00:00:00Z");
const later = "2026-12-20T00:00:00Z";
const earlier = "2026-12-10T00:00:00Z";

test("a user in the trial is new; once it ends with no plan, trial_ended", () => {
  assert.equal(audienceSegment({ status: "trialing", trial_ends_at: later }, NOW), "new");
  assert.equal(audienceSegment({ status: "trialing", trial_ends_at: earlier }, NOW), "trial_ended");
  assert.equal(audienceSegment({ status: "trialing", trial_ends_at: null }, NOW), "trial_ended");
});

test("an abandoned checkout in the trial is still new", () => {
  assert.equal(audienceSegment({ status: "trialing", trial_ends_at: later, razorpay_subscription_id: "sub_1" }, NOW), "new");
});

test("a plan taken, active or past due, is in no segment", () => {
  assert.equal(audienceSegment({ status: "trialing", trial_ends_at: later, plan_id: "monthly" }, NOW), null);
  assert.equal(audienceSegment({ status: "active", plan_id: "monthly" }, NOW), null);
  assert.equal(audienceSegment({ status: "past_due", plan_id: "monthly" }, NOW), null);
});

test("a cancelled or lapsed paid plan is cancelled; an expired row that never paid is trial_ended", () => {
  assert.equal(audienceSegment({ status: "cancelled", razorpay_subscription_id: "sub_1" }, NOW), "cancelled");
  assert.equal(audienceSegment({ status: "expired", razorpay_subscription_id: "sub_1" }, NOW), "cancelled");
  assert.equal(audienceSegment({ status: "expired" }, NOW), "trial_ended");
});

/** A Resend that answers each call from `answers` (method path -> status), 200 by default, and records the calls. */
function fakeResend(answers = {}) {
  const calls = [];
  const fetchFn = async (url, init) => {
    const key = `${init.method} ${url.replace("https://api.resend.com", "")}`;
    calls.push(key);
    const status = answers[key] ?? 200;
    return { ok: status < 300, status };
  };
  return { calls, fetchFn };
}
const ids = { new: "seg_new", trial_ended: "seg_ended", cancelled: "seg_cancel" };
const noWait = async () => {};

test("moving a contact adds it to its segment and takes it out of the others", async () => {
  const resend = fakeResend({ "POST /contacts": 409, "DELETE /contacts/a%2Bb%40x.in/segments/seg_cancel": 404 });
  await moveContact(resend.fetchFn, "k", "a+b@x.in", "trial_ended", ids, noWait);
  assert.deepEqual(resend.calls, [
    "POST /contacts",
    "DELETE /contacts/a%2Bb%40x.in/segments/seg_new",
    "POST /contacts/a%2Bb%40x.in/segments/seg_ended",
    "DELETE /contacts/a%2Bb%40x.in/segments/seg_cancel",
  ]);
});

test("a paying customer is taken out of every segment; an unset segment is left alone", async () => {
  const resend = fakeResend();
  await moveContact(resend.fetchFn, "k", "a@x.in", null, { ...ids, cancelled: undefined }, noWait);
  assert.deepEqual(resend.calls, ["POST /contacts", "DELETE /contacts/a%40x.in/segments/seg_new", "DELETE /contacts/a%40x.in/segments/seg_ended"]);
});

test("a refused add or a rate-limited removal throws", async () => {
  await assert.rejects(moveContact(fakeResend({ "POST /contacts/a%40x.in/segments/seg_new": 422 }).fetchFn, "k", "a@x.in", "new", ids, noWait));
  await assert.rejects(moveContact(fakeResend({ "DELETE /contacts/a%40x.in/segments/seg_new": 429 }).fetchFn, "k", "a@x.in", "cancelled", ids, noWait));
});
