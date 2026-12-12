-- The screener's rows for an explicit list of symbols, called by POST so the list
-- can run to hundreds of symbols (a PostgREST `in` filter rides in the URL).
--
-- Used by the screener's announcement filter (dashboard/lib/screener-reads.ts):
-- the browser takes the symbols from the R2 object live/NSE/announcements.json
-- (workers/announcements.py) and asks for their rows here. It holds no
-- announcement data: announcements live on Cloudflare alone (D1 and R2).
-- Same shape as breadth_snapshot (market_breadth_schema.sql), so the grid's
-- select, filters, order, range and count apply unchanged.
--
-- APPLY ORDER: after storage/rating_access_schema.sql (screener_snapshot_visible).
-- Applied by hand. Until it is, the filter's grid reads fail and show the error.

create or replace function snapshot_for_symbols(p_market text, p_symbols text[])
returns setof screener_snapshot_visible
language sql
stable
security invoker
set search_path = public
as $$
    select s.*
    from screener_snapshot_visible s
    where s.market = p_market
      and s.symbol = any (p_symbols)
$$;

grant execute on function snapshot_for_symbols(text, text[]) to authenticated;
