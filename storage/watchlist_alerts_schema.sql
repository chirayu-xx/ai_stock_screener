-- Price alerts on watched stocks (the Watchlists page), beside the note each row already has.
--
-- On `watchlist_items` rather than in a table of their own: the lists are read on every
-- signed-in page already (the bell, lib/bell-reads.ts), so the alerts and what they hit
-- arrive in that one read, under its row-level security.
--
-- Apply with:  psql "$SUPABASE_DB_URL" -f storage/watchlist_alerts_schema.sql
-- by hand, after dashboard_schema.sql and live_quotes_schema.sql. Safe to re-run. Until it is
-- applied the page reads no alert, saving one fails with a message, and the quote run warns.

alter table watchlist_items
    add column if not exists alert_above numeric,
    add column if not exists alert_below numeric,
    -- The last level crossed: when, which way, and the level (cleared from its own column then).
    add column if not exists alert_hit_at timestamptz,
    add column if not exists alert_hit_side text,
    add column if not exists alert_hit_level numeric;

alter table watchlist_items drop constraint if exists watchlist_items_alerts_valid;
alter table watchlist_items add constraint watchlist_items_alerts_valid
    check (alert_above > 0 and alert_below > 0 and alert_hit_side in ('above', 'below'));

-- Only rows waiting on an alert, so the check below costs what the alerts do, not the lists.
create index if not exists watchlist_items_alerts_idx
    on watchlist_items (symbol)
    where alert_above is not null or alert_below is not null;

-- Called once by each quote run, after it has written `live_quotes` (workers/live_quotes.py):
-- one statement, which writes only the rows whose level the price has reached. An alert fires
-- once and is cleared; the other side of the same stock keeps waiting. A quote whose change was
-- withheld (a split's ex-date) is another unit and fires nothing.
-- shortcut: an alert is not restated for a split, so the old level can fire the session after; divide it by the ratio if that is ever reported.
create or replace function fire_watch_alerts(p_market text)
returns void
language sql
set search_path = public
as $$
    with hit as (
        select i.watchlist_id, i.symbol,
               case when q.price >= i.alert_above then 'above' else 'below' end as side
        from watchlist_items i
        join watchlists w on w.id = i.watchlist_id
        join live_quotes q on q.market = w.market and q.symbol = i.symbol
        where (i.alert_above is not null or i.alert_below is not null)
          and w.market = p_market
          and q.kind = 'stock'
          and q.change_pct is not null
          and (q.price >= i.alert_above or q.price <= i.alert_below)
    )
    update watchlist_items as item
    set alert_hit_at = now(),
        alert_hit_side = hit.side,
        alert_hit_level = case when hit.side = 'above' then item.alert_above else item.alert_below end,
        alert_above = case when hit.side = 'above' then null else item.alert_above end,
        alert_below = case when hit.side = 'below' then null else item.alert_below end
    from hit
    where item.watchlist_id = hit.watchlist_id and item.symbol = hit.symbol
$$;

-- The quote run's alone: it reads and writes every viewer's rows.
revoke all on function fire_watch_alerts(text) from public, anon, authenticated;
grant execute on function fire_watch_alerts(text) to service_role;
