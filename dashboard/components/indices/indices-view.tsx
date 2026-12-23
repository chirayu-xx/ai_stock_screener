"use client";

import { IndexRanking } from "@/components/indices/index-ranking";
import { PageHeadingSkeleton } from "@/components/skeletons";
import { Skeleton } from "@/components/ui/skeleton";
import { useIndexBoard } from "@/lib/use-index-board";

/** The Indices page: every index's chart and its change over each range, read in the browser (useIndexBoard). */
export function IndicesView() {
  const board = useIndexBoard();
  if (board.state === "loading") {
    return (
      <div className="space-y-5 px-4 py-5 sm:px-6" aria-busy="true" aria-live="polite">
        <span className="sr-only">Loading indices…</span>
        <PageHeadingSkeleton />
        <Skeleton className="h-36 w-full rounded-lg" />
        <Skeleton className="h-[40rem] w-full rounded-lg" />
      </div>
    );
  }
  return (
    <div className="space-y-5 px-4 py-5 sm:px-6">
      <h1 className="text-title font-semibold">Indices</h1>
      {board.state === "failed" ? (
        <div className="panel px-5 py-12 text-center text-sm font-medium">Couldn&rsquo;t load the indices. Reload to retry.</div>
      ) : (
        <IndexRanking board={board} />
      )}
    </div>
  );
}
