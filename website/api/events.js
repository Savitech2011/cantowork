/*
 * CantoWork — event gateway for automations that start when something happens.
 *
 * Outside services can't reach a desktop app, so they post here and the
 * event waits in Supabase (public.automation_events) until the app (PC on)
 * or the cloud runner (PC off, "Run in the cloud") picks it up.
 *
 * Public, no install token (the hook id in the URL is the secret):
 *   POST /api/hooks/{hookId}            any service: forms, Stripe, Zapier, a site's own form
 *   POST /api/events/composio            Composio trigger events (email arrived, …),
 *                                        signed with COMPOSIO_WEBHOOK_SECRET
 *
 * With the app's install token (same identity as the plugin gateway):
 *   POST   /api/events/hooks             { kind, label, secret? } → { id, url }
 *   DELETE /api/events/hooks/{id}
 *   POST   /api/events/triggers          { slug, identity: "me"|"canto", label, config? }
 *                                        → a Composio trigger + its hook
 *   GET    /api/events/pull?after=N      new events for this install's hooks
 *
 * Every event is stored once per hook (unique dedupe key): Stripe's event id,
 * Composio's message id, or a hash of the body. Events are kept 7 days.
 */
"use strict";

const crypto = require("crypto");
const gate = require("./_gate");

const SUPABASE_URL = process.env.SUPABASE_URL || "https://fcuouwgtblhgmrxngbha.supabase.co";
const COMPOSIO = "https://backend.composio.dev/api/v3.1";
const MAX_BODY = 64 * 1024;
const HOOKS_PER_OWNER = 50;
const EVENTS_PER_HOOK_DAY = Number(process.env.EVENTS_PER_HOOK_DAY || 500);
const KINDS = ["webhook", "form", "stripe", "composio"];

/* ── small helpers ──────────────────────────────────────────────────────── */
function send(res, status, body, headers) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  for (const [k, v] of Object.entries(headers || {})) res.setHeader(k, v);
  res.end(JSON.stringify(body));
}
const fail = (res, status, message) => send(res, status, { error: message });

function userIdFor(installId, profileHeader) {      // same as api/composio.js
  const profile = String(profileHeader || "local").toLowerCase().replace(/[^a-z0-9_-]/g, "-").slice(0, 40) || "local";
  return `cantowork-${installId}-${profile}`;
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

function parseBody(raw, type) {
  if (/application\/x-www-form-urlencoded/i.test(type || "")) {
    return Object.fromEntries(new URLSearchParams(raw));
  }
  try { return JSON.parse(raw || "{}"); } catch { return { text: String(raw || "").slice(0, 8000) }; }
}

/* Supabase with the service key (tables are closed to everyone else). */
async function db(method, path, { query, body, prefer } = {}) {
  const key = process.env.SUPABASE_SECRET_KEY || process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!key) throw Object.assign(new Error("events store not configured"), { code: 503 });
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

async function composio(method, path, body) {
  const r = await fetch(COMPOSIO + path, {
    method,
    headers: { "x-api-key": process.env.COMPOSIO_API_KEY, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await r.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = {}; }
  return { status: r.status, data };
}

function trim(value, depth = 0) {
  // keep payloads small and plain: long strings cut, deep nesting dropped
  if (depth > 6) return null;
  if (typeof value === "string") return value.length > 6000 ? value.slice(0, 6000) + "…" : value;
  if (Array.isArray(value)) return value.slice(0, 50).map((v) => trim(v, depth + 1));
  if (value && typeof value === "object") {
    const out = {};
    for (const [k, v] of Object.entries(value).slice(0, 80)) out[k.slice(0, 80)] = trim(v, depth + 1);
    return out;
  }
  return value;
}

async function storeEvent(hook, dedupe, source, payload) {
  if (!(await gate.allow(`events:${hook.id}`, EVENTS_PER_HOOK_DAY))) return "limited";
  await db("POST", "automation_events", {
    query: [["on_conflict", "hook_id,dedupe_key"]],
    prefer: "resolution=ignore-duplicates,return=minimal",
    body: { hook_id: hook.id, owner: hook.owner, dedupe_key: String(dedupe).slice(0, 200), source,
      payload: trim(payload) },
  });
  return "stored";
}

/* Stripe-Signature: t=…,v1=… — HMAC-SHA256 of "t.rawBody" with the endpoint's signing secret */
function stripeOk(raw, header, secret) {
  const parts = Object.fromEntries(String(header || "").split(",").map((p) => p.trim().split("=", 2)));
  if (!parts.t || !parts.v1) return false;
  if (Math.abs(Date.now() / 1000 - Number(parts.t)) > 600) return false;
  const want = crypto.createHmac("sha256", secret).update(`${parts.t}.${raw}`).digest("hex");
  const sigs = String(header).split(",").filter((p) => p.trim().startsWith("v1=")).map((p) => p.trim().slice(3));
  return sigs.some((s) => s.length === want.length && crypto.timingSafeEqual(Buffer.from(s), Buffer.from(want)));
}

/* Composio (Standard Webhooks): v1,base64(HMAC-SHA256("id.timestamp.body")) */
function composioOk(raw, h) {
  const secret = process.env.COMPOSIO_WEBHOOK_SECRET;
  if (!secret) return false;
  const id = h["webhook-id"], ts = h["webhook-timestamp"], sig = h["webhook-signature"];
  if (!id || !ts || !sig) return false;
  if (Math.abs(Date.now() / 1000 - Number(ts)) > 300) return false;
  const key = secret.startsWith("whsec_") ? Buffer.from(secret.slice(6), "base64") : secret;
  const want = crypto.createHmac("sha256", key).update(`${id}.${ts}.${raw}`).digest("base64");
  return String(sig).split(" ").some((s) => {
    const v = s.includes(",") ? s.split(",", 2)[1] : s;
    return v.length === want.length && crypto.timingSafeEqual(Buffer.from(v), Buffer.from(want));
  });
}

const thanksPage = (to) => `<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Thanks</title><body style="font:16px/1.6 system-ui,sans-serif;display:grid;place-items:center;min-height:90vh;margin:0;background:#f7f6f3;color:#1b1f2a">
<div style="text-align:center;max-width:420px;padding:24px"><h1 style="font-size:22px;margin:0 0 6px">Thanks, we got it</h1>
<p style="color:#5b6070;margin:0">Your message was sent.${to ? ` <a href="${to}">Go back</a>` : ""}</p></div></body>`;

/* ── public: a service posts an event ───────────────────────────────────── */
async function hookIn(req, res, hookId) {
  if (req.method === "GET") return fail(res, 405, "Send events with POST.");
  if (req.method !== "POST") return fail(res, 405, "POST only.");
  if (!/^[A-Za-z0-9_-]{20,64}$/.test(hookId)) return fail(res, 404, "No such hook.");
  const rows = await db("GET", "automation_hooks", {
    query: [["id", `eq.${hookId}`], ["active", "is.true"], ["select", "id,owner,kind,secret,redirect_url"]],
  });
  const hook = rows && rows[0];
  if (!hook || hook.kind === "composio" || hook.kind === "shopify") return fail(res, 404, "No such hook.");
  const raw = await rawBody(req);
  const type = req.headers["content-type"] || "";
  let dedupe = crypto.createHash("sha256").update(raw).digest("hex");
  const payload = parseBody(raw, type);
  if (hook.kind === "stripe") {
    if (hook.secret && !stripeOk(raw, req.headers["stripe-signature"], hook.secret)) {
      return fail(res, 400, "Stripe signature didn't match this hook's signing secret.");
    }
    if (payload && payload.id) dedupe = `stripe:${payload.id}`;
  } else if (req.headers["idempotency-key"]) {
    dedupe = `idem:${req.headers["idempotency-key"]}`;
  }
  // honeypot field on the copy-paste form: bots fill it, people can't see it
  if (payload && payload._cw_hp) return send(res, 200, { ok: true });
  if (payload && typeof payload === "object") delete payload._cw_hp;
  const out = await storeEvent(hook, dedupe, hook.kind, { headers: { "content-type": type.slice(0, 80) }, body: payload });
  if (/form-urlencoded|multipart/i.test(type)) {
    const back = /^https:\/\/[^\s"<>]+$/.test(hook.redirect_url || "") ? hook.redirect_url : "";
    res.statusCode = 200;
    res.setHeader("Content-Type", "text/html; charset=utf-8");
    return res.end(thanksPage(back));
  }
  return send(res, out === "limited" ? 429 : 200, { ok: out === "stored" });
}

async function composioIn(req, res) {
  const raw = await rawBody(req);
  if (!composioOk(raw, req.headers)) return fail(res, 401, "Bad signature.");
  let env = {};
  try { env = JSON.parse(raw); } catch { return fail(res, 400, "Bad JSON."); }
  if (env.type && env.type !== "composio.trigger.message") return send(res, 200, { ignored: env.type });
  const meta = env.metadata || (env.data && env.data.metadata) || {};
  const triggerId = meta.trigger_id || meta.triggerId;
  if (!triggerId) return send(res, 200, { ignored: "no trigger id" });
  const rows = await db("GET", "automation_hooks", {
    query: [["composio_trigger_id", `eq.${triggerId}`], ["active", "is.true"], ["select", "id,owner,kind"]],
  });
  for (const hook of rows || []) {
    await storeEvent(hook, `composio:${env.id || crypto.createHash("sha256").update(raw).digest("hex")}`, "composio",
      { trigger: meta.trigger_slug || "", body: env.data || {} });
  }
  return send(res, 200, { ok: true, hooks: (rows || []).length });
}

/* ── with the install token ─────────────────────────────────────────────── */
function newHookId() {
  return crypto.randomBytes(24).toString("base64url");
}
function hookUrl(req, id) {
  const host = req.headers["x-forwarded-host"] || req.headers.host || "cantowork.vercel.app";
  return `https://${host}/api/hooks/${id}`;
}

async function owned(owner) {
  return (await db("GET", "automation_hooks", {
    query: [["owner", `eq.${owner}`], ["select", "id,kind,label,composio_trigger_id,active,created_at"], ["limit", 200]],
  })) || [];
}

async function createHook(req, res, owner, body) {
  const kind = String(body.kind || "webhook");
  if (!["webhook", "form", "stripe"].includes(kind)) return fail(res, 400, "kind must be webhook, form or stripe.");
  if ((await owned(owner)).length >= HOOKS_PER_OWNER) return fail(res, 429, "Too many event hooks. Remove some first.");
  const secret = String(body.secret || "").trim();
  if (kind === "stripe" && secret && !/^whsec_[A-Za-z0-9]+$/.test(secret)) return fail(res, 400, "A Stripe signing secret starts with whsec_.");
  const redirect = String(body.redirect_url || "").trim();
  const id = newHookId();
  await db("POST", "automation_hooks", { prefer: "return=minimal", body: {
    id, owner, kind, label: String(body.label || "").slice(0, 80), secret: secret || null,
    redirect_url: /^https:\/\/\S+$/.test(redirect) ? redirect.slice(0, 300) : null,
  } });
  return send(res, 200, { id, url: hookUrl(req, id), kind });
}

async function createTrigger(req, res, installId, profile, owner, body) {
  const slug = String(body.slug || "").toUpperCase();
  if (!/^[A-Z0-9_]{3,80}$/.test(slug)) return fail(res, 400, "slug is required.");
  if (!process.env.COMPOSIO_API_KEY) return fail(res, 503, "The plugin gateway isn't configured.");
  if ((await owned(owner)).length >= HOOKS_PER_OWNER) return fail(res, 429, "Too many event hooks. Remove some first.");
  // the email account it watches: the user's own, or Canto's inbox (a second identity, see core/canto_inbox.py)
  const watchUser = body.identity === "canto" ? userIdFor(installId, `${profile || "local"}--canto-inbox`) : owner;
  const config = body.config && typeof body.config === "object" ? body.config : {};
  const up = await composio("POST", `/trigger_instances/${slug}/upsert`, { user_id: watchUser, trigger_config: config });
  const triggerId = up.data && (up.data.trigger_id || up.data.id);
  if (up.status >= 300 || !triggerId) {
    const msg = (up.data && up.data.error && (up.data.error.message || up.data.error)) || `Composio said ${up.status}`;
    return fail(res, up.status === 404 ? 404 : 400, String(msg).slice(0, 300));
  }
  const id = newHookId();
  await db("POST", "automation_hooks", { prefer: "return=minimal", body: {
    id, owner, kind: "composio", label: String(body.label || slug).slice(0, 80), composio_trigger_id: triggerId,
  } });
  return send(res, 200, { id, trigger_id: triggerId, kind: "composio" });
}

async function deleteHook(res, owner, id) {
  const rows = await db("GET", "automation_hooks", {
    query: [["id", `eq.${id}`], ["owner", `eq.${owner}`], ["select", "id,composio_trigger_id"]],
  });
  const hook = rows && rows[0];
  if (!hook) return fail(res, 404, "No such hook.");
  if (hook.composio_trigger_id && process.env.COMPOSIO_API_KEY) {
    // the same trigger may back another hook of this owner; only remove it when it's the last one
    const others = await db("GET", "automation_hooks", {
      query: [["composio_trigger_id", `eq.${hook.composio_trigger_id}`], ["id", `neq.${id}`], ["select", "id"]],
    });
    if (!(others || []).length) await composio("DELETE", `/trigger_instances/manage/${hook.composio_trigger_id}`);
  }
  await db("DELETE", "automation_hooks", { query: [["id", `eq.${id}`], ["owner", `eq.${owner}`]], prefer: "return=minimal" });
  return send(res, 200, { ok: true });
}

async function pull(res, owner, q) {
  const after = Math.max(0, Number(q.after) || 0);
  const rows = await db("GET", "automation_events", {
    query: [["owner", `eq.${owner}`], ["id", `gt.${after}`], ["select", "id,hook_id,source,payload,received_at"],
      ["order", "id.asc"], ["limit", 100]],
  });
  return send(res, 200, { events: rows || [] });
}

/* ── handler ────────────────────────────────────────────────────────────── */
module.exports = async (req, res) => {
  const q = req.query || {};
  const path = String(q.__path || "").replace(/^\/+|\/+$/g, "");
  const seg = path.split("/").filter(Boolean);
  try {
    if (q.__hook) return await hookIn(req, res, String(q.__hook));
    if (req.method === "POST" && path === "composio") return await composioIn(req, res);

    if (!process.env.PLUGINS_TOKEN_SECRET) return fail(res, 503, "The event gateway isn't configured.");
    const installId = gate.verifyToken(req.headers.authorization);
    if (!installId) return fail(res, 401, "Missing or invalid CantoWork install token.");
    const profile = req.headers["x-cw-profile"];
    const owner = userIdFor(installId, profile);

    let body = {};
    if (req.method === "POST") {
      body = parseBody(await rawBody(req), "application/json");
      if (!body || typeof body !== "object") body = {};
    }
    if (req.method === "GET" && path === "pull") return await pull(res, owner, q);
    if (req.method === "GET" && path === "hooks") return send(res, 200, { hooks: await owned(owner) });
    if (req.method === "POST" && path === "hooks") return await createHook(req, res, owner, body);
    if (req.method === "POST" && path === "triggers") return await createTrigger(req, res, installId, profile, owner, body);
    if (req.method === "DELETE" && seg[0] === "hooks" && /^[A-Za-z0-9_-]{20,64}$/.test(seg[1] || "")) {
      return await deleteHook(res, owner, seg[1]);
    }
    return fail(res, 404, "Unknown events route.");
  } catch (e) {
    if (e && e.code === 413) return fail(res, 413, "That event is too big (64 KB max).");
    if (e && e.code === 503) return fail(res, 503, "The event store isn't configured yet.");
    return fail(res, 502, "The event gateway hit a problem storing that.");
  }
};

module.exports.config = { api: { bodyParser: false } };
module.exports._test = { stripeOk, composioOk, trim, userIdFor, KINDS };
