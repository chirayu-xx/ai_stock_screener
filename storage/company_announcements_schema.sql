-- NSE announcements with their category and impact, one row per announcement.
--
-- Written by workers/announcements.py (a step of workers/upcoming_events.py, in
-- the Quarterly filings workflow, fed by the announcements feed it already
-- reads). Read as the signed-in viewer by the stock page's Announcements tab and
-- the Home card, by the screener's announcement filter (announcement_snapshot,
-- below), and by workers/market_events.py for the bell. Nothing scores it.
--
-- APPLY ORDER: after storage/dashboard_schema.sql (dashboard_has_access()) and
-- storage/rating_access_schema.sql (screener_snapshot_visible, which
-- announcement_snapshot returns). Until it is applied the worker warns and
-- writes nothing, and the dashboard shows no announcements.
--
-- category is screener.announcements.CATEGORIES (routine notices are not
-- stored); direction is the impact: 1 positive, -1 negative, 0 neutral.
-- Retention: 180 days by announced_at. About 60,000 rows and 30 MB in steady
-- state (2025-26 feed: ~120,000 non-routine announcements a year, ~500 B a row
-- with the summary and indexes).

create table if not exists company_announcements (
    market text not null check (market in ('NSE', 'US')),
    symbol text not null,
    -- The feed's id for the announcement (its attachment address).
    seq_id text not null,
    announced_at timestamptz not null,
    category text not null,
    direction smallint not null default 0 check (direction in (-1, 0, 1)),
    subject text not null,
    summary text not null,
    -- The filing on the exchange's archive; null when the feed gave no http link.
    url text,
    classifier_version smallint not null,

    primary key (market, symbol, seq_id)
);

-- A company's announcements, newest first (the stock page's tab), and the
-- screener filter's lookup of one stock's recent ones.
create index if not exists company_announcements_symbol_idx
    on company_announcements (market, symbol, announced_at desc);

-- The Home card and the bell: this market's positive and negative ones, newest first.
create index if not exists company_announcements_impact_idx
    on company_announcements (market, announced_at desc)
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

-- The screener's rows whose stock made an announcement of one of p_directions
-- since p_since. A function rather than an `in` filter: a 90-day positive list
-- runs to hundreds of symbols, past what a URL holds. Same shape as
-- breadth_snapshot (market_breadth_schema.sql), so the grid's select, filters,
-- order and range apply unchanged.
drop function if exists announcement_snapshot(text, smallint[], timestamptz);
create function announcement_snapshot(p_market text, p_directions smallint[], p_since timestamptz)
returns setof screener_snapshot_visible
language sql
stable
security invoker
set search_path = public
as $$
    select s.*
    from screener_snapshot_visible s
    where s.market = p_market
      and exists (
          select 1
          from company_announcements a
          where a.market = s.market
            and a.symbol = s.symbol
            and a.direction = any (p_directions)
            and a.announced_at >= p_since
      )
$$;

grant execute on function announcement_snapshot(text, smallint[], timestamptz) to authenticated;
