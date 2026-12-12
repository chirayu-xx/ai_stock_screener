-- NSE announcements with their category, one row per announcement.
--
-- Written by workers/announcements.py (a step of workers/upcoming_events.py, in
-- the Quarterly filings workflow, fed by the announcements feed it already
-- reads); read by the stock page's Announcements tab as the signed-in viewer,
-- and, only with ANNOUNCEMENT_SCORE_ENABLED, by the screener's Events block
-- (SupabaseRepository.announcement_events). Apply by hand, after
-- storage/dashboard_schema.sql (dashboard_has_access()). Until it is applied the
-- worker warns and writes nothing, and the tab says it has nothing.
--
-- category is screener.announcements.CATEGORIES (routine notices are not
-- stored); direction is +1, -1 or 0, weight what one such event moves the
-- signal. Retention: 180 days by announced_at. About 60,000 rows and 30 MB in
-- steady state (2025-26 feed: ~120,000 non-routine announcements a year,
-- ~500 B a row with the summary and indexes).

create table if not exists company_announcements (
    market text not null check (market in ('NSE', 'US')),
    symbol text not null,
    -- The feed's id for the announcement (its attachment address).
    seq_id text not null,
    announced_at timestamptz not null,
    category text not null,
    direction smallint not null default 0 check (direction in (-1, 0, 1)),
    weight real not null default 0,
    -- The largest rupee amount the summary states, in crore.
    amount_cr double precision,
    subject text not null,
    summary text not null,
    -- The filing on the exchange's archive; null when the feed gave no http link.
    url text,
    classifier_version smallint not null,

    primary key (market, symbol, seq_id)
);

-- A company's announcements, newest first (the stock page's tab).
create index if not exists company_announcements_symbol_idx
    on company_announcements (market, symbol, announced_at desc);

-- The Events block's read: this market's directional rows since a date.
create index if not exists company_announcements_directional_idx
    on company_announcements (market, announced_at)
    where direction <> 0;

alter table company_announcements enable row level security;

-- Same access rule as the rest of the read model: signed in and allowlisted.
-- No write policy: only the service role, which bypasses RLS, writes here.
drop policy if exists company_announcements_read on company_announcements;
create policy company_announcements_read
    on company_announcements for select
    using (dashboard_has_access());

revoke all on company_announcements from anon;
grant select on company_announcements to authenticated;
