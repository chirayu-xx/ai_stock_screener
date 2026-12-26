# Company facts and forward metrics: system design

19 Dec 2026. Step 1 is merged (PR 484); step 2's reader scored 94 of the 95 it needs and
the owner accepted it; step 3 is built, not live; no page is built. Screens and diagrams: section D of `docs/investorstack-plan/index.html`. It widens phase 3 of
`docs/investorstack-plan/index.html` from "ARPOB and ARPU" to every operating figure a company
states, and adds what those figures make possible: forward P/E, PEG, incremental ROCE and a
valuation the viewer builds.

## The whole system

```mermaid
flowchart LR
    subgraph S[Sources, most already collected]
        A[Results filings<br/>segments, balance sheet]
        B[Earnings calls]
        C[Investor decks]
        D[Announcements<br/>orders, capacity]
        E[BRSR<br/>products, exports]
    end
    subgraph R[Readers]
        P[Parsers<br/>no model]
        M[Model reader<br/>every figure + its quote]
    end
    A --> P
    E --> P
    B --> M
    C --> M
    D --> M
    P --> G{Checks}
    M --> G
    G --> F[(fact_readings<br/>D1, append-only,<br/>failures kept with a reason)]
    K[Industry dictionary<br/>checked-in JSON] --> N
    F -->|passed only| N[Fold per company]
    N --> O[business/NSE/SYMBOL.json<br/>R2]
    O --> V1[Financials tab: Drivers, Segments]
    O --> V2[Overview: Your forecast]
    O --> V3[Industry comparison]
```

`fact_readings` is the truth. The R2 files are rebuilt from it (`--publish-all`), so a better dictionary or check is a re-fold, not a re-read: no model is asked again.

## One fact

| Field | Example (KIMS, Q2 FY27 deck) |
|---|---|
| `scope` | company / segment / plant / product, as management names it |
| `said_as` | "ARPOB(Rs.)", the label as printed |
| `metric` | `arpob`, filled in by the dictionary at fold time; empty when unknown |
| `kind` | `actual`, `guidance` (this or next year), `target` (later) |
| `value_low`, `value_high`, `unit` | 48,277, Rs: as stated |
| `value_base` | the same in one unit (rupees, tonnes, units), worked out by code |
| `period` | Q2 FY27 |
| `basis` | consolidated, standalone, adjusted, pro forma, or the one entity a column is for; empty when the page does not say |
| `quote`, `source`, `source_id`, `page` | where it is written |
| `known_at` | when the document was filed, so a later study can be point-in-time |

An unknown label is **stored, not dropped**. The dictionary decides what is charted, never what is
kept. A weekly list of the most frequent unknown labels per industry says what to add next.

### Where it is stored

| Store | Key | Holds |
|---|---|---|
| D1 `fact_readings` | market, symbol, source, source_id | one row per document, its facts as JSON with the check each failed. A second reading replaces the first |
| R2 `business/NSE/{SYMBOL}.json` | symbol | series for the stock page, read through `/api/objects` |
| `screener/industry_drivers.json` | basic industry | names, units, engine: edited by hand, like `sub_industries.json` |

No `company_metrics` table, as first planned: a company's file is folded straight from its own readings, and a second
copy would only add writes against D1's daily limit. The industry table and the Results line read files too.

When two sources give one figure: the newest deck, then the newest call (`SOURCE_ORDER`).

## Checks before a figure is shown

```mermaid
flowchart TD
    F[Fact] --> Q{Figure in its own quote,<br/>beside its label?}
    Q -->|no| X[Stored, not shown]
    Q -->|yes| U{Unit known and<br/>converted by code?}
    U -->|no| X
    U -->|yes| J{In line with its<br/>own last values?}
    J -->|no| H[Held for<br/>a second source]
    J -->|yes| T{Adds up to the<br/>filed total?}
    T -->|off by over 5%| H
    T -->|yes, or nothing to add| OK[Shown]
```

The last two exist because of a fault in InvestorStack itself: its Zydus summary holds FY17-FY23 in
crore and FY24 on in million, so it prints FY24 growth of 1,034% and a three-year growth rate of
150.7%. Every number in it was probably read correctly.

"Printed together" means a verbatim sentence on a call, and the same line or chart block in a deck.
The verbatim check used for commitments is too strict for decks (see the trial).

Zydus states the same EBITDA as "₹18.9 billion" on the call, "18,945" under "Rs. mn" in the deck, and
in plain rupees in the filing. So the model copies figure and unit as written and code converts, the
rule `screener/announcement_detail.quoted_amount` already follows.

## What the trial found

Five documents on the free GLM 5.3, September 2026 quarter; four were read.

| Document | Figures | About a part of the company | Guidance or target | Verbatim quote | Number missing from its own quote |
|---|---|---|---|---|---|
| Zydus deck | 70 (limit) | 35 | 0 | 51 | 6 |
| Zydus call | 52 | 34 | 15 | 51 | 9 |
| KIMS call | 70 (limit) | 35 | 4 | 67 | 7 |
| Dixon call | 70 (limit) | 64 | 37 | 68 | 2 |
| UltraTech deck | none: the reply was cut off at 24,000 tokens | | | | |

What it changes in the design:

- **The verbatim quote check is not enough.** Of the 24 figures whose number is not in their own quote, most are
  right but stated in words ("five observations") or quoted from the line beside them. Some are the model's own:
  Dixon's "high double-digit teen" margins became 13-19%. So the figure must be in its own quote, in digits or
  words, or it is held. A figure worked out by the model ("double our capacity" as 100%) is held too.
- **The document can be wrong.** Dixon's transcript prints "9.7 billion" phones for the quarter; the half year
  beside it is 17.2 million. The model silently wrote 9.7 million. It must copy what is printed, and the check
  against the company's other values must catch it.
- **Long documents are read in parts.** Three of four hit the limit of 70, and the fifth failed outright.
- **Repeats are normal.** Zydus's 24% margin guidance and Dixon's 33-34 million phones each came back twice from
  one call; the fold keeps one.
- **Guidance is there to be had**, where management gives it: 37 of Dixon's 70 figures look ahead, 4 of KIMS's.

Not yet tested: banks, cement and the other engines, and whether every figure carries the right label.

## Step 2: what four hand checks found

27 companies over all nine engines, calls and decks, read in parts by the free GLM 5.3 on 19 Dec 2026
(`sentiment/company_facts.py`). After each check the causes were fixed and
a new 100 figures were drawn, none used before. A doubtful figure counts as wrong.

| Check | Right | What was wrong, and the fix |
|---|---|---|
| 1 | 89 | Slides: a number given to the next box's label. Now each slide keeps its layout (`slide_text`) |
| 2 | 86 | "₹666 crs" read as ₹666; chart figures whose label cannot be told from text. Now "crs" converts, and a slide figure is held unless its label is on its row or in its sentence (`_on_its_row`) |
| 3 | 90 | Standalone, adjusted and pro forma figures kept without saying so (7 of 10). Now each fact has a `basis` |
| 4 | **94** | Six mistakes, below |

It needed 95. The owner accepted 94 and asked for two more checks first (step 3). In the last check 56 of 58 slide figures and 38 of 42 call figures were right:

- KEC's standalone profit (80) labelled consolidated, though the deck also gives the consolidated one (30).
- M&M's SUV capacity "82" and "64.5", said without "thousand a month" (two figures).
- M&M's truck share, "we started at 2%", kept as if it were today's.
- Titan's 11% margin target, meant for jewellery, kept for the company.
- A KEC figure whose scope was the word "scope", one of 49 such. Now held.

The first two are what the checks still to be built stop: two values for one slot, and a value far from the company's
own history. About one slide figure in five was held in the last read, some of them correct: that costs figures, not trust.
A deck that is pictures (Kalyan Jewellers, 53 pages) gives nothing.

## Step 3: what is built

| Piece | Where |
|---|---|
| Reader and its checks | `sentiment/company_facts.py`: every figure also records its slide's page |
| Industry list | `screener/industry_drivers.json`: 84 groups, 699 drivers, all 196 NSE industries. The first 19 groups were the trial's (19 Dec 2026); the other 64 were written on 20 Dec 2026 from `docs/industry_metrics.xlsx`, the metrics Screener tracks for 168 companies and the revenue lines of InvestorStack's models for some 125, then checked against 384 real decks. Each driver says what belongs on it (`means`) and lists the names companies use; edit it by hand, then `--publish-all` (`--names` after a changed `means`) |
| Charts named in the request | `sentiment/company_facts.py` `_charts`: the model is told the industry's charts and what each means, and says which one a figure belongs on; code still checks the figure, its unit, period and place |
| Where a figure stands | `sentiment/slide_panels.py`: from the PDF's word positions, the title over a bar, the period under it, stacked bars' slices, a table's column sets and section headings. It corrects a period only where one bar stands over it |
| Names the list does not hold | `sentiment/figure_names.py`: both free models sort each into the chart its meaning fits (`means` in the list), or none; charted only where they agree. Also which parts are one. Kept on the facts, so asked once; `--names` sorts what is stored |
| Its measure | `tools/figure_names_trial.py` against the hand-made sheet, `tests/fixtures/company_facts/figure_names.json`: 901 names of 30 companies |
| Fold | `screener/business_figures.py`: one series per driver, part of the company and version of the accounts; plans apart |
| Table | D1 `fact_readings` (`storage/d1/fact_readings.sql`), evidence database |
| Worker | `workers/company_facts.py`, `.github/workflows/company-facts.yml`: dispatch-only, newest first, free model, pays nothing unless given `max_cost` |

Two checks were added after the owner accepted 94:

- **Two values for one slot: neither is shown.** A slot is one measure, part, version, and period in one document.
  54% and 54.3% are one value, rounded; the exact one is kept.
- **A lost scale is held.** Where most values of a measure agree in size, one eight times off is dropped. Where there
  is no majority and the values differ a hundredfold, none is shown. A genuine tenfold jump in one quarter looks the
  same and is held too.

**Which lists a company has (22 Dec 2026).** NSE's industry alone chose the list, so L&T Finance ("Investment
Company") was never charted by its credit cost, nor JSLL ("Wellness") by its beds. A company now has, joined:

1. the list of NSE's basic industry;
2. the list its sub-industry (`screener/sub_industries.json`) is named in, as "Investment Company > NBFC Lending & Retail
   Finance" under `lenders`; 12 sub-industries are;
3. the list of any other business its own documents show: two telling measures among its figures, three among a deck's
   words, since the words choose the slides that are sent. `common` in the dictionary names what any company prints.

Of 548 companies read, 18 have a second list. Over 402 decks the text sent grew 0.2%. Each list was also given what a
quarter or more of its companies print and it lacked (EBITDA margin of steel makers, branches of lenders). With nothing
read again, 5,833 charted figures became 6,315. A rebuild logs which companies are read as something else, and every
measure a quarter of an industry's companies print with no chart (`uncharted`): read that log, not the pages.

Four more kinds of mistake showed on the way and are held: a figure the transcript corrects right after it, twelve
months given a quarter's name, one number of one slide given to two parts that differ elsewhere, and the unlabelled
figures of a slide about one business, told by a total under half of the company's. A fifth, one printed number on two
charts: 11 cases in 548 companies, opened one by one, were six wrong, one doubtful and four true coincidences
(`_on_a_second_chart`): the reading whose own words name the measure stays.

**A figure goes on a chart only by its own name (23 Dec 2026).** Told the charts, the reader still named each figure as
printed ("gross debt", "insurance revenue", "volume growth qoq") and put it on the nearest one. Now the name must hold one of
the chart's (`_goes_by_its_name`), add nothing that makes it another thing (`_NOT_THAT`: excluding, commissioned, a year ago),
and not be a month's, one order's or the last quarter's growth (`_of_another_span`). Real synonyms are names in the
dictionary: read `uncharted` in a rebuild's log for the next ones. A growth keeps the date it was read with where the slide
has it over the bar it is measured from: 109 had been moved a year back. A level that falls by half and comes back is held.
1,453 documents: 12,008 figures become about 11,500; of 60 drawn at random 59 were right, against 44 of 48 before.

Not built: adding up to the filed total (needs `filing_details`), `business/NSE/latest.json` and the industry
columns, which come with the pages that read them.

**The backfill has not been run.** Two things made it cheaper (19 Dec 2026):

- **Only the slides that name one of the industry's drivers are sent** (`charted_slides`): the trial's decks fell from
  101 requests to 46 and lost 13 of 764 charted figures, 11 of them KEC's plural "EBITDA Margins", matched since. A
  figure on a skipped slide is not stored, so a driver added later needs those decks read again.
- **GLM 5.3 Flash reads what the free model is too busy for**, within `max_cost`.

| Reader | Right of 100, by hand | Billed |
|---|---|---|
| GLM 5.3 | 94 | $1.40 a million tokens out |
| GLM 5.3 Flash | 93 | $0.184 a million out; $0.18 for the whole test |

The two agreed on 400 of the 411 charted figures both read; where they differed each was right about half the time.
Flash's seven mistakes: two plans kept as facts or misread, a fall kept as a rise ("down by 6%"), three figures given to
the wrong part or version of the accounts, and "1000th store" read as 1,000 opened. The test also found that a reply stops
at 150 figures and said nothing: KIMS lost three regions. Such a part is now read again in halves.

| What | Documents | Flash, at the test's billed cost |
|---|---|---|
| Newest deck of each company | 615 | ~$5 |
| This season's decks and calls | 1,321 | ~$8 |
| A year | 4,463 | ~$29 |

Expect somewhat more: four decks in the test were cut off at 150 figures, and only three were read again in full.

**First live run, 19 Dec 2026** (KIMS, MARICO, TRENT; six documents, Flash, under $0.10): five read in 12 minutes, 419
figures, 22 of the 25 charted points right. What it showed, and what was changed:

- KIMS's deck was lost to one section whose reply never ended. Such a section is now recorded as held
  (`section not read`, with its first words) and the rest of the deck kept.
- Marico's "Domestic Volume Growth" was charted as the company's, and the group's margin as India's: see the rules
  below, which are about kinds of mistake and not companies.
- Asking the busy free pool cost ~50 s a document, or ten minutes with no budget. It is now left alone for 15 minutes
  once found busy, and a run with no budget stops there.

### Rules for every company

Found by sorting every known mistake by kind, then measuring each candidate rule on the trial's 5,511 kept figures of
26 companies before keeping it. The text steps were also run on the newest deck of 90 companies in all 19 groups: none
failed, one (HDFC Bank's) is pictures, five name no driver on any slide, 16 report in lakhs.

| Mistake | Rule | Measured |
|---|---|---|
| A part spelt several ways | `_part`: case, plurals, "business" and the like tell no part from another | 26 merges, none wrong |
| A slide's title or the company's name read as a part | `_part`: it is the whole company | Kotak, JSW |
| The company's figure given to a part | Left out where no quote names the part and its every figure is the company's | Six points, all repeats |
| A whole document of another size (lakhs read as crores) | `disagrees_with_filings`: most of its revenue, EBITDA and profit over three times off the filed ones | 104 figures, the furthest 2.5 times off |
| The company's margin | Within 5 points of the filed one | 25 of 25 within 3 |
| An impossible value | `signed` in the dictionary; a share is at most 130% | None in the trial |
| "Our 1000th store" | Held: a place in a row | Three |
| "(45)", "Rs Mln", "in Cr" | Below zero; a million; a scale with no unit | Bugs, found by the tests |

Not used: stated revenue growth against the filed (19 of 25 near: dollars, mergers).

**Second audit, 22 Dec 2026: 796 stored documents of 548 companies, 103,118 figures, 6,162 charted points.** Each rule was
measured on all of them, old fold against new, before it was kept: 441 points went, 112 came, 5,833 stand. Of 24 of those
drawn at random and compared with their slides, 24 have the value and period printed; one was beds under "Seats", since fixed.

| Mistake | Rule | Measured |
|---|---|---|
| A competitor's bar on a slide of rivals (Park showed Manipal's 68%) | `verified_facts`: the company's figure on a slide titled peers or benchmarking is held | 14 figures of 2 companies; 12 of them CLSEL's own, read twice |
| Two documents of one quarter disagree | `_settled`: neither is shown, unless both round to one value; a later quarter's restates | 18 of 1,143 |
| A period not over ("FY27E" as actual) | `_over_by`: a flow's period has ended by the filing; a level may be the running quarter's | 62 |
| A level's half year beside its quarter | `_ENDS_WITH`: H1 is Q2's; dropped where Q2 has its own | 110, mostly renamed |
| A change read as a level ("market share gain", "+1.40") | `_CHANGED` | 17 |
| A fall read as a loss ("declined to 34%" as -34%) | `_fall_read_as_loss`: below zero only where the words say so | 8 |
| A count of other things (hotels as rooms, beds as seats) | `counts` in the dictionary | 2 industries |
| "Adjusted EBITDA" escapes the size check | `_SAME_SIZE` | 98 of 100 within 3 times |
| A part larger than its whole, levels only | `_over_the_whole`: both held, and every whole of that document smaller than the part | 4 pairs, all contradictions; 2 more quarters, both wrong (LTF, POWERMECH) |
| A year and its last quarter at two heights, levels only | `_at_two_heights`: both held | 2 pairs |
| A series that stopped years ago | `STALE_DAYS` | 41 companies |
| One part under a longer name | `_one_part_twice`: two periods or more agree, none differs | 11 companies |
| "INR mm" | Millions after a currency, millimetres elsewhere | EPL |

A part may truly be larger than the whole (JSW Steel's combined operations, Kotak's customer assets): both are then left out.
A half or full year's margin is not checked against the filings, whose profit has the year's one-off gains in it: Themis's
-26.5% and SAMHI's 37.3% are what their slides print.

`tests/test_company_figure_rules.py` holds a class for each kind, a fold of made-up companies of every group that must
not depend on order, repeats, the company's name or held figures, replies of any shape, and 291 figures checked by hand.
Each rule was broken on purpose in a copy to see a test fail. A new mistake is added there by its kind, with examples
from more than one company, and its rule measured on the trial before it is kept.

The size check needs a filing with the quarter's lines, so a half-yearly SME is not covered by it.

## Industry drivers: a few engines cover every industry

The metrics for each industry are listed in `docs/industry_metrics.xlsx` (194 NSE industries in 79 groups);
`screener/industry_drivers.json` is made from it once the owner has reviewed it.

InvestorStack's six models (Airtel, KIMS, UltraTech, HDFC Bank, Dixon, Zydus) look different but each
revenue build is one of these. An industry names its engine and its drivers; no code per industry.

| Engine | Revenue is | Industries | Also kept |
|---|---|---|---|
| Beds | occupied beds x ARPOB x days | hospitals | occupancy, ALOS, ARPP, planned beds |
| Subscribers | average customers x ARPU x months | telecom, DTH, broadband | net adds, churn, data per user |
| Volume | capacity x utilisation x realisation | cement, steel, sugar, chemicals, paper | EBITDA/t, fuel cost, lead distance |
| Units | units sold x average price | autos, electronics, appliances | exports, market share, capacity |
| Balance sheet | average earning assets x NIM, plus fees | banks, NBFCs | CASA, credit cost, GNPA, ROA |
| Orders | opening orders x execution rate | EPC, defence, capital goods | inflow, book-to-bill |
| Stores | area x sales per sq ft | retail, restaurants, jewellery | same-store growth, additions |
| People | headcount x utilisation x rate | IT services | attrition, deal wins, constant-currency growth |
| Segments | each segment x (1 + its growth) | pharma, FMCG, groups, everything else | launches, R&D %, mix |

Segments is the fallback, so a company with no stated drivers still has an engine from its filings
(a single-segment company is one segment).

**Tested against printed figures:** KIMS's occupied beds x ARPOB x days gives Rs 13,524 mn for Q2 FY27
against a reported Rs 13,630 mn (-0.8%; Q1 and H1 are also -0.8%). The other engines are untested.

## Forward metrics

```mermaid
flowchart LR
    G1[Management's guidance<br/>with its quote] --> C
    G2[Analyst consensus<br/>where it exists] --> C
    G3[Viewer's own number] --> C
    C[Growth, margin, tax<br/>source shown on each] --> E[Engine:<br/>revenue to EPS]
    H[Filed actuals<br/>trailing year, shares, debt] --> E
    E --> M1[Forward P/E<br/>price / forward EPS]
    E --> M2[Forward PEG<br/>forward P/E / EPS growth]
    E --> M3[Growth the price<br/>already assumes]
    H --> M4[Incremental ROCE]
    E --> M5[Value at the<br/>viewer's exit multiple]
```

| Metric | Formula | Needs | Blank when |
|---|---|---|---|
| Forward P/E | live price / forward EPS | a growth source | no source, or EPS at or below 0 |
| Forward PEG | forward P/E / EPS growth % a year | the same, over the same years | growth at or below 0 |
| Incremental ROCE | change in EBIT / change in capital employed | annual statements | capital employed did not grow |
| Incremental margin | change in EBITDA / change in revenue | filed quarters | revenue did not grow |
| Segment ROCE | segment result / (segment assets - liabilities) | segment table | segment assets not filed |
| Guidance progress | year to date / guided figure | guidance + filings | no guidance for this year |
| Implied growth | growth at which today's price gives the viewer's chosen return | price, EPS, exit multiple | loss-making |

Banks use price to book, ROE and ROA in place of EBITDA and ROCE.

### Incremental ROCE, on real filings

FY26 against FY25, consolidated, Rs crore. EBIT is profit before tax plus interest; capital employed is
assets less current liabilities at the year end.

| | EBIT FY25 | EBIT FY26 | Added capital | ROCE FY26 | Incremental |
|---|---|---|---|---|---|
| ZYDUSLIFE | 6,193 | 7,060 | 8,535 | 19.2% | 10.2% |
| DIXON | 1,707 | 2,187 | 2,292 | 33.8% | 20.9% |
| ULTRACEMCO | 9,189 | 12,815 | 6,212 | 11.9% | 58.4% |
| KIMS | 648 | 534 | 1,620 | 8.2% | -7.1% |

EBIT here includes other income and one-offs. One year is also a noisy measure: new capacity adds
capital before it adds profit. So the page shows three years, with one year only in the detail. The
filings we hold begin in March 2025; longer history comes from the stored annual statements, as equity
plus borrowings, since those do not keep current liabilities.

## What the viewer sees, and what we do not publish

The InvestorStack screen ends in its own FY27-FY29 estimates, bear, base and bull multiples and a target
price. `docs/no_published_ranking.md` rules that out for Cupel until registration. So:

- **Drivers** (stock page, Financials tab): the series, each point opening its quote and document.
- **Forward**: guidance and consensus shown as theirs, named and dated. Every other input is last year's
  actual until the viewer changes it, and the exit multiple starts empty. The result is labelled the viewer's own.
- No Cupel estimate, no bear/base/bull defaults, no target price, no ranking by any of it.
- Nothing is scored until a point-in-time study passes (`known_at` is kept for that).

Whether a viewer-driven calculator needs registration is a question for a securities lawyer before launch.

### Where each figure goes

Decided by the owner, 19 Dec 2026: inside the Financials tab, in the statement switch that is already there
(Quarterly results, Drivers, Segments, Profit & loss, Balance sheet, Cash flow). No new tab.

| Place | What it gains | The question it answers | Needs |
|---|---|---|---|
| Financials tab, new **Segments** view | Revenue, profit, margin and capital by segment | Which business earns the money? | Step 1 only, no model |
| Financials tab, new **Drivers** view | Drivers by part of the company, each opening its quote and page; planned capacity | What moved the profit, and where? | Steps 2-4 |
| Stock page, Overview, **Business** card | The industry's three or four lead drivers and the planned capacity; opens Drivers | Is the business itself growing? | Step 4 |
| Stock page, **Key metrics** (exists) | ROCE where it is blank today, incremental ROCE, segment ROCE | Does new money earn a return? | Step 1 + step 5, no model |
| Stock page, **Expectations** (exists) | Opens Your forecast | What must be true at this price? | Step 6 |
| **Results** card | One line of up to three drivers, once the deck is read (often after the filing) | Why did the result move? | Step 4 |
| **Industry** page members table | The industry's drivers as columns; a company that does not state one says so | Which hospital fills its beds best? | Step 4, and the industries work |
| Screener | Driver filters, offered only once an industry is picked | Which fit my rule? | Step 7: useless until most members have the figure |

Not on Home, Movers, Flows or the bell: those are about the day, and these figures change once a quarter.

Guidance and promises stay with What management said (the commitments ledger is their one owner). A driver's
chart shows a guided figure as a hollow point that links there; it keeps no second list.

The members table opens sorted by market cap and the viewer sorts it. No column is a score.

### How it is wired

| File (R2) | Written by | Read by | Note |
|---|---|---|---|
| `business/NSE/{SYMBOL}.json` | the reader's fold, per company it read | Financials (Drivers, Segments), Overview card, Your forecast | every period, with quote, page and document link |
| `business/NSE/latest.json` | the same run | Results page | lead drivers of each company's latest quarter, one read for the whole page |
| `industries/NSE/{slug}.json` (exists) | `workers/industries.py`, evening run | Industry page | gains driver columns from the members' files |

- **Not `facts/`.** `facts/NSE/latest.json` is already the run's company facts, read by Results as `facts`.
- All through `/api/objects`, so no server render and no new Worker route. The file is read when Drivers or
  Segments is first opened; the Overview card reads the same file after the page has painted.
- `dashboard/lib/business.mjs` is the one owner of which drivers lead, how a value and its change are worded, and
  whether a rise is good, bad or neither (from the dictionary: a longer hospital stay is neither, a higher cost per
  tonne is bad). The card, the tab, the result line and the industry table all ask it. `lib/forward.mjs` holds the
  forecast arithmetic. Both have `node:test` files.
- A figure whose **basis** is not known (standalone or consolidated, reported or adjusted) is never put in a series
  with ones that are.
- A company with nothing read yet has no Business card and no Drivers view; one with a single segment has no Segments view.

### Order to build the pages

1. Segments and ROCE: need only step 1, every filer, no model.
2. Drivers view and Overview card, for the industries whose figures pass.
3. Result line and industry columns.
4. Your forecast, after a securities lawyer has answered.

## The reader

```mermaid
sequenceDiagram
    participant W as Commitments worker (hourly, exists)
    participant M as Model
    participant D as D1
    participant R as R2
    W->>D: next unread call or deck
    W->>M: commitments request (as today, calls only)
    W->>M: figures request (new)
    M-->>W: facts with quotes
    W->>W: checks, units
    W->>D: fact_readings
    W->>R: business/NSE/SYMBOL.json
```

A second request and not a longer first one: today's prompt leaves reported results out on purpose, and
changing it would mean re-reading every ledger. The queue, the model fallback and the busy-pool handling
are the existing worker's. Decks join the same queue from `company_documents`.

**Decks carry more figures, calls carry most of the guidance.** Counting numbers with a unit: Dixon's deck
has 324 and its call 113, KIMS 237 and 147, Zydus 165 and 43, UltraTech 106 and 94. Dixon's next-year
volumes and Zydus's 24% margin guidance are on the calls; UltraTech's FY28 capacity is in its deck.

**Risk:** a deck's text loses its layout. KIMS prints a table, which survives. Zydus prints charts, whose
values come out apart from their titles, so a figure can take the wrong label and still be "printed".
The filed-total check is for this, and step 2 is judged by hand.

## Order of work

| Step | What | Done when |
|---|---|---|
| 1 | Segments and half-yearly balance sheet from the results filings already read. No model | Segments add up to revenue for 95% of 50 filings. Built 19 Dec 2026, not live yet: 232 of 244 (95.1%) |
| 2 | Figure reader on 20 companies, one or more per engine, calls and decks | 100 facts checked by hand, 95 right. Last check 94, accepted |
| 3 (built, backfill not run) | `fact_readings`, the fold, the dictionary for those industries; then the backfill | Hospitals, telecom, cement, banks and electronics each show four quarters of their drivers |
| 4 | Drivers on the stock page | Every point opens its quote; page under 2 s |
| 5 | Incremental ROCE, segment ROCE, incremental margin | ROCE within 1 point of the company's own, where it prints one |
| 6 | Forward: guidance, consensus, viewer's scenario | Forward P/E and PEG blank, not zero, without a source |
| 7 | Remaining industries: lists written 20 Dec 2026; industry comparison not built | 80% of stored facts have a metric |

Step 1 first: it needs no model, covers every filer, and supplies the totals step 2 is checked against.

## Naming the charts in the request: measured 20 Dec 2026

Key figures written down by hand from the slides of six decks in new industries (215), free models only:

| | Charted of 215 |
|---|---|
| Before | 63 |
| With the place on the slide checked | 101 |
| With the charts named in the request | 77 |
| Both | 169 |

The rules were worked on with those six, so six more decks were read afresh: 244 figures charted, 242 right. The two
wrong were a motor insurer's share shown as the whole company's and a gross bad loan bar read as the net one. Both
kinds are now held, and with the period spellings and table headings those decks showed up, they chart 339 with none
known to be wrong. On the 17 decks read before, 437 charted figures became 464 and none was lost.

**Paid GLM 5.3 Flash on the same twelve decks** (20 Dec 2026, $0.159 for 78 requests, so about $0.012 a deck and $17 for
1,409): 152 of the 215, against the free model's 169. Of 664 figures it charted 11 were wrong (98.3% right): parts read off a
stacked bar by guess, operating margin as EBITDA margin, the industry's share as the company's, "100%" as a hundred hotels.
Each kind is now held; it charts 634 with none known to be wrong, and the free model 637.

Still missed: charts whose series are told only by colour, and brands whose counts differ from one slide to another.

## Not settled

- **Accuracy: 94 of 100**, accepted by the owner on 19 Dec 2026 with the two checks above built first. Calls were weaker (38 of 42) than decks (56 of 58).
- **Model cost.** The free pool is often busy. On paid GLM 5.3 ($0.07 in, $1.40 out per million tokens) a
  call costs about 1.1 US cents at the trial's average (13,900 tokens in, 7,200 out), so roughly $40 for the
  ~3,500 stored calls, and more once calls are read past the limit of 70. Decks are extra.
- **Some decks cannot be had.** NSE's archive returned an empty file for HDFC Bank's; it is skipped, not guessed.
- **Segments and the balance sheet have their own table** (changed while building step 1). D1's `filing_details`,
  not `quarterly_filings.lines`: the Results page downloads those whole, and a `PARSER_VERSION` bump would have
  rewritten ~30,000 rows the screener and the valuations read. A backfill reads the stored filings' documents instead.
- **A segment table can be right and still not add up to revenue.** Reliance's includes GST, United Spirits' leaves
  out excise duty, Aditya Birla Capital's includes joint ventures. Step 1 measured 232 of 244 tables (95.1%) within 1%;
  the others keep the company's own note, and a page must show that beside them.

## Price of a reading, 22 Dec 2026

796 documents had cost $3.52: $0.0054 a deck, $0.0029 a call. What was left of the past year was 8,731 documents, $39;
since October, 2,063 documents, $8.89. So only the last 90 days are read (`SINCE_DAYS`): a deck prints the quarters before.

| Way | Result |
|---|---|
| Batch service, Together ($0.023 / $0.068 a million tokens) | refuses every GLM 5.3 Flash batch (16 and 22 Dec) |
| Batch service, next provider | costs what a request does |
| The two free models alone | about 11,500 requests at 1,000 a day, from pools nearly always busy: 46 of 796 documents cost nothing |
| `z-ai/glm-5.3-flash:floor` | 41% cheaper for the same tokens; median 28 s a request on Fireworks' slow lane, longest reply 205 s |

`:floor` against the replies bought on 20 Dec, both through today's checks, on the four answer-sheet decks read whole:
100 of 113 key figures against 93, none contradicting the sheet in either (TITAGARH 4 of 11 against 6). A third of the test's cost was three replies cut off at the output limit and read again in halves.
