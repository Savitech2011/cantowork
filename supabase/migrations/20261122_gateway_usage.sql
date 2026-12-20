-- Daily allowance counters for the website gateways (website/api/_gate.js).
-- One row per (bucket, UTC day), e.g. "verify:<install id>" or
-- "register-ip:<address>". Only the gateway (service role) can touch them.

create table if not exists public.gateway_usage (
  bucket text not null,
  day    date not null default (now() at time zone 'utc')::date,
  n      integer not null default 0,
  primary key (bucket, day)
);

alter table public.gateway_usage enable row level security;
-- No policies on purpose: anon and signed-in users can't read or write it.

-- Count one use of p_bucket today; true while it's within p_limit.
create or replace function public.gateway_bump(p_bucket text, p_limit integer)
returns boolean
language plpgsql
security definer
set search_path = ''
as $$
declare
  today date := (now() at time zone 'utc')::date;
  used  integer;
begin
  insert into public.gateway_usage (bucket, day, n)
  values (left(p_bucket, 120), today, 1)
  on conflict (bucket, day) do update set n = public.gateway_usage.n + 1
  returning n into used;

  -- keep the table small: now and then, drop counts older than a week
  if random() < 0.01 then
    delete from public.gateway_usage where day < today - 7;
  end if;

  return used <= p_limit;
end
$$;

revoke all on function public.gateway_bump(text, integer) from public, anon, authenticated;
grant execute on function public.gateway_bump(text, integer) to service_role;
