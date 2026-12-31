import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { BrandMark } from "@/components/brand-mark";
import { AlsoInside, BlendExample, CallExample, IndustryExample, PlansExample, PromisesExample, Verdicts } from "@/components/landing/example";
import { LandingMotion } from "@/components/landing/landing-motion";
import { LandingPricing } from "@/components/landing/landing-pricing";
import { SignedInRedirect } from "@/components/landing/signed-in-redirect";
import { StockSearch } from "@/components/landing/stock-search";
import { VisitorSwap } from "@/components/landing/visitor-swap";
import { GoogleOneTap } from "@/components/google-one-tap";
import { SiteFooter } from "@/components/site-footer";
import { ThemeToggle } from "@/components/theme-toggle";
import { buttonVariants } from "@/components/ui/button";
import { TRIAL_CTA, daysPhrase, trialTerms } from "@/lib/billing.mjs";
import { getTrialDays } from "@/lib/trial-days";
import { getCallsRead } from "@/lib/calls-read";
import { formatDayMonth, formatInteger } from "@/lib/format";
import { OG_IMAGE, faqJsonLd, siteJsonLd } from "@/lib/seo.mjs";
import { cn } from "@/lib/utils";

const TITLE = "Cupel: see which NSE companies keep their promises";
const DESCRIPTION =
  "Cupel reads NSE earnings calls and tracks what each company promised: kept, delayed or dropped. With growth plans, industry rotation, foreign flows by sector and a stock screener for India and the US. Not investment advice.";

// The root layout is noindex for the signed-in app; the landing page is the
// one public page meant to be found.
export const metadata: Metadata = {
  title: { absolute: TITLE },
  description: DESCRIPTION,
  robots: { index: true, follow: true },
  alternates: { canonical: "/" },
  openGraph: { title: TITLE, description: DESCRIPTION, siteName: "Cupel", type: "website", images: [OG_IMAGE] },
};

// Built once and rebuilt every five minutes, the same page for every visitor (the signed-in buttons
// and the market tab are chosen in the browser): served from the cache, not rendered per request.
export const revalidate = 300;

const NAV = [
  { href: "#promises", label: "Promises" },
  { href: "#calls", label: "Calls" },
  { href: "#blend", label: "Cupel's Blend" },
  { href: "#plans", label: "Plans & drivers" },
  { href: "#industries", label: "Industries" },
  { href: "#also", label: "Also inside" },
  { href: "#pricing", label: "Pricing" },
  { href: "#faq", label: "FAQ" },
];

const faq = (trialDays: number) => [
  ["Is this investment advice?", "No. Cupel shows data and measurements for research and education. It does not tell you what to buy or sell, and nothing on it is a recommendation. Read the Disclaimer for the details."],
  ["I already use a free screener. What does this add?", "What a filter cannot tell you: whether management kept its promises, what it said on the call and in which words, what the company plans to build and by when, the figures that drive its business, which industries are moving into the lead, and where foreign money is going by sector. Keep your screener for filtering and use Cupel to decide what to read first."],
  ["Which markets are covered?", "India (NSE, plus companies listed on BSE alone) and the US, under one subscription. Promise tracking, call highlights, growth plans and drivers cover NSE companies."],
  ["Where does the data come from?", "Quarterly results and shareholding from the exchange's filings, announcements from NSE, FPI flows by sector from NSDL, US statements from SEC EDGAR, prices from Yahoo Finance. Live prices refresh about every five minutes in market hours and are indicative; the daily measurements update after the close."],
  ["How does the free trial work?", `Sign in with your email and get ${daysPhrase(trialDays)} of full access. Nothing is charged when it ends. Subscribing during the trial ends it and starts your plan at once, with the first payment that day, and it is refunded in full within 7 days of a payment.`],
  ["How do I pay, and can I cancel?", "Payments go through Razorpay by UPI or card, and the early-bird price uses UPI Autopay. Cancel any time from your account. A payment is refunded in full within 7 days; see the Refund policy."],
];

const ghost = "rounded-md px-2.5 py-2 text-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
const section = "mx-auto w-full max-w-6xl px-4 sm:px-6";
const h2 = "text-title max-w-[22ch] text-balance";

export default async function LandingPage() {
  const [trialDays, calls] = await Promise.all([getTrialDays(), getCallsRead()]);

  return (
    <div className="landing flex min-h-screen flex-col">
      <SignedInRedirect />
      <a href="#main" className="sr-only focus:not-sr-only focus:absolute focus:left-4 focus:top-4 focus:z-50 focus:rounded-md focus:bg-card focus:px-3 focus:py-2 focus:text-sm focus:shadow-md">
        Skip to content
      </a>

      <div aria-hidden data-progress className="landing-progress" />
      <LandingMotion />

      <header className="sticky top-0 z-40 border-b bg-background">
        <div className={cn(section, "flex h-14 items-center gap-4")}>
          <Link href="/" className="flex items-center gap-2.5 rounded-md focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">
            <BrandMark className="size-7" />
            <span className="text-lead font-semibold tracking-[-0.011em]">Cupel</span>
          </Link>
          <nav aria-label="Sections" className="ml-4 hidden items-center gap-1 lg:flex">
            {NAV.map((item) => (
              <a key={item.href} href={item.href} className={ghost}>{item.label}</a>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            {/* A phone's page follows the phone's own light or dark; the room goes to Sign in. */}
            <span className="hidden sm:inline-flex"><ThemeToggle /></span>
            <VisitorSwap
              signedIn={<Link href="/screener" className={cn(buttonVariants(), "h-10")}>Open the app</Link>}
              signedOut={
                <>
                  <Link href="/login" className={cn(buttonVariants({ variant: "ghost" }), "h-10")}>Sign in</Link>
                  <Link href="/login?trial=1" className={cn(buttonVariants(), "h-10")}>{TRIAL_CTA}</Link>
                </>
              }
            />
          </div>
        </div>
      </header>

      <main id="main" className="flex-1">
        <section id="promises" className="scroll-mt-16 border-b">
          <div className={cn(section, "py-7 sm:py-16")}>
            <div className="grid gap-x-12 motion-safe:animate-rise lg:grid-cols-[minmax(0,1fr)_24rem] lg:grid-rows-[auto_1fr]">
              <div>
                <h1 className="text-[clamp(2.125rem,5.4vw,3.75rem)] font-semibold leading-[1.04] tracking-[-0.035em] text-balance">
                  See which companies keep their promises.
                </h1>
                <p className="mt-4 max-w-[52ch] text-lead text-muted-foreground sm:mt-5 sm:text-base">
                  Cupel reads NSE earnings calls and tracks what each company said it would do.
                </p>
                <p className="mt-3 flex flex-wrap items-baseline gap-x-2 text-sm text-muted-foreground sm:mt-4">
                  {/* The app's heartbeat (components/ipos/ipo-row.tsx), in red: the count follows the calls as they are read. */}
                  <span aria-hidden className="relative mr-1 size-2.5 self-center">
                    <span className="absolute inset-0 rounded-full bg-red-500 motion-safe:animate-heartbeat" />
                    <span className="absolute inset-0 rounded-full bg-red-500" />
                  </span>
                  <span className="text-2xl font-semibold tracking-tight text-brand tabular-nums sm:text-3xl">{formatInteger(calls.count)}</span>
                  <span className="font-medium text-foreground">calls read</span>
                  <span>latest held {formatDayMonth(calls.latest)}</span>
                </p>
              </div>
              <Verdicts className="mt-5 self-center lg:row-span-2 lg:mt-0" />
              <div>
                <VisitorSwap signedIn={null} signedOut={<StockSearch className="mt-5 sm:hidden" />} />
                <div className="mt-3 sm:mt-7">
                  <VisitorSwap
                    signedIn={<Link href="/screener" className={cn(buttonVariants({ size: "lg" }), "h-12 px-6")}>Open the app</Link>}
                    signedOut={<Link href="/login?trial=1" className={cn(buttonVariants({ size: "lg" }), "h-12 w-full px-6 sm:w-auto")}>{TRIAL_CTA}</Link>}
                  />
                </div>
                <VisitorSwap signedIn={null} signedOut={<p className="mt-3 text-sm font-medium">{trialTerms(trialDays)}</p>} />
                <p className="mt-1.5 text-xs text-muted-foreground">Data for research and education, not investment advice.</p>
              </div>
            </div>
            <div className="mt-10">
              <PromisesExample />
            </div>
          </div>
        </section>

        <section id="calls" className="scroll-mt-16 border-b">
          <div className={cn(section, "py-10 sm:py-20")}>
            <h2 data-reveal className={h2}>What the call really said, with the quote</h2>
            <div className="mt-6 sm:mt-8">
              <CallExample />
            </div>
            <VisitorSwap
              signedIn={null}
              signedOut={
                <div className="mt-8 max-w-xl">
                  <h3 className="text-heading font-semibold">See this for a stock you own</h3>
                  <StockSearch className="mt-3" />
                </div>
              }
            />
          </div>
        </section>

        <section id="blend" className="scroll-mt-16 border-b">
          <div className={cn(section, "py-10 sm:py-20")}>
            <h2 data-reveal className={h2}>One ranking that reads the calls too</h2>
            <div className="mt-6 sm:mt-8">
              <BlendExample />
            </div>
          </div>
        </section>

        <section id="plans" className="scroll-mt-16 border-b">
          <div className={cn(section, "py-10 sm:py-20")}>
            <h2 data-reveal className={h2}>What they plan next, and what drives the business</h2>
            <div className="mt-6 sm:mt-8">
              <PlansExample />
            </div>
          </div>
        </section>

        <section id="industries" className="scroll-mt-16 border-b">
          <div className={cn(section, "py-10 sm:py-20")}>
            <h2 data-reveal className={h2}>Which industries are moving into the lead</h2>
            <div className="mt-6 sm:mt-8">
              <IndustryExample />
            </div>
          </div>
        </section>

        <section id="also" className="scroll-mt-16 border-b">
          <div className={cn(section, "py-10 sm:py-20")}>
            <h2 data-reveal className={h2}>Also inside</h2>
            <div className="mt-6 sm:mt-8">
              <AlsoInside />
            </div>
          </div>
        </section>

        <section id="pricing" className="scroll-mt-16">
          <div className={cn(section, "py-10 sm:py-20")}>
            <h2 data-reveal className={h2}>One subscription, both markets</h2>
            <p className="mt-3 text-sm text-muted-foreground">Start with {daysPhrase(trialDays)} free. Prices are in rupees.</p>
            <div className="mt-10">
              <Suspense fallback={<div className="panel h-72 motion-safe:animate-pulse" aria-hidden />}>
                <LandingPricing />
              </Suspense>
            </div>
          </div>
        </section>

        <section id="faq" className={cn(section, "scroll-mt-16 border-t py-10 sm:py-20")}>
          <h2 data-reveal className={h2}>Questions</h2>
          <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: faqJsonLd(faq(trialDays)) }} />
          <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: siteJsonLd() }} />
          <div data-stagger className="mt-8 max-w-3xl divide-y border-y">
            {faq(trialDays).map(([q, a]) => (
              <details key={q} className="group py-4">
                <summary className="flex min-h-11 cursor-pointer list-none items-center justify-between gap-4 rounded text-lead font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
                  {q}
                  <span aria-hidden className="text-muted-foreground transition-transform group-open:rotate-45">+</span>
                </summary>
                <p className="mt-3 max-w-[62ch] text-sm leading-relaxed text-muted-foreground">{a}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="relative isolate overflow-hidden bg-primary text-primary-foreground">
          <div className={cn(section, "flex flex-col items-start gap-5 py-14 sm:py-20")}>
            <h2 data-reveal className={h2}>Try it on a stock you own</h2>
            <div className="flex flex-wrap gap-3">
              <VisitorSwap
                signedIn={<Link href="/screener" className={cn(buttonVariants({ variant: "outline", size: "lg" }), "h-11 px-5")}>Open the app</Link>}
                signedOut={
                  <>
                    <Link href="/login?trial=1" className={cn(buttonVariants({ variant: "outline", size: "lg" }), "h-11 px-5")}>{TRIAL_CTA}</Link>
                    <Link href="/login" className="inline-flex h-11 items-center rounded-md px-4 text-sm font-medium underline underline-offset-4 hover:opacity-80 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring">Sign in</Link>
                  </>
                }
              />
            </div>
            <VisitorSwap signedIn={null} signedOut={<p className="text-sm">{trialTerms(trialDays)}</p>} />
          </div>
        </section>
      </main>

      <SiteFooter width="max-w-6xl px-4 sm:px-6" />
      <GoogleOneTap />
    </div>
  );
}
