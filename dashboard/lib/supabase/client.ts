import { createBrowserClient } from "@supabase/ssr";

import { tablesSetting } from "@/lib/d1-gate.mjs";
import { withBrowserTables } from "@/lib/db/browser-tables.mjs";

/**
 * Browser Supabase client. Only ever receives the anon key, which is public by
 * design; RLS is what actually protects the data. A market table the Worker's
 * TABLE_BACKEND moves to D1 is read through its gate instead (lib/db/browser-tables.mjs).
 */
export function createClient() {
  const client = createBrowserClient(
    process.env.NEXT_PUBLIC_SUPABASE_URL!,
    process.env.NEXT_PUBLIC_SUPABASE_ANON_KEY!,
  );
  return withBrowserTables(client, {
    setting: () => (typeof document === "undefined" ? "" : tablesSetting(document.cookie)),
    token: async () => (await client.auth.getSession()).data.session?.access_token ?? null,
  });
}
