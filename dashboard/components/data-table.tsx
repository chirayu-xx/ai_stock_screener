import type { ReactNode } from "react";

import { PlainHeader, SortHeader } from "@/components/screener/sort-header";
import { Table, TableBody, TableCell, TableHeader, TableRow } from "@/components/ui/table";
import { cn } from "@/lib/utils";

export type DataColumn<Row> = {
  id: string;
  label: string;
  title?: string;
  numeric?: boolean;
  /** Its header sorts, by `id`, where the table is given a `sort`. */
  sortable?: boolean;
  defaultDir?: "asc" | "desc";
  /** On the header and every cell of the column. */
  className?: string;
  cell: (row: Row) => ReactNode;
};

/**
 * Every table that is not a list of stocks (that is `ScreenerTable`): rows of industries,
 * sectors, anything named down the first column. The caller says what the columns are; the
 * panel, the pinned first column, the headers, the sort and the hover are here, once.
 * The order is in the URL (`?sort=&dir=`), as the screener's is, and the caller sorts its rows.
 */
export function DataTable<Row>({
  caption,
  columns,
  rows,
  rowKey,
  sort,
  empty,
  className,
}: {
  /** What the table lists, for a screen reader. */
  caption: string;
  /** The first names the row: it is the row's header and stays put when the table scrolls sideways. */
  columns: readonly DataColumn<Row>[];
  rows: readonly Row[];
  rowKey: (row: Row) => string;
  sort?: { by: string; dir: "asc" | "desc"; params: URLSearchParams };
  /** Shown under the headers when there are no rows. */
  empty?: ReactNode;
  className?: string;
}) {
  return (
    <div className="panel overflow-hidden">
      <Table className={className}>
        <caption className="sr-only">{caption}</caption>
        <TableHeader>
          <tr className="border-border">
            {columns.map(({ id, label, title, numeric, sortable, defaultDir, className: own }, index) => {
              const place = cn("px-3", index === 0 && "sticky left-0 z-10 bg-card", own);
              return sort && sortable ? (
                <SortHeader key={id} label={label} title={title} numeric={numeric} column={id} defaultDir={defaultDir}
                  currentSort={sort.by} currentDir={sort.dir} params={sort.params} className={place} />
              ) : (
                <PlainHeader key={id} label={label} title={title} numeric={numeric} className={place} />
              );
            })}
          </tr>
        </TableHeader>
        <TableBody>
          {rows.map((row) => (
            <TableRow key={rowKey(row)} className="group border-border/60 hover:bg-(--control)">
              {columns.map((column, index) =>
                index === 0 ? (
                  <th
                    key={column.id}
                    scope="row"
                    // The hover tint is laid over the card's colour: what scrolls under the pinned name must not show through.
                    className={cn("sticky left-0 z-10 bg-card px-3 py-2 text-left font-medium group-hover:bg-[linear-gradient(var(--control),var(--control))]", column.className)}
                  >
                    {column.cell(row)}
                  </th>
                ) : (
                  <TableCell key={column.id} className={cn("px-3 py-2", column.numeric && "tabular text-right font-mono text-xs", column.className)}>
                    {column.cell(row)}
                  </TableCell>
                ),
              )}
            </TableRow>
          ))}
        </TableBody>
      </Table>
      {rows.length ? null : empty}
    </div>
  );
}
