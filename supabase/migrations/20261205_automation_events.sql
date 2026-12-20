-- CantoWork — automations that start when something happens (item 10).
--
-- Outside services post to the website's event gateway (website/api/events.js):
-- a form, Stripe, Zapier → /api/hooks/{id}; Composio triggers (email arrived) →
-- /api/events/composio. Each event is stored here once per hook, then picked
-- up by the desktop app (PC on) or by the cloud-automations Edge Function
-- (PC off, for automations with "Run in the cloud" on).
--
-- Only the service role touches these tables (RLS on, no policies): the
-- gateway checks the app's install token and filters by owner itself.

create table if not exists public.automation_hooks (
  id                  text primary key check (id ~ '^[A-Za-z0-9_-]{20,64}$'),  -- also the secret in the URL
  owner               text not null check (length(owner) <= 120),              -- cantowork-<install>-<profile>
  kind                text not null check (kind in ('webhook','form','stripe','composio')),
  label               text not null default '' check (length(label) <= 80),
  secret              text check (secret is null or length(secret) <= 200),    -- Stripe signing secret
  redirect_url        text check (redirect_url is null or length(redirect_url) <= 300),
  composio_trigger_id text check (composio_trigger_id is null or length(composio_trigger_id) <= 80),
  active              boolean not null default true,
  created_at          timestamptz not null default now()
);
create index if not exists automation_hooks_owner on public.automation_hooks (owner);
create index if not exists automation_hooks_trigger on public.automation_hooks (composio_trigger_id)
  where composio_trigger_id is not null;

create table if not exists public.automation_events (
  id          bigint generated always as identity primary key,
  hook_id     text not null references public.automation_hooks (id) on delete cascade,
  owner       text not null,
  dedupe_key  text not null check (length(dedupe_key) <= 200),
  source      text not null default '',
  payload     jsonb not null default '{}'::jsonb,
  received_at timestamptz not null default now(),
  constraint automation_events_once unique (hook_id, dedupe_key)
);
create index if not exists automation_events_owner on public.automation_events (owner, id);
create index if not exists automation_events_hook on public.automation_events (hook_id, id);

alter table public.automation_hooks  enable row level security;
alter table public.automation_events enable row level security;
revoke all on public.automation_hooks  from anon, authenticated;
revoke all on public.automation_events from anon, authenticated;

-- Cloud automations can be started by an event instead of a clock.
alter table public.cloud_automations drop constraint if exists cloud_automations_frequency_check;
alter table public.cloud_automations add constraint cloud_automations_frequency_check
  check (frequency in ('hourly','daily','weekdays','weekly','monthly','interval','event'));
alter table public.cloud_automations add column if not exists trigger_hook   text;
alter table public.cloud_automations add column if not exists trigger_kind   text not null default '';
alter table public.cloud_automations add column if not exists trigger_filter jsonb not null default '{}'::jsonb;
alter table public.cloud_automations add column if not exists last_event_id  bigint not null default 0;

-- The app may not move the event cursor itself (only the runner does).
create or replace function public.cloud_automations_guard()
returns trigger language plpgsql set search_path = '' as $$
begin
  if current_user = 'authenticated' then
    if tg_op = 'INSERT' then
      new.running_since := null; new.last_run := null; new.last_status := 'never';
      new.last_delivery := ''; new.last_result := ''; new.run_count := 0;
      -- start from "now": events from before the automation moved to the cloud were the app's
      new.last_event_id := coalesce((select max(e.id) from public.automation_events e
                                      where e.hook_id = new.trigger_hook), 0);
    else
      new.running_since := old.running_since; new.last_run := old.last_run;
      new.last_status := old.last_status; new.last_delivery := old.last_delivery;
      new.last_result := old.last_result; new.run_count := old.run_count;
      new.user_id := old.user_id; new.last_event_id := old.last_event_id;
      if new.trigger_hook is distinct from old.trigger_hook then
        new.last_event_id := coalesce((select max(e.id) from public.automation_events e
                                        where e.hook_id = new.trigger_hook), 0);
      end if;
    end if;
    new.updated_at := now();
  end if;
  return new;
end $$;

-- Event automations with an event waiting, claimed like the timed ones.
create or replace function public.claim_event_automations(p_limit int default 5)
returns setof public.cloud_automations language sql security definer set search_path = '' as $$
  update public.cloud_automations a
     set running_since = now()
   where a.id in (
     select c.id from public.cloud_automations c
      where not c.paused and c.frequency = 'event' and c.trigger_hook is not null
        and (c.running_since is null or c.running_since < now() - interval '10 minutes')
        and exists (select 1 from public.automation_events e
                     where e.hook_id = c.trigger_hook and e.id > c.last_event_id)
      limit greatest(1, least(p_limit, 10))
      for update skip locked)
  returning a.*;
$$;
revoke all on function public.claim_event_automations(int) from public, anon, authenticated;
grant execute on function public.claim_event_automations(int) to service_role;

-- Wake the runner for due timed automations OR waiting events.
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
                 where not paused and frequency <> 'event' and next_run <= now()
                   and (running_since is null or running_since < now() - interval '10 minutes'))
     or exists (select 1 from public.cloud_automations c
                 where not c.paused and c.frequency = 'event' and c.trigger_hook is not null
                   and (c.running_since is null or c.running_since < now() - interval '10 minutes')
                   and exists (select 1 from public.automation_events e
                                where e.hook_id = c.trigger_hook and e.id > c.last_event_id));
$$);

-- Events are kept a week.
select cron.unschedule('automation-events-cleanup') where exists (select 1 from cron.job where jobname = 'automation-events-cleanup');
select cron.schedule('automation-events-cleanup', '17 3 * * *', $$
  delete from public.automation_events where received_at < now() - interval '7 days';
$$);
