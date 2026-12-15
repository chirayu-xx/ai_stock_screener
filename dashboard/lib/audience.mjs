/**
 * Cupel's lifecycle segments in Resend, for the owner's broadcasts: which one a
 * user belongs in, and moving their contact there. No I/O of its own (fetch is
 * passed in), so `node --test` covers it.
 *   new          in the free trial
 *   trial_ended  the trial is over (or was refused) and no plan was taken
 *   cancelled    a paid plan cancelled or lapsed
 * A paying customer is in none of them.
 */

/** The lifecycle segment of one `subscriptions` row at `now`, or null for a customer with a plan. */
export function audienceSegment(row, now = Date.now()) {
  switch (row.status) {
    case "trialing":
      if (row.plan_id) return null; // a plan taken during the trial
      return Date.parse(row.trial_ends_at ?? "") > now ? "new" : "trial_ended";
    case "cancelled":
      return "cancelled";
    case "expired":
      return row.razorpay_subscription_id ? "cancelled" : "trial_ended";
    default:
      return null; // active, past_due
  }
}

const API = "https://api.resend.com";

/**
 * Puts the contact for `email` in `target`'s segment and takes it out of every
 * other one in `segmentIds` ({ new, trial_ended, cancelled }: Resend segment
 * ids; an unset one is left alone). `target` null takes it out of all. The
 * contact is created if missing; an existing one is left as it is, its
 * unsubscribe included. Throws unless every move went through.
 * `wait` paces the calls: Resend allows 10 a second for the whole team.
 */
export async function moveContact(fetchFn, apiKey, email, target, segmentIds, wait = () => new Promise((r) => setTimeout(r, 150))) {
  const call = async (method, path, body) => {
    const response = await fetchFn(`${API}${path}`, {
      method,
      headers: { Authorization: `Bearer ${apiKey}`, "Content-Type": "application/json" },
      body: body && JSON.stringify(body),
      signal: AbortSignal.timeout(5000),
    });
    await wait();
    return response;
  };
  // Refused when the contact exists: that is fine, the segment calls below need only the address.
  await call("POST", "/contacts", { email });
  const who = encodeURIComponent(email);
  for (const [name, id] of Object.entries(segmentIds)) {
    if (!id) continue;
    const add = name === target;
    const response = await call(add ? "POST" : "DELETE", `/contacts/${who}/segments/${id}`);
    // A removal from a segment the contact is not in answers 404: nothing to do.
    if (!response.ok && (add || response.status !== 404)) throw new Error(`Resend answered ${response.status} moving a contact to ${target}`);
  }
}
