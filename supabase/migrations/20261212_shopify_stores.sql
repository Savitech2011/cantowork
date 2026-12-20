-- CantoWork — Shopify stores connected through the website's gateway
-- (website/api/shopify.js, plan: reports/Shopify Store plan.md, Phase 1).
--
-- The store's Admin API token never reaches the desktop app: the gateway
-- keeps it here, encrypted with SHOPIFY_TOKEN_KEY (AES-256-GCM), and makes
-- the API calls itself for the install that connected the store.
--
-- Only the service role touches this table (RLS on, no policies), like the
-- automation tables: the gateway checks the app's install token and filters
-- by owner itself.

create table if not exists public.shopify_stores (
  owner         text not null check (length(owner) <= 120),              -- cantowork-<install>-<profile>
  shop          text not null check (shop ~ '^[a-z0-9][a-z0-9-]{0,60}\.myshopify\.com$'),
  token_enc     text not null check (length(token_enc) <= 2000),         -- v1:<iv>:<tag>:<ciphertext>
  refresh_enc   text check (refresh_enc is null or length(refresh_enc) <= 2000),
  expires_at    timestamptz,                                              -- only for expiring tokens
  scopes        text not null default '' check (length(scopes) <= 1000),
  installed_at  timestamptz not null default now(),
  updated_at    timestamptz not null default now(),
  primary key (owner, shop)
);
create index if not exists shopify_stores_shop on public.shopify_stores (shop);

alter table public.shopify_stores enable row level security;
revoke all on public.shopify_stores from anon, authenticated;
