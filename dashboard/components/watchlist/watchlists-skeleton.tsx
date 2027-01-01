import { Skeleton } from "@/components/ui/skeleton";

/** The page's shape while the lists are read: the tabs, the chart's panel, the two cards under it. */
export function WatchlistsSkeleton() {
  return (
    <div className="space-y-4 px-4 py-5 sm:px-6" aria-busy="true">
      <div className="flex justify-between gap-3">
        <Skeleton className="h-8 w-56" />
        <Skeleton className="h-9 w-12 sm:w-56" />
      </div>
      <Skeleton className="h-[30rem] w-full rounded-panel" />
      <div className="grid gap-4 lg:grid-cols-2">
        <Skeleton className="h-80 w-full rounded-panel" />
        <Skeleton className="h-80 w-full rounded-panel" />
      </div>
    </div>
  );
}
