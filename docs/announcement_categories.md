# Announcement categories

How NSE announcements are split by category and given a positive or negative
impact, for the stock page's Announcements tab, the screener filter, the Home
card and the bell. The rule is `screener/announcements.py`
(`classify`, `CATEGORIES`); this note says where its shape came from and what
it does not do.

## Model
Equisense (equisense.ai) splits Indian exchange announcements into category
tabs (orders, results, management changes, M&A, ratings and so on) so a reader
can skip the routine filings. The earlier session read its public pages, with no
sign-in. It left no notes, and this session could not fetch the pages again.
So the category list below is ours, built to be useful rather than to copy
theirs, and no claim is made here about Equisense's exact tabs.

## Our categories (tab order)
Orders, Capacity, Approvals & launches, M&A, Tie-ups, Fund raise, Dividend &
buyback, Results, Calls & meets, Credit rating, Management, Pledge, Insider &
promoter, Legal & regulatory, Disruption, Governance, Other. "Routine"
(trading window, newspaper ads, certificates, AGM notices, ...) is read but never
stored.

## How a record is read
- Two fields only: the company's subject (`desc`) and the exchange's one-line
  summary (`attchmntText`). The PDF is not read. Eight years of history cannot be,
  and a rule the backtest did not see is not tested.
- A SEBI subject that names the event decides the category (since 2023:
  "Bagging/Receiving of orders/contracts", "Credit Rating- Revision", ...).
  Before 2023 most material news was filed as "Updates" or "Press Release", so a
  generic subject is read from the summary text, first match wins.
- A governance red flag (auditor resigning, default, insolvency, forensic audit,
  fraud) wins whatever subject it was filed under.
- Impact (direction +1/-1/0) only where the filing states one. Results and
  dividends get none here: a result's direction is in its numbers, not its
  notice, and a dividend is routine.

## Size of the feed (Dec 2025 - Nov 2026, 183,429 records)
Routine 35%, calls 17%, other 15%, results 9%, management 8%, insider 3%,
deals 2%, legal 2%, the rest under 2% each. About 4% carry a direction.

## Overlap to reconcile
`workers/concall_feed.call_kind` (branch `claude/concalls-investor-calls-5f1d9c`)
labels a stored call as earnings or investor from its notice text and timing.
Here both kinds fall under "Calls & meets", with no direction. If the tab should
split them, `classify` should ask `call_kind` rather than copy its words.
