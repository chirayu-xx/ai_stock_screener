# Every page a static shell (owner, 1 Dec 2026)

Goal: every signed-in page readable in under 2 s, no page able to trip the Worker's 10 ms
CPU limit (Error 1102), and no loading flash on a page already seen. The Flows page
(22 Nov) is the pattern; this extends it to every page and fixes what makes it look slow.

## Measured before (1 Dec, India, signed in, Supabase reads)

| page | server answers | readable |
|---|---:|---:|
| Home | 1.7-2.1 s | 5.4-6.1 s |
| Screener | 1.1-1.2 s | 5.0 s |
| Stock | 0.2-0.3 s | 4.7 s |
| Results | 0.2-0.4 s | 4.6 s (30 Supabase calls) |
| Market, Sectors, Breadth | 0.2 s | 4.6 s |
| Concalls | 0.2-0.4 s | 3.6 s |
| Flows (static) | 0.4 s | 2.9 s |

~20 signed-in loads in a few minutes locked the site (1102) for everyone. D1's primary is in
Seoul (ICN), Supabase in Tokyo: the move to D1 does not shorten the distance. What costs the
time is the Worker's Next render, ~25 script files, and reads that start only after both.

## Why Flows still takes 2.9 s

1. `BrowserShell` shows the skeleton until `getClaims()` and two Supabase reads (latest run,
   market day) return: a round trip to Tokyo before any content.
2. Each page mounts its own `BrowserShell`, so a link to another page checks access again.
3. Nothing is kept between visits: every visit starts from a skeleton.

## The three pieces every page gets

**1. One persistent shell.** `app/(static)/[market]/layout.tsx` renders `BrowserShell` once;
a link between static pages swaps only the page. Access is decided at once from the session
already in storage (its claims decoded locally, no network); verification, the run and the
market day are read in the background, with their last values kept in `localStorage` so the
header draws complete on the first frame. Safe because the page shows nothing the viewer's
token cannot read: every data read is still checked where the data is (token gate, RLS).

**2. One data hook, stale-while-revalidate.** `usePageData(key, read)`: the last value from
memory, then from IndexedDB, drawn at once; the read runs in the background and replaces it.
A skeleton appears only when the viewer has never loaded that page on this device. Links
prefetch the next page's data on hover / when they enter the viewport. A page already seen
draws in one frame, with its numbers updated a moment later.

**3. Two read paths, both answered in `worker.mjs` before Next loads (~1-3 ms CPU).**
- `/api/objects`: R2 objects the workers publish (precomputed, one read per page section).
- `/api/d1`: named D1 queries (an allow-list, as `object-gate.mjs` lists objects), the token
  checked locally, rating fields stripped for a non-admin and verdict fields for everyone
  (`lib/ratings.mjs`), for per-symbol and per-viewer reads (stock page, watchlists, bell).

No page renders on the server. The Worker keeps billing, webhooks, cron and admin writes.

## Pages and their data

| page | reads | path |
|---|---|---|
| Home | intraday, movers, breadth, watchlist, results/calls lined up | objects + `/api/d1` (watchlist) |
| Screener | whole latest snapshot, no rating fields (one gz object, filtered and sorted in the browser) | object `screener/{MARKET}/latest.json` (new, publisher) |
| Stock `[symbol]` | payload object, price series, filings, shareholding, documents, deals, statements, events | objects + `/api/d1` |
| Results, Results analysis | result feed, quarter lines, decks | object (filings worker) + `/api/d1` |
| Concalls | concall feed, upcoming | object (concall feed worker) |
| Market / movers, Breadth | live movers, breadth members/levels | existing live objects |
| Sectors, Sector `[slug]` | sector directory and objects | existing objects |
| Indices, Index `[index]` | index directory, members | existing live objects |
| IPOs, IPO `[symbol]` | `live/NSE/ipos.json` | existing object |
| Notifications, Watchlists | events, watchlists | `/api/d1` |
| Health, Returns (admin) | run manifest, returns report | `/api/d1` (admin-only names) |

A page with a parameter (`stocks/[symbol]` and the like) is one shell, built once with a
placeholder; `worker.mjs` answers every path of that pattern with it, and the page reads
its parameter from the URL.

## Order

1. Shell + data hook + `/api/d1`, on Flows (measure: target < 1 s readable, no flash on revisit).
2. Home, Screener, Stock page (most visits).
3. Results, Concalls, Market, Breadth, Sectors, Indices, IPOs.
4. Notifications, Watchlists, Health, Returns, Account.
5. Remove the `(app)` server pages once nothing links to them.

Each step: preview alias, a gentle measurement (a few loads, spaced; never a burst on
production), burst test with `wrangler tail` before the production deploy.

## Rules carried over

- Ratings admin-only, verdict for no one: the same rule in `/api/d1` and in every object
  (no rating field in any object a non-admin can read; an admin object is a separate name).
- Absent data drops its section, never the page.
- No explainer copy; empty and error states say what happened.

## Status (1 Dec 2026, branch `feat/static-shell`, preview alias `static-shell`)

Done:

- **Shell and page cache.** `app/(static)/[market]/layout.tsx` mounts `BrowserShell` once; its first
  frame comes from the stored session's claims and the header kept in localStorage. `usePageData`
  draws the value kept from the last visit (memory, then IndexedDB) and replaces it with the fresh
  read. Sign-out clears it.
- **`/api/d1`** (`lib/d1-gate.mjs`, answered in `worker.mjs` before Next). The browser's Supabase
  client sends a moved table's query plan there (`lib/db/browser-tables.mjs`); the gate checks the
  token, compiles the plan with the server's own code (`lib/db/d1-sources.mjs`), nulls ratings for a
  non-admin and the verdict for everyone. Reads in one tick are one request and one D1 batch. The
  Worker tells the browser its `TABLE_BACKEND` in the `cupel-tables` cookie on each page load.
  Today `TABLE_BACKEND` is unset in production, so every browser read still goes to Supabase.
- **Flows** and **Home** are static. Home reads in `lib/home-data.ts`; the results and upcoming
  reads moved to `lib/result-reads.ts` and `lib/upcoming-reads.ts`, which the server modules wrap.
  `/api/objects` also serves the gzipped price series and calendar.
- **Screener** is static (9 Dec 2026, branch `claude/cranky-joliot-eb9b9c`, preview alias `screener-static`).
  `lib/screener-reads.ts` holds the grid read and its filters (`readSnapshotPage`), the run, the
  unrated lists and the filter panel's sectors and industries, each taking the caller's client;
  `lib/queries.ts` wraps them for the server pages that still use them (watchlists, breadth, index and
  sector members). `components/screener/screener-view.tsx` keeps two values (`usePageData`): the
  chrome, keyed by market, and the grid, keyed by the URL's query, so a sort or page change is a client
  navigation to the same static page and its grid draws from the kept copy when it was seen before.
  A custom score reads the whole run in parallel chunks once per weights and tab; call outlooks come
  through `/api/d1` (`concall_feed` is D1-only), which `next dev` does not serve. Saved views moved
  from server actions to the browser client (`lib/saved-view-reads.ts`), RLS owning them as before.

Measured on the preview alias (one load at a time, India, Supabase reads):

| Page | First visit (nothing kept) | Return visit |
|---|---|---|
| Flows | readable 2.38 s | 1.44 s |
| Home | readable 3.0 s (1.5 s of it a cold Worker's first byte); 7.4 s before the reads stopped waiting on each other | every card drawn from the kept copy before any read returned (hydrated 0.68 s) |

## Pending, in order

1. **Production deploy of this branch.** Burst ~30 signed-in loads at the alias with
   `wrangler tail` (count `exceededCpu`), then deploy. `/ind` and `/us` are now served from assets.
2. **Cold first visit.** `worker.mjs` imports the whole OpenNext bundle at the top, so a static
   page's first request in a new isolate pays to evaluate Next (TTFB 1.3-1.5 s). Load it lazily
   (`import()` on the first Next request) and drop the `export *` of its Durable Object classes
   (none is bound).
3. **Fewer reads on a first visit.** Home makes 43 Supabase reads; on a slow minute each took ~5 s
   (Free plan pooler). Market-wide cards (pulse, breadth, season, lined-up, movers) are the same for
   every viewer: publish them as one R2 object per market from the evening run, read through
   `/api/objects`. The `live_market` RPC alone takes 2.3 s: read the live object instead.
4. ~~**Screener**~~: done (see Status); production deploy pending with the rest.
5. **Stock page** (`/[market]/stocks/[symbol]`): one static shell for every symbol, answered by
   `worker.mjs` for `/*/stocks/*`, the symbol read from the URL; the snapshot payload object,
   financials, filings, shareholding, price series through `/api/objects` and `/api/d1`.
6. Results, Concalls, Market, Breadth, Sectors, Indices, IPOs; then Notifications, Watchlists,
   Health, Returns (admin), Account. Each page's readers move to a `*-reads.ts` module the
   server wraps until its last server caller goes.
7. Delete the `(app)` pages and the server readers nothing calls any more; the Worker keeps only
   billing, webhook, cron and admin.
8. **D1 cut-over for the dashboard.** After the backfill catches up and counts match, set the
   Worker's `TABLE_BACKEND` (`wrangler secret put` or the dashboard variable); the static pages
   follow it through the cookie with no deploy.

Known gaps: `lib/site-routes.test.mjs` fails locally only, on an empty untracked
`dashboard/app/.claude/` folder (not in git). The live movers keep `liveFromR2={false}` in the
static shell (a shortcut noted in `browser-shell.tsx`).
