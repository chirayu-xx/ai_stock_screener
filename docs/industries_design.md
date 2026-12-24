# Industries (InvestorStack plan, part E): system design

18 Dec 2026. Reference: InvestorStack's Industries table (`docs/investorstack-plan/industries.webp`;
their page needs a sign-in). It has 430 groups ("305 of 430" with groups under 3 hidden) and the
columns Industry, Stocks, Signal (RRG quadrant), Early Score, RS Rating, 4w/20w/40w EMA (% of members
above, a green-red heat scale), 1M % and more off-screen. Its tabs are Overview / Performance / Breadth,
with a taxonomy picker, a Signal filter, an RRG view and a "< 3 stocks" toggle.

## What we build, in order

| Step | What | Data | Status |
|---|---|---|---|
| E1 | One row per industry at NSE's basic level (196 groups), US at Yahoo's industry | `nse-sectors.json` (`basic`), snapshot `industry` | built 18 Dec 2026 |
| E2 | Cupel sub-industry (~400): BRSR NIC codes for the top 1,000, model tags from the annual report for the rest | BRSR XBRL (coverage to verify), annual-report links in `company_documents` | later |
| E3 | Re-tag on a new BRSR, annual report or listing; monthly re-check | `nse_sectors`' unclassified-first queue | with E2 |
| E4 | Metrics per industry | prices already held for breadth | built 18 Dec 2026 |

Nothing here scores. An "industry rotation" signal (part F) needs its own point-in-time study first.

## E1 + E4: data flow

```mermaid
flowchart TD
    A[Price archive<br/>adjusted closes] --> P
    B[Newest snapshot<br/>cap, stage, RS] --> P
    C[live/NSE/nse-sectors.json<br/>basic industry] --> P
    D[Benchmark<br/>Nifty 50 / S&P 500 closes] --> P
    P["tools/publish_market_breadth.py<br/>evening, both markets<br/>breadth_panels() built once"] --> BB[build_breadth<br/>unchanged]
    P --> BI[workers/industries.build_industries]
    BB --> MB[(market_breadth<br/>Supabase)]
    BI --> DIR["industries/{MARKET}/directory.json<br/>the table"]
    BI --> SLUG["industries/{MARKET}/{slug}.json<br/>one per industry"]
    DIR --> GATE["/api/objects<br/>industry-directory, industry"]
    SLUG --> GATE
    GATE -.-> PAGE["/[market]/industries<br/>static page, next"]
```

```mermaid
flowchart TD
    M[One industry's members<br/>largest cap first] --> L[Cap-weighted level, base 100]
    M --> S[Each member]
    L --> L1[Returns 1D-1Y, YTD]
    L --> L2[RS rating 1-99 across industries]
    L --> L3[Stage of the level]
    L --> L4[Rotation now + 8-week trail]
    S --> S1["% above 4/20/40-week EMA, change since last week"]
    S --> S2["% in Stage 2 (breadth's panel)"]
    S --> S3[Stage mix and dominant stage<br/>snapshot stage]
```

* **Grouping.** NSE: NSE's basic industry, parent NSE's sector (the sector pages' scheme). A stock NSE
  has not classified (BSE-only names, not-yet-asked) is left off: a Yahoo-industry vote, as the sector
  pages use, is too coarse to name a basic industry. US: Yahoo's industry, parent Yahoo's sector.
* **Objects.** `industries/{MARKET}/directory.json` (the table, ~85 KB) and one
  `industries/{MARKET}/{slug}.json` per industry (the detail sheet: the row, the stage mix, the level
  encoded as the sector objects encode theirs, the rotation trail and each member's
  symbol, name and 1D). `DashboardRepository.put_industry_objects`
  writes the industries, then the directory, then removes any object in the folder no longer grouped
  (`_replace_folder`, shared with the sector pages). The dashboard reads both through `/api/objects`
  (`industry-directory`, `industry` + slug).
* **Kept current** by the evening Market breadth run, both markets: membership follows `nse-sectors.json`,
  which `workers/nse_sectors.py` re-asks monthly, unclassified first.
* **Every group is published** with its count; the page hides groups under 3 by default.
* **Measured 18 Dec 2026** (dry run on the 17 Dec run, NSE): 194 industries, 153 with 3 or more stocks;
  built in 2 s inside the publish; 3.2 MB across all objects. Largest: Pharmaceuticals (142; 1Y +34.9%,
  RS 90, Stage 2, leading). 1,337 of the 2,739 staged members were in Stage 4, so most industries'
  dominant stage was Stage 4 that day: the count follows the market, the level's stage follows the caps.

## Metrics (all from closes we already hold)

| Column | Rule | Reuses |
|---|---|---|
| Stocks | members in the run's snapshot with an industry | |
| 1D / 1W / 1M / 3M / 6M / 1Y / YTD | change of the industry's cap-weighted level | `sectors.group_level`, `period_movers.period_changes` |
| 4w / 20w / 40w EMA | % of members whose weekly close (the run's week so far) is above its weekly EMA, and the change since last week | `sectors.close_panel` |
| Stage 2 | % of members in Stage 2, and its change over 5 sessions | breadth's `stage2` panel |
| Stage | the stage of the level itself (`classify_stages`) | `screener.stage` |
| Dominant stage | the commonest snapshot stage among members (a tie goes to the larger caps), with the full mix in the detail | snapshot `stage` |
| RS rating | the level's `RS_HORIZONS` weighted return, percentile across industries, 1-99 | `screener.stage.RS_HORIZONS` |
| Rotation | RRG quadrant from RS-ratio (level / benchmark, a 10-session mean over its 126-session mean) and RS-momentum (ratio over 21 sessions); the detail adds the last 8 week-end points | benchmark points breadth already fetches |

Deviations from InvestorStack, on purpose:

* No "Early Score": undefined in public, so not copied.
* RRG windows were 50 and 10 sessions until 23 Dec 2026: 42% of industries changed quadrant every week, a fifth of the
  changes were undone the next, and 18% of the strongest (RS rating 80 or more) read "Lagging". At 126 and 21 sessions,
  with the line smoothed over 10, those are 20%, 8% and 8% (331 industries, 157 weeks). Chosen for steadiness on our own
  history, not to match another site and not tested against returns. An industry needs 147 sessions for a signal.

## Dashboard

* `app/(static)/[market]/industries/page.tsx`, `force-static`, in the Market tab after Sectors;
  `run_worker_first` in both wrangler configs. Zero Worker CPU for the HTML; one `/api/objects` read
  (`industry-directory`, ~84 KB) for the table, one (`industry`, under 40 KB) for an industry.
* The table (`components/industries/industries-view.tsx`): Overview (Signal, RS rating, 4w/20w/40w
  EMA heat cells, 1M), Performance (1D-1Y, YTD), Breadth (the EMAs and Stage 2 with the week's change,
  the stage most members are in). Filter by signal (counts on the segments), search, and industries
  under 3 stocks hidden behind a toggle. Every header sorts.
* One industry is the same page with `?industry=<slug>` (`industry-view.tsx`): no new Worker route for
  path slugs. Header with its sector's link and the level's 1D; 1M, 1Y, RS rating, signal; breadth;
  the level in `IndexOverview` (compare members); rotation trail (`rotation-chart.tsx`); the stage mix;
  every member in the screener's own table (`MemberTable`, rows read in the browser by `industry-members.tsx`).
* Rules (filter, sort, the heat band, the chart's domain, the query) in `lib/industries.mjs` with a
  `node:test` file. Heat cell and rotation chart are in `DESIGN.md`.
* The stock page's header names the stock's basic industry and links it here: `sectors/{MARKET}/symbols.json`
  carries the basic industry (`in`), the slug is worked out from the name (`stockIndustry`). A US stock
  links its Yahoo industry; an NSE stock NSE has not classified shows Yahoo's, unlinked.
* Checked 18 Dec 2026 on `next dev` with the dry run's objects: table and Pharmaceuticals at 375 px and
  the pane's width, no page overflow. Not yet on a preview alias; the objects reach R2 at the next
  breadth run.

## Step 2: Cupel sub-industries (built 18 Dec 2026)

```mermaid
flowchart LR
  idx["NSE BRSR listing<br/>corporate-bussiness-sustainabilitiy<br/>1,259 filings"] --> prod
  xbrl["each filing's XBRL<br/>Section A item 17:<br/>product, NIC code, % turnover"] --> prod
  prod["workers/sub_industries.py products<br/>(daily full run, new or revised filings only)"] --> P[("R2 live/NSE/brsr-products.json")]
  P --> draft["draft (by hand, once):<br/>one model call per basic industry<br/>names 1-8 groups, assigns every filer"]
  sectors[("live/NSE/nse-sectors.json<br/>basic industry")] --> draft
  draft --> L["screener/sub_industries.json<br/>checked in, editable: the list + its assignments"]
  L --> tag["tag (daily full run):<br/>filers the list does not name,<br/>model picks one of its basic's names (enum)"]
  P --> tag
  tag --> T[("R2 live/NSE/sub-industries.json<br/>sub, evidence = largest filed line")]
  L --> pub["tools/publish_market_breadth.py<br/>workers/industries.py"]
  T --> pub
  pub --> O[("industries/NSE/directory.json<br/>basic rows + sub rows (parent)")]
```

* **Source checked first.** NSE's BRSR listing answers a plain request on `nseindia.in` with each company's latest
  filing and its XBRL on the archive host. 1,253 of the 3,160 grouped stocks file one: 92.8% of market cap, 874 of the
  top 1,000. Each lists the products making up 90% of turnover with a 5-digit NIC code and share.
* **NIC alone does not split an industry.** 65 of 76 pharma filers give 2100; 25 of 41 auto-parts filers 2930; most
  specialty chemicals 2011. So the product names decide, read by a model, and NIC is shown to it as a hint.
* **One call per basic industry, not per company.** The draft names a basic industry's sub-industries and assigns its
  filers in the same answer (65 calls for the whole list, not ~1,250). Code enforces the rules it was given: every
  group holds 3+ filers (smaller ones fold into the largest), at most `filers / 3` groups (8 at most), each symbol once,
  only symbols given. An industry with under 6 filers is not asked: it stays one group.
* **The list is a file, not a table.** `screener/sub_industries.json` is the list *and* the draft's assignments; the
  owner can rename a group or move a company by editing it. Later filers are tagged against it with the names as a JSON
  enum, so the model cannot invent one; the evidence kept is the company's largest filed line, written by code.
* **Model.** The free GLM 5.3 on OpenRouter (owner, 18 Dec 2026), as the Timeline uses: one draft run, then a few tags a
  week. Trial on four industries (216 filers, 18 Dec): 23 groups, e.g. Pharmaceuticals into Formulations & Branded
  Generics (44), Active Pharmaceutical Ingredients (21), Contract Development & Manufacturing (8), Trading & Distribution
  (3); Civil Construction into Roads & Highways, Power & Industrial EPC, Buildings, Railways & Metro, Water & Irrigation.
  The free model's shared pool refuses calls at busy hours
  (19 Dec, noon IST: 7 of 10 got 429); `draft` keeps what it has and asks only for the rest when run again.
* **What it can reach.** 166 basic industries have a filer; 65 have the 6+ a split needs. With NSE's other 129 whole,
  the Detailed table holds 393 rows at the very most, so InvestorStack's ~430 needs the annual-report pass as well.
* **First read.** 1,255 of 1,259 filings (19 Dec; 4 failed, two of them 404 at the archive), about 90 minutes. The
  nightly step has 10 minutes, so it reads filers the list does not name first; the rest follow over some nine days.
* **Reviewed by hand, 23 Dec 2026.** Every split group read against its companies' filed lines: 77 companies moved, some
  groups renamed to say what they hold, Personal Care left whole. The four industries the model had refused (auto
  components, iron & steel products, logistics, holding companies; 112 filers) were split the same way, with no model.
  A company no group describes goes in the file's `unplaced`: it stays at its basic industry and is never tagged. A group
  may hold two companies (Amines, Graphite Electrodes) where a third would not belong. The drafts' mistakes are pinned in
  `tests/test_sub_industries.py`; the figure reader reads the same file, and none of 1,005 companies lost a figure.
* **Companies with no BRSR, 23 Dec 2026.** Every results filing names its segments, or its single line of business
  (`filing_details.segments`), and that is already stored: 1,243 companies were placed from it by hand, no model, and 37
  more industries split. 1,057 had a filed statement. For the rest the company's known business decided, which was a
  mistake: see the audit below. InvestorStack's list of names (read once, signed in, 23 Dec) was used as a checklist of
  what an investor wants apart (CNC machines, wheels, watches, drip irrigation); the names and members are ours.
* **Audit, 24 Dec 2026: no recorded statement, no group.** The owner found companies in the wrong group (Azad, a turbine
  blade maker, among turbine makers). All 2,212 placements in split industries were checked by hand against what each
  company says: 56 moved, 168 went back to their wider industry, and some groups were renamed or split. What put a
  company in its group is now `screener/sub_industry_evidence.json` (`symbol: [source, what it says, link]`), and a test
  fails for a placed company without one. Sources, first that states the business: BRSR lines, results-filing segments
  (the group's figures where they contradict BRSR), revenue mix from a deck or call, the annual report's own statement, a
  public source (only for a company with nothing filed on NSE yet), the registered name when it names the business. If the
  largest business fits no group, or nothing is stated, the company goes in `unplaced`. 74 listed on NSE too recently to
  have filed: place them after their first results. By hand for now; reading annual reports automatically is later work.
  Now 78 industries split into 291 groups holding 2,037 companies. None of 1,005 companies read lost a figure.
* **A group's name stands alone, and a source line names the product (24 Dec 2026).** A stock page shows the sub-industry
  without its basic industry, so Sansera's "Forgings & Castings" did not read as an auto company: every auto parts group
  now starts with "Auto", and forging and casting are two groups. A line that only repeats a classification code ("parts
  and accessories for motor vehicles") or names buyers or places ("Passenger Vehicles 40%") says nothing about what a
  company makes; about 70 were replaced from annual reports and decks, and the test refuses the kind.
* **StockScans and InvestorStack are not sources of members.** InvestorStack's content is its own, not for commercial reuse. StockScans' terms forbid automated reading and commercial copying
  (read 23 Dec 2026), and its label for Talbros, a gasket maker, was "Auto Axles".
* **Deploy order.** The breadth run with this code first, then the dashboard: `sectors/NSE/symbols.json` holds NSE's
  wider industry until then, and the stock page's link would open an industry that has no page.
* **Pages.** A sub-industry is a row of its own (`{basic}--{sub}`, `parent` its basic's slug), built exactly as a basic
  industry, RS rated among sub-industries. The table's Level control: Detailed (sub-industries, and each basic industry
  with none) or NSE (the basic industries). A split basic industry's page lists its sub-industries; a sub-industry's page
  links its basic industry. A basic industry with one group gets no sub-industry row.
* **Not yet.** `tag` reads BRSR lines only, so a new listing without one stays at its basic industry until placed by hand;
  it could read `filing_details` the same way. The stock page still names the basic industry.
