"use client";

import { useMemo, type ReactNode } from "react";
import { useSearchParams } from "next/navigation";

import { StockLink } from "@/components/screener/stock-link";
import { Money } from "@/components/money";
import { publicText } from "@/lib/ratings.mjs";
import { useMarket, useShowRatings } from "@/components/market-provider";
import { EntryBadge } from "@/components/entry-badge";
import { TickFlash } from "@/components/tick-flash";
import {
  CappedChip,
  CoverageCell,
  RedFlagChip,
  TranscriptChip,
} from "@/components/evidence-chips";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { cn } from "@/lib/utils";
import { useStrictBlend, type StrictBlend } from "@/lib/strict-blend-reads";
import { isBlend, strictText } from "@/lib/strict-blend.mjs";
import { aheadOf, driversText, parseWeights, scoreDrivers } from "@/lib/custom-score.mjs";
import { dcfStatus } from "@/lib/labels";
import { visibleColumns, type ColumnId } from "@/lib/columns";
import {
  formatDate,
  formatNumber,
  formatPercent,
  formatScore,
  ratingToken,
  MISSING,
} from "@/lib/format";
import { liveOverlay, quoteTime, ratioOverlay } from "@/lib/live-quotes.mjs";
import type { Market } from "@/lib/markets";
import { stageAge } from "@/lib/stage-age.mjs";
import { STAGES, type SnapshotRow } from "@/lib/types";
import { useLiveQuotes, useNow, type LiveQuote } from "@/lib/use-live-quotes";

/*
 * The grid's rows, rendered in the browser from the rows themselves.
 *
 * Rendered on the server, every cell of every row travelled as markup: a sort
 * or page change sent ~190 KB compressed (~620 KB decoded) of class names,
 * tooltip copy and wrapper elements, repeated a hundred times, for what is
 * ~25 KB of data compressed. As a client component the RSC payload carries the
 * row objects and the cell code is downloaded once with the bundle, so each
 * change of sort, page or filter moves only data. The first paint is still
 * server-rendered HTML -- client components are rendered on the server too.
 *
 * Everything here must therefore be serializable from the page: the rows, the
 * hidden-column ids, and already-rendered action cells. No functions.
 */

/**
 * Signed change cell. Sign is carried by an explicit +/- and by position, so
 * colour is reinforcement rather than the only signal.
 *
 * `decimals` exists for the 1D column: a single session's move is usually
 * inside a percent, so one decimal rounds most of the column to the same two
 * or three values and destroys the ordering the reader is scanning for. It
 * also keeps the grid's 1D figure identical to the stock page's 1D tile.
 */
function ChangeCell({
  value,
  decimals = 1,
  title,
}: {
  value: number | null;
  decimals?: number;
  title?: string;
}) {
  if (value === null || value === undefined) {
    return (
      <span className="text-muted-foreground" title={title}>
        {MISSING}
      </span>
    );
  }
  return (
    <span
      title={title}
      className={cn(
        "tabular",
        value > 0 ? "text-positive" : value < 0 ? "text-negative" : "",
      )}
    >
      {formatPercent(value, decimals, true)}
    </span>
  );
}

/**
 * A 4px rule under the decision score showing where it sits on 0-100.
 *
 * A column of bare four-character numbers gives the eye nothing to grab: to
 * compare two rows you have to actually read and subtract them. The rule turns
 * the same value into a length, which is pre-attentive -- an outlier is
 * visible while scrolling rather than only on inspection. It carries no
 * information the number does not already carry, so it is decoration in the
 * strict sense, but it is decoration that makes the column scannable.
 *
 * Coloured by rating band so it agrees with the rating badge.
 */
function ScoreMeter({
  score,
  rating,
}: {
  score: number | null;
  rating: string | null | undefined;
}) {
  // No rating (a viewer without access) means no band to colour by: no track.
  if (score === null || score === undefined || !rating?.trim()) return null;
  const pct = Math.max(0, Math.min(100, score));
  const token = ratingToken(rating);
  return (
    <span
      className="mt-1 block h-1 w-full overflow-hidden rounded-[1px] bg-muted"
      aria-hidden
    >
      <span
        className="block h-full rounded-[1px] transition-[width] duration-(--duration-slow) ease-(--ease-entrance)"
        style={{
          width: `${pct}%`,
          // HOLD's fill is the ramp's palest step, a swatch colour that all
          // but vanishes on the muted track; its edge tone is the same band.
          background: `var(--rating-${token}${token === "hold" ? "-edge" : ""})`,
        }}
      />
    </span>
  );
}

/** True when the row's gates imply a ceiling below its published score. */
function scoreWasReduced(row: SnapshotRow): boolean {
  const published = row.final_score ?? row.evidence_score;
  const ceiling = row.decision_score;
  return (
    published !== null && ceiling !== null && Math.abs(published - ceiling) > 0.05
  );
}

/**
 * The published score, uncapped. One number per row.
 *
 * A row whose evidence scores 99.8 reads 99.8. Publishing the 70.0 ceiling
 * instead destroyed the most useful number on the row and made every capped
 * candidate look identical.
 *
 * The ceiling used to be annotated beside the score as `⌐70.0`. It is now in
 * the tooltip only. Rendered inline it read as a second, worse score competing
 * with the headline figure -- the reader has no reason to know that one of the
 * two numbers is a policy artefact and the other is the evidence, so the cell
 * asked a question instead of answering one.
 *
 * The *rating* is still gated, and the `EntryBadge` in the next column carries
 * that: a gated row reads `WAIT · below 200DMA` rather than `HOLD`, which is a
 * statement about timing and so does not compete with the score for the same
 * meaning.
 */
function ScoreCell({ row }: { row: SnapshotRow }) {
  const published = row.final_score ?? row.evidence_score;
  const ceiling = row.decision_score;
  // The cap is a rating ceiling, so its tooltip is admin-only too.
  const capped = useShowRatings() && scoreWasReduced(row);

  if (!capped) {
    return (
      <span className="inline-block w-[3.25rem] align-middle">
        <span className="tabular font-mono text-sm font-semibold">
          {formatScore(published)}
        </span>
        <ScoreMeter score={published} rating={row.rating} />
      </span>
    );
  }

  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <span className="inline-block w-[3.25rem] cursor-help align-middle" />
        }
      >
        <span className="tabular font-mono text-sm font-semibold">
          {formatScore(published)}
        </span>
        <ScoreMeter score={published} rating={row.rating} />
      </TooltipTrigger>
      <TooltipContent className="max-w-72">
        <p className="font-medium">Rating limited by a policy gate</p>
        <p className="text-xs opacity-90">
          Evidence scored {formatScore(published)}. Policy gates cap the rating
          at {row.policy_eligible_rating ?? "a lower band"} (ceiling{" "}
          {formatScore(ceiling)}); the score itself is published in full.
        </p>
        {row.decision_cap_reason || row.rating_cap_reason ? (
          <p className="mt-1 text-xs opacity-90">
            {row.decision_cap_reason || row.rating_cap_reason}
          </p>
        ) : null}
      </TooltipContent>
    </Tooltip>
  );
}

/**
 * A factor percentile, shown as a rank within the cross-section.
 *
 * Rendered as "P72" rather than a bare 72 because these are percentiles, not
 * scores on the same 0-100 scale as Decision. Conflating the two would invite
 * reading a quality percentile as if it were a rating band.
 */
function PercentileCell({ value }: { value: number | null }) {
  if (value === null || value === undefined) {
    return <span className="text-muted-foreground">{MISSING}</span>;
  }
  return (
    <span
      title={aheadOf(value) ?? undefined}
      // relative: the sr-only text is absolutely placed, and without a positioned
      // parent inside the grid's scroller it widens the page (phones zoom out).
      className={cn(
        "relative tabular font-mono text-xs",
        value >= 70 ? "text-positive" : value < 30 ? "text-negative" : "",
      )}
    >
      {Math.round(value)}
      <span className="sr-only">, {aheadOf(value)}</span>
    </span>
  );
}

/**
 * The viewer's own score, with what made it: a thin bar split by each
 * measure's part of the blend (the mix read off this row), named in the tooltip.
 */
function CustomScoreCell({ row, weights, strict }: { row: SnapshotRow } & Pick<LiveContext, "weights" | "strict">) {
  const score = row.custom_score ?? null;
  const ranked = strict?.rows.get(row.symbol);
  if (strict && ranked) return <span title={strictText(ranked, strict.weights)}>{formatScore(score)}</span>;
  if (score === null || !weights) {
    return (
      <span className="text-muted-foreground" title="Not enough data on the measures you chose.">
        {MISSING}
      </span>
    );
  }
  const drivers = scoreDrivers(row as unknown as Record<string, unknown>, weights);
  const title = [driversText(drivers), `${Math.round(score)} of 100 on your mix.`].filter(Boolean).join(" ");
  return (
    <span className="inline-flex flex-col items-end gap-1" title={title}>
      <span>{formatScore(score)}</span>
      <span className="flex h-1 w-12 gap-px overflow-hidden rounded-full bg-muted" aria-hidden>
        {drivers.map((entry, at) => (
          <span
            key={entry.key}
            className={cn("h-full", ["bg-primary", "bg-primary/70", "bg-primary/45", "bg-primary/30", "bg-primary/20"][at] ?? "bg-primary/15")}
            style={{ flexGrow: entry.part, flexBasis: 0 }}
          />
        ))}
      </span>
    </span>
  );
}

function DcfCell({ row }: { row: SnapshotRow }) {
  const showRatings = useShowRatings();
  if (row.dcf_status && row.dcf_base_case_upside !== null) {
    return <ChangeCell value={(row.dcf_base_case_upside ?? 0) * 100} />;
  }
  return (
    <Tooltip>
      <TooltipTrigger
        render={<span className="cursor-help text-muted-foreground" />}
      >
        {MISSING}
      </TooltipTrigger>
      <TooltipContent className="max-w-72">
        <p className="font-medium">{dcfStatus(row.dcf_status).label}</p>
        <p className="text-xs opacity-90">
          {publicText(showRatings, dcfStatus(row.dcf_status).meaning) ||
            "No usable DCF result. Treated as neutral evidence, not as a negative signal."}
        </p>
      </TooltipContent>
    </Tooltip>
  );
}

function LiquidityCell({ row }: { row: SnapshotRow }) {
  if (!row.liquidity_grade) {
    return <span className="text-xs text-muted-foreground">{MISSING}</span>;
  }
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <span
            className={cn(
              "tabular cursor-help font-mono text-xs",
              row.portfolio_actionable ? "text-foreground" : "text-caution",
            )}
          />
        }
      >
        {row.liquidity_grade}
      </TooltipTrigger>
      <TooltipContent className="max-w-64">
        <p className="text-xs">
          {row.portfolio_actionable
            ? "The configured target position is executable at the assumed participation rate."
            : "Not executable at the configured target position. This does not change the score or rating."}
        </p>
        <p className="mt-1 text-xs opacity-80">
          20-day median turnover{" "}
          <Money value={row.median_turnover_20d_inr} compact />
        </p>
      </TooltipContent>
    </Tooltip>
  );
}

const STAGE_TONE: Record<string, string> = {
  positive: "text-positive",
  negative: "text-negative",
  caution: "text-caution",
  neutral: "text-foreground",
  muted: "text-muted-foreground",
};

/**
 * Stage and days since it entered Stage 2, e.g. `S2 50d`.
 *
 * The number is days since this advance first reached the full Stage 2 stack,
 * the same figure the stock page shows as "Entered Stage 2". Deliberately not
 * `days_in_stage`, which counts only the current *label*: a pullback under the
 * 50-day average flips Stage 2 to S2 Candidate and restarts it, so a months-old
 * advance read `S2 0d` the day it recovered. All three figures are in the
 * tooltip. See `stageAge`.
 *
 * Deliberately not a pill. The Rating column's `EntryBadge` already speaks in
 * WAIT/BUY chips, and a second chip vocabulary one column over would read as
 * a competing verdict. This is an observation -- which side of which average
 * the price is on, and since when -- so it is set as plain coloured text, with
 * the entry reading and the advance's age in the tooltip.
 */
function StageCell({ row }: { row: SnapshotRow }) {
  const stage = STAGES.find((item) => item.value === row.stage);
  const age = stageAge(row);
  if (!stage) {
    return <span className="text-xs text-muted-foreground">{MISSING}</span>;
  }
  return (
    <Tooltip>
      <TooltipTrigger
        render={
          <span className="inline-flex cursor-help items-baseline gap-1 whitespace-nowrap" />
        }
      >
        <span
          className={cn(
            "font-mono text-xs font-semibold",
            STAGE_TONE[stage.tone],
          )}
        >
          {stage.short}
        </span>
        {age ? (
          <span className="tabular font-mono text-[11px] text-muted-foreground">
            {age.censored ? "≥" : ""}
            {age.days}d
          </span>
        ) : null}
      </TooltipTrigger>
      <TooltipContent className="max-w-72">
        <p className="font-medium">{stage.value}</p>
        <p className="text-xs opacity-90">{stage.meaning}</p>
        <ul className="mt-1 space-y-0.5 text-xs opacity-90">
          {age?.basis === "stage2" ? (
            <li>
              Entered Stage 2 on {formatDate(row.stage2_entry_date)}
              {age.censored ? ", at the latest" : ""}.
            </li>
          ) : null}
          {row.advance_age_days !== null && row.advance_age_days !== undefined ? (
            <li>
              Advance running {row.advance_age_days} days (Stage 2 and its
              pullbacks, unbroken).
            </li>
          ) : null}
          {row.days_in_stage !== null && row.days_in_stage !== undefined ? (
            <li>
              On the {stage.value} label itself for {row.days_in_stage} days.
            </li>
          ) : null}
          {row.price_to_ma150_pct !== null &&
          row.price_to_ma150_pct !== undefined ? (
            <li>
              {formatPercent(row.price_to_ma150_pct, 1, true)} versus the
              150-day average.
            </li>
          ) : null}
        </ul>
        {row.entry_state ? (
          <p className="mt-1 text-xs font-medium">{row.entry_state}</p>
        ) : null}
      </TooltipContent>
    </Tooltip>
  );
}

/**
 * RS rating with its one-month change. A change inside five points is left
 * unmarked: percentile ranks jitter by that much between ordinary sessions.
 */
function RsCell({ row }: { row: SnapshotRow }) {
  const rating = row.rs_rating;
  if (rating === null || rating === undefined) {
    return <span className="text-muted-foreground">{MISSING}</span>;
  }
  const change = row.rs_rating_change_1m;
  const moved =
    change !== null && change !== undefined && Math.abs(change) >= 5;
  return (
    <span className="inline-flex items-baseline justify-end gap-1 whitespace-nowrap">
      <span
        className={cn(
          "tabular font-mono text-xs",
          rating >= 80 ? "text-positive" : rating < 30 ? "text-negative" : "",
        )}
      >
        {Math.round(rating)}
      </span>
      {moved ? (
        <span
          className={cn(
            "tabular font-mono text-[10px]",
            change > 0 ? "text-positive" : "text-negative",
          )}
        >
          {change > 0 ? "↑" : "↓"}
          {Math.abs(Math.round(change))}
        </span>
      ) : null}
    </span>
  );
}

/**
 * Cell renderers, keyed by the same ids the registry uses.
 *
 * Split from `lib/columns.ts` only because that file has to stay JSX-free to be
 * importable by the server-side query builder. Keeping the keys identical is
 * what ties a column's metadata to its rendering; TypeScript enforces that this
 * record is exhaustive, so a registry entry cannot ship without a cell.
 */
/**
 * What a live cell says on hover: when the quote is from, and that it is not
 * the close the model scored.
 */
function liveTitle(quote: LiveQuote, market: Market, now: number): string {
  const time = quoteTime(quote.traded_at, market.timezone, market.locale, now);
  return `Live, last trade ${time} ${market.timezoneLabel}. Rank and rating use the last close.`;
}

/** What the Price and 1D cells need beyond the row. */
type LiveContext = {
  quote: LiveQuote | null;
  /** The quote whose P/E and market cap to show (see `ratioOverlay`). */
  ratios: LiveQuote | null;
  market: Market;
  now: number;
  /** The viewer's mix, read off the URL once for the whole grid rather than per cell. */
  weights: Record<string, number> | null;
  /** The stricter Cupel's Blend, while the grid is ranked by it (an admin's). */
  strict: StrictBlend | null;
};

/**
 * Every cell's renderer. `live.quote` is today's quote when one is newer than
 * the row's bar (see `liveOverlay`); only Price and 1D read it. Market cap
 * and P/E read `live.ratios`.
 */
const CELLS: Record<ColumnId, (row: SnapshotRow, live: LiveContext) => ReactNode> = {
  rank: (row) => row.investment_rank ?? MISSING,
  stock: (row) => <StockLink row={row} />,
  custom: (row, live) => <CustomScoreCell row={row} weights={live.weights} strict={live.strict} />,
  score: (row) => <ScoreCell row={row} />,
  quality: (row) => <PercentileCell value={row.quality_percentile} />,
  momentum: (row) => <PercentileCell value={row.momentum_percentile} />,
  growth: (row) => <PercentileCell value={row.growth_percentile} />,
  value: (row) => <PercentileCell value={row.value_percentile} />,
  steadiness: (row) => <PercentileCell value={row.risk_percentile} />,
  fundamental: (row) => formatScore(row.fundamental_score),
  technical: (row) => formatScore(row.technical_score),
  rating: (row) => <EntryBadge row={row} />,
  stage: (row) => <StageCell row={row} />,
  rs: (row) => <RsCell row={row} />,
  coverage: (row) => (
    <CoverageCell
      fundamental={row.fundamental_coverage}
      technical={row.technical_coverage}
    />
  ),
  dcf: (row) => <DcfCell row={row} />,
  evidence: (row) => (
    <span className="flex items-center gap-1.5">
      <TranscriptChip
        status={row.transcript_status}
        eligible={row.transcript_scoring_eligible}
        guidance={row.transcript_guidance}
      />
      <RedFlagChip
        status={row.red_flag_status}
        severity={row.red_flag_severity}
        wouldChange={row.shadow_red_flag_would_change}
      />
      <CappedChip
        capped={row.rating_capped}
        reason={row.rating_cap_reason ?? row.decision_cap_reason}
        enforced={scoreWasReduced(row)}
      />
    </span>
  ),
  price: (row, { quote, market, now }) =>
    quote ? (
      <TickFlash tick={quote.tick}>
        <span title={liveTitle(quote, market, now)}>
          <Money value={quote.price} list />
        </span>
      </TickFlash>
    ) : (
      <Money value={row.current_price} list />
    ),
  change1d: (row, { quote, market, now }) =>
    quote ? (
      <ChangeCell value={quote.change_pct} decimals={2} title={liveTitle(quote, market, now)} />
    ) : (
      <ChangeCell value={row.pct_change_1d} decimals={2} />
    ),
  change1m: (row) => <ChangeCell value={row.pct_change_1m} />,
  marketCap: (row, { ratios }) => <Money value={ratios?.market_cap ?? row.market_cap} compact />,
  pe: (row, { ratios }) => formatNumber(ratios?.pe_ratio ?? row.pe_ratio, 1),
  liq: (row) => <LiquidityCell row={row} />,
};

const LIVE_COLUMNS = new Set<ColumnId>(["price", "change1d", "marketCap", "pe"]);

/** The body of the grid: one row per stock, cells from `CELLS`. */
export function ScreenerRows({
  rows,
  hiddenColumns,
  factorModel,
  actions,
}: {
  rows: SnapshotRow[];
  hiddenColumns: ColumnId[];
  factorModel: boolean;
  /** Pre-rendered trailing cells by symbol, when the table has a row action. */
  actions?: Record<string, ReactNode>;
}) {
  const columns = visibleColumns(hiddenColumns, factorModel, rows.some((row) => "custom_score" in row));
  const market = useMarket();
  // Only when a live column is on screen: a grid with Price, 1D, market cap
  // and P/E hidden asks for nothing. Sorting stays on the close's figures.
  const wantsLive = columns.some((column) => LIVE_COLUMNS.has(column.id));
  const liveQuote = useLiveQuotes(
    wantsLive ? market.code : null,
    rows.map((row) => row.symbol),
  );
  // Only decides whether a tooltip shows the date, so a coarse clock will do.
  const now = useNow(5 * 60_000);
  const mix = useSearchParams().get("w");
  const weights = useMemo(() => parseWeights(mix), [mix]);
  const blend = useStrictBlend();
  const strict = weights && isBlend(weights) ? blend : null;

  return (
    /* data-match feeds the filter box's instant pass (see FilterBar): the
       same symbol/company text the server's ilike matches on. */
    <tbody data-screener-rows>
      {rows.map((row) => {
        const live = {
          quote: liveOverlay(liveQuote(row.symbol), row.price_bar_as_of),
          ratios: ratioOverlay(liveQuote(row.symbol), row.price_bar_as_of),
          market,
          now,
          weights,
          strict,
        };
        return (
          <tr
            key={row.symbol}
            data-match={`${row.symbol} ${row.company ?? ""}`.toLowerCase()}
            className={cn(
              "group border-t transition-colors duration-(--duration-fast) ease-(--ease-standard)",
              // focus-within, not just hover: keyboard traversal down the
              // grid highlights the same band the mouse would.
              "hover:bg-muted/40 focus-within:bg-muted/40",
            )}
          >
            {columns.map((column) => (
              <td
                key={column.id}
                className={cn("grid-cell", column.cellClassName)}
              >
                {CELLS[column.id](row, live)}
              </td>
            ))}
            {actions ? (
              <td className="grid-cell sticky-col-right text-right">
                {actions[row.symbol]}
              </td>
            ) : null}
          </tr>
        );
      })}
    </tbody>
  );
}
