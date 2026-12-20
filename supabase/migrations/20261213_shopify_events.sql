-- Shopify Phase 2: store events reach automations through the existing event queue.
--
-- Each connected store gets one automation hook of kind 'shopify' per owner
-- (automation_hooks.id, never shown as a URL: Shopify posts to
-- /api/shopify/webhook and the gateway files the event under this hook).
-- The app pulls them with /api/events/pull and the cloud runner claims them
-- by trigger_hook, exactly like Stripe and email events.

alter table public.automation_hooks drop constraint if exists automation_hooks_kind_check;
alter table public.automation_hooks add constraint automation_hooks_kind_check
  check (kind in ('webhook','form','stripe','composio','shopify'));

alter table public.shopify_stores add column if not exists hook_id text
  references public.automation_hooks (id) on delete set null;
