# Cupel pipelines: what each one does and what it updates

29 December 2026. Update this page when a workflow in `.github/workflows/` changes.

## How the pipelines fit together

A pipeline is a job that runs by itself on a timer. It fetches data, works something out, saves the result and stops. Cupel's pages never fetch from NSE or Yahoo when you open them, apart from the candle chart; they show what a pipeline last saved.

```mermaid
flowchart TD
  S["<b>1. Sources outside Cupel</b><br/>NSE and BSE, Yahoo Finance, US sources, company files"]
  P["<b>2. Pipelines fetch it and work it out</b><br/>through the day, after the close, earnings calls, supporting"]
  T["<b>3. Storage keeps the result</b><br/>Supabase, Cloudflare D1, Cloudflare R2"]
  C["<b>4. Cupel pages show it</b><br/>Home, Screener, stock page, Market tab, Tools tab"]
  S -->|fetched on a timer| P -->|saved| T -->|read when a page opens| C
```

Most pipelines run on GitHub Actions. An outside timer, cron-job.org, starts the ones where timing matters, because GitHub's own timer often starts hours late. If a pipeline fails, its pages keep the last good data until the next run succeeds.

## All pipelines at a glance

Times are IST and are the start times seen in the run history for 22–29 December 2026.

### Through the day

| Pipeline | Its job | When it runs | What it updates in Cupel |
| --- | --- | --- | --- |
| Live quotes | Fetches current prices | Every 5 minutes while NSE or the US market is open | Live prices, 1D change, movers, today's index lines, live breadth, sector and industry 1D |
| NSE feeds | Saves NSE's list of new filings before it scrolls away | Every 5 minutes, all day | Nothing directly; Quarterly filings reads it |
| Quarterly filings | Reads new NSE filings and turns them into data | Every 15 minutes; a full sweep around 04:20 | Results, Shareholding, Flows (FII/DII), IPOs, Announcements, notifications |
| Financial statements | Refreshes the annual and quarterly accounts | 08:30, then hourly 14:30–20:30 | Stock page Financials, new listings, US Results |

### After the market closes

| Pipeline | Its job | When it runs | What it updates in Cupel |
| --- | --- | --- | --- |
| Market breadth | Rebuilds the market-wide picture | NSE 20:00, US 04:15 | Breadth, Sectors, Industries, Indices, Movers (1W to 1Y) |
| Daily stock screener (NSE) | Scores every NSE and BSE company | 20:37, second try 22:37 | Screener, stock page scores and facts, search, Cupel's Blend |
| Daily US screener | Scores every US company | 09:07, second try 14:07 | The same pages for the US, without Cupel's Blend |
| Price series | Rebuilds the price chart history | Sunday and Wednesday morning | Stock page price chart |

### Earnings calls and company figures

| Pipeline | Its job | When it runs | What it updates in Cupel |
| --- | --- | --- | --- |
| Earnings call recordings | Turns a call's audio into text the same evening | Every half hour, about 11:30 to midnight, and 08:07 | Concalls, notifications |
| Earnings transcript sentiment | Collects filed transcripts and scores them | Planned for 10:00, 17:00 and 21:00 | Concalls; the call score the screener uses |
| Commitments ledger | Lists what management promised and whether it held | Hourly, and after new transcripts | Stock page Timeline, call highlights |
| Company figures | Pulls operating figures from calls and decks | Hourly | Stock page Financials: Drivers |
| US call transcripts | Fetches S&P 500 call transcripts | Once a day, late night | US Concalls |

### Smaller and supporting jobs

| Pipeline | Its job | When it runs | What it updates in Cupel |
| --- | --- | --- | --- |
| Announcements backfill | Fills in older announcements | 06:05 daily | Older rows in the stock page's Announcements tab |
| Red-flag shadow evidence | Collects risk signals from filings | Once a day, afternoon | Red-flag details on NSE stock pages; never the score |
| Reels | Makes the day's social posts | 08:45, hourly 10:05–19:05, 20:30 | Instagram and X, not the site |
| Trial emails | Emails people whose trial ends within two days | Once a day | Customer email, not the site |
| CI | Tests every code change | On every push and pull request | Nothing; it stops broken code |
| D1 backfill | Copies tables from Supabase to Cloudflare D1 | By hand; last run 19 December | Nothing visible |
| Copy objects to R2 | One-off move of stored files to Cloudflare R2 | Finished 11 November | Nothing visible |

## Each pipeline in depth

### Live quotes

This keeps prices current while a market is open. Every five minutes it asks Yahoo for the price of every company, about a minute's work. Outside market hours, or on a holiday, it stops within seconds.

- **Updates:** live price and 1D change across the site, today's movers, today's line on each index, live breadth counts, and the 1D of every sector and industry. P/E and other price ratios move with it. Once a day it also refreshes the list of stocks in each index and the holiday calendar.
- **Does not touch:** scores, ranks or ratings. Those use closing prices only.
- **If it stops:** pages show the last closing price instead of the live one.

### NSE feeds

NSE's public feeds show only the latest few items; the results feed holds 20. On a busy evening, 20 filings can come and go in minutes. This job reads the four feeds every five minutes and keeps each item for 14 days.

- **Updates:** nothing you see directly. It saves results, shareholding, announcement and board-meeting notices for Quarterly filings to read.
- **If it stops:** Quarterly filings also reads the feeds every 15 minutes, so only a very busy spell would lose filings.

### Quarterly filings

This is the busiest pipeline and the one behind most NSE data. Each run works through the steps below, and each step continues even if an earlier one failed.

| Step | What it does | Where it shows |
| --- | --- | --- |
| Results | Reads each new results filing once and stores revenue, profit, segments and balance sheet | Results, stock page Financials |
| Valuation | Refreshes trailing-year profit for a company that just filed | P/E and other ratios |
| Shareholding and deals | Stores each quarter's promoter, FII, DII and public holding, and the day's bulk and block deals | Stock page Shareholding, Flows |
| FII/DII flows | Stores the day's provisional buying and selling once NSE publishes it | Flows, Breadth |
| FPI by sector | Stores NSDL's fortnightly foreign money by sector | Flows |
| NSE sectors | Asks NSE which sector each stock belongs to | Sectors, Industries |
| IPOs | Stores open, upcoming and listed issues, with subscription | IPOs, Home |
| BSE-only filings | Does the same for companies listed only on BSE | Results, Shareholding |
| Notifications | Records each new result, transcript and announcement | The bell |
| Upcoming events | Reads board-meeting and call notices for dates, and sorts announcements by type and impact | Results, Concalls, Announcements |
| Announcement details | Reads the filing and writes one line on what it says | Announcements, Home |

Once a day, around 04:20, a full sweep takes about 22 minutes. It re-checks for missed filings, reads bank bad-loan and margin figures, tags sub-industries and collects annual-report links.

- **If it stops:** new results, FII/DII figures, IPO data and announcements all stop together.

### Financial statements

This fills the Financials tab for both markets: quarterly results, profit and loss, balance sheet and cash flow. It refreshes a company only when new results are due or its copy is old, so most runs take a minute or two.

- **NSE:** Yahoo's annual accounts. Quarterly numbers come from Quarterly filings where a filing exists. It also refreshes the list of new listings too young to be scored.
- **US:** accounts from SEC filings first, Yahoo for the gaps. It also fills the US Results page and the calendar of upcoming US results.
- **Updates:** stock page Financials, new listings, US Results, notifications.
- **If it stops:** existing accounts stay; a new US quarter would not appear.

### Market breadth

This rebuilds the market-wide picture after each close, in about 13 minutes. It counts how many stocks are above their moving averages, at 52-week highs or lows, or in Stage 2.

- **Updates:** Breadth charts, sector pages, industry and sub-industry pages, movers over a week, month, year and year to date, the Home market cards, and NSE index candles with each index's members.
- **Order matters:** the NSE run at 20:00 finishes before the screener starts at 20:37, because Cupel's Blend uses its industry data.
- **If it stops:** Breadth, Sectors, Industries and index charts stay on the previous session.

### Daily stock screener (NSE)

This is the core of Cupel. It covers NSE, NSE's SME board and companies listed only on BSE. A run usually takes 30 minutes to an hour, and has taken over two hours.

1. It checks whether today's session is already published, and stops if it is. That is why the 22:37 run normally ends in seconds.
2. It runs all the tests.
3. It gathers prices, company accounts, filed quarterly growth and earnings-call scores.
4. It scores and ranks every company, and marks as Not rated any without enough data.
5. It publishes the day's results to Cupel and emails the owner the report.
6. It ranks companies again by the stricter Cupel's Blend.

- **Updates:** the Screener, the score and facts on every NSE stock page, search, history, the starting figures for P/E and other ratios, and Cupel's Blend. Ratings are visible to admins only.
- **If it stops:** Cupel keeps the previous day's run and shows a banner saying so.

### Daily US screener

This runs the same scoring on every listed US company, comparing US stocks only with each other. It uses SEC accounts and Yahoo prices. It takes a few minutes to three hours.

- **Updates:** the US Screener, US stock pages and US search.
- **Leaves out:** Cupel's Blend, red flags, NSE trading-cost data and the email report.

### Price series

This rebuilds the long price history behind the stock page's line chart, adjusted for splits, bonuses and demergers. NSE prices come from NSE's own daily files; US, BSE-only and SME prices come from Yahoo.

- **When:** planned for 03:30 on Sunday and Wednesday; it started between 06:30 and 07:30 on the last two runs.
- **Updates:** the stock page line chart and the comparison charts.
- **If it stops:** the long chart stays at the last rebuild.

### Earnings call recordings

Companies file a transcript days after a call, but often post the audio the same evening. This job finds the audio, turns it into text and scores it that evening. An hour of audio takes about five minutes, split across several machines.

- **Updates:** Concalls, the call score used by that night's screener, notifications.
- **Skips:** video links and recordings not in English. Those calls wait for the filed transcript.
- **If it stops:** calls appear days later, when the transcript is filed.

### Earnings transcript sentiment

This collects transcripts filed on NSE and reads each one twice: once for tone, once for management's outlook. Outlook counts for 85% of the call score and tone for the rest. A filed transcript replaces the text made from the recording.

- **Updates:** Concalls for both markets, and the call score the screener uses. It then starts the Commitments ledger.
- **Timing:** it still uses GitHub's own timer. In the past week it mostly started around 17:00 and 02:15, not at the planned times.
- **If it stops:** new calls have no score, and the screener treats them as neutral rather than bad.

### Commitments ledger

This reads each company's calls in order and keeps a list of what management promised. It marks each promise as new, raised, cut, delivered or dropped. A free AI model does most of the reading, with a small paid backup capped at $0.20 a run by default.

- **Updates:** the stock page Timeline and the call highlights. It also sorts promises for Cupel's Blend.
- **If it stops:** Concalls still shows new calls, but without highlights or Timeline entries.

### Company figures

This reads calls and investor decks for operating numbers such as revenue per user, store count or bed occupancy. Each figure is kept with the sentence it came from. It also reads yearly research spending from annual reports.

- **Updates:** the Drivers view in the stock page's Financials tab.
- **Length:** runs take about 47 minutes while it works through older documents.
- **If it stops:** existing figures stay; new calls and decks are not added.

### US call transcripts

This fetches S&P 500 call transcripts from Alpha Vantage, at most 24 requests a day, newest first. Any spare requests fill in older quarters.

- **Updates:** US Concalls and the call score the US screener uses.
- **Limit:** Alpha Vantage's free key is for personal, non-commercial use.

### Announcements backfill

This fills the announcements history back to 180 days, four weeks at a time. Once the history is full it does nothing, which is why recent runs last under a minute.

- **Updates:** older rows in the stock page's Announcements tab. New announcements come from Quarterly filings.

### Red-flag shadow evidence

This collects risk signals drawn from company filings, such as pledged promoter shares, from an outside service called VIGIL. They are shown as information and never change a score or rating.

- **Updates:** the red-flag details on NSE stock pages, through that evening's screener run.

### Reels

This picks the day's story from data Cupel already holds: an IPO closing, a notable filing, or the FII/DII figures. It draws a short video or a card and sends it to Buffer.

- **Updates:** Instagram and X. Posts go out without approval while the `REELS_AUTOPOST` setting is `true`.

### Trial emails and payments

Two jobs run on the website itself. A daily call at 10:00 emails people whose free trial ends within two days. Razorpay also messages the site each time a subscription changes, and that message updates the customer's access.

- **If they stop:** reminder emails end silently, or paid access is not updated.

### CI, D1 backfill and Copy objects to R2

- **CI** runs the code checks and tests on every change, so a mistake is caught before it reaches the daily runs.
- **D1 backfill** copied tables from Supabase to Cloudflare D1. It ran daily until 13 December and once more on 19 December.
- **Copy objects to R2** was a one-off move in November and is finished.

## Which pipeline feeds which page

| Cupel page | Main pipeline | Also uses |
| --- | --- | --- |
| Home | Market breadth | Live quotes, Quarterly filings |
| Screener | Daily stock screener | Live quotes for price and 1D |
| Cupel's Blend | Daily stock screener (NSE) | Market breadth, Commitments ledger, Company figures |
| Stock page: Overview | Daily stock screener | Live quotes |
| Stock page: line chart | Price series | Live quotes |
| Stock page: Financials | Financial statements | Quarterly filings, Company figures |
| Stock page: Shareholding | Quarterly filings | |
| Stock page: Announcements | Quarterly filings | Announcements backfill |
| Stock page: Timeline | Commitments ledger | |
| Movers, 1 day | Live quotes | |
| Movers, 1 week to 1 year | Market breadth | |
| Indices, Sectors, Industries | Market breadth | Live quotes for 1D |
| Breadth | Market breadth | Live quotes, Quarterly filings for FII/DII |
| Flows | Quarterly filings | |
| Announcements | Quarterly filings | |
| Concalls | Earnings transcript sentiment | Earnings call recordings, US call transcripts, Commitments ledger |
| Results, India | Quarterly filings | |
| Results, US | Financial statements | |
| IPOs | Quarterly filings | |
| Notifications | Quarterly filings | Financial statements, Earnings call recordings |

## When something looks out of date

First check whether the data is due yet. Then open that pipeline on the [GitHub Actions page](https://github.com/chirayu-xx/ai_stock_screener/actions) and look at its latest run: green means it worked, red means it failed.

| What looks old | When it is normally ready | Pipeline to check |
| --- | --- | --- |
| FII/DII figures | The evening, once NSE publishes them: 18:15 on 28 December, 21:01 on 29 December | Quarterly filings |
| A company's results | Within about 15 minutes of filing | Quarterly filings |
| Live prices | Within 5 minutes, market hours only | Live quotes |
| Breadth, Sectors, Industries | About 20:15 | Market breadth |
| Screener and scores, India | Usually by 21:30, sometimes after 22:30 | Daily stock screener |
| Screener and scores, US | From mid-morning to early afternoon the next day | Daily US screener |
| A call on Concalls | The same evening if audio was posted, otherwise when the transcript is filed | Earnings call recordings |

A green run can still store nothing new. The FII/DII step passes and tries again 15 minutes later when NSE has not published the day's figures.
