"use client";

import Link from "next/link";
import { useSearchParams } from "next/navigation";

import { BoardFilter } from "@/components/ipos/board-filter";
import { IpoRow, ListedRow, LiveDot } from "@/components/ipos/ipo-row";
import { IposSkeleton } from "@/components/ipos/ipos-skeleton";
import { useMarket } from "@/components/market-provider";
import { PageTitle } from "@/components/page-title";
import { Reveal } from "@/components/motion";
import { readObject } from "@/lib/browser-objects";
import { formatDateTimeIST } from "@/lib/format";
import type { Ipo } from "@/lib/ipos";
import { BOARDS, boardParam, groupIssues, ipoClock, listQuery, listedColumns, onBoard } from "@/lib/ipos.mjs";
import { marketPath, type Market } from "@/lib/markets";
import { useLiveQuotes } from "@/lib/use-live-quotes";
import { useQueryPage } from "@/lib/use-query-page";

/** Listed issues shown before "Show all": the last two months or so of listings. */
const LISTED_SHOWN = 40;
const NO_ISSUES: Ipo[] = [];

const SECTIONS = [
  { key: "bidding", title: "Bidding now" },
  { key: "upcoming", title: "Upcoming" },
  { key: "awaiting", title: "Awaiting listing" },
] as const;

function Section({
  title,
  count,
  live,
  children,
}: {
  title: string;
  count: number;
  live?: boolean;
  children: React.ReactNode;
}) {
  return (
    <section className="panel overflow-hidden">
      <h2 className="flex items-center gap-2 border-b px-4 py-3 text-base font-semibold tracking-[-0.011em]">
        {live ? <LiveDot /> : null}
        {title}
        <span className="tabular ml-auto font-mono text-xs font-normal text-muted-foreground">{count}</span>
      </h2>
      {children}
    </section>
  );
}

function ListedTable({
  rows,
  market,
  prices,
  tagSme,
}: {
  rows: Ipo[];
  market: Market;
  prices: Map<string, number>;
  tagSme: boolean;
}) {
  const head = "px-3 py-2 text-right font-medium";
  const columns = listedColumns(rows, prices);
  return (
    <div className="overflow-x-auto">
      <table className="w-full border-collapse text-sm">
        <caption className="sr-only">
          Issues listed in the last year: listing-day open and close against the issue price, and the price now
        </caption>
        <thead>
          <tr className="whitespace-nowrap border-b text-[11px] text-muted-foreground">
            <th scope="col" className="px-3 py-2 text-left font-medium">Company</th>
            <th scope="col" className={`${head} hidden sm:table-cell`}>Listed</th>
            <th scope="col" className={`${head} hidden sm:table-cell`}>Issue price</th>
            <th scope="col" className={head}>Listing open</th>
            <th scope="col" className={`${head} hidden md:table-cell`}>Day&rsquo;s close</th>
            {columns.subscribed ? <th scope="col" className={`${head} hidden lg:table-cell`}>Subscribed</th> : null}
            {columns.now ? <th scope="col" className={head}>Now</th> : null}
          </tr>
        </thead>
        <tbody>
          {rows.map((row) => (
            <ListedRow
              key={row.symbol}
              row={row}
              market={market}
              now={prices.get(row.symbol) ?? null}
              columns={columns}
              tagSme={tagSme}
            />
          ))}
        </tbody>
      </table>
    </div>
  );
}

/**
 * NSE's IPOs: what is bidding, what opens next, what has closed and waits to
 * list, and how the last year's issues listed and trade now.
 *
 * Everything is the exchange's own record, stored by the Quarterly filings
 * workflow every quarter of an hour (workers/ipos.py) and read here from one
 * object. The grey-market premium is the one figure that is not: it is shown
 * only when the GMP source is switched on, and labelled unofficial wherever it
 * appears. Nothing on this page is a rating.
 */
export function IposView() {
  const market = useMarket();
  const query = useSearchParams();
  const nse = market.code === "NSE";
  const { data, failed } = useQueryPage<Ipo[]>("ipos", "", async () => {
    if (!nse) return [];
    const object = await readObject<{ rows: Ipo[] }>(market.code, "ipos");
    if (!object) throw new Error("ipos could not be read");
    return object.rows;
  });
  const issues = data ?? NO_ISSUES;
  const { today, closed } = ipoClock(new Date());
  const board = boardParam(query.get("board") ?? undefined);
  const rows = onBoard(issues, board) as Ipo[];
  const groups = groupIssues(rows, today, closed) as Record<"bidding" | "upcoming" | "awaiting" | "listed", Ipo[]>;
  const showAll = query.get("listed") === "all";
  const listed = showAll ? groups.listed : groups.listed.slice(0, LISTED_SHOWN);
  const quoteOf = useLiveQuotes(nse ? market.code : null, listed.map((row) => row.symbol));

  if (market.code !== "NSE") {
    return (
      <div className="space-y-4 px-4 py-5 sm:px-6">
        <h1 className="text-title font-semibold">IPOs</h1>
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">Coming soon</p>
          <p className="mt-1 text-xs text-muted-foreground">IPOs are read from NSE; there is no US source yet.</p>
        </div>
      </div>
    );
  }

  if (!data && failed) {
    return (
      <div className="px-4 py-5 sm:px-6">
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">IPOs could not be read. Reload the page to try again.</p>
        </div>
      </div>
    );
  }
  if (!data) return <IposSkeleton />;

  const counts = Object.fromEntries(BOARDS.map(({ value }) => [value, onBoard(issues, value).length]));
  const base = marketPath(market.slug, "/ipos");
  const prices = new Map(listed.flatMap((row) => {
    const price = quoteOf(row.symbol)?.price;
    return price ? [[row.symbol, price] as const] : [];
  }));
  const live = SECTIONS.filter(({ key }) => groups[key].length);
  const bookTime = groups.bidding.map((row) => row.subscription_as_of).filter(Boolean).sort().at(-1) ?? null;

  return (
    <div className="space-y-4 px-4 py-5 sm:px-6">
      <PageTitle
        title="IPOs"
        info={
          <>
            <p>
              NSE&rsquo;s mainboard and SME issues: what is bidding now, what opens next, what has closed and
              waits to list, and how every issue of the last year listed. Issues on BSE&rsquo;s SME platform
              alone are not here, as NSE does not list them.
            </p>
            <p>
              Subscription is the exchanges&rsquo; combined NSE and BSE book: shares bid for over shares
              reserved, by investor category, refreshed every quarter of an hour while bidding. The book size
              excludes the anchor portion. Listing open is the price the listing day&rsquo;s opening auction
              found; changes are against the issue price.
            </p>
            <p>
              Unlisted price is the issue price plus the grey-market premium a public tracker reports: an
              unofficial price for the shares before they list. No exchange publishes it and it is not a
              forecast.
            </p>
          </>
        }
      />

      {issues.length ? <BoardFilter base={base} current={board} counts={counts} showAll={showAll} /> : null}

      {!issues.length ? (
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">No issues to show yet.</p>
          <p className="mt-1 text-xs text-muted-foreground">
            The list fills on the next run of the Quarterly filings workflow.
          </p>
        </div>
      ) : !rows.length ? (
        <div className="panel px-5 py-10 text-center">
          <p className="text-sm font-medium">
            No {board === "sme" ? "SME" : "mainboard"} issue in the last year.
          </p>
          <Link
            prefetch={false}
            href={`${base}${listQuery("all", showAll)}`}
            className="mt-2 inline-block rounded text-xs font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
          >
            Show every issue
          </Link>
        </div>
      ) : (
        <Reveal className="space-y-4">
          {live.length ? (
            live.map(({ key, title }) => (
              <Section key={key} title={title} count={groups[key].length} live={key === "bidding"}>
                <ul className="divide-y">
                  {groups[key].map((row) => (
                    <li key={row.symbol}>
                      <IpoRow row={row} market={market} today={today} closed={closed} tagSme={board !== "sme"} />
                    </li>
                  ))}
                </ul>
                {key === "bidding" && bookTime ? (
                  <p className="tabular border-t px-4 py-2 text-[11px] text-muted-foreground">
                    Book as at {formatDateTimeIST(bookTime)}
                  </p>
                ) : null}
              </Section>
            ))
          ) : (
            <div className="panel px-5 py-8 text-center">
              <p className="text-sm font-medium">No issue is bidding or announced right now.</p>
            </div>
          )}

          {groups.listed.length ? (
            <Section title="Listed in the last year" count={groups.listed.length}>
              <ListedTable rows={listed} market={market} prices={prices} tagSme={board !== "sme"} />
              {groups.listed.length > listed.length ? (
                <div className="border-t px-4 py-2.5 text-center">
                  <Link
                    prefetch={false}
                    href={`${base}${listQuery(board, true)}`}
                    className="rounded text-xs font-medium underline underline-offset-2 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
                  >
                    Show all {groups.listed.length}
                  </Link>
                </div>
              ) : null}
            </Section>
          ) : null}
        </Reveal>
      )}
    </div>
  );
}
