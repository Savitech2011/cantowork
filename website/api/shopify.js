/*
 * CantoWork — Shopify gateway (Vercel serverless function).
 * Plan: reports/Shopify Store plan.md, Phase 1 (connect and read).
 *
 * The store owner approves CantoWork on Shopify's own page; the store's
 * Admin API token then stays here (encrypted in Supabase, public.shopify_stores)
 * and the desktop app only ever names an operation for this gateway to run.
 *
 * With the app's install token (same identity as the plugin and event gateways):
 *   POST /api/shopify/start        { shop }            → { url }  Shopify's approval page
 *   GET  /api/shopify/status                           → { stores: [{ shop, scopes, installed_at }] }
 *   POST /api/shopify/graphql      { shop, op, variables } → { data, errors?, cost? }
 *   POST /api/shopify/events       { shop }            → { hook_id, topics, refused }  the
 *                                  store's event hook + webhooks (idempotent)
 *   POST /api/shopify/disconnect   { shop }            → { ok }   forget the token here
 *
 * Public (Shopify calls these):
 *   GET  /api/shopify/callback     OAuth redirect: checks Shopify's HMAC and our
 *                                  signed state, swaps the code for a token
 *   GET  /api/shopify/install      the app URL a merchant lands on from Shopify admin
 *   POST /api/shopify/webhook      HMAC-checked webhooks: app/uninstalled, the store events in
 *                                  EVENT_TOPICS (filed in automation_events under the owner's
 *                                  'shopify' hook, without shopper details) and the privacy
 *                                  topics (app config, Phase 5). Subscribed per store on connect.
 *
 * Env: SHOPIFY_API_KEY, SHOPIFY_API_SECRET, SHOPIFY_TOKEN_KEY (32 bytes, base64),
 *      SHOPIFY_API_VERSION, PLUGINS_TOKEN_SECRET, SUPABASE_SECRET_KEY.
 */
"use strict";

const crypto = require("crypto");
const gate = require("./_gate");
const ops = require("./_shopify_ops");

const SUPABASE_URL = process.env.SUPABASE_URL || "https://fcuouwgtblhgmrxngbha.supabase.co";
const API_VERSION = /^\d{4}-\d{2}$/.test(process.env.SHOPIFY_API_VERSION || "") ? process.env.SHOPIFY_API_VERSION : "2026-10";
const SCOPES = [
  "read_products", "write_products", "read_inventory", "write_inventory", "read_orders",
  "read_fulfillments", "write_fulfillments", "read_discounts", "write_discounts",
  "read_customers",
  // Phase 3: marking orders shipped goes through fulfillment orders; publishing a new
  // product to the Online Store needs the publications scope
  "read_merchant_managed_fulfillment_orders", "write_merchant_managed_fulfillment_orders",
  "read_publications", "write_publications",
].join(",");
const SHOP_RE = /^[a-z0-9][a-z0-9-]{0,60}\.myshopify\.com$/;
const STATE_TTL = 15 * 60;                   // seconds the approval page link stays valid
const CALLS_PER_INSTALL_DAY = Number(process.env.SHOPIFY_CALLS_PER_INSTALL_DAY || 5000);
const WRITES_PER_INSTALL_DAY = Number(process.env.SHOPIFY_WRITES_PER_INSTALL_DAY || 300);
const MAX_BODY = 256 * 1024;
const EVENTS_PER_HOOK_DAY = Number(process.env.SHOPIFY_EVENTS_PER_HOOK_DAY || 2000);
/* Store events Canto can start automations from (Phase 2). GraphQL enum → the
   topic header Shopify sends. Checkouts (abandoned carts) wait for protected
   customer data approval (Phase 4): they carry the shopper's contact details. */
const EVENT_TOPICS = {
  ORDERS_CREATE: "orders/create",
  ORDERS_PAID: "orders/paid",
  ORDERS_FULFILLED: "orders/fulfilled",
  REFUNDS_CREATE: "refunds/create",
  INVENTORY_LEVELS_UPDATE: "inventory_levels/update",
  PRODUCTS_UPDATE: "products/update",
};
const TOPIC_NAMES = new Set(Object.values(EVENT_TOPICS));

/* ── small helpers ──────────────────────────────────────────────────────── */
function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}
const fail = (res, status, message, extra) => send(res, status, { error: message, ...(extra || {}) });

function page(res, status, title, text) {
  res.statusCode = status;
  res.setHeader("Content-Type", "text/html; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  const esc = (s) => String(s).replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
  res.end(`<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>${esc(title)} · CantoWork</title>
<body style="font:16px/1.6 Inter,system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;margin:0;background:#f7f6f3;color:#1b1f2a">
<div style="text-align:center;max-width:460px;padding:24px"><h1 style="font-size:22px;margin:0 0 8px">${esc(title)}</h1>
<p style="color:#5b6070;margin:0">${esc(text)}</p></div></body>`);
}

// Pasted env values often carry a trailing newline or space.
const apiKey = () => String(process.env.SHOPIFY_API_KEY || "").trim();
const apiSecret = () => String(process.env.SHOPIFY_API_SECRET || "").trim();

function userIdFor(installId, profileHeader) {      // same as api/composio.js and api/events.js
  const profile = String(profileHeader || "local").toLowerCase().replace(/[^a-z0-9_-]/g, "-").slice(0, 40) || "local";
  return `cantowork-${installId}-${profile}`;
}

function cleanShop(v) {
  let s = String(v || "").trim().toLowerCase().replace(/^https?:\/\//, "").replace(/\/.*$/, "");
  if (s && !s.includes(".")) s += ".myshopify.com";
  return SHOP_RE.test(s) ? s : "";
}

async function rawBody(req) {
  if (typeof req.body === "string") return req.body;
  if (Buffer.isBuffer(req.body)) return req.body.toString("utf8");
  const chunks = [];
  let size = 0;
  for await (const c of req) {
    size += c.length;
    if (size > MAX_BODY) throw Object.assign(new Error("too big"), { code: 413 });
    chunks.push(c);
  }
  if (!chunks.length && req.body && typeof req.body === "object") return JSON.stringify(req.body);
  return Buffer.concat(chunks).toString("utf8");
}

function safeEqual(a, b) {
  const x = Buffer.from(String(a)), y = Buffer.from(String(b));
  return x.length === y.length && crypto.timingSafeEqual(x, y);
}

/* ── token encryption (AES-256-GCM) ─────────────────────────────────────── */
function tokenKey() {
  const k = Buffer.from(String(process.env.SHOPIFY_TOKEN_KEY || "").trim(), "base64");
  if (k.length !== 32) throw Object.assign(new Error("SHOPIFY_TOKEN_KEY must be 32 bytes, base64"), { code: 503 });
  return k;
}
function seal(text) {
  const iv = crypto.randomBytes(12);
  const c = crypto.createCipheriv("aes-256-gcm", tokenKey(), iv);
  const ct = Buffer.concat([c.update(String(text), "utf8"), c.final()]);
  return `v1:${iv.toString("base64url")}:${c.getAuthTag().toString("base64url")}:${ct.toString("base64url")}`;
}
function unseal(box) {
  const [v, iv, tag, ct] = String(box || "").split(":");
  if (v !== "v1" || !iv || !tag || !ct) throw new Error("bad sealed token");
  const d = crypto.createDecipheriv("aes-256-gcm", tokenKey(), Buffer.from(iv, "base64url"));
  d.setAuthTag(Buffer.from(tag, "base64url"));
  return Buffer.concat([d.update(Buffer.from(ct, "base64url")), d.final()]).toString("utf8");
}

/* ── OAuth state: who asked, for which shop, until when ─────────────────── */
function signState(owner, shop) {
  const body = Buffer.from(JSON.stringify({
    o: owner, s: shop, n: crypto.randomBytes(9).toString("base64url"), e: Math.floor(Date.now() / 1000) + STATE_TTL,
  })).toString("base64url");
  const sig = crypto.createHmac("sha256", apiSecret()).update(`state.${body}`).digest("base64url");
  return `${body}.${sig}`;
}
function readState(state) {
  const [body, sig] = String(state || "").split(".");
  if (!body || !sig) return null;
  const want = crypto.createHmac("sha256", apiSecret()).update(`state.${body}`).digest("base64url");
  if (!safeEqual(sig, want)) return null;
  try {
    const d = JSON.parse(Buffer.from(body, "base64url").toString("utf8"));
    if (!d || typeof d.o !== "string" || typeof d.s !== "string" || !(d.e > Date.now() / 1000)) return null;
    return d;
  } catch {
    return null;
  }
}

/* Shopify signs redirect query strings: hex HMAC-SHA256 of the sorted
   "key=value&…" pairs (without hmac itself) with the app's client secret. */
// Keys our own routing adds (vercel.json's rewrite puts __path in, and Vercel
// also copies the :path* route parameter in as "path"); Shopify never sends them.
const ROUTING_KEYS = new Set(["__path", "path"]);

function queryHmacOk(query) {
  const given = String(query.hmac || "");
  if (!/^[0-9a-f]{64}$/.test(given)) return false;
  const msg = Object.keys(query)
    .filter((k) => k !== "hmac" && k !== "signature" && !ROUTING_KEYS.has(k))
    .sort()
    .map((k) => `${k}=${Array.isArray(query[k]) ? query[k].join(",") : query[k]}`)
    .join("&");
  const want = crypto.createHmac("sha256", apiSecret()).update(msg).digest("hex");
  return safeEqual(given, want);
}

/* Webhooks: base64 HMAC-SHA256 of the raw body. */
function webhookHmacOk(raw, header) {
  if (!header) return false;
  const want = crypto.createHmac("sha256", apiSecret()).update(raw, "utf8").digest("base64");
  return safeEqual(header, want);
}

/* ── Supabase (service key; the table is closed to everyone else) ───────── */
async function db(method, path, { query, body, prefer } = {}) {
  const key = process.env.SUPABASE_SECRET_KEY || process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!key) throw Object.assign(new Error("store not configured"), { code: 503 });
  const url = new URL(`${SUPABASE_URL}/rest/v1/${path}`);
  for (const [k, v] of query || []) url.searchParams.append(k, String(v));
  const headers = { apikey: key, "Content-Type": "application/json" };
  if (key.startsWith("eyJ")) headers.Authorization = `Bearer ${key}`;
  if (prefer) headers.Prefer = prefer;
  const r = await fetch(url, { method, headers, body: body ? JSON.stringify(body) : undefined });
  const text = await r.text();
  let data = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = null; }
  if (!r.ok) throw Object.assign(new Error((data && data.message) || `store error ${r.status}`), { code: 502 });
  return data;
}

async function storeRow(owner, shop) {
  const rows = await db("GET", "shopify_stores", {
    query: [["owner", `eq.${owner}`], ["shop", `eq.${shop}`], ["select", "owner,shop,token_enc,refresh_enc,expires_at,scopes,hook_id"]],
  });
  return (rows && rows[0]) || null;
}

/* ── Shopify calls ──────────────────────────────────────────────────────── */
// Shopify only accepts expiring offline tokens for new apps: the code swap asks
// for one (expiring: 1) and accessToken() refreshes it before it runs out.
async function tokenRequest(shop, params) {
  const r = await fetch(`https://${shop}/admin/oauth/access_token`, {
    method: "POST",
    headers: { "Content-Type": "application/json", Accept: "application/json" },
    body: JSON.stringify({ client_id: apiKey(), client_secret: apiSecret(), ...params }),
  });
  const data = await r.json().catch(() => ({}));
  if (!r.ok || !data.access_token) {
    throw Object.assign(new Error(data.error_description || data.error || `Shopify said ${r.status}`), { code: 502 });
  }
  return data;
}

function tokenFields(data) {
  const out = { token_enc: seal(data.access_token), scopes: String(data.scope || "").slice(0, 1000), updated_at: new Date().toISOString() };
  // Expiring offline tokens come with a refresh token; plain ones don't.
  out.refresh_enc = data.refresh_token ? seal(data.refresh_token) : null;
  out.expires_at = data.expires_in ? new Date(Date.now() + Number(data.expires_in) * 1000).toISOString() : null;
  return out;
}

/* A usable access token for the row, refreshing an expiring one when needed. */
async function accessToken(row) {
  const soon = row.expires_at && new Date(row.expires_at).getTime() - Date.now() < 5 * 60 * 1000;
  if (!soon) return unseal(row.token_enc);
  if (!row.refresh_enc) throw Object.assign(new Error("expired"), { code: 401 });
  const data = await tokenRequest(row.shop, { grant_type: "refresh_token", refresh_token: unseal(row.refresh_enc) });
  const fields = tokenFields(data);
  await db("PATCH", "shopify_stores", {
    query: [["owner", `eq.${row.owner}`], ["shop", `eq.${row.shop}`]], body: fields, prefer: "return=minimal",
  });
  return data.access_token;
}

/* Webhook subscriptions are per app and store. App-wide ones (and the
   mandatory privacy topics) need the Shopify CLI's app config, so until then
   each store is subscribed when it connects. Returns what Shopify accepted and
   what it refused (orders topics can need protected-data approval). */
async function subscribe(shop, token, host, topics) {
  const uri = `https://${host}/api/shopify/webhook`;
  const query = `mutation Hook($topic: WebhookSubscriptionTopic!, $sub: WebhookSubscriptionInput!) {
  webhookSubscriptionCreate(topic: $topic, webhookSubscription: $sub) { userErrors { field message } webhookSubscription { id } }
}`;
  const run = async (topic, field) => {
    const r = await fetch(`https://${shop}/admin/api/${API_VERSION}/graphql.json`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Shopify-Access-Token": token },
      body: JSON.stringify({ query, variables: { topic, sub: { [field]: uri, format: "JSON" } } }),
    });
    return r.json().catch(() => ({}));
  };
  const ok = [], refused = [];
  await Promise.all(topics.map(async (topic) => {
    try {
      let d = await run(topic, "uri");                     // newer API versions
      if (d.errors) d = await run(topic, "callbackUrl");   // older ones
      const ue = (d && d.data && d.data.webhookSubscriptionCreate && d.data.webhookSubscriptionCreate.userErrors) || [];
      const taken = ue.some((x) => /taken|already/i.test(String(x.message)));
      if (!d.errors && (!ue.length || taken)) ok.push(topic);
      else refused.push({ topic, message: String((ue[0] && ue[0].message) || (d.errors && JSON.stringify(d.errors)) || "refused").slice(0, 200) });
    } catch (e) {
      refused.push({ topic, message: "network" });
    }
  }));
  return { ok, refused };
}

/* The owner's event hook for this store (one per owner and shop, reused on
   reconnect so automations keep working), plus the store's webhooks. */
async function ensureEvents(owner, shop, token, host) {
  const row = await storeRow(owner, shop);
  if (!row) throw Object.assign(new Error("That store isn't connected."), { code: 404 });
  let hookId = row.hook_id;
  if (!hookId) {
    const old = await db("GET", "automation_hooks", {
      query: [["owner", `eq.${owner}`], ["kind", "eq.shopify"], ["label", `eq.${shop}`], ["select", "id"], ["limit", 1]],
    });
    hookId = old && old[0] ? old[0].id : crypto.randomBytes(24).toString("base64url");
    if (!(old && old[0])) {
      await db("POST", "automation_hooks", { prefer: "return=minimal", body: { id: hookId, owner, kind: "shopify", label: shop } });
    }
    await db("PATCH", "shopify_stores", {
      query: [["owner", `eq.${owner}`], ["shop", `eq.${shop}`]], body: { hook_id: hookId }, prefer: "return=minimal",
    });
  }
  const sub = await subscribe(shop, token || (await accessToken(row)), host, ["APP_UNINSTALLED", ...Object.keys(EVENT_TOPICS)]);
  return { hook_id: hookId, topics: sub.ok.filter((x) => EVENT_TOPICS[x]).map((x) => EVENT_TOPICS[x]), refused: sub.refused };
}

/* What a store event keeps: enough for a report or an alert, and no shopper
   details (names, emails, addresses, notes) until Phase 4's approval. */
const money = (v) => (v == null || v === "" ? null : String(v).slice(0, 20));
function slimEvent(topic, b) {
  b = b && typeof b === "object" ? b : {};
  const items = (arr, n) => (Array.isArray(arr) ? arr.slice(0, n) : []);
  if (topic.startsWith("orders/")) {
    return {
      id: b.id, gid: b.admin_graphql_api_id, name: b.name, created_at: b.created_at, processed_at: b.processed_at,
      cancelled_at: b.cancelled_at || null, test: !!b.test, currency: b.currency || b.presentment_currency,
      financial_status: b.financial_status, fulfillment_status: b.fulfillment_status || null,
      total: money(b.current_total_price || b.total_price), subtotal: money(b.subtotal_price),
      discounts: money(b.total_discounts), source: b.source_name,
      items: items(b.line_items, 20).map((x) => ({ title: x.title, variant: x.variant_title, sku: x.sku,
        qty: x.quantity, price: money(x.price), product_id: x.product_id, variant_id: x.variant_id })),
    };
  }
  if (topic === "refunds/create") {
    const tx = items(b.transactions, 10).filter((x) => x.kind === "refund" && x.status !== "failure");
    return {
      id: b.id, order_id: b.order_id, created_at: b.created_at,
      amount: money(tx.reduce((s, x) => s + Number(x.amount || 0), 0).toFixed(2)), currency: (tx[0] || {}).currency,
      items: items(b.refund_line_items, 20).map((x) => ({ title: (x.line_item || {}).title, qty: x.quantity })),
    };
  }
  if (topic === "inventory_levels/update") {
    return { inventory_item_id: b.inventory_item_id, location_id: b.location_id, available: b.available, updated_at: b.updated_at };
  }
  if (topic === "products/update") {
    return {
      id: b.id, title: b.title, status: b.status, product_type: b.product_type, vendor: b.vendor, updated_at: b.updated_at,
      variants: items(b.variants, 30).map((v) => ({ id: v.id, title: v.title, sku: v.sku, price: money(v.price),
        stock: v.inventory_quantity })),
    };
  }
  return {};
}

/* inventory_levels/update only names an inventory item: look up which product it is. */
async function inventoryName(shop, token, itemId) {
  try {
    const r = await fetch(`https://${shop}/admin/api/${API_VERSION}/graphql.json`, {
      method: "POST",
      headers: { "Content-Type": "application/json", "X-Shopify-Access-Token": token },
      body: JSON.stringify({ query: "query($id: ID!) { inventoryItem(id: $id) { sku tracked variant { id title product { id title status } } } }",
        variables: { id: `gid://shopify/InventoryItem/${Number(itemId)}` } }),
    });
    const d = await r.json();
    const it = d && d.data && d.data.inventoryItem;
    if (!it) return {};
    const v = it.variant || {}, p = v.product || {};
    return { product: p.title, product_id: p.id, product_status: p.status, variant: v.title, variant_id: v.id, sku: it.sku, tracked: it.tracked };
  } catch {
    return {};
  }
}

function trimErrors(errors) {
  return (Array.isArray(errors) ? errors : [errors]).slice(0, 5).map((e) => ({
    message: String((e && e.message) || e || "").slice(0, 300),
    code: e && e.extensions && e.extensions.code ? String(e.extensions.code).slice(0, 60) : undefined,
  }));
}

/* ── routes with the install token ──────────────────────────────────────── */
async function start(req, res, owner, body) {
  const shop = cleanShop(body.shop);
  if (!shop) return fail(res, 400, "Enter your store's address, like your-store.myshopify.com.");
  const host = req.headers["x-forwarded-host"] || req.headers.host || "cantowork.vercel.app";
  const url = new URL(`https://${shop}/admin/oauth/authorize`);
  url.searchParams.set("client_id", apiKey());
  url.searchParams.set("scope", SCOPES);
  url.searchParams.set("redirect_uri", `https://${host}/api/shopify/callback`);
  url.searchParams.set("state", signState(owner, shop));
  return send(res, 200, { url: url.toString(), shop });
}

async function status(res, owner) {
  const rows = await db("GET", "shopify_stores", {
    query: [["owner", `eq.${owner}`], ["select", "shop,scopes,installed_at,updated_at"], ["limit", 20]],
  });
  return send(res, 200, { stores: rows || [], api_version: API_VERSION });
}

async function graphql(res, installId, owner, body) {
  const shop = cleanShop(body.shop);
  if (!shop) return fail(res, 400, "shop is required.");
  let built;
  try { built = ops.build(String(body.op || ""), body.variables); }
  catch (e) { return fail(res, 400, e.message); }
  if (!(await gate.allow(`shopify:${installId}`, CALLS_PER_INSTALL_DAY))) {
    return fail(res, 429, "Today's Shopify allowance for this install is used up. It resets at midnight UTC.");
  }
  if (built.write && !(await gate.allow(`shopify-write:${installId}`, WRITES_PER_INSTALL_DAY))) {
    return fail(res, 429, "Today's limit of store changes for this install is used up. It resets at midnight UTC.");
  }
  const row = await storeRow(owner, shop);
  if (!row) return fail(res, 404, "That store isn't connected. Connect it again from CantoWork.", { reconnect: true });
  let token;
  try { token = await accessToken(row); }
  catch (e) { return fail(res, 401, "Shopify needs you to connect the store again.", { reconnect: true }); }
  const r = await fetch(`https://${shop}/admin/api/${API_VERSION}/graphql.json`, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Shopify-Access-Token": token },
    body: JSON.stringify({ query: built.query, variables: built.variables }),
  });
  if (built.write) console.log("shopify write:", String(body.op).slice(0, 40), shop);   // names only, never values
  if (r.status === 401 || r.status === 403) {
    const why = String(await r.text().catch(() => "")).slice(0, 300);
    console.warn("shopify graphql refused:", r.status, shop, why);
    if (r.status === 403) return fail(res, 403, "Shopify says CantoWork doesn't have permission for that.", { shopify_status: 403, detail: why });
    return fail(res, 401, "Shopify refused the store's token. Connect the store again.", { reconnect: true, shopify_status: 401, detail: why });
  }
  if (r.status === 402) return fail(res, 402, "This Shopify store is frozen or unpaid.");
  if (r.status === 423) return fail(res, 423, "This Shopify store is locked.");
  if (r.status === 429) return fail(res, 429, "Shopify asked us to slow down. Try again in a moment.", { retry: true });
  const data = await r.json().catch(() => null);
  if (!data) return fail(res, 502, `Shopify said ${r.status}.`);
  const cost = data.extensions && data.extensions.cost;
  const out = { data: data.data || null };
  if (data.errors) out.errors = trimErrors(data.errors);
  if (cost) out.cost = { requested: cost.requestedQueryCost, actual: cost.actualQueryCost, throttle: cost.throttleStatus };
  const throttled = out.errors && out.errors.some((e) => e.code === "THROTTLED");
  return send(res, throttled ? 429 : 200, throttled ? { ...out, error: "Shopify asked us to slow down.", retry: true } : out);
}

async function disconnect(res, owner, body) {
  const shop = cleanShop(body.shop);
  if (!shop) return fail(res, 400, "shop is required.");
  await db("DELETE", "shopify_stores", { query: [["owner", `eq.${owner}`], ["shop", `eq.${shop}`]], prefer: "return=minimal" });
  return send(res, 200, { ok: true, note: "CantoWork forgot the store's token. To remove the app from the store too, uninstall CantoWork in Shopify admin › Apps." });
}

/* ── public routes ──────────────────────────────────────────────────────── */
async function callback(req, res, q) {
  if (!queryHmacOk(q)) {
    // names only, never values: enough to see what the signature check was given
    console.warn("shopify callback: hmac mismatch; query keys:", Object.keys(q).sort().join(","), "secret length:", apiSecret().length);
    return page(res, 400, "That link didn't come from Shopify", "Start connecting again from CantoWork.");
  }
  const shop = cleanShop(q.shop);
  const st = readState(q.state);
  if (!shop || !st || st.s !== shop) {
    return page(res, 400, "This link has expired", "Go back to CantoWork and click Connect Shopify again.");
  }
  if (!/^[A-Za-z0-9_-]{8,200}$/.test(String(q.code || ""))) return page(res, 400, "Shopify didn't send a code", "Try connecting again.");
  let data;
  try { data = await tokenRequest(shop, { code: String(q.code), expiring: 1 }); }
  catch (e) { return page(res, 502, "Shopify didn't finish connecting", "Try again from CantoWork in a minute."); }
  await db("POST", "shopify_stores", {
    query: [["on_conflict", "owner,shop"]],
    prefer: "resolution=merge-duplicates,return=minimal",
    body: { owner: st.o, shop, installed_at: new Date().toISOString(), ...tokenFields(data) },
  });
  try { await ensureEvents(st.o, shop, data.access_token, req.headers["x-forwarded-host"] || req.headers.host || "cantowork.vercel.app"); }
  catch (e) { console.warn("shopify events setup:", e.message); }   // the app retries with /events
  return page(res, 200, "Your store is connected", `CantoWork can now see ${shop}. You can close this tab and go back to CantoWork.`);
}

function installLanding(res, q) {
  // Shopify opens the app URL after installing from the admin. CantoWork is a desktop
  // app, so there is nothing to show inside Shopify: point the merchant back to it.
  if (q.hmac && !queryHmacOk(q)) return page(res, 400, "That link didn't come from Shopify", "Open CantoWork to connect your store.");
  return page(res, 200, "CantoWork works from the desktop app",
    "Open CantoWork, go to Business Builder › Settings › Shopify store and click Connect. Canto then works on your store from there.");
}

async function webhook(req, res) {
  const raw = await rawBody(req);
  if (!webhookHmacOk(raw, req.headers["x-shopify-hmac-sha256"])) return fail(res, 401, "Bad signature.");
  const topic = String(req.headers["x-shopify-topic"] || "");
  const shop = cleanShop(req.headers["x-shopify-shop-domain"]);
  if (!shop) return send(res, 200, { ignored: "no shop" });
  if (topic === "app/uninstalled" || topic === "shop/redact") {
    // the token is useless now (or the shop asked to be forgotten): delete every copy of it
    await db("DELETE", "shopify_stores", { query: [["shop", `eq.${shop}`]], prefer: "return=minimal" });
    return send(res, 200, { ok: true });
  }
  if (topic === "customers/data_request" || topic === "customers/redact") {
    // The gateway keeps no customer data. The owner's app may hold a shopper's name and email
    // (abandoned checkouts, Phase 4): pass on only the ids so it can delete or report its copy.
    let b = {};
    try { b = JSON.parse(raw || "{}"); } catch {}
    const ids = {
      customer_id: String((b.customer && b.customer.id) || "").slice(0, 30),
      orders: (b.orders_to_redact || b.orders_requested || []).slice(0, 200).map((x) => String(x).slice(0, 30)),
      request_id: String((b.data_request && b.data_request.id) || "").slice(0, 30),
    };
    const rows = await db("GET", "shopify_stores", {
      query: [["shop", `eq.${shop}`], ["hook_id", "not.is.null"], ["select", "owner,hook_id"], ["limit", 20]],
    });
    const dedupe = `shopify:${req.headers["x-shopify-webhook-id"] || crypto.createHash("sha256").update(raw).digest("hex")}`;
    for (const row of rows || []) {
      await db("POST", "automation_events", {
        query: [["on_conflict", "hook_id,dedupe_key"]],
        prefer: "resolution=ignore-duplicates,return=minimal",
        body: { hook_id: row.hook_id, owner: row.owner, dedupe_key: dedupe.slice(0, 200), source: "shopify",
          payload: { topic, shop, triggered_at: new Date().toISOString(), body: ids } },
      });
    }
    return send(res, 200, { ok: true });
  }
  if (!TOPIC_NAMES.has(topic)) return send(res, 200, { ignored: topic.slice(0, 60) });
  let body = {};
  try { body = JSON.parse(raw || "{}"); } catch { return send(res, 200, { ignored: "bad json" }); }
  const rows = await db("GET", "shopify_stores", {
    query: [["shop", `eq.${shop}`], ["hook_id", "not.is.null"],
      ["select", "owner,shop,token_enc,refresh_enc,expires_at,hook_id"], ["limit", 20]],
  });
  if (!(rows || []).length) return send(res, 200, { ignored: "no hooks" });
  const slim = slimEvent(topic, body);
  if (topic === "inventory_levels/update" && slim.inventory_item_id) {
    try { Object.assign(slim, await inventoryName(shop, await accessToken(rows[0]), slim.inventory_item_id)); } catch {}
  }
  // Shopify retries with the same event id, so each event is stored once per hook
  const dedupe = `shopify:${req.headers["x-shopify-event-id"] || req.headers["x-shopify-webhook-id"] ||
    crypto.createHash("sha256").update(raw).digest("hex")}`;
  let stored = 0;
  for (const row of rows) {
    if (!(await gate.allow(`events:${row.hook_id}`, EVENTS_PER_HOOK_DAY))) continue;
    await db("POST", "automation_events", {
      query: [["on_conflict", "hook_id,dedupe_key"]],
      prefer: "resolution=ignore-duplicates,return=minimal",
      body: { hook_id: row.hook_id, owner: row.owner, dedupe_key: dedupe.slice(0, 200), source: "shopify",
        payload: { topic, shop, triggered_at: String(req.headers["x-shopify-triggered-at"] || "").slice(0, 40), body: slim } },
    });
    stored++;
  }
  return send(res, 200, { ok: true, stored });
}

/* ── handler ────────────────────────────────────────────────────────────── */
module.exports = async (req, res) => {
  const q = req.query || {};
  const path = String(q.__path || "").replace(/^\/+|\/+$/g, "");
  try {
    if (!process.env.SHOPIFY_API_KEY || !process.env.SHOPIFY_API_SECRET) {
      return fail(res, 503, "The Shopify gateway isn't configured.");
    }
    if (req.method === "GET" && path === "callback") return await callback(req, res, q);
    if (req.method === "GET" && (path === "install" || path === "")) return installLanding(res, q);
    if (req.method === "POST" && path === "webhook") return await webhook(req, res);

    if (!process.env.PLUGINS_TOKEN_SECRET) return fail(res, 503, "The Shopify gateway isn't configured.");
    const installId = gate.verifyToken(req.headers.authorization);
    if (!installId) return fail(res, 401, "Missing or invalid CantoWork install token.");
    const owner = userIdFor(installId, req.headers["x-cw-profile"]);

    let body = {};
    if (req.method === "POST") {
      try { body = JSON.parse((await rawBody(req)) || "{}"); } catch { return fail(res, 400, "Bad JSON."); }
      if (!body || typeof body !== "object" || Array.isArray(body)) body = {};
    }
    if (req.method === "GET" && path === "status") return await status(res, owner);
    if (req.method === "POST" && path === "start") return await start(req, res, owner, body);
    if (req.method === "POST" && path === "events") {
      const shop = cleanShop(body.shop);
      if (!shop) return fail(res, 400, "shop is required.");
      try { return send(res, 200, await ensureEvents(owner, shop, null, req.headers["x-forwarded-host"] || req.headers.host || "cantowork.vercel.app")); }
      catch (e) { return fail(res, e.code === 404 ? 404 : 502, e.code === 404 ? e.message : "Couldn't set up store events.", e.code === 404 ? { reconnect: true } : {}); }
    }
    if (req.method === "POST" && path === "graphql") return await graphql(res, installId, owner, body);
    if (req.method === "POST" && path === "disconnect") return await disconnect(res, owner, body);
    return fail(res, 404, "Unknown Shopify route.");
  } catch (e) {
    if (e && e.code === 413) return fail(res, 413, "That request is too big.");
    if (e && e.code === 503) return fail(res, 503, "The Shopify gateway isn't fully configured yet.");
    return fail(res, 502, "The Shopify gateway hit a problem.");
  }
};

module.exports.config = { api: { bodyParser: false } };
module.exports._test = { cleanShop, seal, unseal, signState, readState, queryHmacOk, webhookHmacOk, userIdFor, SCOPES, slimEvent, EVENT_TOPICS };
