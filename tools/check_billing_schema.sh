#!/usr/bin/env bash
# Applies the billing-related storage/*.sql files to a stub-Supabase Postgres in
# their documented order, then billing_schema.sql AGAIN (the re-apply that once
# dropped other files' column grants), and runs the dashboard's own user reads
# as role `authenticated`. Any SQL error or permission error fails it.
# Usage: PGHOST=... PGPORT=... PGUSER=... PGDATABASE=... tools/check_billing_schema.sh
set -euo pipefail
cd "$(dirname "$0")/.."
psql_() { psql -X -q -o /dev/null -v ON_ERROR_STOP=1 "$@"; }

for f in tools/supabase_stub.sql \
         storage/dashboard_schema.sql \
         storage/billing_schema.sql \
         storage/admin_plans_schema.sql \
         storage/trial_guard_schema.sql \
         storage/billing_schema.sql; do
  echo "applying $f"
  psql_ -f "$f"
done

# A seeded user, then the selects as that user. The column lists are read from
# dashboard/lib/plans.ts so this cannot drift from what the app asks for.
SUB_COLS=$(python3 - <<'PY'
import re
s = open("dashboard/lib/plans.ts").read()
i = s.index('.from("subscriptions")')
print(re.search(r'\.select\("([^"]+)"\)', s[i:]).group(1))
PY
)
PLAN_COLS=$(python3 - <<'PY'
import re
s = open("dashboard/lib/plans.ts").read()
i = s.index('.from("plans")')
print(re.search(r'\.select\("([^"]+)"\)', s[i:]).group(1))
PY
)
echo "subscriptions columns: $SUB_COLS"
echo "plans columns: $PLAN_COLS"

psql_ <<SQL
insert into auth.users (id, email) values ('11111111-1111-1111-1111-111111111111', 'user@example.com') on conflict do nothing;
insert into subscriptions (user_id, status) values ('11111111-1111-1111-1111-111111111111', 'trialing') on conflict (user_id) do nothing;
begin;
set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"11111111-1111-1111-1111-111111111111","role":"authenticated"}', true);
select $SUB_COLS from subscriptions where user_id = '11111111-1111-1111-1111-111111111111';
select $PLAN_COLS from plans where active;
select plan_offer_open('pro');
commit;
begin;
set local role anon;
select $PLAN_COLS from plans where active;
commit;
SQL
# The other direction: what a user and the public must NOT be able to do.
# denied(role, sql) fails unless the statement raises insufficient_privilege (42501).
psql_ <<'SQL'
insert into auth.users (id, email) values ('22222222-2222-2222-2222-222222222222', 'other@example.com') on conflict do nothing;
insert into subscriptions (user_id, status) values ('22222222-2222-2222-2222-222222222222', 'trialing') on conflict (user_id) do nothing;
create function pg_temp.denied(p_role text, p_sql text) returns void language plpgsql as $$
begin
  execute format('set local role %I', p_role);
  begin
    execute p_sql;
  exception when insufficient_privilege then
    reset role;
    return;
  end;
  reset role;
  raise exception '% could run: %', p_role, p_sql;
end $$;
begin;
select pg_temp.denied(r, q)
from unnest(array['authenticated', 'anon']) r,
     unnest(array[
       'select razorpay_plan_id from plans',
       'select razorpay_offer_id from plans',
       'select razorpay_subscription_id from subscriptions',
       'select last_event_id from subscriptions'
     ]) q;
-- Row security: a signed-in user sees only their own subscriptions row.
set local role authenticated;
select set_config('request.jwt.claims', '{"sub":"11111111-1111-1111-1111-111111111111","role":"authenticated"}', true);
do $$ begin
  if exists (select 1 from subscriptions where user_id = '22222222-2222-2222-2222-222222222222') then
    raise exception 'a user can read another user''s subscriptions row';
  end if;
  if (select count(*) from subscriptions) <> 1 then
    raise exception 'a user sees % subscriptions rows, expected only their own', (select count(*) from subscriptions);
  end if;
end $$;
commit;
SQL
# The trial starts when the address is confirmed, not when the user is created.
psql_ <<'SQL'
insert into auth.users (id, email) values ('33333333-3333-3333-3333-333333333333', 'typo@example.con');
do $$ begin
  if exists (select 1 from subscriptions where user_id = '33333333-3333-3333-3333-333333333333') then
    raise exception 'an unconfirmed user got a subscriptions row';
  end if;
end $$;
update auth.users set email_confirmed_at = now() where id = '33333333-3333-3333-3333-333333333333';
insert into auth.users (id, email, email_confirmed_at) values ('44444444-4444-4444-4444-444444444444', 'google@example.com', now());
do $$ begin
  if (select count(*) from subscriptions where status = 'trialing' and trial_ends_at > now()
      and user_id in ('33333333-3333-3333-3333-333333333333', '44444444-4444-4444-4444-444444444444')) <> 2 then
    raise exception 'confirming an address (or signing up confirmed) did not start a trial';
  end if;
end $$;
SQL
# A trial restarted after "Refund & end access" gives access for the trial's days only, and an
# event of the refunded subscription, before or after the restart, never brings its period back.
psql_ <<'SQL'
insert into auth.users (id, email, email_confirmed_at) values ('55555555-5555-5555-5555-555555555555', 'refunded@example.com', now());
create function pg_temp.claims() returns jsonb language sql as $$
  select custom_access_token_hook('{"user_id":"55555555-5555-5555-5555-555555555555","claims":{"email":"refunded@example.com"}}'::jsonb) -> 'claims'
$$;
create function pg_temp.expect_plan(p_plan text, p_when text) returns void language plpgsql as $$
begin
  if pg_temp.claims() ->> 'plan' is distinct from p_plan then
    raise exception '%: plan claim is %, expected %', p_when, pg_temp.claims() ->> 'plan', p_plan;
  end if;
end $$;
create function pg_temp.event(p_status text, p_id text, p_at timestamptz) returns void language plpgsql as $$
begin
  if not billing_apply_event('sub_r', '55555555-5555-5555-5555-555555555555', 'pro', p_status, now() + interval '1 year', p_id, p_at) then
    raise exception 'event % was not applied', p_id;
  end if;
end $$;
select pg_temp.event('active', 'evt_1', now() - interval '3 hours');
select pg_temp.expect_plan('pro', 'paid');
do $$ begin
  if not billing_refund_end_access('55555555-5555-5555-5555-555555555555', 'sub_r') then
    raise exception 'the refund did not end access';
  end if;
end $$;
select pg_temp.event('cancelled', 'evt_2', now() - interval '2 hours');
select pg_temp.expect_plan('none', 'refunded, then the cancelled event');
-- What trialPlan() (dashboard/lib/admin.mjs) writes for a refunded row.
update subscriptions set status = 'trialing', trial_ends_at = now() + interval '7 days', trial_denied_at = null,
    plan_id = null, razorpay_subscription_id = null, current_period_end = null
where user_id = '55555555-5555-5555-5555-555555555555';
select pg_temp.expect_plan('trial', 'trial restarted');
do $$ begin
  if to_timestamp((pg_temp.claims() ->> 'access_until')::bigint) > now() + interval '7 days' then
    raise exception 'the restarted trial runs past its own end';
  end if;
end $$;
select pg_temp.event('cancelled', 'evt_3', now() - interval '1 hour');
select pg_temp.expect_plan('none', 'a late event of the refunded subscription');
SQL
echo "billing schema check passed"
