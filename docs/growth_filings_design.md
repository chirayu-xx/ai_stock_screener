# Growth filings

What an order, a plant, a deal or a tie-up filed at the exchange says about a company's growth, read once and kept for good.
Built 30 December 2026. Nothing scores it and no page shows it yet: it is the evidence for the growth list to come.

## Why

A study of 40 companies (30 Dec 2026) found 96 growth facts our promises ledger lacked or held in part. Looked for in every store:

| Where they were | Facts |
|---|---|
| Read already, in the company figures or the announcements | 27 |
| In `company_announcements`, as a heading nobody had opened | 23 |
| Filed more than 180 days ago, so deleted | 35 |
| In no store | 11 |

The calls were not the gap: every stored transcript is in the ledger. The filings were. Deals and tie-ups were never opened, and the
feed's table drops every filing after 180 days, a five-year order included.

## How

```mermaid
flowchart LR
  A[company_announcements<br/>the site's feed, 180 days] -->|orders, plants, deals, tie-ups| R{read}
  A -->|other: press releases, updates| S[sort by heading<br/>60 a request]
  S -->|worth opening| R
  S -->|says nothing| N[done, dropped after 180 days]
  R -->|NSE's form| C[code reads the fields]
  R -->|PDF, its form agrees| T[same as the form]
  R -->|PDF alone| M[a free model copies<br/>what is printed]
  M --> K[code converts it, and holds<br/>what the page does not print]
  C --> G[(growth_filings<br/>kept for good)]
  T --> G
  K --> G
```

SEBI fixes what these filings must state (Regulation 30, Schedule III), so a form and a PDF carry the same lines and fill one record, an *item*
(`sentiment/growth_items.py`):

| Field | From an order | From a plant | From a business bought |
|---|---|---|---|
| `stage` | lowest bidder, awarded, signed, ended | planned, building, started, delayed | agreed, completed, delayed |
| `amount` | its whole value | the investment | the price |
| `yearly` | a year of it, where printed | what it will sell | |
| `lasts`, `due` | how long it runs; when it starts and ends | when it opens | when it closes |
| `today`, `adds`, `becomes`, `used` | | size now, added and afterwards; how full it is | |
| `sales`, `owned` | | | its latest turnover; the share held before and after |
| `inside`, `purpose` | with its own group | sold to customers, or for its own plants | |

A figure is kept as printed beside what it was converted to, in its own currency. One that cannot be trusted is left out and named in `held`.

## What the real forms taught

- The amount field is typed apart from the words: Aarvi's "12.53" is crore. The words win; the field fills a gap; a field that disagrees is noted.
- "Expected annual revenue ₹47 crore" beside ₹1,175 crore is one contract of 25 years, not two figures for one thing.
- RITES filed an order it was only the lowest bidder for.
- More shares of a company already controlled are money put in, not a business bought.
- "30 months, starting 2 April 2027" ends in October 2029, not on the day it starts.
- "5,25,000 MTPA" is metric tonnes, "30 MTPA" million ones.

## Limits it keeps

- Free models only, `RESERVE` requests left for the calls and decks. A run asks for at most `LIMIT` PDFs.
- What fails waits behind what has not been tried, and is let be after `MOST_TRIES`.
- Filings that announce nothing are dropped after 180 days; the rest stay.

## Not done yet

- Filings from before 3 July 2026, which the feed no longer had.
- Joining one event told in several filings, a call and a deck into one entry of a company's growth list.
