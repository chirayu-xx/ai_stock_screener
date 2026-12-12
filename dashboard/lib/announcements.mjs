// A company's announcements for the stock page's Announcements tab, split by
// category as stored by workers/announcements.py. Pure, so node --test can check it.

/**
 * Tab order and names. The ids are screener.announcements.CATEGORIES less
 * "routine" (never stored); tests/test_announcements.py keeps the two equal.
 */
export const ANNOUNCEMENT_CATEGORIES = [
  { id: "orders", label: "Orders" },
  { id: "capacity", label: "Capacity" },
  { id: "approvals", label: "Approvals & launches" },
  { id: "deals", label: "M&A" },
  { id: "tie_ups", label: "Tie-ups" },
  { id: "fund_raise", label: "Fund raise" },
  { id: "payouts", label: "Dividend & buyback" },
  { id: "results", label: "Results" },
  { id: "calls", label: "Calls & meets" },
  { id: "rating", label: "Credit rating" },
  { id: "management", label: "Management" },
  { id: "pledge", label: "Pledge" },
  { id: "insider", label: "Insider & promoter" },
  { id: "legal", label: "Legal & regulatory" },
  { id: "disruption", label: "Disruption" },
  { id: "governance", label: "Governance" },
  { id: "other", label: "Other" },
];

const LABELS = new Map(ANNOUNCEMENT_CATEGORIES.map((category) => [category.id, category.label]));

/**
 * rows: {seq_id, announced_at, category, subject, summary, url?}. Returns the
 * tabs that have something, "all" first, each with its count, and the rows
 * newest first. A category the dashboard does not know goes under Other; a url
 * that is not http(s) is dropped, since it is rendered as a link.
 * @param {{seq_id: string, announced_at: string, category: string, subject?: string, summary?: string, url?: string | null}[] | null | undefined} rows
 * @returns {{tabs: {id: string, label: string, count: number}[], items: {key: string, date: string, category: string, label: string, title: string, url: string | null}[]}}
 */
export function announcementTabs(rows) {
  const items = (rows ?? [])
    .filter((row) => row?.announced_at && row.seq_id)
    .map((row) => {
      const category = LABELS.has(row.category) ? row.category : "other";
      return {
        key: row.seq_id,
        date: row.announced_at,
        category,
        label: LABELS.get(category),
        // The exchange's summary says what happened; the subject alone is often "Updates".
        title: (row.summary || row.subject || "").trim(),
        url: /^https?:\/\//i.test(row.url ?? "") ? row.url : null,
      };
    })
    .sort((a, b) => (a.date < b.date ? 1 : a.date > b.date ? -1 : 0));
  const counts = new Map();
  for (const item of items) counts.set(item.category, (counts.get(item.category) ?? 0) + 1);
  const tabs = ANNOUNCEMENT_CATEGORIES.filter((category) => counts.has(category.id)).map((category) => ({
    ...category,
    count: counts.get(category.id),
  }));
  return { tabs: items.length ? [{ id: "all", label: "All", count: items.length }, ...tabs] : [], items };
}

/**
 * The rows one tab shows; "all" or a tab that no longer exists shows everything.
 * @template {{category: string}} T
 * @param {T[]} items
 * @param {string} tab
 * @returns {T[]}
 */
export function itemsFor(items, tab) {
  const only = items.filter((item) => item.category === tab);
  return only.length ? only : items;
}
