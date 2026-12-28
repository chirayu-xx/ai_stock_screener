"use client";

import Link from "next/link";
import { useMemo } from "react";
import { ArrowLeft } from "lucide-react";

import { useShellViewer } from "@/components/browser-shell";
import { DataTable } from "@/components/data-table";
import { IndexOverview } from "@/components/indices/index-overview";
import { subColumns, type IndustryDirectory, type IndustryRow, type SubIndustryRow } from "@/components/industries/industry-columns";
import { IndustryMembers } from "@/components/industries/industry-members";
import { RotationChart } from "@/components/industries/rotation-chart";
import { useMarket } from "@/components/market-provider";
import { KpiBand } from "@/components/sectors/kpi";
import { PageHeadingSkeleton } from "@/components/skeletons";
import { Skeleton } from "@/components/ui/skeleton";
import { readObject } from "@/lib/browser-objects";
import { formatDate, formatPercent } from "@/lib/format";
import { indexSlug } from "@/lib/indices.mjs";
import { latestRun } from "@/lib/latest-run";
import { industryFromDirectory, industryPath, quadrantLabel, stageMix, withLiveDay } from "@/lib/industries.mjs";
import { marketPath, type Market } from "@/lib/markets";
import { pageKey } from "@/lib/page-cache.mjs";
import { useLiveIndustries } from "@/lib/use-live-sectors";
import { usePageData } from "@/lib/use-page-data";
import { cn } from "@/lib/utils";

type Member = { s: string; c: string | null; d1: number | null };
/** `industries/{MARKET}/{slug}.json` (workers/industries.py). */
type Industry = IndustryRow & {
  run_date: string | null;
  last_session: string | null;
  /** These three come with the industry's own object: undefined while it is on its way (industryFromDirectory). */
  stages?: Record<string, number>;
  level?: { sessions: string; series: string } | null;
  trail?: { d: string; quadrant: string; rs_ratio: number; rs_momentum: number }[];
  members: Member[];
  /** A sub-industry's basic industry, by name (its slug is `parent`). */
  parent_name?: string | null;
  /** A split basic industry's Cupel sub-industries (workers/industries.SUB_FIELDS). */
  subs?: SubIndustryRow[];
};

const pct = (value: number | null) => formatPercent(value, 2, true);
const EMAS = [
  ["e4w", "4w"],
  ["e20w", "20w"],
  ["e40w", "40w"],
] as const;

function Skeletons() {
  return (
    <div className="space-y-8 px-4 py-5 sm:px-6" aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading industry…</span>
      <PageHeadingSkeleton />
      <Skeleton className="h-[76px] w-full rounded-lg" />
      <Skeleton className="h-[360px] w-full rounded-lg" />
    </div>
  );
}

/** One industry: its level, breadth, rotation trail and every member. */
export function IndustryView({ slug }: { slug: string }) {
  const market = useMarket();
  const viewer = useShellViewer();
  // A read that finds nothing is kept as a "missing" marker, so a bad slug is a message, not a spinner.
  const data = usePageData<Industry | { missing: true }>(
    viewer ? pageKey(viewer.id, market.code, `industry:${slug}`) : null,
    async () => {
      // Its stocks' rows need the latest run (IndustryMembers): asked for now, it is there when the members are.
      void latestRun(market.code).catch(() => undefined);
      return (await readObject<Industry>(market.code, "industry", slug)) ?? { missing: true };
    },
  );

  // The table's own read, usually already in this browser: enough for the header and the stocks.
  const directory = usePageData<IndustryDirectory>(viewer ? pageKey(viewer.id, market.code, "industries") : null, () =>
    readObject<IndustryDirectory>(market.code, "industry-directory"),
  );
  const shown = data ?? industryFromDirectory(directory, slug);

  if (!shown) return <Skeletons />;
  if ("missing" in shown) {
    return (
      <div className="space-y-6 px-4 py-5 sm:px-6">
        <BackLink market={market} />
        <div className="panel px-5 py-12 text-center">
          <p className="text-sm font-medium">This industry is not published for {market.label}.</p>
          <p className="mx-auto mt-1 max-w-md text-sm text-muted-foreground">
            It may have been renamed or merged. Pick it from the list of industries.
          </p>
        </div>
      </div>
    );
  }
  return <Body market={market} industry={shown} />;
}

function BackLink({ market }: { market: Market }) {
  return (
    <Link
      href={marketPath(market.slug, "/industries")}
      className="inline-flex items-center gap-1 rounded-md text-xs text-muted-foreground transition-colors hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
    >
      <ArrowLeft className="size-3" aria-hidden />
      All industries
    </Link>
  );
}

function Body({ market, industry: closed }: { market: Market; industry: Industry }) {
  // Its 1D, and its sub-industries', are the live session's, as in the table.
  const live = useLiveIndustries(market.code);
  const day = withLiveDay([closed], closed.last_session, live.values());
  const industry = { ...day.rows[0], subs: closed.subs && withLiveDay(closed.subs, closed.last_session, live.values()).rows };
  const asOf = day.session ?? industry.last_session;
  const members = useMemo(() => closed.members.map((member) => ({ symbol: member.s, company: member.c })), [closed.members]);
  const signal = quadrantLabel(industry.rotation?.quadrant);
  const mix = stageMix(industry.stages);
  const week = (value: number | null) => (value === null ? undefined : `${value > 0 ? "+" : ""}${value} pts this week`);

  return (
    <div className="space-y-8 px-4 py-5 sm:px-6">
      <div>
        <BackLink market={market} />
        <div className="mt-2 flex flex-wrap items-end justify-between gap-x-6 gap-y-2">
          <div className="min-w-0">
            <div className="flex flex-wrap items-baseline gap-x-3 gap-y-1">
              <h1 className="text-title font-semibold">{industry.name}</h1>
              <span className="rounded-md bg-(--control) px-2 py-0.5 text-[11px] font-semibold text-muted-foreground">
                {market.label}
              </span>
            </div>
            <p className="mt-1.5 text-xs text-muted-foreground">
              {industry.parent ? (
                <Link
                  prefetch={false}
                  href={marketPath(market.slug, industryPath(industry.parent))}
                  className="rounded underline decoration-border underline-offset-2 transition-colors hover:text-foreground hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {industry.parent_name ?? industry.parent}
                </Link>
              ) : industry.sector ? (
                <Link
                  prefetch={false}
                  href={marketPath(market.slug, `/sectors/${indexSlug(industry.sector)}`)}
                  className="rounded underline decoration-border underline-offset-2 transition-colors hover:text-foreground hover:decoration-current focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                >
                  {industry.sector}
                </Link>
              ) : null}
              {industry.parent || industry.sector ? " · " : ""}
              {industry.count.toLocaleString(market.locale)} {industry.count === 1 ? "stock" : "stocks"}
            </p>
          </div>
          <div className="sm:text-right">
            <p
              className={cn(
                "numeral text-[1.625rem] font-semibold leading-tight tracking-[-0.02em]",
                industry.d1 === null ? "text-muted-foreground" : industry.d1 >= 0 ? "text-positive" : "text-negative",
              )}
            >
              {pct(industry.d1)}
            </p>
            <p className="text-xs text-muted-foreground">
              Cap-weighted{asOf ? ` · ${formatDate(asOf)}` : ""}
            </p>
          </div>
        </div>
      </div>

      <KpiBand
        items={[
          { label: "1 month", value: pct(industry.m1), tone: industry.m1 },
          { label: "1 year", value: pct(industry.y1), tone: industry.y1 },
          { label: "RS rating", value: industry.rs === null ? "—" : String(industry.rs), hint: industry.stage ?? undefined },
          { label: "Signal", value: signal?.label ?? "—" },
        ]}
      />

      <section aria-labelledby="breadth-title" className="space-y-3">
        <h2 id="breadth-title" className="text-lead font-semibold tracking-[-0.011em]">
          Breadth
        </h2>
        <KpiBand
          items={[
            ...EMAS.map(([key, label]) => ({
              label: `Above ${label} EMA`,
              value: industry[key] === null ? "—" : `${industry[key]}%`,
              share: industry[key] === null ? null : industry[key]! / 100,
              hint: week(industry[`${key}_w`]),
            })),
            {
              label: "In Stage 2",
              value: industry.s2 === null ? "—" : `${industry.s2}%`,
              share: industry.s2 === null ? null : industry.s2 / 100,
              hint: week(industry.s2_w),
            },
          ]}
        />
      </section>

      {industry.subs?.length ? (
        <section aria-labelledby="subs-title" className="space-y-3">
          <h2 id="subs-title" className="text-lead font-semibold tracking-[-0.011em]">
            Sub-industries
          </h2>
          <DataTable caption={`Sub-industries of ${industry.name}`} columns={subColumns(market)} rows={industry.subs} rowKey={(row) => row.slug} />
        </section>
      ) : null}

      {industry.level ? (
        <section aria-labelledby="index-title" className="space-y-3">
          <h2 id="index-title" className="text-lead font-semibold tracking-[-0.011em]">
            Industry index
          </h2>
          <IndexOverview
            market={market}
            name={industry.name}
            row={industry.level}
            liveChange={null}
            members={industry.members.map((member) => ({ symbol: member.s, company: member.c, d1: member.d1 }))}
          />
        </section>
      ) : industry.level === undefined ? (
        <Skeleton className="h-[480px] w-full rounded-lg" />
      ) : null}

      {industry.trail ? <div className="grid gap-4 lg:grid-cols-2">
        <section aria-labelledby="rotation-title" className="panel space-y-3 p-5 sm:p-6">
          <div className="flex items-baseline justify-between gap-3">
            <h2 id="rotation-title" className="text-heading font-semibold">
              Rotation
            </h2>
            <p className="text-xs text-muted-foreground">vs {market.code === "NSE" ? "Nifty 50" : "S&P 500"} · weekly</p>
          </div>
          {industry.trail.length ? (
            <RotationChart trail={industry.trail} name={industry.name} />
          ) : (
            <p className="py-10 text-center text-sm text-muted-foreground">Not enough history for a rotation yet.</p>
          )}
        </section>

        <section aria-labelledby="stages-title" className="panel space-y-4 p-5 sm:p-6">
          <div className="flex items-baseline justify-between gap-3">
            <h2 id="stages-title" className="text-heading font-semibold">
              Stages
            </h2>
            <p className="text-xs text-muted-foreground">{industry.dominant_stage ? `Most in ${industry.dominant_stage}` : null}</p>
          </div>
          {mix.length ? (
            <ul className="space-y-3">
              {mix.map((row) => (
                <li key={row.stage} className="grid grid-cols-[7rem_1fr_3.5rem] items-center gap-3 text-sm">
                  <span className="text-muted-foreground">{row.stage}</span>
                  <span className="h-2 overflow-hidden rounded-full bg-(--control)" aria-hidden>
                    <span
                      className={cn(
                        "block h-full rounded-full",
                        row.stage === "Stage 2" ? "bg-positive" : row.stage === "Stage 4" ? "bg-negative" : "bg-muted-foreground/50",
                      )}
                      style={{ width: `${Math.round(row.share * 100)}%` }}
                    />
                  </span>
                  <span className="tabular text-right font-mono text-xs">{row.count}</span>
                </li>
              ))}
            </ul>
          ) : (
            <p className="py-10 text-center text-sm text-muted-foreground">No member has a stage yet.</p>
          )}
        </section>
      </div> : <Skeleton className="h-[360px] w-full rounded-lg" />}

      <IndustryMembers
        key={industry.slug}
        title={`All ${industry.count.toLocaleString(market.locale)} ${industry.count === 1 ? "stock" : "stocks"}`}
        members={members}
      />
    </div>
  );
}
