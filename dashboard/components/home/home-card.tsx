import Link from "next/link";
import { ChevronRight } from "lucide-react";

import { cn } from "@/lib/utils";

/** A small link in a card's header. */
export const CARD_LINK =
  "touch-target inline-flex min-h-6 items-center gap-1 rounded font-medium hover:text-foreground focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-ring";

/**
 * The frame every Home card shares: a title, an optional note beside it (an
 * unread count, a freshness warning), "All" to the page that holds the rest
 * (`more`, always there and nowhere else) and the body. The body decides whether
 * a card shows at all, so a card with nothing to say renders nothing and never
 * an empty frame.
 */
export function HomeCard({
  title,
  note,
  more,
  className,
  children,
}: {
  title: string;
  note?: React.ReactNode;
  /** The full page, and its name for a screen reader ("All movers"). */
  more?: { href: string; label: string };
  className?: string;
  children: React.ReactNode;
}) {
  return (
    <section className={cn("panel flex animate-rise flex-col p-5 sm:p-6", className)}>
      <header className="mb-3 flex items-center justify-between gap-3">
        <h2 className="text-heading">{title}</h2>
        {note || more ? (
          <div className="tabular flex shrink-0 items-center gap-3 text-xs text-muted-foreground">
            {note}
            {more ? (
              <Link prefetch={false} href={more.href} aria-label={more.label} className={CARD_LINK}>
                All
                <ChevronRight aria-hidden className="-mr-0.5 size-3.5" />
              </Link>
            ) : null}
          </div>
        ) : null}
      </header>
      {children}
    </section>
  );
}

/** A group's name inside a card ("Top gainers", "Due next"). */
export const CARD_GROUP = "text-[11px] font-medium uppercase tracking-wider text-muted-foreground";

/** What a card says when its data could not be read, never a blank that reads as "nothing happened". */
export function LoadError({ what, className }: { what: string; className?: string }) {
  return (
    <p role="alert" className={cn("text-sm text-muted-foreground", className)}>
      {what} could not be loaded. Reload the page to try again.
    </p>
  );
}

/** The shape a card holds while it streams in, so the page does not jump. */
export function HomeCardSkeleton({ rows = 4, className }: { rows?: number; className?: string }) {
  return (
    <div aria-hidden className={cn("panel min-h-56 p-5 sm:p-6", className)}>
      <div className="mb-3 h-4 w-32 animate-pulse rounded bg-muted" />
      <div className="space-y-2.5">
        {Array.from({ length: rows }, (_, index) => (
          <div key={index} className="h-5 animate-pulse rounded bg-muted/70" />
        ))}
      </div>
    </div>
  );
}
