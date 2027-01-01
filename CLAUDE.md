# Cupel — working notes

Daily equity research screener across two markets, NSE and US. `app.py` is the
composition root; the scheduled GitHub Actions workflows are the production
runtime, one per market.

## Commands

```bash
python -m pip install -r requirements.txt -r requirements-dev.txt
TRANSCRIPT_ENABLE_FINBERT=false pytest      # 1085 tests, ~35s
ruff check .                                 # must stay clean

MARKET=US python app.py                      # the same pipeline, US universe
```

Tests are `unittest`-style classes run under pytest. `TRANSCRIPT_ENABLE_FINBERT=false`
keeps the FinBERT path — and the torch import behind it — out of the run; CI and
the scheduled workflows set the same flag.

## Conventions

- **Logging, not printing.** Every module does `logger = logging.getLogger(__name__)`.
  `print()` is acceptable only under `tools/`, where console output is the interface.
- **Rounding goes through `screener.numeric`.** Use `round_half_up` /
  `round_series_half_up`, never bare `round()` on an exported number. Python,
  NumPy and pandas disagree at exact half-cent boundaries, and exports must be
  version-stable.
- **Missing vendor values go through `safe_float`** (`screener.numeric`), which
  treats `None`, `NaN` and stray text alike as "not reported".
- **Design: SOLID and DRY, at the codebase's own grain.** One owner per
  decision: the enricher gathers evidence, `screener/recommendation.py`
  weighs it, the publisher ships it. A rule lives in exactly one function
  and every caller asks it, never a copy of its arithmetic (e.g.
  `RecommendationPolicy._outlook_share`). Extend through config and the
  existing seams (`MarketProfile`, a scoring component, a policy method)
  rather than a branch in a caller. Small, single-purpose functions; no
  abstraction for one caller. Before adding a rule, grep for the place that
  already decides it.
- **Absent evidence is not a zero.** Scores are coverage-normalised: a component
  whose input was never reported leaves both the numerator and the denominator,
  and the result is shrunk toward neutral. Never let an unreported metric score
  as the worst observed value.
- **Every feature and fix ships with its unit tests** (owner, 19 Nov 2026). A
  change that adds or alters behaviour adds or updates a test in the same
  commit: Python under `tests/` (`unittest`-style), the dashboard as a
  `node:test` file beside the module (`dashboard/lib/*.test.mjs`, run by
  `cd dashboard && npm test`). The dashboard runs no component tests, so a
  rule a page or component decides (what shows, for which market, how a value
  is worded) goes in a `lib/*.mjs` function the component calls, and the test
  covers that function. Pure layout or copy needs no test. A bug fix adds the
  test that would have caught it.
- **Dashboard copy: no explainer text** (owner, 19 Nov 2026). A page or panel is its
  heading and its data. No subtitle saying what the page is, how a figure is built
  or how to use a control: it reads as unprofessional and text-heavy. The most a
  heading carries is a short source/date label (`NSE provisional · 19 Nov 2026`).
  Method belongs in a code comment, or behind an existing closed disclosure
  ("How it's counted"). Empty and error states still say what happened and what
  to do next.
- **Dashboard pages are static first: the Worker has 10 ms of CPU a request.**
  Cloudflare Workers Free allows 10 ms; one Next server render costs 60-600 ms,
  and a burst of overruns locks the whole site (Error 1102). So, in this order:
  a static page or file served from assets (zero Worker CPU); ISR/cache for a
  page that does not depend on the viewer; data read in the browser after render
  (Supabase `*_visible` views, or an object workers publish). An API route or
  server render is the last resort, only for what needs a secret (billing,
  webhook, admin), and never on a timer. A new feature states which of these it
  uses. Detail and measurements: "Boundaries that matter" below.
- **Every page readable in under 2 s, ideally under 1 s** (owner, 7 Nov and
  9 Dec 2026). A change that leaves a page slower than that is not done, as a
  failing test would not be. CI enforces what can be checked without a browser
  (`dashboard/lib/page-speed.test.mjs`, in `npm test`): no new server-rendered
  page (`SERVER_RENDERED_PAGES` in `lib/page-speed.mjs` may only shrink; a page
  that moves to `app/(static)` leaves it), every static page `force-static`,
  hashed build files cached `immutable` (`public/_headers`), and the Next
  server loaded lazily in `worker.mjs`. The time itself needs a signed-in
  browser, so a change to a page is measured on its preview alias before the PR
  (navigation and resource timing: first paint and the last data read, a few
  loads spaced out, never a burst on production) and the figures go in the PR.
  Measured 9 Dec 2026 (preview, India): stock and market pages paint in 0.5 s;
  Home's data is done at 4.1 s, Screener's at 6.0 s and Results' at 7.1 s, so
  those are the work left.
- **Reuse the component; never write a second one** (owner, 23 Dec 2026). Before any
  markup, look in `dashboard/components` for the part that already draws it, and extend
  that. A list of stocks is the screener's own grid (`ScreenerTable`; `MemberTable` for the
  stocks of an index, sector or industry), so it has the logos, live prices, sort and
  column picker every other list has. Any other table is `DataTable`
  (`components/data-table.tsx`): the caller gives the columns, nothing else. A stock is named
  by `StockIdentity` (logo, ticker, company), a percent change is `PercentChange`. A page
  that writes its own `<table>` fails `lib/shared-table.test.mjs`, whose list of older ones
  may only shrink.
- **Dashboard design follows `DESIGN.md`** (owner, 16 Dec 2026). Read it before
  any UI change, and reuse its components (Panel, SegmentedControl, PanelSheet,
  icon buttons, LivePrice) before writing new ones, so every page looks the
  same. Colour means direction or a health band; the key figure is the largest; detail opens
  in a sheet, never stretches a card. A new pattern a page adopts is added to
  `DESIGN.md` in the same change.
- **No explanatory footnotes in the dashboard.** A card or chart does not end
  in a sentence telling the viewer how to read it ("Net buying (buys less
  sells)…", "Both rows share one scale", "point at a session to read it"). The
  owner finds it unprofessional (18 Nov 2026). Units go in the values (`₹ cr`),
  labels in short headings and captions; how to use an interaction is said in
  its `aria-label`, for screen readers only. A caveat that changes what a number
  means belongs in a short label beside it, not a paragraph under it.

## Markets

- **`MARKET` selects the market; everything else follows.** `screener/markets.py`
  holds one `MarketProfile` per market — ticker suffix, timezone, session
  cutoff, benchmark index, universe source, currency. A profile supplies
  **defaults only**: every env var keeps its old name and precedence, so an
  unset `MARKET` resolves to exactly the NSE values the pipeline used before it
  was market-aware. That property is what the test suite asserts, and it is why
  adding a market did not disturb the existing one.
- **The scoring layer is market-agnostic and must stay that way.**
  `screener/scoring/`, `factors.py` and `stage.py` are cross-sectional *within
  one run's frame*, so a US run ranks US stocks against US stocks with no
  changes. Never introduce a market branch into a score.
- **Env vars named `*_INR` and `*_IST` are read as market currency and market
  local time.** `MIN_AVG_TURNOVER_INR` is dollars on a US run;
  `MARKET_BAR_COMPLETE_AFTER_IST` is 16:00 ET. The names are kept for
  compatibility with the schema, the publisher and existing workflows, and
  renaming them would cascade for no behavioural gain.
- **`market` is part of every read-model key.** A symbol does not identify a
  company across exchanges — TCS is Tata Consultancy on NSE and The Container
  Store in the US. Any new query against `screener_snapshot` or
  `screener_history` must filter on it, and chart price series live under
  `price-series/{MARKET}/` in Storage; `DashboardRepository` is scoped to one
  market at construction so it cannot be forgotten.
- **US annual statements come from SEC EDGAR; Yahoo is the fallback.**
  `STATEMENT_SOURCE=edgar` (set in the US workflow) makes
  `FinancialStatementCollector` ask `screener/edgar.py` first and Yahoo only
  for what EDGAR cannot serve -- filers reporting in another currency, a ticker
  SEC does not list. EDGAR's facts are rebuilt into Yahoo-shaped frames, so
  `derive_statement_factors` is shared and the scoring layer still has no
  market branch. SEC rejects clients that name no contact: the address lives in
  the `SEC_USER_AGENT` repository variable, and without it the run warns and
  uses Yahoo throughout. Measure the two sources against each other with
  `python -m tools.compare_statement_sources`. Prices and quote metadata
  (`Ticker.info`) are still Yahoo's.
- **NSE quarterly results come from the exchange's filings, stored once; Yahoo
  is the fallback.** `workers/quarterly_filings.py` (the Quarterly filings
  workflow, dispatch-only: cron-job.org calls it every 15 minutes and once a
  day with `full=true`; do not add a `schedule:`, it would double every run)
  is the only job that reads NSE's integrated-filing index and its
  documents. Since NSE's API refused scripts (3 Dec 2026) the index is the archive
  host's results feed (`--source archive`, the default; `--source api` for the old
  index and `--full`). A feed holds only its latest 20 items, so `workers/nse_feeds.py`
  (the NSE feeds workflow, dispatch-only, cron-job.org every 5 minutes, every day; the
  workers run it too) keeps each feed in R2 (`live/NSE/feed-{results,shareholding,announcements,board-meetings}.json`,
  14 days), reading each new document once for its symbol (the document's, renamed by
  `symbolchange.csv`), quarter and basis (`screener/nse_archive.py`). Announcements and
  board meetings link PDFs, so their company's name is looked up in EQUITY_L and the SME
  list (`company_symbols`; a fund, trust or debt issuer is not kept); every announcement
  reader (transcripts, call recordings, upcoming events, company documents) takes its
  records from there, with the attachment address as `seq_id`, and fetches PDFs from the
  archive (`nse_archive.download`). A results filing's id is
  `if:<document number>`, so a filing stored from the API is read once more. It parses each filing once into `quarterly_filings` (one row
  per symbol, quarter and basis; a revision replaces the row; a
  `PARSER_VERSION` bump re-reads them all) and redraws the Financials tab
  for every company it stored a filing for.
  Four readers, none of which fetches anything itself: the stock page's
  quarterly results (`workers/financial_statements.compose_quarters`: every
  filed quarter from its filing, consolidated where the latest quarter was
  filed so -- unless only the standalone filings reach the year-ago
  quarter, a company just begun to consolidate; the Results page's card
  opens on the same basis; Yahoo only for quarters with no filing, minus any line that
  disagrees with the filing on a shared quarter -- a broker's net revenue,
  pretax profit counting associates); the screener's `Revenue_Growth` and
  `Earnings_Growth` (`screener/quarterly_results.py`, by the backtest's own
  rule, `backtest.fundamentals.QuarterPanel`: both quarters on one basis,
  profit not EPS, no rate on a non-positive base; read only where the run
  has Supabase credentials, so a validation dispatch keeps Yahoo's); and the
  bell's results events. Banks and insurers file a different statement,
  parsed by `FINANCIAL_TAGS` into the page's rows as Yahoo means them (a
  bank's revenue is net interest income plus other income); they are stored
  for the stock page, the Results page and the bell, but the screener keeps
  Yahoo's growth for them (`DISPLAY_ONLY_TAXONOMIES`), as for a company
  with no year-ago filing, and one where Yahoo is already on a later quarter; see `quarter_results_*` in
  the run diagnostics. The fourth is the dashboard's Results page and its
  Analysis tab (`dashboard/lib/results-data.ts`, `analysis-data.ts`), which read no
  table: `workers/result_objects.py` publishes each quarter end as two R2 objects,
  `live/{MARKET}/results/{end}.json` (who reported, newest first) and
  `results-lines/{end}.json` (every filing's figures). A run rewrites the quarters it
  stored a filing for, the daily full run all thirteen kept (the running quarter's is
  empty until it ends); US results rewrite all each run. The browser holds the whole
  quarter, so filters, search and growth rules ask for nothing. Home's season card
  still reads the table through the `quarterly_result_feed` view. The table is in
  `storage/quarterly_filings_schema.sql` and must be applied by hand. Measure the two sources with
  `python -m tools.compare_quarter_growth_sources`. The index begins in
  April 2025; the older endpoint `backtest/filings.py` reads ends that
  January. A filing that states only a half year (MTARTECH, Sep 2026) is stored
  as its quarter, less the earlier quarters on the same basis (`PARSER_VERSION` 4).
  A filing the worker could not store (a fetch the archive refused, or a file format the parser does
  not read -- the latter listed by the full run only) is written to a `filing-attempts` artifact of the
  workflow run (JSON, kept 14 days) with its reason, and counted in the run's summary; no table.
  Annual statements, valuation ratios and prices are still Yahoo's.
- **A results filing's segments and balance sheet are in D1's `filing_details`, apart from
  `quarterly_filings`.** `screener/filing_details.py` reads both from the document the Quarterly
  filings worker already holds (no extra fetch): revenue, result, assets and liabilities by
  segment each quarter, the balance sheet each half year. The table is D1 only, hand-laid
  (`storage/d1/filing_details.sql`, evidence database, created by the nightly `apply`), because the
  dashboard reads `quarterly_filings.lines` whole; a failure writing it never loses the result.
  `workers/filing_details.py`, a step of the daily full run, reads what is missing or was read by
  an older `PARSER_VERSION` (its own, not `quarterly_results`'). `segments.reconciled` says the
  segments add up to filed revenue or total income within 1% (95% do: 232 of 244, 19 Dec 2026); the rest
  are as filed, with the company's `note` (Reliance's include GST). Insurers are not read. Nothing
  scores it.
- **Banks' NPAs, margin and capital are in D1's `bank_quality`, read from their results filings.**
  `workers/bank_quality.py`, a step of the daily full run, reads the BANKING filings in `quarterly_filings` it has not
  read (hand-laid, evidence database, no model): gross and net NPA, return on assets and CET1 as filed, put in one unit
  against the filing's own amounts and left null where they contradict it (`screener/bank_quality.py`). `nim_calc` and
  `credit_cost` are worked out on balances interpolated between half-yearly sheets: a trend, 0-0.6 points under the
  NIM a bank states. NBFCs file no NPAs there. A bank is judged on these and price to book, never PEG (owner, 24 Dec
  2026). Nothing scores it.
- **A company listed on BSE alone is screened in the NSE run as `SYMBOL.BO`.**
  `NSE_UNIVERSE_SOURCE=nse_with_bse_only` (set in the NSE screener and price
  series workflows) adds every mainboard company whose ISIN NSE does not list,
  read from the last five BSE bhavcopies (BSE's APIs refuse scripts and
  headless browsers alike). The symbol is its Yahoo ticker, so it can never
  equal an NSE symbol and `ticker_for` passes it through; `is_bse_only`
  (`screener/markets.py`) is the one test for it. Prices, statements, live
  quotes and charts are Yahoo's; NSE's filings, shareholding, impact cost and
  transcripts have nothing for it and degrade. Its results and shareholding
  filings come from `workers/bse_source.py` (written by the owner; the repo
  itself never fetches from BSE): `workers/bse_filings.py`, a step of the
  Quarterly filings workflow, turns them into NSE index records and stores
  them through `workers.quarterly_filings` and `workers.shareholding`, so every
  reader of those tables shows them. Until a filing is stored, its results
  event is its stored statements gaining a quarter, as in the US. The dashboard shows it as
  `SYMBOL` tagged BSE (`dashboard/lib/listing.mjs`).
  In every market, a session a name did not trade is still a session: Yahoo
  carries the close forward with zero volume and the collector keeps that bar;
  only a name with no volume anywhere in the window is dropped.
- **SME companies are in the NSE run (`NSE_UNIVERSE_SOURCE=nse_with_sme`), on
  one combined ranking with the mainboard.** NSE Emerge's list
  (`SME_EQUITY_L.csv`, bare symbol, Yahoo `SYMBOL.NS`) and BSE groups M/MT not on
  NSE (`SYMBOL.BO`) join the universe; an unset value still means
  `nse_with_bse_only`. `Is_SME` is a display flag, never read by scoring. An SME
  is admitted to the scored frame only once it has a statement record
  (`FinancialStatementCollector._record_coverage`), so the 0.95 statement-coverage
  guard is unchanged; so admission can change day to day and shift every rank
  slightly. An SME with no statement record, or under 60 sessions of bars, is
  appended to the export after ranking as an `UNRATED` row (`recommendation.unrated_rows`):
  no score, no rank, and `Unrated_Reason` says why. `Is_SME` and `Unrated_Reason`
  are snapshot columns (`is_sme`, `unrated_reason`), deliberately not rating
  fields so every viewer reads them; apply `dashboard_schema.sql`, then
  `rating_access_schema.sql` (the `*_visible` views carry them), before the
  publisher that writes them. Yahoo prices about half the NSE SME list (7 Nov 2026
  sample); the rest drop at the no-price filter. The bhavcopy bar fallback keeps
  its EQ/BE series. SME results filings are read from the exchange's own
  `index=sme` (`quarterly_results.read_boards`; a failure there leaves the mainboard run
  whole) into `quarterly_filings`. Most SMEs file half-yearly, and a longer period is never a
  quarter: `quarterly_results.stored_lines` keeps every quarter line empty and carries the
  figures as filed under `lines.cumulative` with `lines.period_days` (181/182). Growth, the
  trailing year and the feed read the quarter lines only, and `facts_frame` skips any row with
  `period_days` over `MAX_QUARTER_DAYS`; a dashboard that shows a half-year reads `cumulative`.
- **A young listing is shown, not dropped.** Under `MIN_PRICE_SESSIONS_REQUIRED`
  (60) sessions a name cannot be scored. On NSE, `workers/new_listings.py` lists
  the mainboard ones apart (by listing date; a chart from the second session);
  in every market without that worker (`MarketProfile.new_listings_worker`, the
  US today) the run appends it to the export as an `UNRATED` row, so it is
  searchable with a page and a chart (Anthropic, `ANT`, listed 19 Nov 2026). A
  company that moves from BSE to NSE starts a new `.NS` line on Yahoo: under 60
  sessions, its BSE bars (`BSE_Symbol`'s `.BO`) are put before its NSE ones
  (`session_bars.prepend_earlier_listing`), so it stays rated; see
  `technical_bse_history_spliced_symbols`.
- **An NSE SME name Yahoo has no history for is priced from the bhavcopy.**
  With `SME_BHAVCOPY_PRICES_ENABLED` (NSE workflow) `screener/sme_bars.py` keeps
  the SM/ST/SZ rows of every daily file for ~2 years in `reports_advanced/sme_bars.csv.gz`
  (workflow cache `stock-screener-sme-bars-v1`), fetching only the sessions it lacks:
  a cold start is ~500 files (~6.5 min, 2.4 MB), then one a run. It is asked only
  for an SME symbol Yahoo returned nothing for, or whose bars stop short of the session (Yahoo does not carry a quiet SME name forward); a session the name did not trade
  is carried forward with zero volume, as Yahoo does. Bars are unadjusted and go
  through the same price-basis restatement as Yahoo's. See
  `technical_sme_bhavcopy_priced_symbols`. Charts (price-series) still need Yahoo.
- **A BSE-only name BSE's file shows did not trade is carried to the session.**
  Yahoo does not carry a quiet `.BO` name forward (9 Nov 2026: 42 of 42 lagging
  sampled names were absent from that day's BSE bhavcopy; every name Yahoo had
  was in it), which held the alignment guard at 88.9% < 90%. `UniverseResult.bse_traded`
  names the universe's `.BO` symbols in the newest bhavcopy; when that file is the
  expected session's, `session_bars.carry_quiet_session` gives a name not in it a
  zero-volume bar at its last close (last bar within a week). A name BSE traded
  that Yahoo lacks stays behind: that is real lag. See
  `technical_quiet_session_carried_symbols`.
- **The stock page's candles are KLineChart over Yahoo's bars, in both markets.**
  Our line chart (`components/stock/price-chart.tsx`) is first; Candles
  (`components/stock/candle-chart.tsx`, `klinecharts`, loaded only in the browser)
  draws 5m/15m/1h/D/W/M bars read through `/api/candles` (`lib/candle-gate.mjs`),
  which `worker.mjs` answers before Next loads: the viewer's token checked, Yahoo's
  v8 chart passed through unparsed and kept in the edge cache for the interval's
  `ttl` -- one read per interval opened, never on a timer; the live quote moves the
  last bar. Defaults are SMA 50/200, volume, the RS line -- the stock against its
  own sector's level (`sectors/{MARKET}/{slug}.json`, read by the page already, so
  D/W/M only; no RS pane intraday), in percent since the first bar on screen, and the
  screener's daily RS rating (`screener_history_visible.rs_rating`, read in the browser;
  only as far back as the runs go, and absent while `screener_history` is on D1, whose
  copy keeps no `rs_rating`). Drawings
  are kept in the viewer's localStorage per stock (`lib/chart-drawings.mjs`). The bars
  are Yahoo's, not restated for demergers or rights issues, and Yahoo grants no licence
  to show them to others. TradingView's widget is gone: it refused NSE symbols, and BSE
  was end-of-day. `BSE_Symbol` stays in the export. What aayq's chart has that ours
  has not, tool by tool: `docs/chart_parity.md`.
- **NSE index candles are NSE's own daily bars, in the stock page's chart.**
  `workers/index_bars.py` (a step of the Market breadth workflow's NSE job) keeps every
  index's OHLC from the archive's `ind_close_all_DDMMYYYY.csv` (ten years, one file a
  session; the first run fills it in ~6 min) in R2 (`index-bars/NSE/history.csv.gz`) and
  writes one `index-bars/NSE/{slug}.json.gz` per equity index on NSE's live indices page,
  grouped as NSE groups them (`allIndices` on nseindia.in; the last directory's groups when it
  refuses), then `directory.json`. Fixed income, India VIX and Nifty 50's leveraged, inverse and
  dividend-points indices are left out (owner, 6 Dec 2026). The index pages draw them with the
  same `CandleChart` (`index` prop: D/W/M only, W and M folded in the browser by `periodBars`;
  the live index quote moves the last bar), read through `/api/objects` (worker.mjs, no Next);
  `getIndexDirectory` adds them (`withNseIndices`), so they are searchable and listed by group
  on `/indices`, now a Market tab page. Sector pages link their NSE indices (`sectorIndices`).
  The same step stores each index's constituents from niftyindices.com
  (`index-members/NSE/{slug}.json`; ESG, Shariah and USD indices publish none), each index's
  close and 1D/1M/1Y in the directory, and
  `index-members/NSE/symbols.json`, each stock's indices, which the stock page lists by NSE
  group (`byNseGroup`). `next dev` reads the real R2 bucket (`remote` in `wrangler.jsonc`).
  No Yahoo; no intraday (NSE's API holds only the current session). Nothing scores it.
- **The Indices page draws every index from one object a market.** `/indices` is static
  (`app/(static)/[market]/indices`): one ranked table, a chart a row, one range from 1D to Max. It reads
  `index-bars/{MARKET}/lines.json.gz` (a year of daily closes of every index, ~77 KB) and then
  `lines-long.json.gz` (each week's last close, for 3Y, 5Y and Max), written by `workers/index_bars.py`
  (`put_lines`) for NSE and by `tools/publish_market_breadth.py` (`publish_index_lines`, Yahoo's closes)
  for the US. Its 1D lines are `live/{MARKET}/intraday.json` for the indices Yahoo serves
  (`MarketProfile.charted_indices`) and `live/NSE/index-days.json` for the rest: the quote run already reads
  every NSE index's level (`allIndices`), and adds that one level a run to the day's object
  (`publish_index_days`). A day that starts late or skips runs is read whole from NSE's own index charts
  (`workers/index_days.py`: one request an index, so never on every run), and `workers/index_bars.py`
  writes the whole day once more each evening. An index with no line today draws the past month,
  labelled 1M, as Home does: never a blank. The Breadth page has no index charts. Rules in `dashboard/lib/index-lines.mjs`; an index younger than a range has no change over it.
- **NSE prices are Yahoo's, with one bar from the bhavcopy when Yahoo lacks it.**
  `PRICE_BAR_FALLBACK_ENABLED` (set in the NSE workflow) lets
  `screener/session_bars.py` fill a symbol's missing expected-session bar from
  NSE's daily file -- only that bar, only when it continues Yahoo's history.
  The patched symbols are listed in the run diagnostics under
  `technical_session_bar_patched_symbols`. There is no US source, so a Yahoo
  gap there still fails the alignment guard.
- **A change of price basis is restated from the bars, in the chart and in
  the screen.** Neither NSE's action feed nor Yahoo can be drawn or scored as
  served: the feed has no ratio for a demerger or a rights issue, quotes ISINs
  the security never traded under, misdates some actions and omits fund unit
  splits; Yahoo adjusts for neither demergers nor rights issues and
  back-adjusts some splits only part of the way. Each leaves a cliff of 30-90%
  that no holder took. Two rules in `backtest/corporate_actions.py` size a
  change from the security's own bars: `ex_date_price_factor` (previous close
  over the ex-date open, for an action the feed names) and `open_gap_factor`
  (an open beyond `MarketProfile.max_open_gap` was not traded to -- NSE caps
  its opening auction at 20%; the US does not, so the rule is off there).
  `workers/price_series_publisher.reconcile_with_prices` applies both to the
  chart and checks every stated ratio against the gap the price actually
  showed. `PRICE_BASIS_RESTATEMENT_ENABLED` (set in the NSE workflow) makes
  `screener/price_basis.py` apply both to Yahoo's adjusted close and drop
  single-session bad prints; see `technical_price_basis_restated_symbols`,
  `technical_bad_print_symbols` and `technical_action_ledger_status` in the
  run diagnostics. All of it is display-grade: the backtest still excludes a
  position that spans a demerger, rights issue or buyback.
- **An action is keyed by ISIN, then ISIN core, then ticker as of the
  ex-date** (`AdjustmentTable.key_for`). Keyed on the feed's ISIN alone, a
  split whose ISIN the archive never saw matches no price row and is silently
  dropped.
- **Notifications are events derived from data other jobs already collect.**
  `workers/market_events.py` (a step in the Quarterly filings and Financial
  statements workflows; the frequent runs pass `--no-statements`, leaving
  statement events and the prune to Financial statements)
  writes `market_events`, one row per `(market, kind, symbol, event_key)`,
  written once: a `results` event from the stored NSE filings (so the bell
  never announces a quarter the page cannot show), or in the US from
  the stored statements gaining a quarter (no filing index there, so the first
  sighting of a company is a hidden baseline, not an announcement), and a
  `transcript` event from the transcript tables. The dashboard's bell counts
  events recorded after the viewer's `notification_reads.seen_at`, scoped to
  their watchlists when they have any. Display evidence only: nothing scores
  it. A new kind is one function in the worker and one entry in
  `dashboard/lib/notifications.mjs`; the tables are in
  `storage/notifications_schema.sql` and must be applied by hand.
- **An NSE call is read the evening it is held, from its recording; the filed
  transcript replaces it.** A company files its transcript days after the
  call but a "link of recording" notice the same evening. The Earnings call
  recordings workflow (`workers/call_recordings.py`) downloads the audio the
  notice names, cuts it at pauses, transcribes one piece per runner with
  `faster-whisper` (`requirements-speech.txt`, outside the production lock),
  and stores the text as an ordinary transcript whose document's
  `extraction_method` starts `speech:`. Tone, outlook and the screener read
  it unchanged -- no scoring code knows the difference. When the transcript
  worker stores the filed transcript it deletes the recording's
  (`delete_speech_transcripts`): left beside it, the recording would be that
  call's "previous quarter" in `latest_transcript_sentiment`. Which transcript is of
  which call is told by date (`FILED_WITHIN_DAYS`, 14, `transcripts/periods.py`), never by
  quarter: a company holds a second call in a quarter, and HFCL's of 14 Dec 2026 was refused
  because October's was stored. Half the
  notices name an audio file; `transcripts/recording_sources.py` resolves
  some of the rest -- a shared-drive file, or the one recording of this
  quarter on an investor page, told by its name or, since most are named by
  the conference provider's number, by being the only audio file uploaded in
  the week of the notice. Every page a notice names is tried, the deepest
  first (the home page in its letterhead is a link too), including an
  address printed without `http`. A page that builds its player with a
  script, loads it only when a row is opened, or refuses a plain request is
  opened in the runner's Chrome (`transcripts/page_browser.py`,
  `CALL_RECORDING_BROWSER` in the workflow): what the page labels as a
  call's audio is clicked and the file it then asks for is taken, nothing is
  played, and the site's own investor pages one link in are opened the same
  way. Every rule takes nothing rather than choose between recordings, and a
  file the site says was uploaded more than six days before the notice is
  never taken, whatever it is called. These are rules about pages, not about
  companies: none names a site. A run spends at most
  `browse_seconds_per_run` in the browser and leaves the rest of the
  notices, unmarked, for the next run. A video is never fetched: the video
  site refuses a hosted runner's address (13 Oct 2026).
  No third party's transcript is read: the one vendor that publishes them
  openly was asked and requires a licence (13 Oct 2026). A recording not in
  English, or a call
  with no recording to fetch, waits for the filed transcript. The speech
  text has no speaker labels, so the tone score reads it as one voice -- its
  agreement with the filed transcript's score has not been measured yet.
  `workers/concall_feed.py` derives `concall_feed` (one row per call, no
  text) for the dashboard's Concalls page. Its `call_date` is the day the call was
  held: its recording's, or the one day in the two weeks before the filing the company gave
  notice of a recording (`noticed_on`; `company_documents`). `transcripts.call_date` is the day
  the transcript was filed, which the row's outlook keeps as `Transcript_Read_Date`: a run knows
  the call by that date, and the stock page matches the two on it. Since 19 Nov 2026 it lives in D1
  alone: every step that runs the worker sets `TABLE_BACKEND_D1=concall_feed`,
  the D1 backfill no longer copies it (out of `ORDER` in `tools/d1_tables.py`),
  and the dashboard reads it from D1 whatever `TABLE_BACKEND` says
  (`D1_ONLY`, `dashboard/lib/db/table-backend.mjs`); the browser's score
  preview gets outlooks from `/api/live?kind=calls`. Supabase's table
  (`storage/concalls_schema.sql`) is frozen at that day and is still where
  the D1 layout is described from: a new column goes on both.
- **The Concalls page reads R2, not `concall_feed`.** `replace_concall_feed` writes, beside the
  table, `live/{MARKET}/concalls.json` (the newest 150, all the plain page shows, ~35 KB sent) and
  `concalls-all.json` (every call of the window, read once a filter or a search is on). Upcoming
  dates for Results and Concalls are `live/{MARKET}/upcoming.json`, written by both upcoming workers.
  An expired edge copy of a Tools object (`STALE_OBJECTS`, `lib/object-gate.mjs`) is served at once for
  up to an hour while a new one is read behind it; never a live one. `/api/d1` keeps an answer at the edge for a minute (`READ_TTL`), keyed by the query and whether
  the viewer is an admin.
- **Management's sentiment on the Concalls page is the outlook score in a
  word.** `workers/concall_feed.management_stance` reads the call's outlook
  score into a band (`sentiment.outlook.stance_from_score`: bullish from 72,
  optimistic 62, neutral 53, cautious 45, bearish below) and quotes the
  scored statement that moved it most that way. The bands sit where the
  stored scores fall -- median 59, 85% above 50 -- because the ranking
  measures a call against the median call, not 50. No request asks for it:
  asked of the model, the label cost more than the outlook (a request of its
  own with thinking on, some 17,000 tokens a call) and moved nothing that
  ranks; asked as a field of the extraction it read most calls neutral; asked
  how upbeat management sounded, nearly all optimistic (14-15 Oct 2026). To
  make the label better, make the outlook score better. Do not label a call
  from the word-list tone score: its risk component counts vocabulary, and
  called a wealth manager "Bearish" for discussing market risk.
- **Operating figures (ARPOB, ARPU, capacity) are read from calls and decks, stored once, folded per company;
  nothing scores them.** `workers/company_facts.py` (the Company figures workflow, dispatch-only; never a
  `schedule:`) reads each NSE call and investor deck in parts on the free GLM 5.3 (`sentiment/company_facts.py`: the
  model copies a figure as printed, code converts and checks it; a deck keeps its slide layout, `slide_text`) into the
  D1 table `fact_readings` (`storage/d1/fact_readings.sql`, hand-laid, no Supabase twin; `TABLE_BACKEND_D1`), one row a
  document, every figure kept with the check it failed (`held`). `screener/business_figures.py` folds a company's rows
  into R2 `business/NSE/{SYMBOL}.json`: a series per driver, part of the company and version of the accounts, plans
  apart. Drivers are named per industry in `screener/industry_drivers.json`, with the names companies use for each:
  edit it by hand, then run `--publish-all`; no document is read again. After a change to the checks of a slide itself
  (`verified_facts`, `slide_panels`) run `--recheck`: it fetches the stored decks and checks their stored figures again, asking no model. Two values for one slot show neither, and a
  value that lost its scale is held. A deck is sent without the slides that name no driver and
  talk of no operations (`charted_slides`). Accuracy by hand, 19 Dec 2026: 94 of 100, and 93 on GLM 5.3 Flash, which reads what both
  free models (the commitments ledger's) fail on, only when `max_cost` is given. A section no reply can be had for is stored as a held
  fact (`UNREAD`) and the rest of its document kept; a run with no budget stops once both free pools are busy.
  The request names the industry's charts with their meanings, and the model says which each figure belongs on (`chart`).
  `sentiment/slide_panels.py` then checks a slide's figure by where its words stand: the title over a bar, the period under
  it, a table's columns and headings. Where it cannot tell (two bars for one year, told by colour), the figure is held.
  On six decks' 215 key figures (20 Dec 2026): 63 charted before, 77 with the charts named, 169 with the place checked too.
  GLM 5.3 Flash, paid, finds 152 of them (asked as `:floor`, the providers' slow lanes: 41% cheaper, 100 of 113 key figures against 93, 22 Dec 2026);
  only the latest quarter's documents are read (`SINCE_DAYS`); it quotes bare numbers, so a part told by colour alone, a name that
  says another measure and a lone number with no place are held.
  A name the dictionary does not hold is sorted into its charts by both free models (`sentiment/figure_names.py`, two small
  requests a company with a new name): each driver's `means` says what belongs on it, code offers only the charts whose unit
  fits, and a name is charted only where both agree, never over a listed name's figure. They also say which parts are one
  ("Warora", "Warora Power Project"); two a document gives two values stay two. The answer is kept on the facts (`driver`,
  `part`, `named`), asked once, and again when a `means` or the prompt changes: run `--names`. Measure a change with
  `python -m tools.figure_names_trial` against the hand-made sheet (`tests/fixtures/company_facts/figure_names.json`).
  A company has the list of its NSE industry, of its sub-industry (`screener/sub_industries.json`, named in a list's
  `industries` as "Basic > Sub") and of any other business its own figures show (`with_its_businesses`); a rebuild logs
  each measure a quarter of an industry's companies print that no list of theirs charts.
  Every NSE industry has a list since 20 Dec 2026 (83 groups; the first 19 were the trial's alone, and 784 companies
  with a deck had none): `tests/test_industry_drivers.py` fails when NSE names one no list has. How an industry writes
  its measure (KL, quintals, MMSCMD, cases; "60,000 MTPA" for metric tonnes) is turned into one unit by `_MEASURES`.
  A rule is about a kind of mistake, never a company: measure it on the trial figures, and test it in
  `tests/test_company_figure_rules.py`. A document whose revenue and profit are another size than the filed ones is left out. Design: `docs/company_facts_design.md`.
- **A figure is put on its company's own line by a model that knows the company (`--place`, by hand; not live yet).** The reader
  above meets every number as a stranger: Lloyds' "next year, around 9.5 million tons", said of pellets, was read as iron ore.
  `sentiment/figure_placement.py` gives a second reading the company's memory, which is its published file (every product with the
  figures settled so far) and its open promises, beside the passage; the model picks a line and closed answers and never supplies
  a number or sees how the figure was read. Code compares (`objections`, `settle`): kept at once where they agree; held, or
  moved to another line, only once a second model says the same; `placed` on the stored fact says which, so a figure is asked
  about once (again when the prompt changes). Every plan and a call's actuals are placed; a deck's actuals are not. Never
  add a company's wording here: a mistake is fixed in what the model is told or in what every answer means. The placers
  (`PLACERS`) are free and none is a GLM, which is what read the figures; the paid one is asked only within
  `--place-max-cost` (0). A plan is management's latest word: a placed later document's target replaces an older one. Tonnes and
  counts said of the standalone company fill the periods a line lacks; money and margins never do. `--unplace --symbols …`
  takes a company's placing back. Design and the hand
  check: `docs/figure_accuracy_design.md`.
- **A company's yearly research spend is read from its annual report, no model, into one R2 object; only the admins' Cupel's Blend reads it.**
  `workers/research_spend.py` (a step of the Company figures workflow, 40 reports a run) reads each newest `annual_report` link
  of `company_documents` once, to memory, and keeps one row a company in `live/NSE/research-spend.json` (~1 MB, no table, no PDF
  or text kept). `screener/research_spend.py` is the one owner of how a report is read: the legal section first
  (Rule 8(3)), the group's figure over the parent's where the report confirms it (its sales, from the stored statements, tell the two apart and refuse an absurd one), and a figure from elsewhere only when a second
  place agrees. `running` came off profit and `capital` did not (M&M: Rs 1,004 of 5,691 crore), so only `running` may be added back
  to a profit. Rs crore. A state other than `amount` says what the report says (`nil`, `inside`, `not applicable`, `no amount`).
  A report is 13 MB on average, 80% pictures: never fetch them all on a home line, or in one go from the exchange. Sectors that
  make nothing are not read (`NO_RESEARCH`). After a change to the reader raise `workers.research_spend.READER`: the hourly step
  then reads every report once more, 40 a run, over about two days.
- **Each company's commitments ledger is D1 only, read by the free GLM 5.3; nothing
  scores it.** `workers/commitments.py` (the Commitments ledger workflow, dispatch-only:
  started by transcript-sentiment.yml's `start-highlights` job as soon as its transcripts are stored
  and in the Concalls feed, and by cron-job.org hourly for what is left, body
  `{"ref":"main","inputs":{"limit":"75"}}`) reads each
  company's oldest filed NSE call not yet in its ledger, given the ledger's open entries
  (`sentiment/commitments.py`: one request a call, an 8-step prompt, quotes checked
  against the transcript; status rules decided in code, e.g. "on track" needs
  management's own word and a commitment done on first hearing is a result, dropped).
  Readings go to `commitment_readings`, ledgers to `commitment_ledgers` (one row a
  company, `call_ids` the calls applied; `storage/d1/commitment_*.sql`, hand-laid,
  evidence database). The reader is OpenRouter's `z-ai/glm-5.3:free` (owner, 16 Dec 2026):
  1,000 requests a UTC day for an account that bought $10 of credits, no token cap; a run
  stops 25 short of it rather than pay. The free model is one provider's pool shared by every
  OpenRouter user (Decart; up 67% of an evening's half hour, 16 Dec 2026): its 429
  (`upstream_provider_shared_pool`), like any other failure, sends the call to a second free model,
  `prime-intellect/intellect-4:free` (the same 1,000 a day; it always thinks first, so `THINKING_ROOM` gives it
  48,000 more tokens, and its paid version costs four times Flash: never use it; a pool that refuses is left alone for a minute, doubling to 15), then to the paid GLM 5.3
  Flash (~$0.002 a call) within `--max-cost` ($0.20 a run; 0 reads free only). Waited out instead,
  it held every worker and runs read 1-33 calls of 75 (19 Dec 2026). A run that had calls to read
  and read none is red; its page shows what it left. The same worker did the backfill (~3,500 calls,
  a round per company at a time). Trial and prompt work: `python -m tools.commitments_trial`
  (Token Harbor locally; nothing stored). After each run the worker rewrites `live/NSE/call-highlights/{SYMBOL}.json` for every company it read (`publish_highlights`: each read call's highlights and the result announced up to 45 days before it), which the stock page's Earnings calls tab reads through `/api/objects` (a Concalls row links to it on its call); `--publish-all` rewrites every company's. Each highlight carries a tone (positive, negative, neutral; `PROMPT_VERSION` 2026-12-17; earlier readings have none). The outlook and the commitments stay two requests a call: one request asking for both (17 Dec 2026, JUBLINGREA on one model) kept the outlook but listed 10-14 of the 25 commitments the commitments prompt alone found, on both tries. Every workflow reads the outlook on the same free model (`tools.extract_transcript_outlook --free-first`, the worker's `Reader` with its request swapped; a busy pool is waited out there, paid Flash only after another failure), since 17 Dec 2026, between seasons: free GLM 5.3 reads a call differently from the paid Flash, so recut `STANCE_BANDS` after the next season's first ~200 calls. Never several free accounts to multiply an
  allowance: Token Harbor's terms forbid it (s. 3).
- **Said vs did and dropped guidance are stored beside a call, never scored.**
  With `OUTLOOK_PROMISE_TRACKING=true` (off by default) `workers/concall_feed.py`
  adds to a call's `outlook_detail` (`sentiment/promises.py`): the growth it
  guided for `FY27` / `H1 FY27` against the filed quarters of that period
  (`kept`, `missed`, `not_yet_due`; company-wide revenue or profit only, 2
  points of tolerance), the company's kept/missed count up to that call, and whether guidance
  it gave last call was not restated. The feed grades against today's filings;
  a point-in-time check must pass `as_of` = the call's date to `guidance_outcome`. Margin, order-book and capacity
  statements hold no figure the filings carry and are not checked. Nothing in
  `screener/` reads either: they enter the ranking only after a point-in-time
  check shows they add to it. No weight in `outlook_items` changed, so no rescore.
- **The outlook model is paid in production and free in development.**
  `sentiment/llm_provider.py` sends the request to OpenRouter in GitHub
  Actions -- and refuses Token Harbor there -- and to Token Harbor's free
  DeepSeek model on a developer's machine, unless `--provider openrouter` or
  `OUTLOOK_PROVIDER` says otherwise; a missing free key is an error, never a
  fall back to the paid one. Local runs read the production Supabase and the
  screener reads the latest outlook of any model, so a Token Harbor reading
  is a trial: printed, never stored. The free allowance is 5M tokens a
  rolling week, about 400 extractions; a spent allowance stops the run
  (`QuotaSpentError`) rather than failing every call after it. One
  exception, by hand: the September 2026 quarter's 247 calls were re-read
  with the October prompt on Token Harbor and stored (29 Oct 2026); their
  `model_name` starts `tokenharbor/`. Two models reading one call rank it
  differently (0.65 Spearman against the stored GLM readings), so the score
  carries the reader as well as the call.
- **Outlook weights score a reading; they are not part of it.** After a
  change to `sentiment.outlook.outlook_items`, run
  `python -m tools.rescore_transcript_outlooks` before the next screener run
  and recut `STANCE_BANDS` at the same shares: the ranking compares each call
  with the run's median, and calls scored under two sets of weights are not
  comparable. No model is asked anything.
- **NSE shareholding and bulk/block deals are display evidence, read from the
  exchange.** `workers/shareholding.py` (a step of the Quarterly filings
  workflow) stores each quarter's shareholding pattern, parsed once from its
  XBRL by `screener/shareholding.py`, in `shareholding_patterns`, and the
  exchange's deal history in `bulk_block_deals`; the stock page's Shareholding
  tab (NSE only) reads both. The SME board (`index=sme`) is read beside the mainboard by
  `quarterly_results.read_boards`; a failure reading it leaves the mainboard whole. FII and DII are the filing's own "Institutions
  (Foreign/Domestic)" subtotals and public is the rest, as StockScans and
  Screener print it; a group nobody is in is 0, since a complete filing omits
  its subtotal. Filings before September 2022 have no such split, so the
  sweep starts there. The deals export's JSON stops at 70 rows; its CSV form
  (`csv=true`) is complete. Since NSE's API refused scripts (3 Dec 2026) the worker
  reads the archive host by default (`--source archive`): the shareholding feed kept
  by `workers/nse_feeds.py` (below), keyed `shp:<document number>`, and the day's
  `bulk.csv` / `block.csv`. Neither holds history (the tables already do), so `--full`
  means something only with `--source api`. The tables are in `storage/shareholding_schema.sql`
  and must be applied by hand.
- **The US Results page reads the same `quarterly_filings` table, filled from the
  statements.** `workers/us_results.py` (a step of the US Financial statements
  workflow) writes each stock's last quarters as `market = 'US'` rows,
  so `quarterly_result_feed` and the page need no US branch. The quarters are
  EDGAR's 10-Q/10-K facts first (`screener.edgar.quarterly_income`, a fourth
  quarter as the year less nine months; `SEC_USER_AGENT` on the Refresh step),
  Yahoo's for any cell EDGAR lacks: Yahoo fills revenue and profit weeks after the
  10-Q (6 Dec 2026: ULTA, CRM, LOW, TGT, WMT filed, Yahoo held EPS alone). A
  quarter shows once its 10-Q is filed, not at the 8-K, whose XBRL is cover page
  only; quarter ends are named by the nearest month end, as Yahoo names them. A US row has the
  company's fiscal `period_end`, one basis, no document link, `filed_at` = the date of
  the 10-Q/10-K that first reported it (EDGAR's `filed`, kept as `quarterly.income.filed_on`;
  the card shows it as a date) and `broadcast_at` = when we first saw the quarter (the
  bell's `market_events` time), never moved. A stock whose statements were fetched in the
  last day has its stored quarters redrawn (8 Dec 2026: quarters stored before their EBITDA
  showed no operating profit for good). EDGAR's quarters carry EBITDA, Yahoo's rule (pretax +
  interest + D&A), and a quarter of a cash-flow line filed only year to date (most 10-Qs' D&A). Every reader of the table
  filters on `market` (`DashboardRepository._scoped`): a US ticker can equal an
  NSE symbol.
- **Upcoming results dates and earnings calls are one row per stock.**
  `workers/upcoming_events.py` (a step of the Quarterly filings workflow, NSE
  only) writes `upcoming_events`: `next_result_date` from the board-meeting
  feed (the later intimation wins a reschedule), and `next_call_at` /
  `next_call_date` from the "Con. Call" notice's PDF -- the API carries
  neither. A call is an *earnings* call, not an investor meet, when the
  notice's text names a conference or earnings call and ties it to results;
  a time is kept only in India time. The worker clears a passed date, reads
  a notice once (`updated_at` is when it last looked at the stock), and
  skips BSE-only names. Both feeds are the archive's, kept by `workers/nse_feeds.py`
  (both boards in one feed); it holds two weeks of intimations, not every meeting ahead,
  so it only sets result dates and a stock it does not name keeps its date. Display evidence; the table is in
  `storage/upcoming_events_schema.sql`, applied by hand.
- **NSE announcements carry a category, an event and an impact, on Cloudflare only;
  nothing scores them.** `workers/announcements.py` (called by `workers/upcoming_events.py`
  beside the company documents, on the same feed) classifies each record with
  `screener.announcements.classify`, the one owner of a category, an impact (`direction`
  1/-1/0) and an event (`EVENTS`: what happened, e.g. `order_win`, `auditor_resigned`; null
  where the category says it all), into the D1 table `company_announcements`
  (`storage/d1/company_announcements.sql`, evidence database, hand-laid, no Supabase twin;
  laid 12 Dec 2026; 180 days, routine notices dropped; every step that runs `upcoming_events`
  or `market_events` sets `TABLE_BACKEND_D1`), and merges the run's positive and negative rows
  into `live/NSE/announcements.json` (90 days; rebuilt from the table when absent), and every
  kept row into one object per India date, `live/NSE/announcements-day/{YYYY-MM-DD}.json` (~350
  rows, ~16 KB; 30 days; each run rebuilds the dates its rows fall on from the table, fills any
  date `announcements-days.json` does not list, and removes older ones). A row whose id is its link carries the link alone in both objects. The
  table is filled back to its 180 days by `python -m workers.announcements --backfill` (the Announcements
  backfill workflow, dispatch-only, cron-job.org at 00:35 UTC, just after D1's daily write count resets): the four weeks before the oldest row from
  the exchange's dated index (`nse.announcements`, both boards), dated by `an_dt`, keyed by the link; it
  reads nothing once the table reaches retention. A positive or negative row with a filing is given one
  line of what it says (`detail`, and `value_cr`), and so is a live neutral rating, dividend or buyback
  (`read_when_neutral`; a legal matter or an order too, since most headings say only "orders passed" or "awarding of order"; NSE's fund-raising form too, whose kind (`qip`, `preferential_issue`, `rights_issue`) and size are its
  own fields, no model): a rating's grades before and after decide an upgrade or downgrade (`rating_move`, grade
  then outlook, on one scale), a payout's price a share is shown against the last close ("12.3% above CMP",
  "1.25% of CMP"), both only as the filing prints them,
  by `workers/announcement_details.py`, a step of every Quarterly filings run, 15 rows a run, newest first: Cloudflare
  Workers AI's free `@cf/meta/llama-3.3-70b-instruct-fp8-fast` reads the first three pages and writes the line and
  copies the figure the filing is about as written; code converts it to crore (`screener.announcement_detail.quoted_amount`;
  a figure not in the filing is dropped), because both Llama models misread Indian digit grouping when asked for crore
  (INR 2,58,06,235 as 258, 13 Dec 2026), and rules for which figure is the size kept choosing wrong. **The same reply names the event, and that is the
  row's label** (owner, 26 Dec 2026; `MODEL_LABELS`, `decided`): the heading's rules (`classify`) only label a row until it is read, so
  a wrong label is fixed in the prompt's meanings, not with another rule about words. Measure a change with
  `python -m tools.announcement_label_trial` (208 filings read by hand; on the 104 kept apart the model was right on 91, wrong on 5,
  silent on 8, the rules on 71, 17 and 16). It is never told the rules' event. Code keeps what it can prove about an order. ~60 of the free
  10,000 neurons a day per filing (~160 a day; a weekday brings 27-44), so rows older than two days are described only 19:00-21:00 UTC,
  after the day's filings, ~120 a night (`BACKLOG_HOURS`: the allowance is held over 24 hours, so a drain
  until refused left the next day's filings waiting, 14 Dec 2026); a live row the rules leave in "other" (a press release
titled "receipt of large customer order", BBOX, 14 Dec 2026) is first given an event by the same 70B
from NSE's subject and summary (`HEADING_EVENTS`, ~12 neurons, 30 a run; the 8B marked 43 of 51 routine filings an event),
and described when it names one; a backfilled one is not (owner, 14 Dec 2026); the `WORKERS_AI_API_TOKEN` secret, or the D1 token given Workers AI permission. A neutral row is
  stored with `detail` "" so the partial index `company_announcements_undescribed_idx` holds only rows
  waiting; a scan or a filing that says nothing more is stored "" too. Every reader shows the line in place
  of NSE's heading. The Market page's "All"
  opens on 1D and reads only the dates its window covers (`windowDates`), each once a visit. NSE receives most events twice, a PDF and
  then a structured form (XBRL, a third of rows): `once_each` / `onceEach` show one, link the form's row to its PDF, and are
  the bell's rule too (`first_filed`, since an event is written once); a form whose figure (`form_figure`) equals its PDF's
  takes the PDF's line and is not read by the model (`twin_line`). A form with no PDF
  opens NSE's announcements page for the company (`filingLink`). SEBI's "Awarding of order(s)" covers an order won and one the
  company placed (`order_placed`, neutral), so a bare one claims nothing until its filing is read, and NSE's form of it alone never
  proves a win; a penalty, demand or insolvency stayed or dropped is `ruling_for_company`.
  "Capacity addition" is a proposal (`capacity_expansion`);
  `capacity_added` is for what has started. A row shows
  its event in words (`eventLabel`), green or red by its impact (`impactTone`), never the words
  "Positive"/"Negative"; the filters are named by the events they cover. Five readers: the
  stock page's Announcements tab (D1 through `/api/d1`, bounded by the symbol index; five
  category groups, searchable, each linking its filing), the Home card (the week's wins and
  upgrades or defaults and exits, watched stocks first) and the screener's Announcements filter
  (1/7/30/90 days), both from the object through `/api/objects`, the filter passing its symbols
  to the Supabase function `snapshot_for_symbols` (`storage/snapshot_for_symbols_schema.sql`,
  applied by hand after `rating_access_schema.sql`; it carries no announcement data); the Market
  tab's Announcements page (`app/(static)/[market]/announcements`, static: one row per company
  with its events and filing links, latest first, filtered by kind, window, event, index, sector, watchlist and
  search, from the object and the R2 symbol maps; its move since the first filing reads only the
  shown stocks' price series; rules in `lib/announcement-digest.mjs`); and the
  bell (`market_events` kind `announcement`, read from D1 through the repository, for watched
  stocks only: `WATCHED_ONLY_KINDS`). A missing table or object reads as no announcements, any
  other failure as an error. Rules in `lib/announcements.mjs`; tests keep its category and
  event ids equal to Python's. A point-in-time study found no lift from scoring them
  (`docs/Review/p12_announcements_preregistration.md`); the scoring code was removed and is at
  commit d6c9ea2.
- **Management's promises are display evidence, shown on the stock page's Timeline tab (NSE).**
  `workers/commitments.py` reads each filed call into a ledger in D1 (`commitment_ledgers`) and, after each
  run, writes the read companies' `live/NSE/commitments/{SYMBOL}.json` (`--publish-all`, the workflow's
  `publish_all` input, rewrites every company's), read through `/api/objects`. Where a promise stands, its
  slip, its section and its gauge are `dashboard/lib/commitments.mjs`; its `dueEnd` and the worker's
  `due_end` read a date the same way, held equal by the same cases in both tests. Only a company-wide
  revenue, revenue growth or EBITDA margin promise for one named year is set against the filed quarters
  (`yardstick`: any other word in its title leaves it unchecked; banks never), EBITDA without other income.
  A reading carries the day its transcript was filed; everything published goes under the day the call was
  held, the Concalls feed's (`held_days`), so a link finds its call. `call-highlights-index.json` lists the
  read calls: the Concalls icon and "Read the call" show for those alone. The latest waiting calls are read first.
  "Past due" needs a call after the date that still speaks of it; a date no later call mentions is
  "Unanswered". Nothing scores it.
- **What orders, plants and deals filed at the exchange state is in D1's `growth_filings`, kept for good; nothing scores
  or shows it yet.** `workers/growth_filings.py` (a step of the Company figures workflow; mode `growth` runs it alone)
  copies them from `company_announcements`, which drops a filing after 180 days, sorts the "other" headings sixty a
  request, and reads each filing once into items (`sentiment/growth_items.py`: size, length, stage, today's capacity and
  what is added, a bought business's turnover). NSE's structured form is read by code (`read_form`); a PDF whose form
  states the same sums is not read; any other PDF is read by a free model (`sentiment/growth_filings.py`), which copies
  what is printed while code converts it and holds what the page does not print. Free models only. A wrong announcement
  label an older reader gave is put back in line by `python -m workers.announcement_details --read-again EVENT` (the
  Announcements backfill workflow's `read_again`). Design: `docs/growth_filings_design.md`.
- **How right the Drivers tab is, is measured over every company, never one at a time** (owner, 30 Dec 2026).
  `workers/figure_audit.py` (`--due`, a step of the hourly Company figures run) puts every figure through
  `screener/figure_checks.py` once a day, no model: `backed` (another document, its quarters' sum, the filing),
  `doubted` (`DOUBTS`) or `alone`, into R2 `live/NSE/figure-audit.json`; `--place` takes companies in its order, worst
  first. Once a week a random sample of all figures is looked at again by the free placers, wrong only when two say so,
  into `live/NSE/figure-scores.json`: that number, not one company's page, says what to fix next. A doubt never hides or
  changes a figure. A new kind of mistake is one check there, measured on all companies first. Design:
  `docs/figure_audit_design.md`.
- **The Growth plans card's names are a model's, everything else on it is the ledger's.** `workers/plan_names.py` (a
  step of the Commitments ledger workflow) asks once for each open plant, launch or project told by its cost (`capex`, on the card only once judged growth and named for what it builds: `names_what_is_built`, as the model calls a budget growth half the time), and each the last call closed: a short name and
  whether it is growth, forty a request (never how big it is: the card shows the plan due next, a date; owner, 30 Dec 2026), of Cloudflare's Llama 3.3 70B (Workers Paid; owner, 30 Dec 2026; $0.003 a request, all 7,071
  open plans about $0.50) and, while it refuses or once `MOST_SPENT` ($1, for good; the count is `live/NSE/plan-names-spent.json`) is
  used, of OpenRouter's free models. A name with a word or number its plan has not is cut at its comma or dropped. Kept in R2
  `live/NSE/plan-names.json`, put on the plans by `publish_ledgers`; the browser works the card out of the Timeline's object.
  A size on the card is the ledger's own figure. A plan whose figure moved is not called bigger or smaller: it is as often one
  phase, what is done so far or the rest of the year, and models asked to tell them apart were right on 70-78% of their claims, or,
  both agreeing, found one change in six (31 Dec 2026, two wordings, 163 cases).
  Beside it, the Drivers and segments card (`dashboard/lib/business-card.mjs`) shows what the Financials tab's Drivers and Segments
  hold, read once for both (`components/stock/use-business.ts`).
- **Company documents are links to the exchange's archive, one row each.**
  `workers/company_documents.py` writes `company_documents` (NSE): investor
  presentations, transcripts, recording notices and credit ratings classified from
  the announcements `workers/upcoming_events.py` already fetches (so no extra
  exchange call), and annual reports from the per-company endpoint, a seventh of
  the universe a day in the full run. Links only; a year by `announced_at`
  (annual reports: the latest three). The Results card does not store its deck:
  it is the newest presentation within -1..+7 days of the result's broadcast
  time. Transcripts and recordings use the collectors' own tests. Display
  evidence, SME included: announcements are read from both boards, an annual report is
  asked of the mainboard first and NSE Emerge when it has none, and announcement rows keep
  only companies in the latest snapshot. The table is in
  `storage/company_documents_schema.sql`, applied by hand. The backfill (`--backfill-days 365`) is run by hand, never scheduled.
- **Sector pages are display evidence, on R2 only.** `workers/sectors.py`, run by
  `tools/publish_market_breadth.py`, writes `sectors/{MARKET}/directory.json` and one
  `sectors/{MARKET}/{slug}.json` per sector: our own cap-weighted level (base 100,
  previous-session cap weights, today's share count), its 1D/1M/1Y, valuation medians, P/E
  buckets and every member's snapshot fields (no rating). Each sector object is written before
  the directory. `/[market]/sectors` and `/[market]/sectors/[slug]` read them
  (`dashboard/lib/sector-objects.ts`); the compare chart on index and sector pages reads each
  stock's price series through `/api/price-series` (R2, no Supabase fallback). During the session
  the 1D figures are live: the publisher also writes `sectors/{MARKET}/weights.json` (each
  member's market cap at the close), and `workers/live_quotes.py` turns it and each run's quotes
  into `live/{MARKET}/sectors.json` (`live_sector_changes`, the level's own weighting), read through `/api/live?kind=sectors`
  whatever `TABLE_BACKEND` says. A member's live 1D is its quote. A live figure counts only from a
  later session than the objects' close (`liveFor`, `dashboard/lib/sectors.mjs`). Nothing scores it.
  NSE's pages are NSE's 22 sectors, the scheme NSDL's FPI report uses, not Yahoo's 11:
  `workers/nse_sectors.py` (a step of the Quarterly filings workflow, 150 s a run) asks each NSE and
  SME stock's quote for its classification (`secInfo.sector`, with macro, industry and basic
  industry) into `live/NSE/nse-sectors.json`, unclassified first, each again monthly; the publisher
  groups by it (`nse_sector_rows`) once it covers 90% of the NSE symbols, and Yahoo's until then. The object keeps NSE's
  own words; a reader that groups by them takes `nse_sectors.on_current_scheme`: a quote still on the retired scheme
  (capitals: "TEXTILES") takes today's classification of the same-named basic industry, or counts as unclassified;
  `PLACED` there holds the stocks the owner put in another industry than NSE's. A
  BSE-only name takes the NSE sector most of its Yahoo industry's classified members share, or is
  left off. `sectors/{MARKET}/symbols.json` maps each member to its page and, where NSE classified it,
  its NSE industry (the stock page's sector link and the industry beside it, `stockIndustry`); a sector no longer grouped is removed from R2 after the directory is written. The screener's
  sector filter, sector models and breadth's sector groups stay on Yahoo's `sector`.
- **Cupel's Blend is the stricter ranking on NSE, for every viewer, and the browser's six-measure mix in the US.**
  `workers/cupel_blend.py` (the NSE screener's last step, on the scores just published; Market breadth writes the industries it reads at 20:00 IST, before the scores exist) ranks
  every rated NSE company on fourteen marks whose weights add to 100 (`screener/cupel_blend.WEIGHTS`, the owner's
  judgement of 25 Dec 2026, not fitted to returns; no backtest gate) into `live/NSE/cupel-blend.json`. No rule
  removes a company; unknown counts as the middle. `screener/guidance.py` reads targets from the promises ledger: a
  figure counts only if the call prints it (checked in the call's text once, remembered in
  `live/NSE/guidance-checks.json`), a target naming the year beats a general one, and an unguided year is what its
  segments guide, each by its share of sales, and for the rest the lower of what peers guide and its own trend, never
  invented. Only plain wording is read by rule: **never add a company's wording to `guidance.py`'s lists**. Any other
  promise about money (of 5,800, 26 Dec 2026, 3,200) is sorted by `workers/promise_measures.py`, hourly after the
  commitments ledger: both free models say what it measures and of the company or which part (`company_parts`: filed
  segments, else the split management states), and only what both say counts, kept in `live/NSE/promise-measures.json`
  and asked once. A second source fills what the ledger lacks, or holds from an earlier quarter (`guidance.filled`):
  the planned sales, margins and profits of the Drivers tab (`screener/planned_figures.py`, `live/NSE/planned-figures.json`,
  written by `workers/company_facts.py`'s publish), sorted by the same two models whatever their name. A rupee target
  with no year in its sentence is not used. The evening run logs every company forecast flat while its sales are up over 15% (`doubtful`). `screener/forecast.py` makes sales, profit, the future PEG
  (research added back) and the expected return from them. These are our estimates
  (`cupel_blend.ESTIMATES`), so a viewer never gets them before SEBI registration: every NSE viewer reads
  `live/NSE/cupel-blend-viewers.json` (percentile, mix and the other marks; owner, 25 Dec 2026), and the object gate
  refuses `cupel-blend.json`, which holds them, to a non-admin. The US, and NSE until the first run, keep the browser's mix
  (`dashboard/lib/cupel-blend.mjs`), and `screener/recommendation.py` reads none of it.
- **Industry pages are display evidence, on R2 only.** `workers/industries.py`, run by
  `tools/publish_market_breadth.py` from the breadth panels it already built, writes
  `industries/{MARKET}/{slug}.json` (the detail: level, 8-week rotation trail, members), then
  `industries/{MARKET}/directory.json` (the table), then sweeps the folder (`_replace_folder`, shared
  with the sector pages). NSE groups by NSE's basic industry (`nse-sectors.json`, unclassified left off),
  the US by Yahoo's industry. Weekly 4/20/40 EMA breadth, Stage 2 share, the level's stage and RS
  rating (1-99 across industries), RRG quadrant. Read through `/api/objects` (`industry-directory`,
  `industry`). All of it ends on the last screener run, and on a weekday the breadth job (20:00 IST) runs before
  that evening's run, so it is a session behind; the 1D is therefore live: `workers/live_quotes.py` writes
  `live/{MARKET}/industries.json` each run by the sectors' own `live_sector_changes`, from the directory's stocks and the
  sector weights, and the menu and both pages draw it through one rule (`withLiveDay`, `lib/industries.mjs`). Below a basic industry, Cupel sub-industries (`workers/sub_industries.py`): each BRSR filing's
  product lines (NIC code, % turnover) kept in `live/NSE/brsr-products.json`; the list and its assignments are the
  checked-in `screener/sub_industries.json` (drafted once by the free GLM model, one call per basic industry; edit it
  by hand), later filers tagged into `live/NSE/sub-industries.json` in the Quarterly filings full run. A sub-industry
  is a row with `parent`, slug `{basic}--{sub}`. A company with no BRSR is placed by hand from what it states: results filing (`filing_details.segments`), deck or annual report. Never from memory (owner, 24 Dec 2026): every placed company has its source in `screener/sub_industry_evidence.json`, and a test fails without one; no statement, or no group that fits its largest business, means `unplaced`, at its basic industry.
  Design: `docs/industries_design.md`. Nothing scores it.
- **Movers over a week, month, year and YTD are one R2 object, written at the close.**
  `tools/publish_market_breadth.py` calls `workers/period_movers.py`, which writes
  `live/{MARKET}/period-movers.json` (each `index_members` index's top gainers and losers,
  by the screener's 5/21/252-session lookbacks; YTD from last year's final close); the Movers
  page's 1D stays live (`live_market()`). Nothing scores it.
- **A bulk deal NSE also lists as a block deal counts once.** A block over 0.5% appears in
  both lists; `workers/fpi_flows.unique_deals` and `dashboard/lib/deals.mjs` `uniqueDeals`
  key a deal by date, symbol, client, side, quantity and price. Deals are shown netted per
  stock (Home, Shareholding) and foreign deals per stock over a day, week and month (Flows).
- **NSE FII/DII cash flows are display evidence, on Cloudflare only.**
  `workers/market_flows.py` (a step of the Quarterly filings workflow, on when the
  `MARKET_FLOWS_ENABLED` repository variable is `true`) writes the evening's provisional
  cash-market buy/sell/net (rupees crore, FII and DII) to the D1 table `fii_dii_flows`
  (`storage/d1/market_flows.sql`, hand-laid, no Supabase twin; the step sets
  `TABLE_BACKEND_D1`) and `live/NSE/fii-dii-flows.json` (newest 260 sessions, rebuilt
  from the table when behind it), which the Market tab's Breadth page reads (`components/market/fii-dii-flows.tsx`).
  NSE's `fiidiiTradeReact` is read first; when it refuses (as on 3 Dec 2026), or the market has
  closed and it still serves an earlier session (29 Dec 2026, until 21:00 IST), MSEI's page, the same
  combined table, is read instead (the late case only with both FII and DII for the day). Neither keeps an archive, so history starts the day it was
  switched on. A stored session is not written again. Nothing scores it.
- **NSE IPOs are display evidence, on Cloudflare only.** `workers/ipos.py` (a step of
  the Quarterly filings workflow, on when the `IPO_CENTRE_ENABLED` repository variable is
  `true`) reads NSE's current, upcoming and past issues (mainboard and SME), each issue's
  combined NSE+BSE book by category (`ipo-active-category`) and its detail (lot, registrar,
  RHP), the listing day's open from the stock's own quote once it trades (`opening_price`; the hourly
  post's listing premium), and its open and close from that day's bhavcopy the day after, into the D1 table
  `ipo_issues` (`storage/d1/ipo_issues.sql`, hand-laid, no Supabase twin; `TABLE_BACKEND_D1`)
  and `live/NSE/ipos.json`, which the Tools tab's IPOs page reads. Nothing about IPOs goes
  to Supabase. A field once read is never overwritten with nothing (an SME's book reads
  zero offered after it closes). Older issues fill in `--book-budget` at a time. GMP is off
  unless `IPO_GMP_ENABLED` is `true`: the unofficial figure the public tracker
  investorgain.com prints (its Next flight payload, `reportTableData`), labelled unofficial
  wherever shown. The same switch reads each unlisted issue's page on the tracker once for
  its restated financials (`financials`, as the tracker prints them from the RHP, in its
  unit; NSE publishes no structured figures and its RHP tables vary too much to parse).
  BSE-only SME issues are absent. NSE's past-issues feed also lists NCDs,
  partly-paid shares and SME companies moving to the mainboard under their old bidding dates:
  an issue listed more than 30 days after it closed is not an IPO and is dropped, stored or not
  (`MAX_LISTING_LAG_DAYS`). Nothing scores it.
- **US upcoming results come from Alpha Vantage's earnings calendar.**
  `workers/us_upcoming.py` (a step of the US Financial statements workflow, the
  first run of the day, before 09:00 UTC) makes one request a day, keyed by the `ALPHAVANTAGE_API_KEY`
  secret, and writes `next_result_date` and a before/after-market note to
  `upcoming_events` for universe stocks (`market = 'US'`; NSE rows untouched). No
  estimates are kept. A missing key, a refusal or a calendar under 1,000 rows (it holds ~3,500) warns,
  writes nothing and keeps the step green.
  Alpha Vantage free key: personal, non-commercial use only (ToS s.2a); if the
  dashboard gains other viewers, this source must be dropped or licensed.
- **US (S&P 500) call transcripts come from Alpha Vantage, a few a day, and score
  as NSE's do.** The US call transcripts workflow (`us-transcripts.yml`, 13:30 UTC)
  runs `workers/us_transcripts.py`: the S&P 500 is `index_members` (Wikipedia if
  that read fails); each call is found by its results 8-K (Item 2.02) in EDGAR, and
  its fiscal quarter named from the last 10-Q/10-K's cover page (`fy`/`fp`; a label
  off the company's usual offset from its fiscal year end is corrected, as
  Salesforce's FY2026 10-K and Target's Nov 2022 10-Q need; Alpha Vantage uses the
  company's own labels, checked 19 Nov 2026). It asks `EARNINGS_CALL_TRANSCRIPT` at
  most 24 times a run, 1.5 s apart (the free key refuses a second request within
  a second, and the 25th is the calendar's), newest 8-K first; leftover budget
  fills in earlier quarters. There is no bulk backfill. Stored as ordinary
  transcripts (`market = 'US'`, extraction `api:alphavantage`, keyed by the 8-K
  accession in `transcript_filings`); a call not there yet is asked again, at most
  3 times. Then the outlook (`--market US`: `sentiment.outlook.system_prompt` is
  NSE's prompt with the country and currency changed -- NSE's stays byte-identical
  -- and the order book is read in US$ million under the same key) and the US
  concall feed. Tone comes from transcript-sentiment.yml, whose queue covers both
  markets. The US screener has `TRANSCRIPT_SENTIMENT_ENABLED` on (weights as NSE,
  `TRANSCRIPT_FAIL_ON_ERROR` off). The bell skips a call stored more than 30 days
  after it was held (`STALE_CALL_DAYS`), so the fill-in is not announced. SEC holds
  no call audio (EDGAR takes no audio files). Same licence caveat as the calendar.
- **Access is carried in the token; billing writes it.** `storage/billing_schema.sql`
  adds `plans` (price is data: `amount_paise`), `subscriptions` (a 7-day trial row
  per new user, written when the address is first confirmed: asking for a sign-in code
  creates an auth user, so a mistyped address is never confirmed and gets no trial; /admin
  lists it under "Not confirmed" only, and shows a lapsed trial as expired) and a Supabase custom access token hook that puts `plan` (admin,
  allowlist, trial, a plan id, none) and `access_until` into the JWT.
  `dashboard_has_access()` and `getViewer()` read those claims; a token without
  `plan` falls back to `dashboard_allowlist` until it refreshes. The Razorpay
  webhook (`dashboard/app/api/billing/webhook`) is the only writer of paid status
  (service role: that route, `create-subscription`, and `billing/confirm`, which applies the same event through `billing_apply_event` only after the checkout signature verifies and Razorpay's own subscription state is read, so a payer has access in seconds); the admin users page's "Refund & end access" refunds the latest payment, cancels at once and calls `billing_refund_end_access`, after which the token hook refuses that subscription whatever a later webhook says; a `subscription.charged` for a subscription held as cancelled, after its paid period (a cycle-end cancel Razorpay did not honour), is undone by the webhook (cancel now, full refund, `late_charge_undone` row in `admin_actions`) and never applied; ratings stay
  admin-only whatever the plan. The `cupel-staging` Worker (workers.dev, deployed from the `staging` branch) uses Razorpay TEST keys on the live database: `RAZORPAY_TEST_PLANS` (`lib/plan-overrides.mjs`; ignored when `APP_ENV=production`) swaps in test plan and offer ids at checkout and in the admin view, and every admin action that writes plans or settings is refused outside production (`APP_ENV=production` is set on the production Worker only, never on staging or a preview Worker; unset fails closed). Checkout outside production is refused unless the email is in `PREVIEW_CHECKOUT_EMAILS` (unset = nobody), since staging purchases write to the shared `subscriptions` table. Applied by hand; `billing_schema.sql` revokes and re-grants every column on `subscriptions`, so it grants all of them itself (a test checks) and re-applying it alone is safe.
- **cron-job.org dispatches workflows with a GitHub token.** Every
  dispatch-only workflow (live quotes, quarterly filings, financial statements,
  call recordings, Muhurat trading, market breadth -- one job a market, Mon-Fri,
  body `{"ref":"main","inputs":{"market":"NSE"}}` at 14:30 UTC and `"US"` at 22:45 UTC;
  GitHub ran its schedule 13 hours late on 7 Dec 2026 and the index candles stopped at
  Friday -- and the D1 backfill once its job is
  created: daily 00:10 UTC, body `{"ref":"main","inputs":{"tables":"all"}}`; the Announcements backfill,
  daily 00:35 UTC, body `{"ref":"main"}`) is started by a cron-job.org job calling
  GitHub's `workflow_dispatch` API with a fine-grained token, set as the
  `Authorization` header of each job (nine, eleven with the D1 and Announcements backfills). It needs **Actions: Read and
  write** on this repository (Workflows: write is a different permission and
  gives 403), and it has no expiration. A bad or revoked token makes every call
  fail and nothing starts: on 11 Nov 2026 live quotes stopped at 16:20 UTC (401),
  and after the first replacement they stayed down on 403 until the permission
  was fixed. cron-job.org keeps the status code, not the response body; read the
  history of a job for it. A new token goes into every job.
- **Live prices are display-only, every five minutes during the session.**
  `workers/live_quotes.py` (the Live quotes workflow, dispatch-only:
  cron-job.org calls it every 5 minutes on weekdays; do not add a
  `schedule:`) writes `live_quotes`, one row per market and symbol from
  Yahoo's batch quote endpoint, and once a day the constituents of each
  `MarketProfile.live_indices` into `index_members`. The dashboard reads them
  in the browser after render: the grid's Price and 1D, the stock page's
  tiles, the Market page's movers by index (`live_market()`), and each index's
  page (`/[market]/indices/[slug]`), whose constituents table is
  `index_members` read through the screener's own `getSnapshotPage`. Nothing
  scores or sorts on them, and only that page filters, by membership alone; a
  quote shows only when it is from a later
  session than the row's bar. A change past `max_open_gap` is withheld as a
  unit change, not a move. Each run also writes `live/{MARKET}/intraday.json`
  (`publish_intraday`: the session's five-minute levels of each `headline_indices`
  index from Yahoo's chart endpoint, rebuilt whole each run), which the home page's
  index tiles draw as today's line (`dashboard/lib/intraday.mjs`); its baseline is
  the previous close the tile's own 1D implies, because Yahoo's is two sessions old
  after a holiday. The same run stores the whole market's live counts (`live/{MARKET}/breadth.json`,
  `live_breadth()`'s answer), and `tools/publish_market_breadth.py` the 40 sessions of breadth and
  headline indices Home draws (`home-market.json`, 3 KB): Home reads those, never the breadth table's
  ten years, and what it takes from D1 (`loadHomeNews`) fills in after the page. Each run also stores `live_market()`'s answer, ratings stripped, as
  `live/{MARKET}/market.json` (`publish_live_market`): Home and the movers poll read it
  through `/api/objects` (`lib/live-movers-reads.ts`), the function only when it is absent
  or a longer list is asked for. The tables are in
  `storage/live_quotes_schema.sql` and must be applied by hand. `market_calendar` (`storage/market_calendar_schema.sql`, applied by hand; rebuilt by this worker once a day from `screener/market_calendar.py`: NSE's trading-holiday list, a checked-in list of special sessions with their hours -- Muhurat trading -- to extend each year from the exchange's circular, NYSE's static holidays) lets a special session run on its own hours without `--force` and a holiday return before any fetch; absent the table the worker keeps its weekday rule. cron-job.org gets a one-off schedule on each special-session day (a Sunday), not a 7-day schedule. The Market
  page's breadth charts take a live point from the same quotes:
  `tools/publish_market_breadth.py` also writes each stock's next-session
  levels (`market_breadth_levels`: yesterday's EMAs -- a price is above
  today's EMA exactly when it is above yesterday's -- the prior year's high
  and low, the six-month base), and `live_breadth()` counts the live prices
  against them, so the live point equals the close the evening run will
  publish at that price. Stage 2 and RS rating stay on the last close. A Not rated company counts in every price measure (EMA, 52-week, advancers) and in no RS ratio, numerator or denominator (`latest_snapshot_unrated`). Both
  are in `storage/market_breadth_schema.sql`, applied by hand.
- **A price ratio is the price over a stored basis, worked out where the
  price is.** `valuation_basis` holds each symbol's company side -- trailing
  profit, book equity, trailing EBITDA, debt, cash, shares, dividend -- as
  totals (`screener/valuation_basis.py`). The trailing year is the latest
  four filed quarters on one basis where NSE filings have them
  (`trailing_year`), else Yahoo's; the vendor's quarter is kept as the
  basis's `period_end` so a filed year never replaces a later one. Two
  writers: the dashboard publisher, every symbol of the evening run; and
  `workers/quarterly_filings.refresh_valuation_basis`, the trailing lines
  alone, minutes after a company files. Scoring works the ratios out at the
  close (`price_ratios`); the dashboard reads them at the live quote from the
  `live_valuation` view (grid, stock page, results card, through
  `LiveRatio`). The view's arithmetic is held equal to `price_ratios` by
  `tests/test_valuation_basis.py`, which runs the view's SQL on SQLite. Both
  are in `storage/valuation_basis_schema.sql`, applied by hand; apply it
  before deploying the dashboard, whose stock quotes are read through the view.
- **NSE-only evidence degrades, it does not fail.** The impact-cost overlay
  (`screener/liquidity.py`), transcript sentiment and the VIGIL red-flag feed
  have no US counterpart. They are switched off by env in the US workflow and
  the affected columns read "Unavailable" or stay neutral — never zero.
  The liquidity grade has one: a US stock is graded by its 20-day median
  turnover (`MarketProfile.turnover_grade_floors`, $20M / $5M; owner, 12 Dec
  2026), as `Turnover - liquid / less liquid / illiquid`, and the screener's
  grade filter offers each market its own values (`dashboard/lib/screener-choices.mjs`).

- **Social posts go out through Buffer, with nobody's approval while the `REELS_AUTOPOST` repository
  variable is `true`** (owner, 26 Dec 2026; any other value saves drafts). The Reels workflow (`reels.yml`,
  dispatch-only, cron-job.org: `morning` 08:45 IST, `hourly` 10:05 to 19:05 IST, `evening` 20:30 IST, every day)
  picks its stories from R2 (`tools/reel_data.py`). An hourly run sends the best filing not sent yet, by the rules in
  `tools/reel_filing.py` (the top 2,000 companies; order wins, buybacks, ratings, approvals, capacity, one `Kind` each; capacity whose line gives no MW or tonnes is told by the rupees invested;
  launches, by the top 1,000, and approvals need no figure (owner, 29 Dec 2026): the filing's own title is quoted (`named_quote`) and they rank after what has a value;
  an order of 1% of the company or Rs 100 crore, none under Rs 25 crore or above the whole company), and with none, an IPO
  card (`issue_stories`: who listed and at what premium over its issue price, who opens and closes); the 17:05 run also sends the day's one card of IPO subscriptions (`bids`; owner, 28 Dec 2026); the evening sends the
  flows and the filings left, at `SLOTS`. A story sent is marked in R2 (`social/sent/{name}.json`), which is how the next run
  picks another. Buffer's free plan allows about 65 API requests a day for two channels, and a story takes five: add no
  polling. It fills `reels/template/` and sends it with `tools/buffer_post.py`: the reel
  goes to Instagram alone, X gets the still card (owner, 26 Dec 2026). A post
  is published on its own day only, an IPO's before 16:00, and never twice. Only what the exchange gave goes in: no price move (but a listing's opening price against its issue price; owner, 28 Dec 2026), opinion or grey market premium, a
  missing figure is left out, each filing says what it means for the company (`impact`: an order beside its yearly sales, a drug's US market, what a licence
  allows, what a launch is for in the company's own words; by rule first; where a launch, an approval or capacity gives a rule nothing but the company's size, by Workers AI while `REELS_AI_IMPACT` is `true`
  (owner, 29 Dec 2026; `tools/reel_reading.py`): it points at the filing's numbered sentences, for the quote too, and its line is posted only when code finds it borne out by
  that sentence, ~45 neurons a filing; praise is not an impact), and a filing's quote must be found in its PDF. The reel is drawn on
  Linux in software (`light`); a Mac runner may never come. `tools/reel_voice.py` narrates it by rule with
  Kokoro's `af_heart` (owner's voice, 27 Dec 2026), told to Instagram as AI made. Instagram serves a reel at 720p and ~0.5 Mbit/s: judge a change on a copy
  encoded so, keep type large and moving detail bold, and test a run with the `post` job removed
  (a dry run's drafts are real, and one was published twice).

## Boundaries that matter

- **The dashboard Worker is on Cloudflare Workers Free: 10 ms of CPU per
  request, and a server-rendered page costs 60-600 ms.** This is the cause of
  every Error 1102 ("Worker exceeded resource limits"). Each signed-in page is a
  dynamic Next.js render inside the Worker -- the proxy's `getClaims()`, the
  React server render, parsing Supabase's JSON -- measured at P50 169 ms, P90
  343 ms, P99 444 ms, peaks near 2 s (Cloudflare metrics, 14 Nov 2026).
  Cloudflare lets a Worker overrun for a while, then refuses every request,
  even a 10 ms one: a burst of ~13-20 page loads, or one open tab that
  re-renders on a timer, locks the whole site, signing out included. No tuning
  brings a Next server render under 10 ms. Signed-out pages overrun too
  (`wrangler tail` on `cupel-preview`, 14 Nov 2026, CPU ms per load):
  - the first request an isolate serves loads the Next server, whatever the
    page: 260-430 ms (`/privacy` 340, `/robots.txt` 263);
  - the request that finds an ISR page stale (`revalidate = 300`: `/`,
    `/login`, `/refunds`, `/pricing-static`) regenerates it: 390-430 ms;
  - `/help` renders per request (it reads the session): 36-175 ms;
  - warm cached pages (legal, `/login`, `/pricing`, sitemap): 5-17 ms, at the
    limit; a signed-out redirect from a private page: 1-4 ms.
  So:
  - Add no server work per request. No auto-refresh, `router.refresh()` on a
    timer or polling of a server route (the Results AutoRefresh was reverted for
    this). No server action for something the browser can do: an action that
    sets cookies or revalidates re-renders the current page in the same
    request, which is why sign-out is `components/sign-out-form.tsx` (Supabase
    called from the browser) and not a server action.
  - Anything live is read in the browser, from Supabase through the `*_visible`
    views (RLS decides access) or from R2 -- as live quotes already are.
  - A page that does not depend on the viewer is static or ISR and is served
    from the cache before Next loads (`enableCacheInterception` in
    `dashboard/open-next.config.ts`): `/`, `/login`, signed-out `/pricing`.
  - **Direction (14 Nov 2026): every page becomes a static shell that reads its
    data in the browser.** The HTML is a file in the assets directory, which
    Cloudflare serves without running the Worker (zero CPU, any scale); the
    Worker keeps only what needs a secret (billing, webhook, cron, admin).
    What a page reads moves with it, and nothing may rely on being hidden on
    the server: the verdict strip (`withoutVerdict`) and the rating rule must
    hold in the `*_visible` views themselves; reads that use the service role
    today (`lib/queries.ts`, `lib/home-cache.ts`) become views or objects the
    workers publish to R2; the proxy's token refresh and session lifetime move
    to the browser client. Until then, 1102 under a burst is expected. The
    dashboard stays on the Free plan: there is no budget for Workers Paid
    (owner, 11 Nov 2026), so do not propose it.
    **The Flows page is the first (22 Nov 2026), and the pattern for the rest.** A page
    under `app/(static)` is `force-static`, outside the `(app)` layouts, so no server
    code runs for it; `scripts/static-pages.mjs` (after every `opennextjs-cloudflare
    build`; `lib/static-pages.mjs` picks the pages, never an ISR one) copies its HTML
    into `.open-next/assets`. `components/browser-shell.tsx` does the access check
    (`lib/shell-access.mjs`, the proxy's and `requireAccess()`'s rule) and draws the
    same header (`AppFrame`, which the server's `AppShell` wraps) from browser reads
    under RLS. R2 objects are read through `/api/objects`, which `dashboard/worker.mjs`
    (the Worker's `main`) answers before Next loads: a Bearer token checked locally,
    a fixed list of objects (`lib/object-gate.mjs`), the body passed through unparsed.
    A link to a static page is a client navigation (26 Nov 2026): the build also copies its RSC
    payload and segments (segments under flat base64url names), the page is `run_worker_first` in both
    wrangler configs (so `html_handling` is `"none"`; the build fails if a page is missing there), and
    `worker.mjs` answers the router's `rsc: 1` request from those files, never loading Next. Until the
    access check lands, `BrowserShell` draws the whole frame with the account zone holding its place.
    **Home is the second (1 Dec 2026).** `app/(static)/[market]/layout.tsx` mounts the shell once;
    `usePageData` draws the copy kept from the last visit, then the fresh read. A moved market table is
    read in the browser through `/api/d1` (`lib/d1-gate.mjs`, in `worker.mjs`), which compiles the
    browser's query plan with the server's own code (`lib/db/d1-sources.mjs`) and nulls ratings for a
    non-admin; the Worker's `TABLE_BACKEND` reaches the browser in the `cupel-tables` cookie. A page's
    readers live in a `*-reads.ts` module any client can call (`lib/result-reads.ts`); the server
    module wraps it in its caches. Status and what is left: `docs/static_pages_plan.md`.
    **The stock page is one shell a market (18 Dec 2026).** `app/(static)/[market]/stock` is served for
    every `/{market}/stocks/{symbol}` as a rewrite (`stockShell`, `lib/static-pages.mjs`; the RSC answer
    names the shell in `x-nextjs-rewritten-path`, so the router keeps the URL; `next.config.ts` rewrites
    the same under `next dev`); the page takes the symbol from the URL. Its reads are `lib/stock-reads.ts`;
    the company's payload object is redacted for the viewer inside `/api/objects` (`TRANSFORM`), never
    passed through, and the Watch control writes from the browser (`lib/watchlist-writes.ts`).
    It draws in parts (`readInParts`, `lib/read-parts.mjs`): in `StockParts` a name that is absent is still
    being read (a skeleton), null or empty means the company has none. `StockView` is keyed by the symbol,
    because the page stays mounted from one stock to the next. The bell and the page both hold the tab's
    title; a page that sets its own uses `retitled`, or the two rewrite each other and freeze the tab.
  - Before a production deploy, burst ~30 signed-in loads at `cupel-preview`
    with `npx wrangler tail --format json` and count `exceededCpu` against
    `main`. Rollback: `npx wrangler rollback <version> -y`.
  - **Each branch previews at its own URL; never `deploy` over `cupel-preview`.**
    The Worker serves one build, so one branch's `deploy` replaces another's
    (19 Nov 2026: an IPO build replaced the sector pages mid-check). From
    `dashboard/`, with `.env.production` loaded (`set -a; . ./.env.production; set +a`):
    `npx opennextjs-cloudflare build -c wrangler.preview.jsonc && node scripts/static-pages.mjs`, then
    `npx opennextjs-cloudflare upload -c wrangler.preview.jsonc --preview-alias <branch>`
    (lowercase letters, digits, dashes). That uploads a version at
    `https://<branch>-cupel-preview.<account>.workers.dev` without changing what
    the Worker serves; re-run both to update it. Sign in again on that host
    (cookies are per host; the email code works, Google there is untested
    against Supabase's redirect list). `WORKER_SELF_REFERENCE` still reaches the
    deployed version. The burst test runs on the alias URL too (`wrangler tail`
    sees every version). `wrangler deployments list -c wrangler.preview.jsonc`
    shows what the main preview URL serves; `deploy` there only when the owner
    asks.

- **Buy/sell ratings and the Returns page are admin-only.** Signed-in viewers
  read `screener_snapshot`, `screener_history` and `screener_runs` only
  through their `*_visible` views (`storage/rating_access_schema.sql`), which
  null every rating field for a non-admin; the base tables are closed to
  `authenticated` (`storage/rating_access_lockdown.sql`). A dashboard read of
  those tables goes to the view, and a surface that shows a rating checks
  `isAdmin()` (`dashboard/lib/ratings.mjs` holds the rule, kept equal to the
  SQL by its test). Re-apply the schema file after adding a column to any of
  the three tables, or the view will not carry it.
- **A watchlist is drawn as an index of its own, and its alerts live on its rows.** `/watchlists` is static
  (`components/watchlist/`): `lib/watchlist-index.mjs` weighs the list equally, each stock from the day it was added
  (a removed stock leaves no record, so only those still on it count). The lists, their notes and alerts are one read
  (`sharedWatchlists`), shared with the bell and the stock page's Watch control: ask it, never the tables again. The
  run's rows, closes and news are read only for stocks not already held under that run (`useBySymbol`), and a write
  edits the lists in hand, so nothing is read again after it. Price alerts are columns of `watchlist_items`
  (`storage/watchlist_alerts_schema.sql`, applied by hand): each quote run calls `fire_watch_alerts`, one statement
  over a partial index, which clears a level as it is reached and stamps the hit the bell shows (`alertEvents`).
  A list's closes are one request, `/api/list-prices` (`lib/list-prices.mjs`): a file a stock, read by the browser, took
  15 s for 63 stocks (1 Jan 2027). `worker.mjs` checks the token and asks the price server, a Durable Object a market in
  its own Worker, `cupel-prices` (`prices-worker.mjs`, `wrangler.prices.jsonc`), which reads the same R2 series from Asia
  and holds them in memory for an hour; it stores nothing. Its own Worker, because one that holds such a class gets no
  preview URL. Deploy it before the site or a preview that binds it, and when `lib/list-prices.mjs` changes. If it fails,
  the site's Worker reads the files itself (3-6 s). Time a change to this page with a 63-stock list, the largest real one.
- **Saved screener views live in the viewer's account.** `saved_views`
  (`storage/saved_views_schema.sql`, applied by hand after `dashboard_schema.sql`,
  whose `dashboard_has_access()` its policy uses) holds at most `SAVED_VIEWS_MAX`
  (50, `dashboard/lib/saved-views.mjs`) per user and market, enforced by a trigger;
  a test keeps the two equal. Until it is applied the screener keeps views in
  localStorage; after, a viewer's browser views move to the account on their next
  visit (`lib/saved-view-reads.ts`).
- **The model's rank and score are shown to no one, admins included.** The
  pipeline still writes them; the dashboard strips them on the server
  (`isVerdictField`, `withoutVerdict` in `dashboard/lib/ratings.mjs`) until the
  service is SEBI-registered, and `SHOW_VERDICT` is the one switch back. Viewers
  rank by their own "Your score" (`dashboard/lib/custom-score.mjs`). Do not add
  a surface, preset or sort that shows or reorders by the verdict.
- **`screener/recommendation.py` is the only writer of canonical decisions**
  (`Rating`, `Rank`, `Buy_Eligible`, `Final_Score`, ...). The scoring layer emits
  components and `Core_*` diagnostics only. A rescored export purges stale
  canonical columns first.
- **Objects go through `open_object_store`, which `OBJECT_STORE_BACKEND` steers.**
  `supabase` (also unset or "", as a workflow passes an unset variable) is the
  Supabase bucket; `dual` writes Supabase then Cloudflare R2 (`storage/r2_store.py`,
  S3 over `requests` with SigV4, no boto3), reads Supabase, logs each backend's
  upload time and never fails a run on an R2 error; `r2` is R2 only. Keys are the
  same in both. `R2_ACCOUNT_ID`, `R2_BUCKET`, `R2_ACCESS_KEY_ID`,
  `R2_SECRET_ACCESS_KEY` carry the bucket. They are repository secrets; each
  workflow that writes objects sets `r2` whenever the `R2_BUCKET` secret exists
  (since 16 Nov 2026, to end Supabase storage egress; the dashboard reads R2 first and
  Supabase only on a miss), so the Supabase bucket is frozen at that day and a run's
  prune sweeps R2's own folders. `tools/copy_objects_to_r2.py` is the
  one-off copy (dry run unless `--apply`); `tools.storage_peek` reads R2 with
  `OBJECT_STORE_BACKEND=r2`.
- **Tables go through `table_session()`, which `TABLE_BACKEND` steers** (the D1
  move, `docs/d1_migration_plan.md`). Both repositories send every call through
  `self.session`; `supabase` (also unset or "") is a plain session, `dual` writes
  Supabase then D1 (a D1 error is logged, never fails the run) and reads Supabase,
  and `d1` is D1 alone. That is the default; a table named in `TABLE_BACKEND_DUAL`,
  `TABLE_BACKEND_DUAL_D1` (writes as `dual`, reads D1) or `TABLE_BACKEND_D1` takes that mode
  instead (`TableRouter`). `storage/d1_backend.py` turns the PostgREST subset the
  repositories use into one SQLite statement per call, with a bulk upsert as one
  `json_each` parameter, and runs it through D1's REST API (`D1_ACCOUNT_ID`,
  `D1_API_TOKEN`, `D1_DATABASE_ID`, `D1_TABLE_DATABASES`). An upsert that changes
  nothing but `updated_at` writes nothing, in D1 and, through
  `storage/skip_unchanged_writes.sql` (applied by hand), in Supabase's
  `concall_feed` and `valuation_basis`. Each table's database is the layout's
  (`storage/d1_layout.py`, by `D1_CORE_ID` / `D1_EVIDENCE_ID` / `D1_HISTORY_ID`); a
  snapshot row's other columns are packed into `extra` and read back by name, history
  keeps its D1 columns only, deleting a run deletes its snapshot rows, and
  `prune_screener_snapshots` is SQL in the backend. Every workflow job that uses the
  repositories reads the `TABLE_BACKEND_DUAL` / `TABLE_BACKEND_DUAL_D1` / `TABLE_BACKEND_D1` repository variables
  (a "Route tables to D1" step after its tests). An embedded resource, a JSON path and
  `pending_transcripts_for_analysis` have no D1 form yet and are refused, never guessed;
  under `dual_d1` such a read goes to Supabase. The six transcript tables' ids are
  Supabase's, so `dual` writes them asking for the rows back and upserts those into D1
  (`RETURNED_ROW_KEYS`). Writes stop at
  `D1_MAX_ROWS_WRITTEN` per run (default 90k): the Free plan allows 100k a day.
- **The dashboard reads moved tables through one seam, steered by its own `TABLE_BACKEND`**
  (a Worker variable: unset/`supabase`, `d1`, or a comma list of tables). `dashboard/lib/db/market-repository.ts`
  replaces the Supabase clients' `from` (`createClient`, `createAdminClient`), so readers keep their code:
  a moved table is answered from the D1 bindings (`D1_CORE`, `D1_EVIDENCE`, `D1_HISTORY`) by
  `lib/db/table-query.mjs` (the PostgREST subset as SQLite; anything else is refused), and
  `index_members` / `market_calendar` from the R2 live objects. With no RLS in D1 it checks access itself
  and nulls rating fields for a non-admin in the SQL (the `*_visible` views' rule). `live_quotes` in the
  setting moves the browser's live reads to `/api/live` (`lib/live-compute.mjs` ports `live_valuation`,
  `live_market`, `live_breadth`; no rating). `screener_snapshot` stays on Supabase until its D1 layout is decided.
  Production has it unset (a Worker secret, `wrangler secret put/delete TABLE_BACKEND`): on 5 Dec 2026 nine
  tables moved for ten minutes and ~90 page loads read 2.8M D1 rows, each lookup a whole-table scan. A table
  moves only once every dashboard query on it is bounded by its key or an index, measured per query
  (`d1QueriesAdaptiveGroups`) on the preview. Two cannot yet: `bulk_block_deals` (a stock's deals by symbol;
  the index would be a 104k-row build) and `quarterly_filings` (the `quarterly_result_feed` view groups the
  whole table, 34k rows a load). Building an index writes one row per row of its table, so `INDEXES` in
  `tools/d1_tables.py` (built by the nightly `apply`) takes small tables only; `apply` also runs
  `PRAGMA optimize`, without whose statistics the planner walked the primary key over an index. Never `d1`
  while `screener_snapshot` is not dual-written or a table's D1 copy holds rows Supabase deleted (`new_listings`,
  `company_documents`, `screener_runs`); a D1 read that fails is an error on the page (no Supabase fallback).
- **Live data, the search index and full history also go to R2 as objects** (R2 only,
  when the run has the R2 secrets; the tables are still written and still read).
  The method that replaces `live_quotes`, `index_members`, `market_calendar` or a
  breadth table writes `live/{MARKET}/<name>.json` beside it; the publisher writes
  `search-index/{MARKET}/{run_date}.json` (no rating) and archives the run's
  history rows to `archive/screener-history/{MARKET}/{run_date}.json.gz`, read
  back before it counts. None fails a run. Layout: `docs/d1_migration_plan.md`.
- **A snapshot row's payload is a Storage object, not a column.** The complete
  source record is `market-data/snapshot-payload/{MARKET}/{run_date}/{symbol}.json.gz`,
  written before the run is published and swept with the run when it is
  pruned; `getStock` reads it. In the column it was a third of the free
  database for a single day (Oct 2026).
- **`backtest/` is point-in-time.** It must never read anything the model could
  not have seen on the day being simulated.
- **`app.py` is also a backwards-compatible API.** It re-exports names that
  callers and tests import directly, so its "unused" imports are deliberate —
  `pyproject.toml` exempts it from `F401`. Do not strip them.
- **Dependencies are locked.** Edit `requirements*.in`, then regenerate the
  `.txt` locks (each lock header carries its command). `torch` and `transformers`
  stay in the production lock because `validation/reproducibility.py` records
  their versions in the run manifest; removing them changes the manifest hash.

## Layout

```
screener/     live scoring path (scoring/ is a package: constants, points,
              fundamental, sector_models, technical, engine); markets.py and
              universe.py hold the per-market facts and universe sources
backtest/     point-in-time simulation, deliberately separate from the live path
workers/      scheduled jobs (dashboard publish, transcripts, call recordings,
              red flags)
storage/      Supabase repositories
validation/   reproducibility manifests and replay
dashboard/    Next.js front end, with its own README; routes are nested
              under /[market] (/ind, /us; /nse redirects). Concalls, Results and Returns
              share the header's Tools tab (`lib/tools.ts`, the `(tools)` route group);
              Today's movers (/market), Sectors and Breadth share the Market tab
              (`lib/market-pages.ts`, the `(market)` route group). Each tab opens a menu
              of its pages (`components/nav-menu.tsx`); Market's reads its figures from
              the pages' own R2 objects when opened, never before (`lib/market-menu-reads.ts`)
```

## Gotchas

- The repo is edited from both Windows and WSL. `.gitattributes` pins LF; keep
  `core.autocrlf=input` locally or the whole tree shows as modified.
- **The NSE and US screeners are dispatched by cron-job.org with `scheduled=true`.**
  Their `schedule:` blocks are gone (GitHub drops and delays them; see
  `quarterly-filings.yml`). The body is
  `{"ref":"main","inputs":{"mode":"production","scheduled":"true"}}`: NSE at 07
  past 11, 13, 15 and 17 UTC, US at 37 past 21, 23, 1, 3 and 5 UTC, daily.
  `inputs.scheduled` counts everywhere the files test the `schedule` event
  (dedupe, session guard, NSE email, the production gates); a plain manual
  dispatch leaves it off and behaves as before. The dedupe step finds a covered
  session by the guard step's conclusion, whatever the trigger.
- **The scheduled workflows run the suite inside their own job env.** Every
  variable in a workflow's `env:` block leaks into its `unittest` pre-flight, so
  a test that assumes a variable is unset passes in CI and fails the cron run
  (US, 29 Sept 2026: `PRICE_BAR_PROBE_ENABLED`). Test defaults through
  `config_with_env_cleared(...)` in `tests/test_markets.py`. CI's
  `workflow-env-tests` job replays each workflow's test step; reproduce one
  locally with `python -m tools.run_tests_under_workflow_env <workflow.yml>`.
- **The backtest archive under `reports_advanced/` is local and not in git.**
  NSE's results endpoint thins out after early 2025, so
  `reports_advanced/backtest` ends at FY2024 annual and December 2024 quarterly
  filings. `python -m tools.extend_fundamental_panel` writes
  `reports_advanced/backtest_ext`, the same archive with later periods taken
  from the stored vendor statements; pass that as `--root` for any backtest
  that runs past mid-2025, and to `tools.backfill_returns_history build`.
- `ruff`'s ratchet list in `pyproject.toml` records rules the codebase does not
  yet satisfy, with counts. Removing an entry means fixing its violations.
