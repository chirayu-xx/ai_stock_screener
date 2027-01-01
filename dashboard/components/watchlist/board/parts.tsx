"use client";

import Link from "next/link";
import { useTheme } from "next-themes";
import { useEffect, useMemo, useRef, useState } from "react";
import { toast } from "sonner";
import { BellPlus, BellRing, Check, GitCompareArrows, NotebookPen, Search } from "lucide-react";

import { COLORS, CompareLines, MAX_COMPARE } from "@/components/indices/compare-chart";
import { inList, useWatchlists } from "@/components/watchlist/use-watchlists";
import { marketPath } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";
import { alertProblem, type Mark } from "@/lib/watchlist-news.mjs";
import { saveMark } from "@/lib/watchlist-writes";
import { PanelSheet } from "@/components/panel-sheet";
import { PercentChange } from "@/components/percent-change";
import { SegmentedControl } from "@/components/segmented-control";
import { StockIdentity } from "@/components/stock-identity";
import { Button } from "@/components/ui/button";
import { Input } from "@/components/ui/input";
import { Popover, PopoverContent, PopoverTrigger } from "@/components/ui/popover";
import { Skeleton } from "@/components/ui/skeleton";
import { WatchlistRowAction } from "@/components/watchlist/watchlist-row-action";
import { SPANS, type Board, type BoardItem, type NewsItem, type Span, type Tone } from "@/components/watchlist/board/use-board";
import { MISSING, formatDayMonth, formatMoney, formatNumber } from "@/lib/format";
import { cn } from "@/lib/utils";

const TONES = { positive: "text-positive", negative: "text-negative", caution: "text-caution" };
export const toneClass = (tone: string | null) => (tone ? TONES[tone as NonNullable<Tone>] : "text-foreground");
const FOCUS = "focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

/** A gap to an index, in percentage points: a difference of two percents is not a percent. */
export function Points({ value, className }: { value: number | null; className?: string }) {
  if (value === null) return <span className={cn("tabular text-muted-foreground", className)}>{MISSING}</span>;
  return (
    <span className={cn("tabular", value >= 0 ? "text-positive" : "text-negative", className)}>
      {value > 0 ? "+" : ""}
      {value.toFixed(1)} pts
    </span>
  );
}

export function SpanControl({ board }: { board: Board }) {
  return (
    <SegmentedControl<Span>
      label="Count returns from"
      value={board.span}
      onChange={board.setSpan}
      options={SPANS.map((value) => ({ value, label: value === "Added" ? "Since added" : value }))}
    />
  );
}

/** Children once they have a width: a canvas chart drawn inside a hidden layout keeps its zero. */
function WhenShown({ height, children }: { height: number; children: React.ReactNode }) {
  const box = useRef<HTMLDivElement>(null);
  const [shown, setShown] = useState(false);
  useEffect(() => {
    if (!box.current) return;
    const watch = new ResizeObserver(([entry]) => setShown(entry.contentRect.width > 0));
    watch.observe(box.current);
    return () => watch.disconnect();
  }, []);
  return (
    <div ref={box} style={{ minHeight: height }}>
      {shown ? children : null}
    </div>
  );
}

/** The list as an index, or one of its stocks, with the picked indices and stocks over it. */
export function BoardChart({ board, subject = null, height }: { board: Board; subject?: string | null; height: number }) {
  const item = subject ? board.items.find((entry) => entry.symbol === subject) : null;
  const { index, overlays, pointsOf } = board;
  const line = useMemo(() => (subject ? pointsOf({ name: subject, kind: "stock", slot: 0 }) : index), [subject, index, pointsOf]);
  const members = useMemo(
    () => overlays.filter((entry) => entry.name !== subject).map((entry) => ({ symbol: entry.name, slot: entry.slot, points: pointsOf(entry) })),
    [overlays, subject, pointsOf],
  );
  const from = item?.line[0]?.time ?? index[0]?.time;
  if (board.failed) {
    return (
      <div className="grid place-items-center text-sm text-muted-foreground" style={{ height: height + 24 }}>
        Prices did not load. Reload the page to try again.
      </div>
    );
  }
  if (!board.ready) return <Skeleton className="w-full" style={{ height: height + 24 }} />;
  if (!from || line.length < 2) {
    return (
      <div className="grid place-items-center text-sm text-muted-foreground" style={{ height: height + 24 }}>
        No closes yet since {subject ? "this stock" : "these stocks"} joined. Pick 1M to see the month before.
      </div>
    );
  }
  return (
    <WhenShown height={height + 24}>
      <CompareLines name={subject ?? board.list.name} index={line} members={members} from={from} height={height} />
    </WhenShown>
  );
}

/** Pick the indices, and the list's own stocks, drawn over the chart: one control, one limit. */
export function ComparePicker({ board }: { board: Board }) {
  const [query, setQuery] = useState("");
  const { resolvedTheme } = useTheme();
  const colors = resolvedTheme === "light" ? COLORS.light : COLORS.dark;
  const term = query.trim().toLowerCase();
  const slots = new Map(board.overlays.map((entry) => [entry.name, entry.slot]));
  const full = board.overlays.length >= MAX_COMPARE;

  const indices = board.indices.filter((index) => (term ? index.name.toLowerCase().includes(term) : index.headline !== null || slots.has(index.name)));
  const stocks = board.items.filter((item) => !term || item.symbol.toLowerCase().includes(term) || (item.company ?? "").toLowerCase().includes(term));
  const groups = [
    { title: "Indices", rows: indices.map((index) => ({ name: index.name, sub: index.group, kind: "index" as const, change: board.over(index.name) })) },
    { title: board.list.name, rows: stocks.map((item) => ({ name: item.symbol, sub: item.company ?? null, kind: "stock" as const, change: item.since })) },
  ].filter((group) => group.rows.length);

  return (
    <Popover>
      <PopoverTrigger render={<Button variant="outline" className="gap-2" aria-label="Choose indices and stocks to compare" />}>
        <GitCompareArrows aria-hidden />
        Compare
        <span className="tabular text-muted-foreground">{board.overlays.length}</span>
      </PopoverTrigger>
      <PopoverContent align="end" collisionPadding={12} className="w-80 max-w-[calc(100vw-1.5rem)] gap-0 p-0">
        <label className="relative block border-b border-border p-2.5">
          <span className="sr-only">Search indices and stocks</span>
          <Search aria-hidden className="pointer-events-none absolute top-1/2 left-5 size-4 -translate-y-1/2 text-muted-foreground" />
          <Input type="search" value={query} onChange={(event) => setQuery(event.target.value)} placeholder="Nifty Pharma, SANSERA…" className="pl-9" />
        </label>
        <div className="max-h-80 overflow-y-auto overscroll-contain p-1.5">
          {groups.map((group) => (
            <section key={group.title} aria-label={group.title}>
              <h3 className="px-2 pt-2 pb-1 text-xs font-medium text-muted-foreground">{group.title}</h3>
              <ul>
                {group.rows.map((row) => {
                  const slot = slots.get(row.name);
                  const on = slot !== undefined;
                  return (
                    <li key={row.name}>
                      <button
                        type="button"
                        aria-pressed={on}
                        disabled={!on && full}
                        onClick={() => board.toggle(row.name, row.kind)}
                        className={cn("flex min-h-10 w-full items-center gap-2.5 rounded-row px-2 text-left hover:bg-(--control) disabled:cursor-not-allowed disabled:opacity-50", FOCUS)}
                      >
                        <span
                          aria-hidden
                          className={cn("grid size-4 shrink-0 place-items-center rounded-[4px] text-white", !on && "ring-1 ring-border-strong")}
                          style={on ? { backgroundColor: colors.members[slot] } : undefined}
                        >
                          {on ? <Check className="size-3" /> : null}
                        </span>
                        <span className="min-w-0 flex-1 truncate text-sm">
                          {row.name}
                          {row.kind === "stock" && row.sub ? <span className="ml-1.5 text-xs text-muted-foreground">{row.sub}</span> : null}
                        </span>
                        <PercentChange value={row.change} className="shrink-0 text-xs" />
                      </button>
                    </li>
                  );
                })}
              </ul>
            </section>
          ))}
          {!groups.length ? <p className="px-2 py-8 text-center text-sm text-muted-foreground">Nothing matches “{query}”</p> : null}
        </div>
        <p className="tabular border-t border-border px-3.5 py-2 text-xs text-muted-foreground" aria-live="polite">
          {board.overlays.length} of {MAX_COMPARE} picked
        </p>
      </PopoverContent>
    </Popover>
  );
}

/** The list's change, the page's one large figure, and how far that is from the first index picked. */
export function ListFigure({ board, className }: { board: Board; className?: string }) {
  const { change, benchmark, over, ready } = board;
  const index = benchmark ? over(benchmark) : null;
  if (!ready) return <Skeleton className={cn("h-14 w-56", className)} />;
  return (
    <div className={className}>
      <h2 className="text-sm font-medium text-muted-foreground">{board.list.name}</h2>
      <div className="flex flex-wrap items-baseline gap-x-3">
        <PercentChange value={change} className="text-[2rem] leading-tight font-semibold tracking-[-0.025em]" />
        {benchmark && change !== null && index !== null ? (
          <p className="text-sm">
            <Points value={change - index} className="font-medium" /> <span className="text-muted-foreground">vs {benchmark}</span>
          </p>
        ) : null}
      </div>
    </div>
  );
}

/** A stock's line since it is counted, green or red by where it ends, over the index's in grey. */
export function MiniLines({ item, domain, className }: { item: BoardItem; domain?: [number, number]; className?: string }) {
  const { line, benchmarkLine } = item;
  if (item.reading) return <Skeleton className={className} />;
  if (line.length < 2) return <div className={cn("grid place-items-center text-xs text-muted-foreground", className)}>{line.length ? "Added today" : item.unread ? "Did not load" : "No prices"}</div>;
  const values = [...line, ...benchmarkLine].map((point) => point.value);
  const [low, high] = domain ?? [Math.min(0, ...values), Math.max(0, ...values)];
  const first = Date.parse(line[0].time);
  const width = Date.parse(line.at(-1)!.time) - first || 1;
  const y = (value: number) => 3 + (1 - (value - low) / (high - low || 1)) * 94;
  const path = (points: typeof line) => points.map((point) => `${(((Date.parse(point.time) - first) / width) * 100).toFixed(2)},${y(point.value).toFixed(2)}`).join(" ");
  const stroke = { fill: "none", vectorEffect: "non-scaling-stroke", strokeLinejoin: "round", strokeLinecap: "round" } as const;
  return (
    <svg viewBox="0 0 100 100" preserveAspectRatio="none" aria-hidden className={cn("block overflow-visible", (item.since ?? 0) >= 0 ? "text-positive" : "text-negative", className)}>
      <line x1="0" x2="100" y1={y(0)} y2={y(0)} stroke="var(--border-strong)" strokeDasharray="3 3" vectorEffect="non-scaling-stroke" />
      <polyline points={path(benchmarkLine)} stroke="var(--muted-foreground)" strokeOpacity={0.55} strokeWidth={1.25} {...stroke} />
      <polyline points={path(line)} stroke="currentColor" strokeWidth={1.75} {...stroke} />
    </svg>
  );
}

/** One thing that happened or is due: the day, the stock, the event in its tone, and what it says. */
export function NewsRow({ item, board, named = true }: { item: NewsItem; board: Board; named?: boolean }) {
  const body = (
    <>
      <span className="flex items-baseline gap-2 text-sm">
        {named ? <span className="font-mono text-xs font-semibold">{item.symbol}</span> : null}
        <span className={cn("min-w-0 flex-1 truncate font-medium", toneClass(item.tone))}>{item.label}</span>
        <time dateTime={item.day} className="tabular shrink-0 text-xs text-muted-foreground">
          {item.day === board.today ? "Today" : formatDayMonth(item.day)}
        </time>
      </span>
      {item.text ? <span className="mt-0.5 line-clamp-2 block text-xs leading-relaxed text-muted-foreground">{item.text}</span> : null}
    </>
  );
  const shape = cn("block rounded-row px-2 py-2 transition-colors duration-(--duration-fast) hover:bg-(--control)", FOCUS);
  if (item.href) return <a href={item.href} target="_blank" rel="noreferrer" className={shape}>{body}</a>;
  return <Link href={marketPath(board.market.slug, `/stocks/${encodeURIComponent(item.symbol)}`)} prefetch={false} className={shape}>{body}</Link>;
}

/** Events shown before the reader asks for the rest. */
const NEWS_SHOWN = 5;

export function NewsList({ board, symbol }: { board: Board; symbol?: string }) {
  const [all, setAll] = useState(false);
  const of = (items: NewsItem[]) => (symbol ? items.filter((item) => item.symbol === symbol) : items);
  const due = of(board.upcoming);
  const feed = of(board.feed);
  if (board.newsFailed) return <p className="text-sm text-muted-foreground">News did not load. Reload the page to try again.</p>;
  if (!board.newsReady) return <Skeleton className="h-40 w-full" />;
  return (
    <div className="space-y-4">
      {due.length || !symbol ? (
        <section>
          <h3 className="mb-1 text-xs font-medium text-muted-foreground">Coming up</h3>
          {due.length ? (
            <ul className="-mx-2">{due.map((item) => <li key={item.key}><NewsRow item={item} board={board} named={!symbol} /></li>)}</ul>
          ) : (
            <p className="text-sm text-muted-foreground">No result or call dates announced yet</p>
          )}
        </section>
      ) : null}
      <section>
        <h3 className="mb-1 text-xs font-medium text-muted-foreground">Last 60 days</h3>
        {feed.length ? (
          <ul className="-mx-2">{(all ? feed : feed.slice(0, NEWS_SHOWN)).map((item) => <li key={item.key}><NewsRow item={item} board={board} named={!symbol} /></li>)}</ul>
        ) : (
          <p className="text-sm text-muted-foreground">Nothing filed</p>
        )}
        {!all && feed.length > NEWS_SHOWN ? (
          <Button variant="ghost" size="sm" className="-ml-2 text-muted-foreground" onClick={() => setAll(true)}>
            Show {feed.length - NEWS_SHOWN} more
          </Button>
        ) : null}
      </section>
    </div>
  );
}

/** A figure and its name, in the strip a stock's panel opens with. */
function Tile({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="bg-card px-3 py-2.5">
      <dt className="truncate text-xs text-muted-foreground">{label}</dt>
      <dd className="tabular mt-0.5 text-lead font-semibold">{children}</dd>
    </div>
  );
}

export function StockTiles({ item, board }: { item: BoardItem; board: Board }) {
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-row border border-border bg-border sm:grid-cols-4">
      <Tile label={board.span === "Added" ? `Since ${formatDayMonth(item.addedOn)}` : board.span}><PercentChange value={item.since} /></Tile>
      <Tile label={`vs ${board.benchmark ?? "index"}`}><Points value={item.ahead} /></Tile>
      <Tile label="Stage"><span className={item.row?.stage && /[34]/.test(item.row.stage) ? "text-caution" : undefined}>{item.row?.stage ?? MISSING}</span></Tile>
      <Tile label="RS rating">{item.row?.rs_rating == null ? MISSING : formatNumber(item.row.rs_rating, 0)}</Tile>
    </dl>
  );
}

const NO_MARK: Mark = { note: null, above: null, below: null, hit: null };

/** One alert: saved as the field is left, refused beside the field when the price is already past it. */
function AlertField({ side, value, price, onSave }: { side: "above" | "below"; value: number | null; price: number | null; onSave: (value: number | null) => void }) {
  const [problem, setProblem] = useState<string | null>(null);
  const away = value && price ? (value / price - 1) * 100 : null;
  const label = side === "above" ? "Above" : "Below";
  const leave = (text: string) => {
    const level = text.trim() === "" ? null : Number(text);
    const found = alertProblem(side, level, price);
    setProblem(found);
    if (!found && level !== value) onSave(level);
  };
  return (
    <label className="min-w-0 flex-1">
      <span className="flex justify-between gap-2 text-xs text-muted-foreground">
        {label}
        {away !== null ? <span className="tabular">{Math.abs(away).toFixed(1)}% away</span> : null}
      </span>
      <Input
        // The level as saved: a new one (a save, an alert that fired) starts the field again.
        key={value}
        type="number"
        inputMode="decimal"
        min={0}
        step="any"
        defaultValue={value ?? ""}
        placeholder="None"
        aria-invalid={problem ? true : undefined}
        onBlur={(event) => leave(event.target.value)}
        onKeyDown={(event) => (event.key === "Enter" ? event.currentTarget.blur() : undefined)}
        className="tabular mt-1"
      />
      {problem ? <span role="alert" className="mt-1 block text-xs text-negative">{problem}</span> : null}
    </label>
  );
}

/** A stock's note and price alerts, saved to the account as each field is left. */
export function NoteAndAlerts({ item, board, className }: { item: BoardItem; board: Board; className?: string }) {
  const { edit } = useWatchlists();
  const { id } = board.list;
  const { note, above, below } = item.mark ?? NO_MARK;
  const save = async (change: { note?: string | null; above?: number | null; below?: number | null }) => {
    const result = await saveMark(createClient(), id, item.symbol, change);
    if (!result.ok) return void toast.error(result.error);
    edit(inList(id, (list) => ({ ...list, marks: { ...list.marks, [item.symbol]: { ...(list.marks[item.symbol] ?? NO_MARK), ...change } } })));
  };
  return (
    <div key={item.symbol} className={cn("grid gap-4 sm:grid-cols-2", className)}>
      <label className="block">
        <span className="text-xs text-muted-foreground">Note</span>
        <textarea
          defaultValue={note ?? ""}
          onBlur={(event) => {
            const next = event.target.value.trim() || null;
            if (next !== note) void save({ note: next });
          }}
          maxLength={280}
          rows={3}
          placeholder={`Why I watch ${item.symbol}`}
          className="mt-1 block w-full resize-none rounded-md border border-input bg-card px-3 py-2 text-base outline-none placeholder:text-muted-foreground hover:border-border-strong focus-visible:border-ring focus-visible:ring-3 focus-visible:ring-ring/50 md:text-sm"
        />
      </label>
      <div>
        <p className="text-xs text-muted-foreground">Price alert{item.price ? ` · now ${formatMoney(item.price, board.market)}` : ""}</p>
        <div className="mt-2 flex gap-3">
          <AlertField side="above" value={above} price={item.price} onSave={(level) => void save({ above: level })} />
          <AlertField side="below" value={below} price={item.price} onSave={(level) => void save({ below: level })} />
        </div>
      </div>
    </div>
  );
}

/** Opens a stock's panel; filled in once it holds a note or an alert, so a glance down the list finds them. */
export function NoteButton({ item, onOpen }: { item: BoardItem; onOpen: (symbol: string) => void }) {
  const note = item.mark?.note;
  const alert = Boolean(item.mark?.above || item.mark?.below);
  const Icon = alert ? BellRing : note ? NotebookPen : BellPlus;
  const label = alert || note ? `Note and alerts for ${item.symbol}` : `Add a note or alert for ${item.symbol}`;
  return (
    <Button
      variant="ghost"
      size="icon"
      className={cn("size-9 rounded-full", alert || note ? "text-foreground" : "text-muted-foreground")}
      aria-label={label}
      title={note || label}
      onClick={() => onOpen(item.symbol)}
    >
      <Icon aria-hidden />
    </Button>
  );
}

/** A stock in full, over the page: its chart against the picks, note, alerts and news. */
export function StockSheet({ board, symbol, onClose }: { board: Board; symbol: string | null; onClose: () => void }) {
  const item = board.items.find((entry) => entry.symbol === symbol);
  return (
    <PanelSheet
      open={Boolean(item)}
      onOpenChange={(open) => (open ? undefined : onClose())}
      title={item?.symbol ?? ""}
      aside={item ? <span className="tabular text-sm">{formatMoney(item.price, board.market)} <PercentChange value={item.day} /></span> : null}
      actions={
        item ? (
          <>
            <WatchlistRowAction watchlistId={board.list.id} symbol={item.symbol} />
            <Button nativeButton={false} render={<Link href={marketPath(board.market.slug, `/stocks/${encodeURIComponent(item.symbol)}`)} prefetch={false} />}>Open stock page</Button>
          </>
        ) : null
      }
    >
      {item ? (
        <div className="space-y-5 py-4">
          <StockIdentity symbol={item.symbol} company={item.company} logoDomain={item.logo} link={false} emphasis="company" />
          <BoardChart board={board} subject={item.symbol} height={200} />
          <StockTiles item={item} board={board} />
          <NoteAndAlerts item={item} board={board} className="sm:grid-cols-1" />
          <NewsList board={board} symbol={item.symbol} />
        </div>
      ) : null}
    </PanelSheet>
  );
}

/** The lists and the add button, over every layout. */
export function BoardHeader({ selector, search, children }: { selector: React.ReactNode; search: React.ReactNode; children?: React.ReactNode }) {
  return (
    <header className="flex flex-wrap items-center gap-x-3 gap-y-2">
      <h1 className="sr-only">Watchlists</h1>
      <div className="min-w-0 flex-1">{selector}</div>
      {search}
      {children ? <div className="w-full sm:order-none sm:w-auto">{children}</div> : null}
    </header>
  );
}

/** The layout's own view of the list, or the screener's grid with every column. */
export function ViewControl({ own, value, onChange }: { own: string; value: "own" | "grid"; onChange: (value: "own" | "grid") => void }) {
  return (
    <SegmentedControl label="View" value={value} onChange={onChange} options={[{ value: "own", label: own }, { value: "grid", label: "All columns" }]} />
  );
}
