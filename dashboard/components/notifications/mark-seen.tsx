"use client";

import { useEffect } from "react";

import { NOTIFICATIONS_SEEN_EVENT } from "@/components/notifications/bell";
import { markNotificationsSeen } from "@/lib/bell-reads";
import type { MarketCode } from "@/lib/markets";
import { createClient } from "@/lib/supabase/client";

/**
 * Arriving on the notifications page is reading it.
 *
 * An effect rather than a write during render: a server component that
 * mutated while rendering would also fire on a prefetch, marking the feed read
 * for a page the viewer never opened. The window event is how the bell in the
 * header, which the layout rendered before this page existed, learns to clear.
 */
export function MarkNotificationsSeen({ market }: { market: MarketCode }) {
  useEffect(() => {
    void markNotificationsSeen(createClient(), market);
    window.dispatchEvent(new Event(NOTIFICATIONS_SEEN_EVENT));
  }, [market]);
  return null;
}
