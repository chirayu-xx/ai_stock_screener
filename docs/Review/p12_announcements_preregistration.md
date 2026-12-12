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

## Result
Pending.
