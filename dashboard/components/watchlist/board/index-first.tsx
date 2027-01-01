"use client";

import { useSearchParams } from "next/navigation";
import { useMemo, useState, type ReactNode } from "react";

import { DataTable, type DataColumn } from "@/components/data-table";
import { PercentChange } from "@/components/percent-change";
import { StockIdentity } from "@/components/stock-identity";
import { WatchlistRowAction } from "@/components/watchlist/watchlist-row-action";
import { BoardChart, BoardHeader, ComparePicker, ListFigure, MiniLines, NewsList, NoteButton, Points, SpanControl, StockSheet, ViewControl } from "@/components/watchlist/board/parts";
import { useBoard, type Board, type BoardItem } from "@/components/watchlist/board/use-board";
import { formatDayMonth, formatMoney } from "@/lib/format";
import type { Watchlist } from "@/lib/types";

/** Stocks named at each end of the movers; the rest are one line between them. */
const ENDS = 4;

/** What moved the list: each stock's share of its change, longest bar first, adding up to the figure above. */
function Movers({ board, onOpen }: { board: Board; onOpen: (symbol: string) => void }) {
  const all = board.contributions;
  const split = all.length > ENDS * 2 + 1;
  const middle = split ? all.slice(ENDS, -ENDS) : [];
  const shown = split ? [...all.slice(0, ENDS), null, ...all.slice(-ENDS)] : all;
  const most = Math.max(...all.map((entry) => Math.abs(entry.points)), 0.01);
  return (
    <ul className="space-y-0.5">
      {shown.map((entry) =>
        entry ? (
          <li key={entry.symbol}>
            <button
              type="button"
              onClick={() => onOpen(entry.symbol)}
              aria-label={`${entry.symbol} moved the list by ${entry.points.toFixed(1)} points`}
              className="grid min-h-9 w-full grid-cols-[6.5rem_1fr_4.5rem] items-center gap-3 rounded-row px-2 text-left hover:bg-(--control) focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring"
            >
              <span className="truncate font-mono text-xs font-semibold">{entry.symbol}</span>
              <span className="grid grid-cols-2" aria-hidden>
                <span className="flex justify-end border-r border-border-strong">
                  {entry.points < 0 ? <span className="h-3 rounded-l-sm bg-negative" style={{ width: `${(-entry.points / most) * 100}%` }} /> : null}
                </span>
                <span className="flex">
                  {entry.points >= 0 ? <span className="h-3 rounded-r-sm bg-positive" style={{ width: `${(entry.points / most) * 100}%` }} /> : null}
                </span>
              </span>
              <Points value={entry.points} className="text-right text-xs" />
            </button>
          </li>
        ) : (
          <li key="middle" className="grid min-h-9 grid-cols-[1fr_4.5rem] items-center gap-3 px-2 text-xs text-muted-foreground">
            {middle.length} others
            <Points value={middle.reduce((sum, row) => sum + row.points, 0)} className="text-right" />
          </li>
        ),
      )}
    </ul>
  );
}

const SORTS: Record<string, (item: BoardItem) => number | string | null> = {
  stock: (item) => item.symbol,
  price: (item) => item.price,
  day: (item) => item.day,
  added: (item) => item.addedOn,
  since: (item) => item.since,
  ahead: (item) => item.ahead,
};

/** The list as an index. Its line and figure lead; what moved it, the news and the stocks follow. */
export function IndexFirst({ list, selector, search, grid }: { list: Watchlist; selector: ReactNode; search: ReactNode; grid: ReactNode }) {
  const board = useBoard(list);
  const params = useSearchParams();
  const [open, setOpen] = useState<string | null>(null);
  const [view, setView] = useState<"own" | "grid">("own");

  const by = params.get("sort") && SORTS[params.get("sort")!] ? params.get("sort")! : "since";
  const dir = params.get("dir") === "asc" ? "asc" : "desc";
  const rows = useMemo(() => {
    const value = SORTS[by];
    return [...board.items].sort((a, b) => {
      const [x, y] = [value(a), value(b)];
      if (x === null || y === null) return x === y ? 0 : x === null ? 1 : -1;
      const order = typeof x === "string" ? x.localeCompare(String(y)) : x - Number(y);
      return dir === "asc" ? order : -order;
    });
  }, [board.items, by, dir]);

  const columns: DataColumn<BoardItem>[] = [
    { id: "stock", label: "Stock", sortable: true, defaultDir: "asc", cell: (item) => <StockIdentity symbol={item.symbol} company={item.company} logoDomain={item.logo} sme={item.row?.is_sme} textClassName="max-w-44" /> },
    { id: "price", label: "Price", numeric: true, sortable: true, cell: (item) => formatMoney(item.price, board.market) },
    { id: "day", label: "1D", numeric: true, sortable: true, cell: (item) => <PercentChange value={item.day} /> },
    { id: "since", label: board.span === "Added" ? "Since added" : board.span, numeric: true, sortable: true, cell: (item) => <PercentChange value={item.since} className="font-semibold" /> },
    { id: "ahead", label: `vs ${board.benchmark ?? "index"}`, numeric: true, sortable: true, cell: (item) => <Points value={item.ahead} /> },
    { id: "trend", label: "Trend", className: "w-36", cell: (item) => <MiniLines item={item} className="h-8 w-28" /> },
    { id: "added", label: "Added", numeric: true, sortable: true, cell: (item) => <span className="text-muted-foreground">{formatDayMonth(item.addedOn)}</span> },
    { id: "note", label: "Note", className: "w-14", cell: (item) => <NoteButton item={item} onOpen={setOpen} /> },
    { id: "remove", label: "Remove", className: "w-16", cell: (item) => <WatchlistRowAction watchlistId={board.list.id} symbol={item.symbol} /> },
  ];

  return (
    <div className="space-y-4 px-4 py-5 sm:px-6">
      <BoardHeader selector={selector} search={search} />

      <section className="panel p-5 sm:p-6" aria-label={`${board.list.name} as an index`}>
        <div className="mb-4 flex flex-wrap items-start justify-between gap-3">
          <ListFigure board={board} />
          <div className="flex flex-wrap items-center gap-2">
            <SpanControl board={board} />
            <ComparePicker board={board} />
          </div>
        </div>
        <BoardChart board={board} height={340} />
      </section>

      <div className="grid gap-4 lg:grid-cols-2">
        <section className="panel p-5 sm:p-6">
          <h2 className="mb-3 text-heading font-semibold">What moved it</h2>
          <Movers board={board} onOpen={setOpen} />
        </section>
        <section className="panel relative min-h-80 overflow-hidden">
          <div className="p-5 sm:p-6 lg:absolute lg:inset-0 lg:overflow-y-auto">
            <h2 className="mb-3 text-heading font-semibold">Dates and news</h2>
            <NewsList board={board} />
          </div>
        </section>
      </div>

      <section className="space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="text-heading font-semibold">Stocks</h2>
          <ViewControl own="Performance" value={view} onChange={setView} />
        </div>
        {view === "own" ? (
          <DataTable className="[&_td]:py-2.5" caption={`Stocks on ${board.list.name}`} columns={columns} rows={rows} rowKey={(item) => item.symbol} sort={{ by, dir, params: new URLSearchParams(params) }} />
        ) : (
          grid
        )}
      </section>
      <StockSheet board={board} symbol={open} onClose={() => setOpen(null)} />
    </div>
  );
}
