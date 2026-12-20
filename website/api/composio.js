/*
 * CantoWork — Plugins gateway (Vercel serverless function)
 *
 * The desktop app never holds the Composio API key. Every install talks to
 * this gateway instead, which:
 *   • keeps COMPOSIO_API_KEY server-side (Vercel encrypted env var)
 *   • hands each install a signed token (HMAC with PLUGINS_TOKEN_SECRET)
 *   • forces every request onto that install's own Composio user id, so one
 *     install can never see or use another install's connected accounts
 *   • only allows the handful of operations the Plugins feature needs
 *
 * Routes (all under /api/composio/…, rewritten here by vercel.json):
 *   POST register                         → { token }   (send a CantoWork sign-in
 *                                           token to get your account's token;
 *                                           without one, a few per network per day)
 *   GET  toolkits | toolkits/categories | toolkits/{slug} | tools
 *   POST connected_accounts/link          { toolkit_slug, callback_url } → hosted sign-in link
 *   GET  connected_accounts               (always filtered to this user)
 *   GET  connected_accounts/{id}          (only if this user owns it)
 *   DELETE connected_accounts/{id}        (only if this user owns it)
 *   POST tools/execute/{tool_slug}        { arguments } (runs as this user)
 *   POST files/upload/request             { toolkit_slug, tool_slug, filename, mimetype, md5 } → presigned upload
 */
"use strict";

const COMPOSIO = "https://backend.composio.dev/api/v3.1";

function send(res, status, body, extraHeaders) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  for (const [k, v] of Object.entries(extraHeaders || {})) res.setHeader(k, v);
  res.end(JSON.stringify(body));
}
const fail = (res, status, message) => send(res, status, { error: { message, status } });

/* ── install tokens (shared with verify-email.js) ───────────────────────── */
const gate = require("./_gate");
const { verifyToken } = gate;

// Daily allowances. Signed-in accounts always get the same token back;
// tokens without a sign-in are capped per network address.
const ANON_REGISTERS_PER_IP = Number(process.env.ANON_REGISTERS_PER_IP || 3);
const ACTIONS_PER_INSTALL = Number(process.env.PLUGIN_ACTIONS_PER_INSTALL || 400);
// Open-source launch: one ceiling for everyone together, so a flood of installs (or one
// abuser with many tokens) can't run up the project's Composio bill. Raise it as the plan allows.
const ACTIONS_GLOBAL_PER_DAY = Number(process.env.PLUGIN_ACTIONS_GLOBAL_PER_DAY || 20000);

async function register(req, res) {
  const userId = await gate.signedInUser(req.headers.authorization);
  if (userId) return send(res, 200, { token: gate.tokenFor(gate.installIdForUser(userId)) });
  if (!(await gate.allow(`register-ip:${gate.clientIp(req)}`, ANON_REGISTERS_PER_IP))) {
    return fail(res, 429, "Too many new installs from this network today. Sign in to CantoWork and try again.");
  }
  return send(res, 200, { token: gate.tokenFor(gate.randomInstallId()) });
}
function userIdFor(installId, profileHeader) {
  const profile = String(profileHeader || "local").toLowerCase().replace(/[^a-z0-9_-]/g, "-").slice(0, 40) || "local";
  return `cantowork-${installId}-${profile}`;
}

/* ── Composio calls ─────────────────────────────────────────────────────── */
async function composio(method, path, { query, body } = {}) {
  const url = new URL(COMPOSIO + path);
  for (const [k, v] of query || []) if (v !== undefined && v !== null && v !== "") url.searchParams.append(k, String(v));
  const r = await fetch(url, {
    method,
    headers: { "x-api-key": process.env.COMPOSIO_API_KEY, ...(body ? { "Content-Type": "application/json" } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const text = await r.text();
  let data = {};
  try { data = text ? JSON.parse(text) : {}; } catch { data = { raw: text.slice(0, 300) }; }
  return { status: r.status, data };
}
const relay = (res, { status, data }, headers) => send(res, status, data, headers);

/* pick only the query params we allow through, as [key, value] pairs */
function pick(query, keys) {
  const out = [];
  for (const k of keys) {
    const v = query[k];
    if (Array.isArray(v)) v.forEach((x) => out.push([k, x]));
    else if (v !== undefined) out.push([k, v]);
  }
  return out;
}

async function owns(userId, accountId) {
  const r = await composio("GET", "/connected_accounts", {
    query: [["user_ids", userId], ["connected_account_ids", accountId], ["limit", 1]],
  });
  return r.status === 200 && (r.data.items || []).some((a) => a.id === accountId);
}

/* The gateway (not the client) decides which auth config a toolkit uses:
   an existing enabled one, preferring Composio-managed OAuth, else a new
   managed one, else a key-based custom one (the hosted page asks the user). */
async function authConfigFor(slug) {
  const list = await composio("GET", "/auth_configs", { query: [["toolkit_slug", slug], ["limit", 50]] });
  if (list.status !== 200) return { error: list };
  const items = (list.data.items || []).filter((a) => (a.status || "ENABLED") === "ENABLED");
  items.sort((a, b) => Number(!!b.is_composio_managed) - Number(!!a.is_composio_managed));
  if (items.length) return { id: items[0].id };

  const tk = await composio("GET", `/toolkits/${encodeURIComponent(slug)}`);
  if (tk.status !== 200) return { error: tk };
  let auth_config;
  if ((tk.data.composio_managed_auth_schemes || []).length) {
    auth_config = { type: "use_composio_managed_auth" };
  } else {
    const modes = (tk.data.auth_config_details || []).map((d) => String(d.mode || "").toUpperCase());
    const scheme = ["API_KEY", "BEARER_TOKEN", "BASIC"].find((s) => modes.includes(s));
    if (!scheme) return { error: { status: 422, data: { error: { message: `${tk.data.name || slug} needs its own developer app before people can connect it.` } } } };
    auth_config = { type: "use_custom_auth", authScheme: scheme };
  }
  const made = await composio("POST", "/auth_configs", { body: { toolkit: { slug }, auth_config } });
  const id = made.data && made.data.auth_config && made.data.auth_config.id;
  if (!id) return { error: made };
  return { id };
}

function localCallback(u) {
  try {
    const url = new URL(u);
    return url.protocol === "http:" && ["localhost", "127.0.0.1"].includes(url.hostname) &&
      url.pathname === "/api/plugins/callback";
  } catch { return false; }
}

/* ── handler ────────────────────────────────────────────────────────────── */
module.exports = async (req, res) => {
  if (!process.env.COMPOSIO_API_KEY || !process.env.PLUGINS_TOKEN_SECRET) {
    return fail(res, 503, "The plugin gateway isn't configured.");
  }
  const path = String((req.query && req.query.__path) || "").replace(/^\/+|\/+$/g, "");
  const seg = path.split("/").filter(Boolean);
  const method = req.method;
  const q = req.query || {};
  let body = req.body;
  if (typeof body === "string") { try { body = JSON.parse(body); } catch { body = {}; } }
  body = body && typeof body === "object" ? body : {};

  try {
    if (method === "POST" && path === "register") return await register(req, res);
    if (method === "GET" && path === "health") {
      return send(res, 200, { ok: true });
    }

    const installId = verifyToken(req.headers.authorization);
    if (!installId) return fail(res, 401, "Missing or invalid CantoWork install token.");
    const userId = userIdFor(installId, req.headers["x-cw-profile"]);

    // actions that spend the shared Composio quota get a daily allowance
    const spends = method !== "GET" && (path === "connected_accounts/link" || seg[0] === "tools" || path === "files/upload/request");
    if (spends && !(await gate.allow(`plugin-actions:${installId}`, ACTIONS_PER_INSTALL))) {
      return fail(res, 429, "Today's plugin allowance is used up. It resets tomorrow.");
    }
    if (spends && !(await gate.allow("plugin-actions:all", ACTIONS_GLOBAL_PER_DAY))) {
      return fail(res, 429, "CantoWork's shared app-connection service is busy today. Try again tomorrow, or add your own " +
        "Composio key in Settings → Set up to use your own allowance.");
    }

    // catalog (shared by everyone — cache at the edge to spare the quota)
    if (method === "GET" && path === "toolkits") {
      return relay(res, await composio("GET", "/toolkits", { query: pick(q, ["limit", "cursor", "sort_by", "category", "search"]) }),
        { "Cache-Control": "public, s-maxage=21600, stale-while-revalidate=86400" });
    }
    if (method === "GET" && path === "toolkits/categories") {
      return relay(res, await composio("GET", "/toolkits/categories"),
        { "Cache-Control": "public, s-maxage=21600, stale-while-revalidate=86400" });
    }
    if (method === "GET" && seg[0] === "toolkits" && seg.length === 2 && /^[a-z0-9_-]+$/i.test(seg[1])) {
      return relay(res, await composio("GET", `/toolkits/${seg[1]}`),
        { "Cache-Control": "public, s-maxage=21600, stale-while-revalidate=86400" });
    }
    if (method === "GET" && path === "tools") {
      return relay(res, await composio("GET", "/tools", { query: pick(q, ["toolkit_slug", "query", "important", "limit", "cursor", "tool_slugs"]) }));
    }

    // hosted sign-in link, always for this install's user
    if (method === "POST" && path === "connected_accounts/link") {
      const slug = String(body.toolkit_slug || "").toLowerCase();
      if (!/^[a-z0-9_-]+$/.test(slug)) return fail(res, 400, "toolkit_slug is required.");
      if (!localCallback(body.callback_url)) return fail(res, 400, "callback_url must point at the local CantoWork app.");
      const ac = await authConfigFor(slug);
      if (ac.error) return relay(res, ac.error);
      return relay(res, await composio("POST", "/connected_accounts/link", {
        body: { auth_config_id: ac.id, user_id: userId, callback_url: body.callback_url },
      }));
    }

    // this user's connections only
    if (method === "GET" && path === "connected_accounts") {
      const query = [["user_ids", userId], ...pick(q, ["statuses", "toolkit_slugs", "limit", "cursor"])];
      return relay(res, await composio("GET", "/connected_accounts", { query }));
    }
    if (seg[0] === "connected_accounts" && seg.length === 2 && /^[A-Za-z0-9_-]+$/.test(seg[1])) {
      if (!(await owns(userId, seg[1]))) return fail(res, 404, "No such connection.");
      if (method === "GET") {
        const r = await composio("GET", `/connected_accounts/${seg[1]}`);
        const a = r.data || {};
        // never hand credentials back to the desktop
        return send(res, r.status, { id: a.id, status: a.status, status_reason: a.status_reason,
          toolkit: a.toolkit, created_at: a.created_at, is_disabled: a.is_disabled });
      }
      if (method === "DELETE") return relay(res, await composio("DELETE", `/connected_accounts/${seg[1]}`));
    }

    // run a tool as this user
    if (method === "POST" && seg[0] === "tools" && seg[1] === "execute" && seg.length === 3 && /^[A-Za-z0-9_-]+$/.test(seg[2])) {
      const args = body.arguments && typeof body.arguments === "object" ? body.arguments : {};
      return relay(res, await composio("POST", `/tools/execute/${seg[2]}`, { body: { user_id: userId, arguments: args } }));
    }

    // presigned slot for a file a tool needs (e.g. "Save to Google Drive" from the chat)
    if (method === "POST" && path === "files/upload/request") {
      const slugOk = (s) => /^[A-Za-z0-9_-]{1,80}$/.test(String(s || ""));
      if (!slugOk(body.toolkit_slug) || !slugOk(body.tool_slug)) return fail(res, 400, "toolkit_slug and tool_slug are required.");
      const filename = String(body.filename || "").slice(0, 200);
      const mimetype = String(body.mimetype || "application/octet-stream").slice(0, 120);
      if (!filename || !/^[a-f0-9]{32}$/.test(String(body.md5 || ""))) return fail(res, 400, "filename and md5 are required.");
      return relay(res, await composio("POST", "/files/upload/request", {
        body: { toolkit_slug: body.toolkit_slug, tool_slug: body.tool_slug, filename, mimetype, md5: body.md5 },
      }));
    }

    return fail(res, 403, "That operation isn't allowed through the CantoWork gateway.");
  } catch (e) {
    return fail(res, 502, "The plugin gateway couldn't reach Composio.");
  }
};
