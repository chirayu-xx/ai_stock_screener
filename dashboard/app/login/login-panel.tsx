"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { TRIAL_CTA, daysPhrase, trialName } from "@/lib/billing.mjs";
import { stockOfNext } from "@/lib/stock-names.mjs";

import { GoogleOneTap } from "@/components/google-one-tap";

import { GoogleButton } from "./google-button";
import { LoginForm } from "./login-form";

type PanelProps = { trialDays: number; sessionLabel: string };

/** The sign-in panel for this URL's ?error and ?trial, read in the browser so the page stays static. */
export function LoginPanel(props: PanelProps) {
  const params = useSearchParams();
  const next = params.get("next");
  return (
    <>
      <LoginPanelView {...props} errorCode={params.get("error")} trial={params.get("trial") === "1"} next={next} />
      <GoogleOneTap next={next} />
    </>
  );
}

/**
 * ?trial=1 is the sign-up path: the same code form, framed as the start of a
 * free trial. A new address gets an account; a known one just signs in. A stock's link
 * opened by a stranger names that stock, unless a sign-in went wrong (errorCode).
 */
export function LoginPanelView({
  trialDays,
  sessionLabel,
  errorCode,
  trial: asked,
  next = null,
}: PanelProps & { errorCode: string | null; trial: boolean; next?: string | null }) {
  const stock = errorCode ? null : stockOfNext(next);
  const trial = asked || stock !== null;
  // Each case names what actually happened. "Expired or already used" is by far
  // the most common, and it is worth saying that a link can be spent before it
  // is clicked: mail providers routinely prefetch URLs to scan them, which
  // consumes a single-use token and makes the real click look broken.
  const errorMessage =
    errorCode === "session_expired"
      ? `You were signed out because that sign-in was more than ${sessionLabel} old. Request a new code to carry on.`
      : errorCode === "expired"
      ? "That link had already been used or has expired. Sign-in links and codes work once and last 15 minutes. Request a new code below."
      : errorCode === "denied"
        ? "That sign-in link was rejected. It may have been issued for a different address, or access may have been revoked."
        : errorCode === "invalid_link"
          ? "That sign-in link could not be verified. Request a new one."
          : errorCode === "missing_code"
            ? "That link was incomplete — it arrived without a sign-in token. Request a new one."
            : null;

  return (
    <>
      <div className="panel animate-rise p-6 sm:p-8">
        <h1 className="text-heading font-semibold">{stock ? `See ${stock} on Cupel` : trial ? `Start your ${trialName(trialDays)}` : "Sign in"}</h1>
        <p className="mt-1 text-sm text-muted-foreground">
          {stock
            ? `Its results, earnings calls and filings on one page. Free for ${daysPhrase(trialDays)}, no card needed.`
            : trial
            ? "Full access to both markets, no card needed. Continue with Google, or get a 6-digit code by email."
            : "Continue with Google, or get a 6-digit code by email. No password needed."}
        </p>

        <div className="mt-6 space-y-4">
          <GoogleButton next={next} />
          <p className="flex items-center gap-3 text-xs text-muted-foreground before:h-px before:flex-1 before:bg-border after:h-px after:flex-1 after:bg-border">
            or with your email
          </p>
          <LoginForm notice={errorMessage} trial={trial} next={next} />
        </div>
      </div>

      <p className="mt-6 text-center text-xs leading-relaxed text-muted-foreground">
        {stock ? (
          "Already have an account? The same steps sign you in."
        ) : (
          <>
            {trial ? "Already have an account? " : "New here? "}
            <Link href={trial ? "/login" : "/login?trial=1"} className="underline underline-offset-2 hover:text-foreground">
              {trial ? "Sign in" : TRIAL_CTA}
            </Link>
          </>
        )}
        <br />
        Data for research and education, not investment advice.
      </p>
    </>
  );
}
