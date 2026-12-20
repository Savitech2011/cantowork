-- CantoWork — the cloud runner uses each person's own keys (open-source launch, 2026-12-19).
-- The person turns the runner on in the app; their AI key and web-search key are encrypted
-- by the cloud-runner-keys Edge Function (AES-GCM, server secret RUNNER_KEYS_SECRET) and kept
-- here. Clients can't read or write this table at all: only the Edge Functions
-- (service role) touch it. cloud_runner_status() tells a signed-in person what is set.

create table if not exists public.cloud_runner_keys (
  user_id     uuid primary key references auth.users (id) on delete cascade,
  ai_provider text not null check (ai_provider in ('openrouter','google_gemini','groq','zai')),
  ai_model    text not null default '' check (length(ai_model) <= 120),
  ai_key_enc  text not null,
  search_key_enc text,
  updated_at  timestamptz not null default now()
);
alter table public.cloud_runner_keys enable row level security;
revoke all on public.cloud_runner_keys from public, anon, authenticated;

create or replace function public.cloud_runner_status()
returns jsonb language sql security definer stable set search_path = '' as $$
  select coalesce(
    (select jsonb_build_object('configured', true, 'ai_provider', k.ai_provider, 'ai_model', k.ai_model,
                               'has_search', k.search_key_enc is not null, 'updated_at', k.updated_at)
       from public.cloud_runner_keys k where k.user_id = auth.uid()),
    jsonb_build_object('configured', false));
$$;
revoke all on function public.cloud_runner_status() from public, anon;
grant execute on function public.cloud_runner_status() to authenticated;

-- The encryption secret: made inside Vault from random bytes (nobody ever sees it), readable
-- only by the service role, i.e. the Edge Functions. A RUNNER_KEYS_SECRET function secret, if
-- set, takes precedence (for self-hosters without Vault).
do $$
begin
  if not exists (select 1 from vault.secrets where name = 'runner_keys_secret') then
    perform vault.create_secret(encode(extensions.gen_random_bytes(32), 'hex'), 'runner_keys_secret',
                                'CantoWork cloud runner: encrypts the keys people give it');
  end if;
end $$;

create or replace function public.runner_keys_secret()
returns text language sql security definer stable set search_path = '' as $$
  select decrypted_secret from vault.decrypted_secrets where name = 'runner_keys_secret' limit 1;
$$;
revoke all on function public.runner_keys_secret() from public, anon, authenticated;
grant execute on function public.runner_keys_secret() to service_role;
