import { Skeleton } from "@/components/ui/skeleton";
import { PanelSkeleton, RingSkeleton } from "@/components/skeletons";

/**
 * The stock page before its first read lands (components/stock/stock-page.tsx); a later
 * visit draws the copy kept from the last one instead.
 *
 * Each block mirrors the page it stands in for -- the hero panel with its
 * identity row, price and 300px chart, the tab strip, then the Overview's
 * score column beside factor blocks and waterfall -- so nothing re-flows when
 * the data lands. Keep it in step with stock-view.tsx.
 */
export function StockSkeleton() {
  return (
    <div className="space-y-4 px-4 py-5 sm:px-6" aria-busy="true" aria-live="polite">
      <span className="sr-only">Loading stock…</span>

      <div className="panel p-5 sm:p-6">
        <Skeleton className="h-3 w-28" />
        <div className="mt-3 flex items-center gap-3">
          <Skeleton className="size-14 shrink-0 rounded-xl" />
          <div className="flex min-w-0 flex-wrap items-center gap-3">
            <Skeleton className="h-8 w-28" />
            <Skeleton className="h-6 w-48" />
            <Skeleton className="h-6 w-20 rounded-full" />
          </div>
          <Skeleton className="ml-auto h-8 w-20 shrink-0 self-start rounded-full" />
        </div>
        <Skeleton className="mt-2 h-3 w-80 max-w-full" />

        <Skeleton className="mt-5 h-10 w-56" />

        <div className="mt-4">
          <Skeleton className="h-8 w-32" />
          <ChartSkeleton />
        </div>
      </div>

      <div className="flex justify-center sm:justify-start">
        <Skeleton className="h-10 w-80 max-w-full rounded-full" />
      </div>

      <OverviewSkeleton />
    </div>
  );
}

/** The price chart's range buttons and plot, until its series is in. */
export function ChartSkeleton() {
  return (
    <div className="mt-4 space-y-3">
      <Skeleton className="h-8 w-64 max-w-full rounded-full" />
      <Skeleton className="h-[300px] w-full rounded-row" />
    </div>
  );
}

/** The Overview tab, until the company's record is in. */
export function OverviewSkeleton() {
  return (
    <div className="grid gap-4 lg:grid-cols-[minmax(0,20rem)_minmax(0,1fr)]">
      <RingSkeleton />
      <div className="space-y-4">
        <PanelSkeleton lines={3} />
        <PanelSkeleton lines={2} />
      </div>
    </div>
  );
}
