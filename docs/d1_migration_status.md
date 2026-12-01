# D1 migration status (1 Dec 2026)

Reads stay on Supabase. Every workflow write is to reach D1 (owner, 1 Dec 2026).

## Today's outage: D1's daily read limit

The account went over D1 Free's 5 million rows read a day, so D1 refuses every
query, writes included, until 00:00 UTC (05:30 IST).

- Workflow writes to the 16 dual-written tables reach Supabase; their D1 copies
  fail and are only logged. Nothing is lost in Supabase; D1 misses those rows.
- The three D1-only tables (`concall_feed`, `fii_dii_flows`, `ipo_issues`) can be
  neither written nor read until midnight; the Concalls page is empty until then.
- Cause, as far as can be seen: today's three backfill passes (each copied row is
  checked against D1) and full-table counts (about 900k reads). D1 cannot be
  queried for a breakdown until midnight.

## Where each table's writes go

| Tables | Writes | Reads |
|---|---|---|
| 16 tables in `TABLE_BACKEND_DUAL` | Supabase, then D1 | Supabase |
| `concall_feed`, `fii_dii_flows`, `ipo_issues` | D1 only | D1 |
| Transcript tables (6, incl. `transcript_filings`, `transcript_filing_documents`) | Supabase only until named in `TABLE_BACKEND_DUAL` (ready) | Supabase |

Transcripts can now be dual-written. Supabase generates their row ids, so `dual`
writes them with `return=representation` and upserts the rows Supabase returns
into D1 (`RETURNED_ROW_KEYS` in `storage/d1_backend.py`); deleting a transcript
deletes its sentiments and outlooks in D1 too. The two filings tables are in the
layout and the backfill, and each table has its natural-key unique index.

Before naming them in `TABLE_BACKEND_DUAL`:

1. Let the backfill's `apply` create the two tables and five indexes. A unique
   index D1 refuses is a `::warning::` in the run: the D1 copy holds a row
   Supabase deleted after the backfill copied it (no delete reached D1 then).
   Re-copy that table (clear it in D1, reset its `d1_backfill_state` progress).
2. Then name the six tables. The `dual` session is shared, so three transcript
   copy failures in a row switch the copy off for every dual table in that run.
3. Every workflow's "Route tables to D1" step now passes `TABLE_BACKEND_DUAL_D1`
   too, so a table can be moved to `dual_d1` by that variable alone.

## What D1 still lacks

Counted before D1 locked:

| Table | Supabase | D1 | Missing |
|---|---|---|---|
| `screener_history` | 395,158 | 386,425 | ~8,700 |
| `market_events` | 13,838 | 13,535 | ~300 |
| `screener_snapshot` | 8,733 | 8,664 | ~70 |
| `shareholding_patterns` | 39,438 | 39,403 | ~35 |
| `universe_index` / `market_breadth` | 2,021 / 253 | 2,001 / 250 | ~25 |
| `company_documents`, `estimate_history`, `red_flag_snapshots` | 26k / 46k / 2.4k | not counted | small after the first copy |

About 10,000-30,000 rows, inside the backfill's 45,000 budget.

## Timing

- The D1 backfill runs daily at 00:10 UTC (05:40 IST) and should finish the
  catch-up in under half an hour.
- Condition: the five tables marked done today (`valuation_basis`,
  `bulk_block_deals`, `quarterly_filings`, `financial_statements`,
  `upcoming_events`) also missed this evening's writes. Their progress in
  `d1_backfill_state` must be reset after midnight UTC so the run re-checks them.

## Budget

`D1_BACKFILL_ROWS_PER_DAY` stays at 45,000. D1 Free allows 100,000 rows written a
day for the workflows and the backfill together; a larger backfill budget would
take room from the workflows' own writes. Exceeding either daily limit stops
every D1 query until 00:00 UTC.

## Pending

1. After 00:00 UTC: reset backfill progress, let the run copy the gap, recount
   (one scalar-subquery query per database, to spare reads).
2. Transcript dual-writes: code ready; the steps above, then the variable.
3. Make a failed D1 mirror visible in the run summary, not only in the log.
4. Keep counts and checks off full-table scans; the read limit is account-wide.
