/**
 * Tables whose workers write D1 alone (TABLE_BACKEND_D1 in their workflows), so
 * they are read from D1 whatever TABLE_BACKEND says: every table tools/d1_tables.py
 * leaves out of ORDER that has a frozen Supabase twin, and a hand-laid D1-only
 * table a page reads through /api/d1 (tests/test_concall_feed.py keeps it so).
 */
export const D1_ONLY = new Set(["concall_feed", "company_announcements", "filing_details"]);

/**
 * Whether `table` is read off Supabase under the Worker's `TABLE_BACKEND`:
 * unset or "supabase" reads Supabase, "d1" reads every moved table from
 * Cloudflare, a comma list moves only those. A D1-only table always is.
 *
 * @param {string} setting the trimmed TABLE_BACKEND value
 * @param {string} table
 */
export function readsOffSupabase(setting, table) {
  if (D1_ONLY.has(table)) return true;
  if (!setting || setting === "supabase") return false;
  return setting === "d1" || setting.split(",").some((name) => name.trim() === table);
}
