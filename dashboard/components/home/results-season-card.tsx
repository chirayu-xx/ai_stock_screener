import Link from "next/link";

import { Bar } from "@/components/home/bar";
import { HomeCard, LoadError } from "@/components/home/home-card";
import { QuickWatch } from "@/components/home/quick-watch";
import { StockIdentity } from "@/components/stock-identity";
import { formatDate, formatInteger, formatPercent } from "@/lib/format";
import { marketToday } from "@/lib/home.mjs";
import { barScale } from "@/lib/home.mjs";
import type { LinedUp, ResultsSeason, SeasonMover } from "@/lib/home-data";
import { marketPath, type Market } from "@/lib/markets";
import { cn } from "@/lib/utils";

const BAR_CAP = 300;
/** Fewer profit movers than this are not listed. */
const MIN_ROWS = 3;

function Movers({ title, rows, scale }: { title: string; rows: SeasonMover[]; scale: number }) {
  if (!rows.length) return null;
  return (
    <div>
      <h3 className="pb-1 text-xs font-medium uppercase tracking-wider text-muted-foreground">{title}</h3>
      <ul className="divide-y divide-border">
        {rows.map((row) => (
          <li key={row.symbol} className="py-2">
            <div className="flex items-center gap-3">
              <StockIdentity symbol={row.symbol} company={row.company} className="min-w-0 flex-1" />
              <span className={cn("tabular shrink-0 font-mono text-xs", row.change >= 0 ? "text-positive" : "text-negative")}>
                {row.loss ? "turned to loss" : formatPercent(row.change, 0, true)}
              </span>
              <QuickWatch symbol={row.symbol} />
            </div>
            <Bar value={row.loss ? scale : row.change} scale={scale} tone={row.change >= 0 ? "positive" : "negative"} className="mt-1.5 h-1" />
          </li>
        ))}
      </ul>
    </div>
  );
}

/**
 * Results in one card: how many companies reported on the latest results day with the
 * largest year-on-year profit rises and falls (the Results page's stored filings), then the
 * companies due in the next seven days. Either half shows alone when the other is empty.
 * Full width, it lays its parts side by side (a container query), so it is one band of
 * columns rather than a short card beside tall ones.
 */
export function ResultsSeasonCard({
  market,
  season,
  lined,
  failed,
}: {
  market: Market;
  season: ResultsSeason | null;
  lined: LinedUp | null;
  failed: { reported: boolean; due: boolean };
}) {
  const today = marketToday(market);
  const missing = failed.reported && failed.due ? "Results" : failed.reported ? "Reported results" : failed.due ? "Upcoming results" : null;
  if (!season && !lined) return missing ? <HomeCard title="Results"><LoadError what={missing} /></HomeCard> : null;
  // One outlier rate (a tiny base) must not flatten the rest: bars cap at 300%,
  // and a company that fell into loss has no rate, so its bar is full.
  const movers = season ? [...season.rises, ...season.falls] : [];
  const scale = Math.min(BAR_CAP, barScale(movers.filter((row) => !row.loss).map((row) => row.change)));

  return (
    <HomeCard title="Results" note={season ? (season.day === today ? "today" : formatDate(season.day)) : "next 7 days"}>
      <div className="@container">
        <div className="grid gap-x-8 gap-y-4 @3xl:auto-cols-fr @3xl:grid-flow-col">
          <div className="flex flex-col">
            <dl className="grid grid-cols-2 gap-3">
              {season ? (
                <div>
                  <dd className="tabular numeral text-2xl font-semibold">{formatInteger(season.count)}</dd>
                  <dt className="text-xs text-muted-foreground">reported {season.day === today ? "today" : formatDate(season.day)}</dt>
                </div>
              ) : null}
              {lined ? (
                <div>
                  <dd className="tabular numeral text-2xl font-semibold">{formatInteger(lined.count)}</dd>
                  <dt className="text-xs text-muted-foreground">due this week</dt>
                </div>
              ) : null}
            </dl>
            <Link prefetch={false}
              href={marketPath(market.slug, "/results")}
              className="mt-3 self-start rounded text-xs font-medium text-muted-foreground hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring @3xl:mt-auto"
            >
              All results
            </Link>
          </div>
          {season && movers.length >= MIN_ROWS ? (
            <>
              <Movers title="Biggest profit rises" rows={season.rises} scale={scale} />
              <Movers title="Biggest profit falls" rows={season.falls} scale={scale} />
            </>
          ) : null}
          {lined?.next.length ? (
            <div>
              <h3 className="pb-1 text-xs font-medium uppercase tracking-wider text-muted-foreground">Due next</h3>
              <ul className="divide-y divide-border">
                {lined.next.map((row) => (
                  <li key={row.symbol} className="flex items-center gap-3 py-2">
                    <StockIdentity symbol={row.symbol} className="min-w-0 flex-1" />
                    <span className="tabular shrink-0 text-xs text-muted-foreground">{formatDate(row.event_date)}</span>
                  </li>
                ))}
              </ul>
            </div>
          ) : null}
        </div>
      </div>
      {missing ? <LoadError what={missing} className="mt-3" /> : null}
    </HomeCard>
  );
}
