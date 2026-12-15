# Cupel Dashboard

Private web dashboard for the daily screener. Replaces the emailed spreadsheet
and the static `dashboard_*.html` report with a searchable, filterable view of
the full scored universe.

Every view is nested under a market segment — `/ind` (India: NSE and the
companies listed on BSE alone) and `/us` — and the market switch beside the
brand moves between them, keeping the destination. `/` redirects to `/ind`, so
links saved before markets existed still resolve, and `/nse/...`, India's
segment until BSE joined it, redirects to the same page under `/ind`.

Next.js 16 (App Router) · TypeScript · Tailwind v4 · shadcn/ui (Base UI) ·
Supabase (Postgres + Auth).

## How data gets here

```text
GitHub Actions: daily-stock-screener.yml  (16:30 IST, 18:30 IST recovery)
        │
        ├─ python app.py                    → advanced_analysis_YYYYMMDD.csv
        ├─ upload report artifact
        ├─ save market-data cache
        └─ python -m workers.dashboard_publisher --csv <that CSV>
                    │
                    ▼
        Supabase: screener_runs
                  screener_snapshot   (latest runs, full row in `payload`)
                  screener_history    (slim, retained indefinitely)
                    │
                    ▼
        This app (Cloudflare Workers), reading as the signed-in user under RLS
```

The publish step is the **last** step in the workflow. If Supabase is
unreachable, the report artifact and the warm cache are already saved, and the
dashboard keeps serving the previous run behind its staleness banner.

## Storage model

The screener emits a wide, evolving CSV — v4 is ~370 columns and grows whenever
an evidence stage adds audit fields. Mirroring each column as a typed Postgres
column would break the schema on every model revision, so each row is split:

- **typed columns** for the ~80 fields the grid sorts, filters, and indexes on
- **`payload` jsonb** for the complete row, powering drill-down

A new audit column therefore appears in drill-down with no migration. Only a new
*filterable* field needs one.

Full snapshots are pruned to the latest run per market (`prune_screener_snapshots`,
publisher default: keep 1 -- each is ~90 MB against the free plan's 500 MB). `screener_history` keeps 15 fields per stock per day forever
at roughly 0.4 MB/day, which is what makes the movers view work after snapshot
pruning. It is also the Returns page's record of every published ranking: that
page prices a past day's top N forward from it, from the first day this table
was written (2026-08-11 for NSE, 2026-09-18 for US). Before that date the page
reads `simulated_rankings`, weekly point-in-time backtest rankings from November
2018 written once by `tools/backfill_returns_history.py`, and labels every
figure built on them as backtest. Its "all ranked stocks" comparison is
`universe_index`, a daily equal-weight index the publisher appends to each run.
Both tables are in `storage/returns_backfill_schema.sql`.

## Notifications

The bell in the header's account capsule, and `/[market]/notifications`.

```text
GitHub Actions: financial-statements.yml  (03:00, 09:00, 15:00 UTC)
        └─ python -m workers.market_events --market NSE|US
                    │   results     NSE: the exchange's results-filing index
                    │               US:  the stored statements gaining a quarter
                    │   transcript  a call transcript stored in the last week
                    ▼
        Supabase: market_events        (shared; one row per event, written once)
                  notification_reads   (per viewer and market: when they last looked)
```

Unread is everything recorded after the viewer's `seen_at`; opening the bell or
the page moves it to now. Both are scoped to the viewer's watchlists when they
have any, with the whole market one filter away on the page: in a results
season the market files hundreds of results a day, and a badge that is always
full says nothing.

The bell's state is read in the market layout, so it costs three small reads
per market visit, not per page. Every read degrades to "nothing" if the tables
are missing, so this code can deploy before `storage/notifications_schema.sql`
is applied; the bell is simply empty until it is.

Wording, the unread rule and day grouping live in `lib/notifications.mjs`
(tested in `lib/notifications.test.mjs`). A kind that file does not know still
renders, by its name.

## Search and indices

The header's magnifier (and the screener toolbar's field, and ⌘K) opens one
dialog over the market's stocks and indices (`components/global-search.tsx`,
the shared `StockPicker`). The indices arrive in the same cached
`/api/search-index` answer as the stocks, so the dialog costs one request a
tab. A page with a picker of its own -- the watchlist's "Add stocks" -- keeps
⌘K; the header's button still searches there.

Each index has a page, `/[market]/indices/[slug]` (the slug is the label,
`lib/indices.mjs`), with its level chart where `market_breadth` holds one and
its constituents from `index_members` in the screener's own table: the same
`getSnapshotPage`, columns, sorts and live Price and 1D. Constituents the run
does not rate are named under the table. `/[market]/indices` lists them all.
US indices have charts and no constituent lists yet.

Disclosures open with motion: every `<details>` through one delegated
listener (`SmoothDetails` in `components/motion.tsx`), and lists that grow --
the movers' expand bar, the results' margin rows -- through `useExpand`. Both
are GSAP, already in the bundle, and both do nothing under reduced motion.

## Live prices

The grid's Price and 1D cells, the stock page's tiles, and the Market page's
"Today's movers" by index, refreshed every five minutes during the session.

```text
cron-job.org, every 5 min on weekdays  ->  live-quotes.yml (workflow_dispatch)
        └─ python -m workers.live_quotes --market NSE
                    │   one Yahoo quote request per 500 symbols (~15 s a run)
                    │   index constituents re-read once a day
                    ▼
        Supabase: live_quotes     (one row per market and symbol, overwritten)
                  index_members   (constituents of each index on the Market page)
                  live_market()   (every index's movers as one JSON value)
```

Display only: sorting, filters, rank and rating stay on the last close. Pages
render exactly as before and read the quotes in the browser afterwards
(`lib/use-live-quotes.ts`, one store per tab, so a sort or a step back shows
the live figures with no new request). A quote replaces a row's close only
when it is from a later session than the row's bar, so after the evening
publish the close stands again. Each viewer polls once per worker run, aligned
to when the next one lands, and not at all while the tab is hidden; the rules
are in `lib/live-quotes.mjs` (tested in `lib/live-quotes.test.mjs`). Every read
degrades to the close if the tables are missing, and the Market page leaves the
section out.

## Access control

Invite-only, enforced at three layers:

1. `shouldCreateUser: false` on sign-in — Supabase will not provision an account
   for an unknown address.
2. `dashboard_allowlist` + `requireAccess()` in the app. A user invited from
   Supabase → Authentication → Users is added as a viewer when they accept
   (`storage/dashboard_invites_schema.sql`); anyone else is listed by hand.
3. **RLS policies** — the authoritative gate. Every browser read runs as the
   signed-in user; `anon` has no policy and reads nothing.

The service-role key never reaches the browser. It is used by the ingestion job
(GitHub Actions secrets) and, as `SUPABASE_SERVICE_ROLE_KEY`, by the two billing
routes alone (`app/api/billing/*` via `lib/supabase/admin.ts`): the Razorpay
webhook has no signed-in user to write as. Access itself is read from the
token's `plan` and `access_until` claims (`storage/billing_schema.sql`).

The weekly audit signs in with a password instead of an email code
(`scripts/smoke-check.mjs`, read-only; the account is a viewer on the
allowlist). Run it with `CREED_DASHBOARD_PASSWORD`, `NEXT_PUBLIC_SUPABASE_URL`
and `NEXT_PUBLIC_SUPABASE_ANON_KEY` set. It opens every page of `/ind` and
`/us`, and ten sample stock pages with each tab, in the Mac's own headless
Chrome (`scripts/cdp.mjs`, no browser package; `CHROME_PATH` overrides where it
looks), and exits 1 on a console error, uncaught or hydration error, failed
request, load over 10 s, empty table or chart, `NaN`/`undefined` on screen, a
header run date that is not the latest `screener_runs` date, a grid under 90%
of `row_count`, or stale live prices while the market is open. It prints one
line per finding and writes `smoke-summary.json` (`--json=path` to move it).
`CREED_DASHBOARD_EMAIL` (default `creed.audit@example.com`) and `DASHBOARD_URL`
(default `https://cupel.in`, or the first argument) override the
account and site. "Nothing measured in this range" and "No stocks on this list
today" print as `WARN` and do not fail the run.

`proxy.ts` (Next.js 16 renamed Middleware to Proxy) only refreshes the auth
token and does an optimistic redirect for sessionless requests. Per the Next.js
guidance it is *not* the authorization solution — `requireAccess()` and RLS are.

## Rank, score and "Your score"

The pipeline still computes `Investment_Rank`, `Final_Score` and the blend
weights, and the Returns backtest still reads them, but **no viewer is shown
them, admins included**. A paid ranking is research under SEBI's Research
Analyst rules whatever it is called, so until the service is registered the
dashboard publishes evidence, not a verdict. `lib/ratings.mjs` holds the rule:

- `isVerdictField` names the verdict columns (rank, published/evidence/decision
  score, block blends, `*_weight`, rank and score changes). `withoutRatings`
  strips ratings and verdict for a viewer; `withoutVerdict` strips the verdict
  for an admin, who keeps the buy/sell ratings. Both run on the server, so the
  numbers never reach the browser. The database views do not null the verdict
  yet (`storage/rating_access_schema.sql`).
- `SHOW_VERDICT` (off) is the one switch that gives an admin the rank, score
  ring, waterfall, rank history and score columns back.
- Gone for everyone: the rank and score columns, the Movers page (rank
  changes), rank chips, the minimum-score filter, presets sorted by a verdict,
  and the feed filters' Score rule. Grids sort by market cap by default.

Instead each viewer ranks the grid by a score they build (`Your score`, the
screener toolbar; `lib/custom-score.mjs`, URL key `w`):

1. Weights over the five factor block scores (Quality, Growth, Momentum, Value,
   Risk), plus RS rating and concall tone; a missing block counts as 50.
2. That blend is ranked across the whole run onto 0-100, as the model ranks its
   research score; filters narrow the list but never change a score.
3. Optional points: `d` (valuation) adds `d/100` per point the DCF valuation
   score sits from 50, where the run marked the DCF eligible; `c` (concall)
   adds `c/100` per point a call of the last 180 days sits from the run's
   median call (85% outlook from `concall_feed`, 15% tone), halving every 90
   days. Below 30 calls the reference is 50.

The builder starts from equal weights and ships no other preset, so the order is
always the viewer's method. It is computed on each request from columns every
viewer can already read (`runScores` in `lib/queries.ts`).
The full change log and its reasons: [`docs/no_published_ranking.md`](../docs/no_published_ranking.md).

## Setup

### 1. Database

Run both files in the Supabase SQL Editor, in order:

```text
storage/supabase_schema.sql     # transcripts + red flags (may already be applied)
storage/dashboard_schema.sql    # this dashboard's tables, views, and RLS
storage/concalls_schema.sql     # the Concalls page's feed (after dashboard_schema.sql)
storage/live_quotes_schema.sql  # live prices and index movers (after dashboard_schema.sql)
storage/dashboard_invites_schema.sql  # invited users join the allowlist on accepting
```

Then invite yourself (the SQL Editor runs as owner, bypassing RLS):

```sql
insert into dashboard_allowlist (email, role)
values ('you@example.com', 'admin');
```

### 2. Auth

In Supabase → Authentication → URL Configuration, add the callback URLs:

```text
http://localhost:3000/auth/callback
https://<your-domain>/auth/callback
```

Supabase's built-in SMTP is rate-limited (a few messages per hour). That is
workable for a small invite list; configure a custom SMTP provider if you add
more people.

**Sign-in email and code.** The login page asks for the email, then the
6-digit code from it; the email's button opens `/auth/callback?token_hash=...`,
which lands on a Continue page and spends the token only when pressed (mail
scanners open links, and the code and link share one token). Supabase sends the
email, so this cannot be deployed from the repo: `emails/magic-link.html` and
`emails/confirm-signup.html` are the source of record. Before deploying a build
that has the code step:

1. Authentication, Email Templates, Magic Link: paste the whole of
   `emails/magic-link.html`, subject `Sign in to Cupel`. It prints
   `{{ .Token }}` and links to
   `{{ .SiteURL }}/auth/callback?token_hash={{ .TokenHash }}&type=email`.
   Then Confirm signup: paste `emails/confirm-signup.html`, subject
   `Your Cupel code`. Supabase sends this one instead of Magic Link to an
   address it has not seen, so a new person gets the same code and Continue
   link and is signed in by it. Left as Supabase's default, it is a bare
   confirmation link that lands on the home page signed out, and the person
   has to ask for a second code.
2. Authentication, Sign In / Providers, Email: set "Email OTP Expiration" to
   `900` (15 minutes; the page and email say so) and keep "Email OTP Length" at 6.
3. Site URL (URL Configuration) must be the deployed origin; the template also
   loads the brand mark from `{{ .SiteURL }}/email/cupel-mark.png`.
4. Check SMTP Settings: the built-in sender allows only a few messages an hour;
   use a custom SMTP provider if more people sign in.

The sender name is the one configured under SMTP Settings.

**Session lifetime.** A sign-in lasts seven days from the moment the link was
used, however recently the dashboard was opened; after that `proxy.ts` revokes
the session and sends the next request to the login page. Set
`SESSION_MAX_AGE_HOURS` to change it. The rule is in `lib/session-policy.mjs`
and reads the signed `amr` claim, so it cannot be extended from the browser.
It is enforced by this app, not by Supabase: a refresh token copied out of a
browser stays exchangeable at the Supabase API until this app next sees that
session. Closing that gap is Supabase's own "Time-box user sessions" setting
(Authentication → Sessions), which needs a paid plan.

### 3. Load a run

```powershell
python -m workers.dashboard_publisher --csv reports_advanced\advanced_analysis_20260812.csv --dry-run
python -m workers.dashboard_publisher --csv reports_advanced\advanced_analysis_20260812.csv
```

`--dry-run` parses, maps, and reports coercion and column drift without
contacting Supabase. Always worth running first against an unfamiliar export.
Scheduled publishing also passes `--if-exists skip`, which treats an already
published trading date as a successful no-op. The CLI default remains `error`
so an operator cannot accidentally replace a completed snapshot.

### 4. Local development

```powershell
cd dashboard
copy .env.example .env.local   # then fill in Supabase and Brandfetch values
npm install
npm run dev
```

### 5. Deploy

Cloudflare Workers, through `@opennextjs/cloudflare` (`wrangler.jsonc`,
`open-next.config.ts`). From `dashboard/`:

```bash
npx wrangler login                                   # once
npx wrangler r2 bucket create cupel-next-cache       # once: Next's incremental cache
npm run cf:deploy                                    # = opennextjs-cloudflare build && deploy
scripts/deploy-production.sh                         # production: build, size, deploy, prime (env listed inside)
npm run cf:preview                                   # same build, run locally in workerd
```

Two kinds of variable:

- **Build time** (`NEXT_PUBLIC_*`): Next inlines them into the browser bundle, so
  they must be in the environment of the `cf:deploy` / `cf:build` run (for
  local use, `dashboard/.env.production` or `.env.local`). Setting them only on
  the Worker does nothing for the browser.
- **Runtime** (everything else): Worker secrets and variables. Set a secret with
  `npx wrangler secret put NAME`, or in the dashboard under Workers & Pages >
  cupel-dashboard > Settings > Variables and secrets. Secrets marked below are
  secret; do not put them in `wrangler.jsonc`.

Environment variables to copy from the old Vercel project:

| Variable | Value |
| --- | --- |
| `NEXT_PUBLIC_SUPABASE_URL` | `https://YOUR_PROJECT.supabase.co` |
| `NEXT_PUBLIC_SUPABASE_ANON_KEY` | project anon key |
| `NEXT_PUBLIC_SITE_URL` | deployed origin, no trailing slash |
| `NEXT_PUBLIC_BRANDFETCH_CLIENT_ID` | public client ID from the Brandfetch developer portal |

Help & Support (`/help`, `POST /api/support`) opens a Jira Service Management
request for the signed-in member. Optional: with any of these unset the page
shows a mailto link instead of the form.

| Variable | Value |
| --- | --- |
| `JSM_SITE` | the Atlassian site, `cupel-team` or `cupel-team.atlassian.net` |
| `JSM_EMAIL` | the Atlassian account the API token belongs to |
| `JSM_API_TOKEN` | that account's API token (secret) |
| `JSM_SERVICE_DESK_ID` | the service project's id, from `/rest/servicedeskapi/servicedesk` |
| `JSM_REQUEST_TYPE_ID` | the request type new tickets use, from that desk's `/requesttype` list |

Server-side variables (runtime secrets unless noted):

| Variable | Value |
| --- | --- |
| `SUPABASE_SERVICE_ROLE_KEY` | service-role key (secret); cached shared reads and billing |
| `RAZORPAY_KEY_ID`, `RAZORPAY_KEY_SECRET`, `RAZORPAY_WEBHOOK_SECRET` | Razorpay credentials (secrets) |
| `RESEND_API_KEY` | Resend key for the trial-ending emails (secret) |
| `CRON_SECRET` | shared secret the trial-ending route checks (secret); see below |
| `RESEND_SEGMENT_NEW`, `RESEND_SEGMENT_TRIAL_ENDED`, `RESEND_SEGMENT_CANCELLED` | optional, Resend segment ids the daily job keeps users in (in trial / trial over, no plan / plan cancelled or lapsed); unset ones are left alone |
| `TRIAL_GUARD_SALT` | salt for the free-trial device check (secret) |
| `APP_ENV` | `production` on the production Worker ONLY. Unset (or anything else) means preview: checkout is refused except for `PREVIEW_CHECKOUT_EMAILS`, plan edits are read-only, and `RAZORPAY_TEST_PLANS` swaps in test ids. Never set it on a preview Worker or in `wrangler.jsonc` `vars` (replaces Vercel's `VERCEL_ENV`) |
| `SESSION_MAX_AGE_HOURS` | optional, hours a sign-in lasts (default 168) |
| `PREVIEW_TRIAL_DAYS` | optional, trial length override |
| `SCREENER_TRACE` | optional, `1` turns on request tracing |

The Brandfetch client ID is intentionally browser-visible: Brandfetch requires
it in each Logo API image URL. Put the real value in the build environment and in the ignored
local `dashboard/.env.local`; commit only the placeholder in `.env.example`.
After changing a `NEXT_PUBLIC_` value, redeploy because Next.js
inlines public environment variables at build time.

**Function region.** The Supabase project is in `ap-northeast-1` (Tokyo) and
every page waits on one or two Supabase reads before it can answer, so the
Worker should run next to the database. `wrangler.jsonc` sets Smart Placement
(`"placement": {"mode": "smart"}`), which moves the Worker toward the back end
it talks to; a Worker cannot be pinned to a region the way `vercel.json` did.
Check it after a deploy (the Cloudflare dashboard shows the placement
status) and compare a page's time against the old numbers. The region is in
the database host's address (`db.<project>.supabase.co`).

**Rendering limits.** A Worker's free plan allows 10 ms of CPU per request and a
3 MiB compressed bundle; the paid plan allows 30 s and 10 MiB. A
server-rendered page may need the paid plan. Static files are served from the
assets binding and do not count. The visitor's country on the landing page
comes from Cloudflare's `cf-ipcountry` header.

**Bundle size.** The compressed Worker is about 2.73 MiB against the free plan's 3 MiB
limit, roughly 9% headroom (`npx wrangler deploy --dry-run` prints it as
"gzip"). A heavy dependency or a large new page can tip it over, so check that
number before adding either; the paid plan's limit is 10 MiB.

**Next's cache.** `unstable_cache` reads (Home, Results, Market breadth) are
kept in the R2 bucket `cupel-next-cache`, with an in-datacentre cache in front.

**Staging (payment tests).** A second Worker, `cupel-staging` on workers.dev,
deployed from the `staging` branch, replaces the old Vercel Preview link. It
runs on the live database with Razorpay TEST keys, `RAZORPAY_TEST_PLANS` and
`PREVIEW_CHECKOUT_EMAILS` set, and `APP_ENV` unset, so checkout is refused
except for the listed emails and plan edits stay read-only. Never set
`APP_ENV=production` on it. Deploy it with a copy of `wrangler.jsonc` that
changes `name` and the `WORKER_SELF_REFERENCE` service to `cupel-staging`.

**Trial-ending emails.** Cloudflare Workers has no cron wired to this app, so the
daily job is run by cron-job.org:

- Request: `GET https://cupel.in/api/cron/trial-ending`
- Schedule: `30 4 * * *`, timezone UTC
- Header: `Authorization: Bearer <CRON_SECRET>` (the same value as the Worker secret)
- Timeout 60 s, no retries
- Create the job before the domain moves, and enable it once the domain points at the Worker; nothing in the repo checks that it exists, and without it trial-ending emails silently stop.

Without `CRON_SECRET` set, or with a wrong header, the route answers 401 and
sends nothing.

The same run moves every user whose subscription changed, or whose trial ended, in
the last two days to their Resend segment (`lib/audience.mjs`); a paying customer
is taken out of all three. To fill the segments with everyone already signed up,
call it once with `?audience_days=365`.

Company logo domains come from Yahoo's issuer `website` metadata and are
published as `screener_snapshot.logo_domain`. Re-run
`storage/dashboard_schema.sql` before the first logo-enabled publish. Existing
fundamental caches intentionally refresh once to backfill this new field; a
missing domain or failed Logo API response falls back to a ticker initial.

The repository already holds `SUPABASE_URL` and `SUPABASE_SERVICE_ROLE_KEY` as
Actions secrets for the transcript and red-flag workers; the publish step reuses
them.

## Design notes

**Rating colours are a diverging ramp, not a categorical palette.** It runs
teal → slate → amber/orange → rose rather than the conventional green → red,
because red/green is the most common confusion pair and separating BUY from SELL
is this grid's entire job. Every badge also renders its text label, so hue is
never the sole carrier of meaning. All ten badge colour pairs were measured for
contrast; the lowest is 4.55:1 against its own tint, above the 4.5:1 floor.
`REDUCE` is orange-800 rather than amber-700 specifically because amber measured
4.25:1 and failed.

**Absent evidence is drawn as absent.** The model treats a missing transcript,
an unsupported DCF, or an uncovered red-flag symbol as *neutral* — not as bad
news. The evidence chips therefore distinguish three states, not two: applied,
present-but-ineligible, and absent. Collapsing the middle state would misreport
the model.

**Capped scores show both numbers.** When a policy ceiling holds a row below its
evidence score, the grid shows the decision score with the evidence score behind
it. Showing only the published number would hide the most important fact about
that row.

## Sign-up, trial and billing

- **Sign-up.** The email-code form creates an account for an unknown address
  (`shouldCreateUser: true`); `/login?trial=1` frames it as "Start your 7-day
  free trial". In Supabase, the **Confirm signup** email template must carry the
  `{{ .Token }}` code like the magic-link one does: paste
  `emails/confirm-signup.html` (see Setup, Auth).
- **Access** is read from the token's `plan` and `access_until` claims
  (`lib/billing.mjs`, `lib/auth.ts`). A token with no `plan` claim predates
  plans and is judged by `dashboard_allowlist`, as before. A signed-in person
  whose plan has run out is sent to `/pricing?lapsed=1`, not `/no-access`.
- **Pages.** `/pricing` (public, plans read from the `plans` table, never
  written into the page), `/account` (plan, status, renewal, cancel, deletion
  request), the trial banner in the app header. Checkout loads Razorpay's
  `checkout.js` on first press and calls `POST /api/billing/create-subscription`;
  the payment is trusted only when the `subscriptions` row reads as set up, then
  the session is refreshed so the claims catch up.
- **Preview without a database.** In `next dev`, `/billing-preview?view=pricing|account&state=signedout|trial|setup|lapsed|active|past_due|cancelled`
  renders both pages from made-up rows; `PREVIEW_TRIAL_DAYS=2` shows the banner on `/auth/preview`.
