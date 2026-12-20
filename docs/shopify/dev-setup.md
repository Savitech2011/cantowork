# Shopify: dev setup (Phase 0)

Part of [reports/Shopify Store plan.md](../../reports/Shopify%20Store%20plan.md). Everything here is free. Nothing takes real payments.

Keep account details, the app's client secret and store tokens out of git and out of chat. Secrets go only in Vercel env (step 5).

## 1. Partner account (you do this, about 5 minutes)

1. Sign up at <https://www.shopify.com/partners> → **Join now**. Use the CantoWork business email.
2. When it asks what you plan to do, pick **build apps**. Shopify may then make a "Quickstart" dev store for you automatically. That store is fine to use.
3. Finish the email check. The password and any codes stay with you.

## 2. Development store

1. Open the **Dev Dashboard** (<https://dev.shopify.com>, also linked from the Partner Dashboard) → **Create store**. If your account still shows the older Partner Dashboard, the path is **Stores → Add store → Create development store**.
2. Name it something like `canto-test-shop`. The address becomes `canto-test-shop.myshopify.com`. Write it down because Phase 1 needs it.
3. Pick the most complete plan offered for dev stores, so every admin feature is there to test.

## 3. Test data

1. **Products:** Shopify admin → Products → **Import** → upload [test-catalogue.csv](test-catalogue.csv) (30 products, Bright Leaf Home, a candle and home-goods shop). It is built to give Canto real work:
   - 6 products with thin, one-line descriptions and no SEO text, for "rewrite product copy".
   - 4 variants with stock of 3 or less, for low-stock alerts.
   - 3 products left as **draft**, for "publish".
   - A spread of prices ($9–$89), so there are best sellers and slow sellers.
2. **Collections:** make 3 automated collections: Candles (type = Candle), Kitchen (type = Kitchen), Gifts under $25 (price < 25).
3. **Payments:** Settings → Payments → Choose a provider → search "Bogus" → **Test payment gateway** → Activate (done for `canto-test-shop` on 2026-12-12). At checkout the card number `1` = approved, `2` = declined, `3` = gateway failure, with any future expiry date and any 3-digit code.
4. **Orders:** over two or three days, place about 20 test orders from the storefront (store password is in Online Store → Preferences):
   - about 12 paid, then fulfil 6 of them in admin with a made-up tracking number
   - 1 refunded in full and 1 partly refunded
   - 2 checkouts left without paying (an email filled in, then the tab closed), for abandoned-cart follow-ups
   - 2 orders over $100, for the "big order" alert
   - use 4 or 5 different made-up customer names, with plus-addressed emails you own (`you+bob@…`), so repeat buyers exist

## 4. The CantoWork app

1. Dev Dashboard → **Apps → Create app**. Name it `CantoWork` and choose to create it manually, not from a CLI template.
2. App URL: `https://cantowork.vercel.app/api/shopify/install`
3. Allowed redirect URL: `https://cantowork.vercel.app/api/shopify/callback`
4. Scopes (v1, keep to these):
   `read_products, write_products, read_inventory, write_inventory, read_orders, read_fulfillments, write_fulfillments, read_discounts, write_discounts, read_customers` (read_analytics and read_themes dropped 2026-12-19: unused)
5. Webhooks API version: the newest stable one shown. Phase 1 code pins the same version.
6. Leave distribution unset for now. We pick public, unlisted in Phase 5.
7. Copy the app's **Client ID** and **Client secret** for step 5. Don't paste them anywhere else.

## 5. Secrets in Vercel (you or Claude, after you say so)

Vercel project for the website → Settings → Environment Variables (Production + Preview):

| Name | Value |
|---|---|
| `SHOPIFY_API_KEY` | the app's Client ID |
| `SHOPIFY_API_SECRET` | the app's Client secret |
| `SHOPIFY_TOKEN_KEY` | 32 random bytes, base64. Make it with `node -e "console.log(require('crypto').randomBytes(32).toString('base64'))"`. It encrypts store tokens at rest. |
| `SHOPIFY_API_VERSION` | e.g. `2026-10` (the version from step 4.5) |

The desktop app never gets any of these.

## Progress (2026-12-12)

- Partner account and Dev Dashboard organisation made (on the personal email for now; add the business email as owner later).
- Dev store `canto-test-shop.myshopify.com` ("Dev" type, Advanced plan preview). Store currency switched from LKR to USD. The only market is Sri Lanka (the store address), so use a Sri Lanka shipping address on test orders, or add a US market first.
- Test payment gateway active.
- 30 products imported and checked; collections Candles, Kitchen and Gifts under $25 (price < 25) made.
- App `CantoWork` created in the Dev Dashboard, version `cantowork-1` released: not embedded, Shopify-managed install (not the legacy flow), webhooks API version `2026-10`, the scopes above, privacy URL `https://cantowork.vercel.app/privacy.html`.
- Still to do: test orders (step 3.4) and the Vercel secrets (step 5).

## Done when

- [ ] Partner account works
- [ ] Dev store `….myshopify.com` exists, with the test gateway on
- [ ] 30 products imported, 3 collections made
- [ ] about 20 test orders, refunds and abandoned checkouts in place
- [ ] CantoWork app created with the URLs and scopes above
- [ ] 4 env vars set in Vercel

Then Phase 1 (connect + read) can be built and tested against this store.

## Phase 1 live (2026-12-12)

- Supabase `public.shopify_stores` created (RLS on, no anon/authenticated access).
- Gateway `api/shopify.js` + `api/_shopify_ops.js` deployed to cantowork.vercel.app.
- Vercel production env: `SHOPIFY_API_KEY`, `SHOPIFY_API_SECRET` (set by the owner); `SHOPIFY_TOKEN_KEY` (random 32 bytes, generated straight into Vercel, never shown) and `SHOPIFY_API_VERSION=2026-10` were added during go-live because they were missing.
- Lessons from the first real connect:
  - Vercel adds the route parameter `path` (and our rewrite adds `__path`) to the callback query; both must be left out of Shopify's HMAC check.
  - Shopify refuses non-expiring offline tokens for new apps ("Non-expiring access tokens are no longer accepted"). The code swap sends `expiring: 1`; the gateway refreshes the token before it runs out. If the refresh token itself expires, the owner reconnects.
  - App-wide webhooks can't be set in the Dev Dashboard; the gateway subscribes `APP_UNINSTALLED` per store at connect. The mandatory privacy topics need the Shopify CLI app config (Phase 5).
- First real sync of canto-test-shop matched the catalogue: 30 products, 27 active, 3 drafts, the 4 planted low-stock variants, 6 thin descriptions (cutoff 40 chars), 0 orders.

## Phase 2 live (2026-12-12)

- Migration `20261213_shopify_events` applied; gateway (`shopify.js`, `_shopify_ops.js`, `events.js`) deployed; cloud runner `cloud-automations` v10 (Shopify filters).
- Order and refund webhooks need **Protected customer data › Level 1** (Dev Dashboard › Settings › Protected customer data). Set for dev stores only, reasons: store management, app functionality, analytics; no Level 2 fields. The page showed "Draft" but subscriptions were accepted. Public launch needs the review (Phase 5).
- Test order #1001 (draft #D1 marked paid, $113: Fig Leaf 8 oz + Gift Box) reached the event queue within ~11 s: orders/create, orders/paid, two stock changes with product names, products/update. No shopper fields in the stored payload. A big-order trigger (≥ 100) matched it. A sync then counted 1 order, USD 113.00, 1 to ship.

## Phase 3: store changes (built 2026-12-12)

- Every write is an approval card (Business Builder › Approvals) showing the store's current value next to the new one. `core/shopify/actions.py` plans the change from the live store, checks again before writing (a stale card is refused), logs it in Run history with an undo step, and refreshes the synced copy.
- Kinds: product text (owner can allow auto), new product (always DRAFT, Canto Design pictures via staged upload), publish, stock (`changeFromQuantity` guard), price and discount (owner-only, discounts end within 92 days), mark shipped (needs the owner's tracking number; no customer email by default).
- Undo: text and price put back the old value; a new product is archived; publish is taken back; stock is set back; a discount is deactivated; a shipment is cancelled (a customer email already sent stays sent). Undo warns first if the value changed since.
- Not possible at all: refunds, cancelling orders, deletes, themes. The gateway has no such operation.
- Gateway: write ops are marked `write: true` with their own daily cap (`SHOPIFY_WRITES_PER_INSTALL_DAY`, default 300); logs name only the op, never values.
- New scopes: `read/write_merchant_managed_fulfillment_orders`, `read/write_publications`. They need a new app version and the store to reconnect.
- Canto's shift adds up to 3 store chores a day (restock best sellers, orders over 2 days unshipped, thin descriptions, slow sellers).
- Abandoned-cart follow-up moved to Phase 4 (needs shopper email = Level 2 data).

## Phase 3 live (2026-12-13)

- Gateway deployed; app version **cantowork-2** released with the 4 new scopes; canto-test-shop reconnected (Shopify's "Update data access" page, approved by the owner).
- Live test (scratchpad `live_phase3.py`, a temporary business linked to canto-test-shop): 5 thin descriptions rewritten, a draft product with a Canto Design picture, a draft published, stock, price, a discount code and #1001 marked shipped — then every change undone through Run history. The store's counts matched before and after (6 thin, 4 low stock, 1 to ship).
- Lessons:
  - `inventorySetQuantities` needs `@idempotent(key:)` in 2026-10; without it Shopify answers 200 with the field null. `_write` now treats any write without a confirmation as failed.
  - Location names need `read_locations`, which we don't ask for; stock changes name locations by number.
  - Shopify re-flows description HTML (newlines between list items), so text checks compare without HTML or spacing.
  - Leftovers on the dev store from the test runs: three archived "Canto Live Test Bottle" products and two switched-off CANTOLIVE discount codes.

## Phase 4: shoppers (built 2026-12-13, not live yet)

- Level 2 protected customer data, **name and email only** (no address, no phone).
- Gateway ops `Customers`, `OrderLookup`, `AbandonedCheckouts` (read only); the gateway stores nothing about shoppers. `customers/redact` and `customers/data_request` webhooks are passed to the app as ids only (they need the Shopify CLI app config to be subscribed, Phase 5).
- `core/shopify/customers.py`: abandoned checkouts of the last 7 days kept in the business (`shop_checkouts`, 30-day retention, wiped on unlink and on redact); order look-ups for "where's my order" (only the sender's own orders); segments (repeat, lapsed, recent, all) of customers who agreed to marketing email.
- Approval kinds `shopify_customer_email` (cart follow-up or order update) and `shopify_campaign` (max 50). Always ask; consent and opt-outs re-checked right before sending; marketing emails carry the footer; cart emails may only link to that shopper's own cart.
- Store inbox: during the shift Canto searches the owner's Gmail (last 2 days) for order questions and drafts a reply only when the sender has an order in the store.
- Go-live needs: Name + Email fields under Protected customer data (dev stores), the gateway deploy, then a live test with a test shopper on canto-test-shop.

## Phase 4 go-live (2026-12-13)

- Protected customer data saved: Level 1 reasons + Level 2 **First and last name** and **Email** (customer service, store management, app functionality, personalization, marketing). Phone and address not requested.
- Gateway deployed; the three shopper queries ran cleanly against canto-test-shop.
- Test shopper: Tess Shopper, tess.shopper@example.com (reserved domain, can't receive mail), agreed to marketing email. A test cart (Bath Salt Soak) was left at checkout with only that email and name.
- Live finding fixed: cancelled shipments (from the Phase 3 test) were still shown as tracking; `find_orders` now skips cancelled/failed fulfillments.
- Shopify lists a checkout as abandoned only after it has been idle a while; CantoWork also waits an hour before treating it as abandoned.
- Live result: Shopify listed the test cart after 9 minutes. A sync stored it (1 checkout, 1 that can be emailed: Tess Shopper, USD 26.65, Bath Salt Soak), a cart follow-up card was prepared to the test address with her own cart link (test queue, nothing sent), and the follow-up duty is withheld while a card is waiting. Phase 4 live 2026-12-13.
