"use client";

import type { ReactNode } from "react";

import { RotationChart } from "@/components/industries/rotation-chart";
import { CompanyLogo } from "@/components/company-logo";
import { EventChip } from "@/components/event-chip";
import { Drivers } from "@/components/stock/business-card";
import { HighlightList, LeadHighlight } from "@/components/stock/earnings-calls";
import { GrowthPlans } from "@/components/stock/growth-card";
import { PromiseBoard } from "@/components/stock/timeline";
import { STANDING, timelineRows } from "@/lib/commitments.mjs";
import { formatDate, formatDayMonth, formatInteger } from "@/lib/format";
import { quadrantLabel } from "@/lib/industries.mjs";
import {
  ALSO, BLEND, BLEND_MEANS, CALLS, COMPANY, DRIVERS, FILINGS, FIRST_SEEN, FLOWS, HIGHLIGHTS, INDUSTRY, PLAIN_WORDS, PLANS, PROMISES, SIGNALS, SOURCES, journey,
} from "@/lib/landing-example.mjs";
import { strictMix } from "@/lib/strict-blend.mjs";
import { cn } from "@/lib/utils";

/*
 * What Cupel alone reads out of a company, shown on one real company (lib/landing-example.mjs) by
 * the app's own components. The figures are fixed, so the page needs no read and draws at once.
 */

function Source({ href, children }: { href: string; children: ReactNode }) {
  return (
    <a
      href={href}
      target="_blank"
      rel="noreferrer"
      className="inline-flex min-h-11 items-center text-sm text-muted-foreground underline underline-offset-4 hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      {children}
      <span className="sr-only"> (opens in a new tab)</span>
    </a>
  );
}

function Company({ note }: { note: string }) {
  return (
    <div className="flex items-center gap-3">
      <CompanyLogo symbol={COMPANY.symbol} domain="kimshospitals.com" />
      <p className="text-sm font-semibold">
        {COMPANY.name}
        <span className="block text-xs font-normal text-muted-foreground">{note}</span>
      </p>
    </div>
  );
}

const TONE: Record<string, string> = { positive: "text-positive", negative: "text-negative", caution: "text-caution" };
const ROWS = timelineRows(PROMISES, CALLS, null);
const lastCall = formatDayMonth(CALLS[CALLS.length - 1]);

/** The first screen's proof: three of the promises below, each with its verdict. */
export function Verdicts({ className }: { className?: string }) {
  return (
    <a
      href="#ledger"
      className={cn("panel block p-4 transition-colors hover:bg-(--control) focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring sm:p-5", className)}
    >
      <span className="block text-sm text-muted-foreground">{COMPANY.name}, what it promised</span>
      <span className="mt-2 block divide-y">
        {FIRST_SEEN.map((id) => {
          const row = ROWS.find((one) => one.entry.id === id)!;
          return (
            <span key={id} className="flex items-baseline justify-between gap-4 py-2 text-sm last:pb-0">
              <span className="min-w-0 font-medium text-pretty">{row.entry.title}</span>
              <span className={cn("shrink-0 font-semibold", TONE[row.tone])}>{STANDING[row.standing as keyof typeof STANDING].word}</span>
            </span>
          );
        })}
      </span>
    </a>
  );
}

/** The Timeline tab: each promise from the call that made it to its due date. */
export function PromisesExample() {
  return (
    // The filter chips are a finger tall here: a stranger's first tap must land.
    <div id="ledger" className="panel scroll-mt-20 p-5 sm:p-6 [&_[aria-pressed]]:min-h-10 [&_[aria-pressed]]:px-4">
      <h2 className="sr-only">Every promise, call by call</h2>
      <div className="mb-5 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <Company note={`Three calls, ${formatDayMonth(CALLS[0])} to ${lastCall}`} />
        <Source href={SOURCES.transcript}>{lastCall} transcript at NSE</Source>
      </div>
      <PromiseBoard rows={ROWS} calls={CALLS} now={Date.parse(COMPANY.asOf)} today={formatDayMonth(COMPANY.asOf)} axisClassName="relative z-10" words={PLAIN_WORDS} />
    </div>
  );
}

/** The Earnings calls tab: the statement that matters, then the rest, each opening to the words used. */
export function CallExample() {
  const [lead, ...rest] = HIGHLIGHTS;
  return (
    <div className="panel space-y-6 p-5 sm:p-6">
      <div className="flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <Company note={`Earnings call, ${lastCall}`} />
        <Source href={SOURCES.transcript}>Transcript at NSE</Source>
      </div>
      <LeadHighlight item={lead} />
      <HighlightList items={rest} tagged />
    </div>
  );
}

/** The Overview's Growth plans and Drivers cards. */
export function PlansExample() {
  return (
    <div>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-x-6 gap-y-2">
        <Company note="Sep 2026 quarter" />
        <span className="flex flex-wrap gap-x-4">
          <Source href={SOURCES.transcript}>Transcript</Source>
          <Source href={SOURCES.presentation}>Presentation</Source>
        </span>
      </div>
      <div className="grid gap-4 md:grid-cols-2">
        <GrowthPlans card={PLANS} />
        <Drivers card={DRIVERS} />
      </div>
    </div>
  );
}

/** Cupel's Blend: what the ranking weighs, largest first. No company is named: this is a mix, not a list of picks. */
export function BlendExample() {
  const mix = strictMix(BLEND);
  const largest = mix[0].share;
  return (
    <figure className="panel max-w-3xl p-5 sm:p-6">
      <figcaption className="flex items-baseline justify-between gap-3">
        <span className="text-heading font-semibold">Cupel&apos;s Blend</span>
        <span className="text-xs text-muted-foreground">India</span>
      </figcaption>
      <ul className="mt-5 space-y-3">
        {mix.map(({ key, label, share }) => (
          <li key={key}>
            <p className="flex items-baseline justify-between gap-4 text-sm">
              <span className="font-medium">{label}</span>
              <span className="font-semibold tabular-nums">{share}%</span>
            </p>
            <span aria-hidden className="mt-1.5 block h-2 overflow-hidden rounded-full bg-muted">
              <span className="block h-full rounded-full bg-brand" style={{ width: `${(share / largest) * 100}%` }} />
            </span>
            <p className="mt-1 text-sm text-muted-foreground">{BLEND_MEANS[label as keyof typeof BLEND_MEANS]}</p>
          </li>
        ))}
      </ul>
      <p className="mt-6 border-t pt-4 text-sm font-medium">Or set your own weights, in India and the US. A way to choose what to read first, not advice.</p>
    </figure>
  );
}

/** The Industries page: one industry week by week, and how many lead. */
export function IndustryExample() {
  const { from, since, to } = journey(INDUSTRY.trail);
  const word = (quadrant: string) => quadrantLabel(quadrant)!.label.toLowerCase();
  return (
    <div className="panel grid gap-6 p-5 sm:p-6 md:grid-cols-[18rem_minmax(0,1fr)] md:items-center md:gap-10">
      <div className="mx-auto w-full max-w-60 md:max-w-none">
        <RotationChart trail={INDUSTRY.trail} name={INDUSTRY.name} />
      </div>
      <div>
        <h3 className="text-heading font-semibold">{INDUSTRY.name}</h3>
        <p className="mt-1 text-sm">
          Were {word(from.quadrant)} the market on {formatDayMonth(from.d)}, <span className={TONE[quadrantLabel(to.quadrant)!.tone ?? ""]}>{word(to.quadrant)}</span> it since {formatDayMonth(since.d)}.
        </p>
        <p className="mt-6 text-sm text-muted-foreground">Every NSE industry, {formatDate(INDUSTRY.asOf)}</p>
        <dl className="mt-2 grid grid-cols-2 gap-1.5 sm:grid-cols-4 md:grid-cols-2 lg:grid-cols-4">
          {SIGNALS.map(([signal, count]) => {
            const { label, tone } = quadrantLabel(String(signal))!;
            return (
              <div key={signal} className="rounded-row bg-muted px-3 py-2">
                <dt className={cn("text-sm font-medium", tone ? TONE[tone] : "")}>{label}</dt>
                <dd className="text-heading font-semibold tabular-nums">{count}</dd>
              </div>
            );
          })}
        </dl>
      </div>
    </div>
  );
}

const widest = Math.max(...FLOWS.sectors.map(({ net }) => Math.abs(net)));

/** What else is inside: the two less common ones with their own figures, the rest by name. */
export function AlsoInside() {
  return (
    <div>
      <div className="grid gap-4 md:grid-cols-2">
        <div className="panel flex flex-col p-5 sm:p-6">
          <h3 className="text-heading font-semibold">Foreign money by sector</h3>
          <p className="mt-0.5 text-sm text-muted-foreground">Net buying by foreign investors, {FLOWS.period}</p>
          <dl className="mt-4 flex-1 space-y-2.5 text-sm">
            {FLOWS.sectors.map(({ name, net }) => (
              <div key={name} className="grid grid-cols-[minmax(0,1fr)_3rem_6.5rem] items-center gap-3 sm:grid-cols-[minmax(0,1fr)_6rem_6.5rem] md:grid-cols-[minmax(0,1fr)_3rem_6.5rem] lg:grid-cols-[minmax(0,1fr)_6rem_6.5rem]">
                <dt className="truncate">{name}</dt>
                <span aria-hidden className={cn("flex h-2", net < 0 && "justify-end")}>
                  <span className={cn("rounded-full", net < 0 ? "bg-negative" : "bg-positive")} style={{ width: `${Math.max(6, (Math.abs(net) / widest) * 100)}%` }} />
                </span>
                <dd className={cn("text-right font-semibold tabular-nums", net < 0 ? "text-negative" : "text-positive")}>
                  {net < 0 ? "−" : "+"}₹{formatInteger(Math.abs(net))} Cr
                </dd>
              </div>
            ))}
          </dl>
          <div className="mt-3"><Source href={FLOWS.url}>Report at NSDL</Source></div>
        </div>
        <div className="panel p-5 sm:p-6">
          <h3 className="text-heading font-semibold">Announcements in one line</h3>
          <p className="mt-0.5 text-sm text-muted-foreground">NSE filings, read for you</p>
          <ul className="mt-2 divide-y">
            {FILINGS.map((filing) => (
              <li key={filing.url} className="py-3 last:pb-0">
                <p className="flex items-center justify-between gap-3 text-sm">
                  <span className="font-semibold">{filing.company}</span>
                  <EventChip tone="positive">{filing.event}</EventChip>
                </p>
                <p className="mt-1 text-sm">{filing.text}</p>
                <Source href={filing.url}>{formatDayMonth(filing.filed)} filing at NSE</Source>
              </li>
            ))}
          </ul>
        </div>
      </div>
      <dl className="mt-6 grid gap-x-10 sm:mt-8 sm:grid-cols-2 lg:grid-cols-3">
        {ALSO.map(([name, what]) => (
          <div key={name} className="border-t py-2.5">
            <dt className="text-sm font-semibold">{name}</dt>
            <dd className="mt-0.5 text-sm text-muted-foreground">{what}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}
