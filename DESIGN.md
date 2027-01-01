---
name: Cupel
description: Daily equity research for NSE and US stocks. A dark, quiet data surface where colour means direction.
colors:
  ground-dark: "#09090b"
  card-dark: "#111113"
  muted-dark: "#1c1c1f"
  border-dark: "#27272a"
  border-strong-dark: "#3f3f46"
  text-dark: "#fafafa"
  text-muted-dark: "#a1a1aa"
  brand-dark: "#818cf8"
  positive-dark: "#4db6ac"
  negative-dark: "#ff8a80"
  caution-dark: "#ffb74d"
  ground-light: "#fafafa"
  card-light: "#ffffff"
  muted-light: "#f4f4f5"
  border-light: "#e4e4e7"
  text-light: "#09090b"
  text-muted-light: "#5f5f68"
  brand-light: "#4f46e5"
  positive-light: "#00796b"
  negative-light: "#c62828"
  caution-light: "#b45309"
  ma50: "#f59e0b"
typography:
  display:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "clamp(2rem, 3.6vw, 2.75rem)"
    fontWeight: 600
    lineHeight: 1.1
    letterSpacing: "-0.035em"
  price:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "2rem"
    fontWeight: 600
    lineHeight: 1.25
    letterSpacing: "-0.025em"
  title:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "clamp(1.5rem, 2.4vw, 1.875rem)"
    fontWeight: 600
    lineHeight: 1.2
    letterSpacing: "-0.03em"
  heading:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "1.125rem"
    fontWeight: 600
    lineHeight: 1.625rem
    letterSpacing: "-0.015em"
  lead:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "0.9375rem"
    fontWeight: 600
    lineHeight: 1.375rem
    letterSpacing: "-0.01em"
  body:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "0.875rem"
    fontWeight: 400
    lineHeight: 1.25rem
  label:
    fontFamily: "Geist, system-ui, sans-serif"
    fontSize: "0.6875rem"
    fontWeight: 400
    lineHeight: 1rem
    letterSpacing: "0.05em"
  ticker:
    fontFamily: "Geist Mono, ui-monospace, monospace"
    fontSize: "1.75rem"
    fontWeight: 700
    lineHeight: 1.25
rounded:
  row: "8px"
  panel: "10px"
  pill: "9999px"
spacing:
  panel-phone: "20px"
  panel: "24px"
  grid-gap: "16px"
  tile-gap: "6px"
components:
  panel:
    backgroundColor: "{colors.card-dark}"
    rounded: "{rounded.panel}"
    padding: "24px"
  tile:
    backgroundColor: "{colors.muted-dark}"
    rounded: "{rounded.row}"
    padding: "12px 16px"
  icon-button:
    rounded: "{rounded.pill}"
    size: "36px"
  measure-chip:
    rounded: "{rounded.row}"
    padding: "6px 10px"
---

# Cupel design system

The dashboard at cupel.in. Every page in `dashboard/` follows this file. The
tokens live in `dashboard/app/globals.css` (`:root` light, `.dark` dark); this
file says how to use them. When the two disagree, globals.css wins and this
file is corrected.

## Overview

An Operate surface: a reader comes back daily to scan, compare and drill in.
The page is its heading and its data. Quiet neutrals carry everything; colour
appears only where a number has a direction. The reference the owner admires is
InvestorStack (Dec 2026): dense, almost no words, the important figure largest.

## Colors

### Neutral
Zinc ramp. Ground `#09090b`, panel `#111113`, tile/muted `#1c1c1f`, border
`#27272a` (dark); light mirrors it. Text is foreground or `muted-foreground`,
never a third grey.

### Direction (the only meaningful colour)
- `text-positive` / `bg-positive/10`: a gain, above median, a passed check.
- `text-negative` / `bg-negative/10`: a loss, a failed check.
- `text-caution`: below median but not bad, a warning.

- Heatmap tiles (`heatFill`, `lib/heat.mjs`): the same teal and salmon, deeper
  (`--heat-up`, `--heat-down`). Every heatmap uses it; there is one green and
  one red on the site.

### Brand
Indigo (`--brand`, `--ring`): focus rings, the price line, selection. Never for
a number's meaning.

### Named rules
- **Colour is direction or health.** A green or red number must be a change,
  a distance, a pass/fail, or a figure inside a health band (healthy green,
  unhealthy red, neutral between). Bands live in one place each
  (`HEALTH_BANDS` in `dashboard/lib/key-fundamentals.mjs`) and are stated in the
  panel's ⓘ. Labels, headings and neutral figures stay grey or white.
- **Canvas repeats tokens.** Chart colours cannot read CSS variables; they
  repeat them in one `palette()` per chart (see `components/stock/price-chart.tsx`).

## Typography

Geist for everything, Geist Mono for tickers only. Figures always use
`.tabular` (tabular numerals) so columns align; a lone hero figure uses
`.numeral`.

### Hierarchy
- Price on a stock page: 2rem semibold, the largest thing on the page.
- Panel heading: `text-heading` (1.125rem semibold), on Home's cards too.
- A group's name inside a card ("Top gainers", "Due next"): the tile label style
  (`CARD_GROUP` in `components/home/home-card.tsx`).
- A key figure in a tile or strip: `text-lead` semibold.
- Tile label: 11px, uppercase, `tracking-wider`, muted.
- Secondary detail (dates, units, "As of"): `text-xs` muted.

Two figure sizes per panel at most: one headline size, one detail size.

## Layout

- Page content sits in `.panel` cards: `p-5 sm:p-6`, `rounded-panel`.
- Cards in a row are equal height (`grid lg:grid-cols-3`, default stretch,
  never `items-start`). A card never grows to hold optional detail.
- Metric strips: `grid gap-px` over `bg-border` with `bg-muted/40` cells, or
  separate tiles at `gap-1.5`. 2 columns on phones, 4 on tablets, up to 8 wide.
- On phones a header stacks (ticker, then company name on its own line) and
  secondary buttons drop their text to an icon.
- Every change is checked at 375, 768 and 1280 px: `scrollWidth` equals the
  viewport and nothing overlaps.

## Elevation & Depth

Flat in dark mode (`--elevation-panel: none`); a 1px hairline shadow in light.
Depth comes from the ground → panel → tile step in lightness, not shadows.
Floating things (popovers, sheets, the chart's measure chip) use `bg-popover`
with a border and `shadow-sm`.

## Shapes

`rounded-row` (8px) for tiles, rows, chips and buttons; `rounded-panel` (10px)
for cards; `rounded-full` for icon buttons, dots and badges.

## Figures

- A price move is signed, with two decimals and coloured by direction
  (`components/percent-change.tsx` `PercentChange`): one stock never reads -0.45% in one
  card and -0.4% in the next. A move that prints as 0.00% has no colour.
- Growth rates and margins keep one decimal (`formatChange`).
- Rupees under a crore are in lakh, from a crore up in crore ("₹25.2 lakh",
  "₹2.58 cr"), never "₹0.252 cr".

## Components

Reuse these before writing a new one.

- **HomeCard** (`components/home/home-card.tsx`): every card on Home, with its
  heading, an optional note and `more`, the "All ›" link to the full page. That
  link sits at the top right and nowhere else. A read that failed shows
  `LoadError`, never an empty space.
- **StockIdentity / StockListRow** (`components/stock-identity.tsx`): a stock in any
  list is its logo, ticker and company. A row's own control (a bookmark) is
  `action`, beside the link and never inside it; `flush` lines the rows up with
  the heading of a padded card.
- **WatchCard** (`components/home/watch-card.tsx`): the watched stocks once each, those
  with news as rows, the rest as one-line heat tiles, the largest move first.
- **IndexSpark** (`components/indices/index-spark.tsx`): an index's line anywhere, green above
  the level its change is measured from and red below. Home and the Indices page share it.
- **AccountMenu** (`components/account-menu.tsx`): the account's initials open the address, Account
  and Sign out by name. An action that ends something is never an unlabelled icon.
- **EventChip** (`components/event-chip.tsx`): what a filing reports, tinted by its
  impact.

- **Panel** (`components/stock/field-list.tsx` `Panel`): heading, optional ⓘ
  `info` disclosure (the only place method may be explained), children.
- **NavMenu** (`components/nav-menu.tsx`): a header tab that holds several pages
  (Market, Tools). It opens on hover or press and names the open page beside
  itself; no page draws a row of sibling pages. Each page is a 15px semibold
  link with its figure for the day; its shortcuts are 13px muted rows whose
  names start under its name and whose figures end under its figure. A phone
  opens the pages alone, in a bottom sheet. Figures and shortcut rules live in
  `lib/market-menu.mjs`.
- **SegmentedControl** (`components/segmented-control.tsx`): every set of 2-6
  exclusive choices (tabs, ranges). A segment may carry its own figure, as the
  chart's range buttons carry each range's return.
- **PanelSheet** (`components/panel-sheet.tsx`): detail that would make a card
  grow (a full list, filters) opens here, side sheet on desktop and bottom sheet
  on phones. Never an inline `<details>` that stretches a card.
- **Earnings calls tab** (`components/stock/earnings-calls.tsx`, stock page, NSE): one company's
  call highlights inline. The move since the call's result is the key figure, the call picker's
  segments carry each call's move, the call's first highlight leads with its quote open, and the
  rest are topic chips and one-line rows that open to the quote. A dot marks a highlight's tone
  (grey when unmarked). A Concalls row's icon button links to the tab on its call (`?tab=calls&call=`),
  and is there only for a call that has been read; so is the Latest call sheet's "Read the call".
  Rules in `lib/call-highlights.mjs`.
- **Timeline tab** (`components/stock/timeline.tsx`, stock page, NSE): what management promised, in the
  order it must be proved. On top, a gauge for each promise the filed quarters can check: the filed figure
  large, the promise as a band on the gauge, the gap in words. Below, one bar per promise from the call that
  first said it to its due date: a filled dot is a call that spoke of it, a hollow one a call that did not,
  stripes the time past its first date, a fade no date at all. This year has a column a quarter, later years
  one each, and the axis stays under the header. Green, red and amber only where something happened; a
  promise opens its quotes in a PanelSheet. Rules in `lib/commitments.mjs`.
- **Growth plans card** (`components/stock/growth-card.tsx`, stock page Overview, NSE): what the last call changed of
  the company's plants and launches, as the figure (`3 pushed later, 2 done`), at most three of them, soonest due first, each with its
  size in small grey under its name (`80,000 units per month`) and, on a new one, when it is due, then the plan due next and how many dates it moved beside the usual share. Colour only on what moved or was done. No plan, no card.
  Its icon button opens the Timeline tab. Rules in `lib/growth-card.mjs`.
- **Drivers and segments card** (`components/stock/business-card.tsx`, stock page Overview, NSE): the company's first
  operating figure large with its change on a year ago, at most three more (two where it has plans), then what is planned,
  one line a driver and three at most, what it builds or sells before a ratio, then sales by segment as thin grey bars (the
  largest three, the rest as one). Green or red as on the Drivers table. Its title says what it holds; neither, no card.
  Its icon button opens the Financials tab on the same view. A card opens a tab with `useOpenStockTab`, never a link.
  Rules in `lib/business-card.mjs`.
- **Drivers and Segments** (`components/stock/business-views.tsx`, the Financials tab's statement switch,
  NSE): Drivers is the company's operating figures as a table like the statements', newest period right
  and in bold, a part of the company picked by segments (a dropdown past six) and a length of period by segments, and a YoY column green or
  red by whether the move is good for that driver (grey where neither); a driver's name opens its quote and
  deck page in a PanelSheet. Plans sit under it, one list per driver. Segments is the newest filing's table
  with each segment's share as a thin grey bar. Each shows only where it has rows. Rules in `lib/business.mjs`.
- **Icon button**: secondary actions are icon-only, round, `size-9`, with an
  `aria-label` and a `title`, e.g. the call card's "All items" and the watch
  button on phones. No text buttons for "show more".
- **LivePrice / LiveChange** (`components/live-quote.tsx`): any price or 1D
  change that can move during the session.
- **PriceChart** (`components/stock/price-chart.tsx`): range buttons show each
  range's return; click a session, then another, to measure the return between
  them (chip top-left, a tinted band; Escape or × clears). Rules in
  `lib/price-series.mjs` (`measureReturn`, `rangeReturns`).
- **Tables** (`components/data-table.tsx`): `DataTable` draws every table that is not a list of
  stocks: pinned first column, the screener's sort headers, the order in the URL. Stocks are
  `ScreenerTable`, or `MemberTable` for the members of an index, sector or industry.
- **Breadth heat cell** (`components/industries/industry-columns.tsx` `Share`): a
  share of stocks (above an EMA, in Stage 2) tinted only outside the neutral
  band: green from 60%, red at 40% and under, deeper past 75% / under 25%
  (`breadthBand`, `lib/industries.mjs`); Home's Breadth bars use the same bands. The week's change in points sits beside
  it when the view is about breadth.
- **Rotation chart** (`components/industries/rotation-chart.tsx`): RS-ratio
  across, RS-momentum up, crossing at 100; the leading and lagging quadrants
  faintly tinted, the eight-week trail fading toward its start, this week a
  dot in the quadrant's colour. Its reading is the `aria-label`.
- **Index ranking** (`components/indices/index-ranking.tsx`, Indices page): one range, 1D to Max,
  drives every chart and the order; a column's heading picks it too. A change's tint is as strong as it
  is beside the range's strongest move. Names in a list drop the "Nifty" they share.
- **Above-and-below line** (`components/indices/index-spark.tsx`): a small chart whose line is green
  above the level its change starts from and red below, over a ruled line at that level. Under the
  pointer a chip, or the card's own figures, reads the day, level and change. Use it for any new small line.
- **Factor rose** (`components/stock/key-fundamentals.tsx`): the factor profile
  with Cupel's Blend in the centre; a chip picks a factor and lists its real
  scored inputs.
- **Dials, ribbons, arrows** (`components/stock/overview-cards.tsx`): one shape
  per idea, the figure inside it, no legend.

- **A list as an index** (`components/watchlist/board/index-first.tsx`): the list's change is the page's one large
  figure, its gap to the first index beside it in points ("+10.1 pts vs Nifty 50"); `CompareLines` draws the list in
  indigo and the picks in the categorical colours. One Compare control holds indices and stocks, five at most.
- **Movers bars** (same file): each stock's share of a total, either side of one rule, the four largest at each end
  named and the rest one line, so the bars add up to the figure above.
- **Mini lines** (`MiniLines`, `components/watchlist/board/parts.tsx`): a stock's line since a date, green or red by
  where it ends, over the index's in grey, from a dashed zero.

## Do's and Don'ts

Do:
- Lead with the figure; make the most important number the largest.
- Write a missing value as "—", never 0, never a blank.
- Put units in the value (`₹2,156 Cr`, `8.9×`, `+4.33%`).
- Keep a rule a component decides (what shows, how it is worded) in a
  `dashboard/lib/*.mjs` function with a `node:test` beside it.
- Explain an interaction in its `aria-label`, for screen readers only.

Don't:
- No subtitles, explainer sentences or footnotes under a chart or card
  ("Split-adjusted closes…", "Both rows share one scale"). The owner finds it
  unprofessional. A caveat that changes a number's meaning is a short label
  beside it.
- No audit or method detail for viewers: scoring coverage, gate checks,
  "counted in", policy text. It lives in the admin-only Audit tab.
- No unlabelled marks (a tick, a dot) whose meaning needs a legend.
- No colour on a number that has no direction or health band.
- No new server-rendered page or per-request server work (see CLAUDE.md,
  "Dashboard pages are static first").
- No model rank, score or rating outside admin surfaces.
