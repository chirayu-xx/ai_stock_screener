import type { Metadata } from "next";
import Link from "next/link";
import { Suspense } from "react";

import { BrandMark } from "@/components/brand-mark";
import { Calls } from "@/components/landing/calls";
import { Evening } from "@/components/landing/evening";
import { MarketGlance } from "@/components/landing/market-glance";
import { FactorBar } from "@/components/landing/factor-bar";
import { Filings } from "@/components/landing/filings";
import { HeroGrid } from "@/components/landing/hero-grid";
import { LandingMarket } from "@/components/landing/landing-market";
import { LandingMotion } from "@/components/landing/landing-motion";
import { LandingPricing } from "@/components/landing/landing-pricing";
import { Pipeline } from "@/components/landing/pipeline";
import { StageLine } from "@/components/landing/stage-line";
import { ScoreField } from "@/components/landing/score-field";
import { SignedInRedirect } from "@/components/landing/signed-in-redirect";
import { VisitorSwap } from "@/components/landing/visitor-swap";
import { GoogleOneTap } from "@/components/google-one-tap";
import { SiteFooter } from "@/components/site-footer";
import { ThemeToggle } from "@/components/theme-toggle";
import { buttonVariants } from "@/components/ui/button";
import { TRIAL_CTA, daysPhrase, trialTerms } from "@/lib/billing.mjs";
import { getTrialDays } from "@/lib/trial-days";
import { OG_IMAGE, faqJsonLd, siteJsonLd } from "@/lib/seo.mjs";
import { cn } from "@/lib/utils";

const TITLE = "Cupel: NSE and US stock screener, results and earnings calls";
const DESCRIPTION =
  "Screen NSE and US stocks, read quarterly results as companies file them, and follow what management said on earnings calls. Data for research and education, not investment advice.";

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

// NSE announcements and NSDL sector flows only: neither has a US source.
const ADDS = [
  ["Earnings calls", "Read for you, usually that evening", "S&P 500 transcripts"],
  ["Management guidance", "Read from the call", "Read from the call"],
  ["Company announcements", "Summed up in a line, filtered by event, index, sector or watchlist", "Not covered"],
  ["Foreign money by sector", "FPI buying and selling, every fortnight", "Not covered"],
  ["Ranking", "Your own weights", "Your own weights"],
] as const;

const NAV = [
  { href: "#filings", label: "Announcements" },
  { href: "#how", label: "How it works" },
  { href: "#ranking", label: "Measures" },
  { href: "#market", label: "Calls & market" },
  { href: "#pricing", label: "Pricing" },
  { href: "#faq", label: "FAQ" },
];

const faq = (trialDays: number) => [
  ["Is this investment advice?", "No. Cupel shows data and measurements for research and education. It does not tell you what to buy or sell, and nothing on it is a recommendation. Read the Disclaimer for the details."],
  ["I already use a free screener. What does this add?", "Earnings calls read for you, in India usually the same evening. NSE announcements summed up in a line, with filters for event, index, sector and your watchlist. FPI buying and selling by sector. India and the US in one plan, ranked by weights you set yourself. If your free screener does what you need for filtering, keep it and use Cupel to decide what to read first."],
  ["Which markets are covered?", "India (NSE, plus companies listed on BSE alone) and the US, under one subscription."],
  ["Where does the data come from?", "Quarterly results and shareholding from the exchange's filings, announcements from NSE, FPI flows by sector from NSDL, US statements from SEC EDGAR, prices from Yahoo Finance. Live prices refresh about every five minutes in market hours and are indicative; the daily measurements update after the close."],
  ["How does the free trial work?", `Sign in with your email and get ${daysPhrase(trialDays)} of full access. Subscribing during the trial ends it and starts your plan at once, with the first payment that day, and it is refunded in full within 7 days of a payment.`],
  ["How do I pay, and can I cancel?", "Payments go through Razorpay by UPI or card, and the early-bird price uses UPI Autopay. Cancel any time from your account. A payment is refunded in full within 7 days; see the Refund policy."],
];

const ghost = "rounded-md px-2.5 py-2 text-sm text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";
const section = "mx-auto w-full max-w-6xl px-4 sm:px-6";
const h2 = "text-title max-w-[22ch] text-balance";

export default async function LandingPage() {
  const trialDays = await getTrialDays();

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
            <span className="flex size-8 shrink-0 items-center justify-center rounded-md bg-primary text-primary-foreground">
              <BrandMark className="size-4" />
            </span>
            <span className="text-lead font-semibold tracking-[-0.011em]">Cupel</span>
          </Link>
          <nav aria-label="Sections" className="ml-4 hidden items-center gap-1 lg:flex">
            {NAV.map((item) => (
              <a key={item.href} href={item.href} className={ghost}>{item.label}</a>
            ))}
          </nav>
          <div className="ml-auto flex items-center gap-2">
            <ThemeToggle />
            <VisitorSwap
              signedIn={<Link href="/screener" className={cn(buttonVariants(), "h-9")}>Open the app</Link>}
              signedOut={
                <>
                  <Link href="/login" className={cn(buttonVariants({ variant: "ghost" }), "hidden h-9 sm:inline-flex")}>Sign in</Link>
                  <Link href="/login?trial=1" className={cn(buttonVariants(), "h-9")}>{TRIAL_CTA}</Link>
                </>
              }
            />
          </div>
        </div>
      </header>

      <main id="main" className="flex-1">
        <LandingMarket>
          <section className="isolate overflow-x-clip border-b">
            <div className={cn(section, "py-12 sm:py-16")}>
              <div className="max-w-4xl motion-safe:animate-rise">
                <h1 className="text-[clamp(2.25rem,5.4vw,4rem)] font-semibold leading-[1.04] tracking-[-0.035em] text-balance">
                  Your weights decide which stocks come first.
                </h1>
                <p className="mt-5 max-w-[58ch] text-lead text-muted-foreground sm:text-base">
                  Say how much quality, growth or the latest earnings call should count, and Cupel ranks NSE and US stocks that way. The measures update after each market closes.
                </p>
                <div className="mt-7 flex flex-wrap items-center gap-3">
                  <VisitorSwap
                    signedIn={<Link href="/screener" className={cn(buttonVariants({ size: "lg" }), "h-11 px-5")}>Open the app</Link>}
                    signedOut={
                      <>
                        <Link href="/login?trial=1" className={cn(buttonVariants({ size: "lg" }), "h-11 px-5")}>{TRIAL_CTA}</Link>
                        <Link href="/login" className={cn(buttonVariants({ variant: "outline", size: "lg" }), "h-11 px-5")}>Sign in</Link>
                      </>
                    }
                  />
                </div>
                <VisitorSwap signedIn={null} signedOut={<p className="mt-3 text-sm font-medium">{trialTerms(trialDays)}</p>} />
                <p className="mt-2 text-xs text-muted-foreground">Data for research and education, not investment advice.</p>
              </div>
              <div className="mt-10">
                <HeroGrid />
              </div>
            </div>
          </section>

          <section id="evening" className="scroll-mt-16 border-b bg-card">
            <div className={cn(section, "py-14 sm:py-20")}>
              <h2 data-reveal className={h2}>Results land. Cupel reads them that evening.</h2>
              <div className="mt-10 max-w-4xl">
                <Evening />
              </div>
            </div>
          </section>

          <section id="adds" className={cn(section, "scroll-mt-16 py-14 sm:py-20")}>
            <h2 data-reveal className={h2}>What Cupel adds to a free screener</h2>
            <table className="mt-8 w-full max-w-4xl text-left text-sm">
              <caption className="pb-2 text-left text-xs text-muted-foreground">One plan covers both markets</caption>
              <thead>
                <tr className="border-b text-xs text-muted-foreground">
                  <th scope="col" className="py-2 pr-4 font-medium">What you get</th>
                  <th scope="col" className="py-2 pr-4 font-medium">India</th>
                  <th scope="col" className="py-2 font-medium">US</th>
                </tr>
              </thead>
              <tbody className="divide-y">
                {ADDS.map(([what, india, us]) => (
                  <tr key={what} className="align-top">
                    <th scope="row" className="py-3 pr-4 font-medium">{what}</th>
                    <td className="py-3 pr-4">{india}</td>
                    <td className="py-3">{us}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </section>

          <section id="filings" className="isolate overflow-x-clip scroll-mt-16 border-t bg-card">
            <div className={cn(section, "py-14 sm:py-20")}>
              <h2 data-reveal className={h2}>Know what a filing says before you open it</h2>
              <p className="mt-3 max-w-[60ch] text-sm text-muted-foreground">
                AI reads each NSE order win, upgrade, default or resignation and writes one line on it. Where it can’t, you see the exchange’s own summary. Open any of them at the exchange. India only.
              </p>
              <div className="relative mt-8">
                <ScoreField shape="filings" className="bottom-full right-[calc(50%-50vw)] h-8 w-screen lg:h-40 lg:w-[50vw]" />
                <Filings />
              </div>
            </div>
          </section>

          <section id="how" className={cn(section, "scroll-mt-16 border-t py-14 sm:py-20")}>
            <h2 data-reveal className={h2}>From filings to your screen, every evening</h2>
            <div className="mt-10">
              <Pipeline />
            </div>
            <p className="mt-6 max-w-[64ch] text-xs text-muted-foreground">
              Sources: NSE and BSE filings, NSDL, SEC EDGAR, Yahoo Finance. Live prices are indicative.
            </p>
          </section>

          <section id="ranking" className="isolate overflow-x-clip scroll-mt-16 border-y bg-card">
            <div className={cn(section, "py-14 sm:py-20")}>
              <h2 data-reveal className={h2}>What you can weigh</h2>
              <div className="relative mt-10">
                <ScoreField shape="measures" className="bottom-full right-[calc(50%-50vw)] h-9 w-screen lg:h-32 lg:w-[50vw]" />
                <div data-reveal className="max-w-3xl">
                  <FactorBar />
                </div>
              </div>
              <p className="mt-6 max-w-[60ch] text-sm font-medium">A way to decide what to read first. Not a buy or sell call, and not investment advice.</p>
            </div>
          </section>

        <section id="stage" className={cn(section, "scroll-mt-16 py-14 sm:py-20")}>
          <h2 data-reveal className={h2}>See where a stock is in its cycle</h2>
          <div className="mt-8 max-w-3xl">
            <StageLine />
          </div>
        </section>

        <section id="market" className="isolate overflow-x-clip scroll-mt-16 border-y">
          <div className={cn(section, "py-14 sm:py-20")}>
            <h2 data-reveal className={h2}>Every call read. The whole market, one tab.</h2>
            <div className="relative mt-10">
            <ScoreField shape="breadth" className="bottom-full right-[calc(50%-50vw)] h-9 w-screen lg:h-40 lg:w-[50vw]" />
            <figure className="space-y-3">
              <Calls />
              <MarketGlance />
              <figcaption className="text-xs text-muted-foreground">Invented companies and figures.</figcaption>
            </figure>
            </div>
          </div>
        </section>

        </LandingMarket>

        <section id="pricing" className="scroll-mt-16">
          <div className={cn(section, "py-14 sm:py-20")}>
            <h2 data-reveal className={h2}>One subscription, both markets</h2>
            <p className="mt-3 text-sm text-muted-foreground">Start with {daysPhrase(trialDays)} free. Prices are in Indian rupees (INR).</p>
            <div className="mt-10">
              <Suspense fallback={<div className="panel h-72 motion-safe:animate-pulse" aria-hidden />}>
                <LandingPricing />
              </Suspense>
            </div>
          </div>
        </section>

        <section id="faq" className={cn(section, "scroll-mt-16 border-t py-14 sm:py-20")}>
          <h2 data-reveal className={h2}>Questions</h2>
          <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: faqJsonLd(faq(trialDays)) }} />
          <script type="application/ld+json" dangerouslySetInnerHTML={{ __html: siteJsonLd() }} />
          <div data-stagger className="mt-8 max-w-3xl divide-y border-y">
            {faq(trialDays).map(([q, a]) => (
              <details key={q} className="group py-4">
                <summary className="flex min-h-9 cursor-pointer list-none items-center justify-between gap-4 rounded text-lead font-medium focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring [&::-webkit-details-marker]:hidden">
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
            <ScoreField className="inset-0" />
            <h2 data-reveal className={h2}>Try it on this week&apos;s results</h2>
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
