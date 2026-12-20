-- CantoWork — automations that run in the cloud (PC off is fine).
-- The desktop app copies an automation here when "Run in the cloud" is on;
-- pg_cron wakes the cloud-automations Edge Function every minute, which runs
-- what is due and emails the result through the CantoWork plugin gateway.

create extension if not exists pg_cron;
create extension if not exists pg_net;

create table if not exists public.cloud_automations (
  id               uuid primary key,                 -- same id as the task in the app
  user_id          uuid not null default auth.uid() references auth.users (id) on delete cascade,
  name             text not null,
  description      text not null default '',
  prompt           text not null,
  frequency        text not null check (frequency in ('hourly','daily','weekdays','weekly','monthly','interval')),
  at_time          text not null default '09:00' check (at_time ~ '^\d{2}:\d{2}$'),
  weekday          int  not null default 0 check (weekday between 0 and 6),        -- 0 = Monday
  day_of_month     int  not null default 1 check (day_of_month between 1 and 31),
  interval_minutes int  not null default 60 check (interval_minutes between 5 and 10080),
  tz               text not null default 'UTC',                                     -- IANA zone of the PC
  connector        text not null default 'Gmail' check (connector in ('Gmail','HUD')),
  notify_target    text not null default '' check (length(notify_target) <= 254),
  paused           boolean not null default false,
  next_run         timestamptz,
  running_since    timestamptz,
  last_run         timestamptz,
  last_status      text not null default 'never',
  last_delivery    text not null default '',
  last_result      text not null default '',
  run_count        int  not null default 0,
  created_at       timestamptz not null default now(),
  updated_at       timestamptz not null default now(),
  constraint prompt_size check (length(prompt) <= 8000)
);
create index if not exists cloud_automations_due on public.cloud_automations (next_run) where not paused;

create table if not exists public.cloud_automation_runs (
  id            bigint generated always as identity primary key,
  automation_id uuid not null references public.cloud_automations (id) on delete cascade,
  user_id       uuid not null references auth.users (id) on delete cascade,
  started_at    timestamptz not null default now(),
  finished_at   timestamptz,
  status        text not null default 'running',
  delivery      text not null default '',
  output        text not null default ''
);
create index if not exists cloud_automation_runs_by_job on public.cloud_automation_runs (automation_id, started_at desc);

-- The app's plugin-gateway token, so the cloud can send email as this user.
-- Write-only for the user (through set_cloud_plugin_access); only the runner reads it.
create table if not exists public.cloud_plugin_access (
  user_id        uuid primary key references auth.users (id) on delete cascade,
  gateway_token  text not null,
  plugin_profile text not null default 'local',
  updated_at     timestamptz not null default now()
);

alter table public.cloud_automations     enable row level security;
alter table public.cloud_automation_runs enable row level security;
alter table public.cloud_plugin_access   enable row level security;

drop policy if exists "own automations" on public.cloud_automations;
create policy "own automations" on public.cloud_automations
  for all to authenticated
  using (user_id = (select auth.uid()))
  with check (user_id = (select auth.uid()));

drop policy if exists "own runs" on public.cloud_automation_runs;
create policy "own runs" on public.cloud_automation_runs
  for select to authenticated using (user_id = (select auth.uid()));

-- Users may not write the runner's bookkeeping columns directly.
create or replace function public.cloud_automations_guard()
returns trigger language plpgsql set search_path = '' as $$
begin
  if current_user = 'authenticated' then
    if tg_op = 'INSERT' then
      new.running_since := null; new.last_run := null; new.last_status := 'never';
      new.last_delivery := ''; new.last_result := ''; new.run_count := 0;
    else
      new.running_since := old.running_since; new.last_run := old.last_run;
      new.last_status := old.last_status; new.last_delivery := old.last_delivery;
      new.last_result := old.last_result; new.run_count := old.run_count;
      new.user_id := old.user_id;
    end if;
    new.updated_at := now();
  end if;
  return new;
end $$;
drop trigger if exists cloud_automations_guard on public.cloud_automations;
create trigger cloud_automations_guard before insert or update on public.cloud_automations
  for each row execute function public.cloud_automations_guard();

revoke all on public.cloud_plugin_access from anon, authenticated;
revoke all on public.cloud_automation_runs from anon;
revoke all on public.cloud_automations from anon;

create or replace function public.set_cloud_plugin_access(p_token text, p_profile text)
returns void language plpgsql security definer set search_path = '' as $$
begin
  if auth.uid() is null then raise exception 'sign in first'; end if;
  if p_token !~ '^v1\.[0-9a-f]{24}\.[A-Za-z0-9_-]+$' then raise exception 'bad token'; end if;
  insert into public.cloud_plugin_access (user_id, gateway_token, plugin_profile, updated_at)
  values (auth.uid(), p_token, left(coalesce(nullif(p_profile, ''), 'local'), 40), now())
  on conflict (user_id) do update
    set gateway_token = excluded.gateway_token, plugin_profile = excluded.plugin_profile, updated_at = now();
end $$;
revoke all on function public.set_cloud_plugin_access(text, text) from public, anon;
grant execute on function public.set_cloud_plugin_access(text, text) to authenticated;

-- The runner takes due tasks; a task stuck "running" for 10 minutes is retried.
create or replace function public.claim_due_automations(p_limit int default 5)
returns setof public.cloud_automations language sql security definer set search_path = '' as $$
  update public.cloud_automations a
     set running_since = now()
   where a.id in (
     select id from public.cloud_automations
      where not paused and next_run is not null and next_run <= now()
        and (running_since is null or running_since < now() - interval '10 minutes')
      order by next_run
      limit greatest(1, least(p_limit, 10))
      for update skip locked)
  returning a.*;
$$;
revoke all on function public.claim_due_automations(int) from public, anon, authenticated;
grant execute on function public.claim_due_automations(int) to service_role;

-- Shared secret between pg_cron and the Edge Function, generated here so it
-- never leaves the database.
do $$
begin
  if not exists (select 1 from vault.secrets where name = 'cloud_automations_cron') then
    perform vault.create_secret(encode(extensions.gen_random_bytes(32), 'hex'), 'cloud_automations_cron',
                                'pg_cron -> cloud-automations Edge Function');
  end if;
end $$;

create or replace function public.cloud_automations_cron_secret()
returns text language sql security definer set search_path = '' as $$
  select decrypted_secret from vault.decrypted_secrets where name = 'cloud_automations_cron' limit 1;
$$;
revoke all on function public.cloud_automations_cron_secret() from public, anon, authenticated;
grant execute on function public.cloud_automations_cron_secret() to service_role;

select cron.unschedule('cloud-automations') where exists (select 1 from cron.job where jobname = 'cloud-automations');
select cron.schedule('cloud-automations', '* * * * *', $$
  select net.http_post(
    url     := 'https://fcuouwgtblhgmrxngbha.supabase.co/functions/v1/cloud-automations',
    headers := jsonb_build_object('Content-Type', 'application/json',
                                  'x-cron-secret', (select decrypted_secret from vault.decrypted_secrets
                                                    where name = 'cloud_automations_cron' limit 1)),
    body    := '{}'::jsonb,
    timeout_milliseconds := 5000)
  where exists (select 1 from public.cloud_automations
                 where not paused and next_run <= now()
                   and (running_since is null or running_since < now() - interval '10 minutes'));
$$);
