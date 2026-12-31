import "server-only";

import { CALLS_READ, callsRead } from "@/lib/landing-example.mjs";
import { readLiveRows } from "@/lib/live-objects";

/** The landing page's count of calls read, as of now; the last known one when the list cannot be read. */
export async function getCallsRead(): Promise<typeof CALLS_READ> {
  try {
    return callsRead(await readLiveRows("NSE", "call-highlights-index")) ?? CALLS_READ;
  } catch {
    return CALLS_READ;
  }
}
