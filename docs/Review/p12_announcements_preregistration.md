# P12 -- NSE exchange announcements as an Events block

Written 12 Dec 2026, before the scored run. The classifier, the signal and the
judging rules below were fixed first. Anything changed after the run is listed
under the result.

## Evidence
- Source: NSE's corporate announcements, Jun 2018 to Nov 2026, one request a
  month (`python -m tools.fetch_announcement_history`), kept outside git as
  `reports_advanced/backtest_ext/announcements/YYYY-MM.csv.gz`. Each record has
  its symbol, ISIN, broadcast time (`an_dt`, India time), subject (`desc`) and
  the exchange's one-line summary (`attchmntText`). The PDF is not read.
- Classifier: `screener.announcements.classify`, the same function the live
  worker stores with. It gives each record one of 18 categories, plus a direction
  (+1, -1 or 0) and a weight. A direction is given only where the filing itself
  states one: an order won, capacity commissioned, a buyback or bonus decided, a
  rating upgraded or downgraded, a pledge created, released or invoked, an adverse
  or favourable legal order, a disruption, a governance red flag (auditor
  resigning, default, insolvency, forensic audit), a senior exit. Results,
  dividends, calls, insider filings and routine notices have no direction.
- Point in time: a record is known from its broadcast time. A month-end signal
  reads only records broadcast before that day's 15:30 IST close
  (`backtest.announcements.signal_moment`). Records are placed on a security by
  their ISIN, then by the ISIN's core, then by the symbol as of the broadcast day
  (`SecurityMaster.resolve_symbol`).

## Variable
`Announcement_Signal` (`screener.announcements.announcement_signal`) is in
(-1, 1). It is a weighted mean of the directions of a stock's events in the last
90 days. Each event fades with a 30-day half-life. An amount of 5% of market cap
counts double, 10% or more triple. The mean is shrunk toward 0 by a prior weight
of 1. A repeat of the same kind and direction is counted once: within 7 days, or
90 days for payouts and deals, or 30 days for governance and pledges. A stock with
no directional event reads 0.

## Variants (base: `model_5`)
- `model_5_events_10`: the Events block (50 + 50 x signal) added at weight 0.10,
  the production default (`FACTOR_WEIGHT_EVENTS`). Primary.
- `model_5_events_20`: the same at 0.20. Secondary.

## Judging (monthly Top 20, net of costs, signals 31 Dec 2018 - 30 Sep 2026)
- Pass: net CAGR at least model_5 + 2.0 points; max drawdown no more than 3
  points deeper; CAGR above model_5 in both halves (Dec 2018 - Sep 2022 and
  Oct 2022 - Sep 2026 signals). These are P11's rules.
- Adopt: if `model_5_events_10` passes, turn the flag on at 0.10. If only
  `model_5_events_20` passes, the result is noted but the flag stays off until a
  forward check confirms it: the 0.20 weight is the second of two tries.
- Kill: under 85% of directional records placed on a security, or any pass test
  failed.
- Diagnostic, not judged: monthly Spearman rank correlation of the signal with
  the next month's return, over model_5's universe.

## Command

    python -m tools.run_p0_backtest --with-fundamentals --announcement-grid \
        --root reports_advanced/backtest_ext --start 2018-12-31 --end 2026-09-30 \
        --horizons 1 --no-pdf --no-comparison --fills-out reports_advanced/p12_fills.csv
    python -m tools.p12_report reports_advanced/p12_fills.csv

## Result (12 Dec 2026) -- KILL, nothing adopted
Run from the uncommitted tree that became `74b2e91`; later edits there touched only docstrings and files the backtest does not import. 94 signals. `p12_fills.csv` sha256 `e38a975d9b33579b...`.
One run before it was stopped part-way and thrown away, because it had loaded the
classifier before the "Disclosure" fix (`_FOLLOW_UP` matched the "closure" inside
"Disclosure", so every "Disclosure ..." buyback or open offer was silenced). No
result from it was looked at. The fix went in before this run.

| strategy | net CAGR | Dec18-Sep22 | Oct22-Sep26 | max DD | Sharpe |
|---|---|---|---|---|---|
| model_5 | 43.2 | 50.7 | 36.3 | -26.0 | 1.58 |
| events 0.10 | 39.8 | 49.6 | 30.8 | -28.0 | 1.49 |
| events 0.20 | 40.8 | 53.6 | 29.2 | -28.0 | 1.46 |

- Placement: 45,533 directional records, 460 placed on no security (99.0%; floor 85%).
- Both variants lose net CAGR (-3.4 and -2.4 points) and the second half
  (-5.5 and -7.1). The 0.20 weight is ahead in the first half only. Drawdown is
  2 points deeper, inside the limit. Both fail.
- 32.0% of universe stock-months carry a non-zero signal.
- Diagnostic: the signal does predict next month's return, weakly. Rank IC is
  +0.022 (t 4.5, 93 months). Over the month's median, next-month return is +1.96%
  after good news, +1.74% after none and +1.34% after bad news. As with P11's group
  RS, the effect is real across the universe but does not help model_5's Top 20
  after costs: the block moves names into the Top 20 on news the price already
  carries.
- `ANNOUNCEMENT_SCORE_ENABLED` stays off. Any retry needs a new pre-registration,
  for example the signal as a veto on bad news (governance, pledge invoked,
  downgrade) rather than a weighted block.

## After the result (12 Dec 2026)

The owner asked for no score: announcements show a positive or negative impact on the stock
page, the screener filter, the Home card and the bell, and nothing ranks on them. The Events
block, its config, `backtest/announcements.py`, `tools/p12_report.py` and
`tools/fetch_announcement_history.py` were removed. To re-run this study, check out `d6c9ea2`.
