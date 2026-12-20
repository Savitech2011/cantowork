/*
 * CantoWork — shared gateway helpers (not a route: Vercel skips files that
 * start with "_" when it builds functions, but they can still be required).
 *
 *   • install tokens   v1.<24 hex install id>.<HMAC>, signed with PLUGINS_TOKEN_SECRET
 *   • who is asking    a Supabase access token → the signed-in user's id
 *   • daily allowances counted in Supabase (public.gateway_bump), so every
 *                      server instance shares one count; falls back to this
 *                      instance's memory if the store isn't configured
 */
"use strict";

const crypto = require("crypto");

const TOKEN_VERSION = "v1";
// Public project values (the same ones the website ships); env vars override.
const SUPABASE_URL = process.env.SUPABASE_URL || "https://fcuouwgtblhgmrxngbha.supabase.co";
const SUPABASE_ANON_KEY = process.env.SUPABASE_ANON_KEY ||
  "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImZjdW91d2d0YmxoZ21yeG5nYmhhIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTI1OTU1OTQsImV4cCI6MjEwODE3MTU5NH0.eRxn3RZYVM9kXpbbLcHRBH89BtdnUnR5rWjWU3s39H4";

/* ── install tokens ─────────────────────────────────────────────────────── */
function hmac(text) {
  return crypto.createHmac("sha256", process.env.PLUGINS_TOKEN_SECRET).update(text).digest("base64url");
}
function tokenFor(installId) {
  return `${TOKEN_VERSION}.${installId}.${hmac(installId)}`;
}
/* A signed-in account always gets the same install id, so asking again
   gives the same token (and the same allowance) instead of a fresh one. */
function installIdForUser(userId) {
  return crypto.createHmac("sha256", process.env.PLUGINS_TOKEN_SECRET)
    .update(`user:${userId}`).digest("hex").slice(0, 24);
}
function randomInstallId() {
  return crypto.randomBytes(12).toString("hex");
}
function verifyToken(header) {
  const m = /^Bearer\s+(\S+)$/.exec(header || "");
  if (!m) return null;
  const parts = m[1].split(".");
  if (parts.length !== 3 || parts[0] !== TOKEN_VERSION || !/^[0-9a-f]{24}$/.test(parts[1])) return null;
  const expected = Buffer.from(hmac(parts[1]));
  const given = Buffer.from(parts[2]);
  if (expected.length !== given.length || !crypto.timingSafeEqual(expected, given)) return null;
  return parts[1];
}

/* ── who is asking ──────────────────────────────────────────────────────── */
/* Returns the Supabase user id for a "Bearer <access token>" header, or null. */
async function signedInUser(header) {
  const m = /^Bearer\s+(eyJ[\w-]+\.[\w-]+\.[\w-]+)$/.exec(header || "");
  if (!m) return null;
  try {
    const r = await fetch(`${SUPABASE_URL}/auth/v1/user`, {
      headers: { apikey: SUPABASE_ANON_KEY, Authorization: `Bearer ${m[1]}` },
    });
    if (!r.ok) return null;
    const u = await r.json();
    return typeof u.id === "string" && u.id ? u.id : null;
  } catch {
    return null;
  }
}

function clientIp(req) {
  const h = req.headers || {};
  const raw = h["x-vercel-forwarded-for"] || h["x-real-ip"] || h["x-forwarded-for"] || "";
  return String(raw).split(",")[0].trim() || "unknown";
}

/* ── daily allowances ───────────────────────────────────────────────────── */
const memory = new Map();
function bumpInMemory(bucket, limit) {
  const key = `${new Date().toISOString().slice(0, 10)}:${bucket}`;
  if (memory.size > 20000) memory.clear();
  const n = (memory.get(key) || 0) + 1;
  memory.set(key, n);
  return n <= limit;
}

/* Count one use of `bucket` today; true while it's within `limit`. */
async function allow(bucket, limit) {
  // New-style secret key (sb_secret_…) or the legacy service_role key.
  const key = process.env.SUPABASE_SECRET_KEY || process.env.SUPABASE_SERVICE_ROLE_KEY;
  if (!key) return bumpInMemory(bucket, limit);
  // Only the legacy key is a JWT that also goes in Authorization; new keys go in apikey alone.
  const headers = { apikey: key, "Content-Type": "application/json" };
  if (key.startsWith("eyJ")) headers.Authorization = `Bearer ${key}`;
  try {
    const r = await fetch(`${SUPABASE_URL}/rest/v1/rpc/gateway_bump`, {
      method: "POST",
      headers,
      body: JSON.stringify({ p_bucket: String(bucket).slice(0, 120), p_limit: limit }),
    });
    if (!r.ok) return bumpInMemory(bucket, limit);
    return (await r.json()) === true;
  } catch {
    return bumpInMemory(bucket, limit);
  }
}

module.exports = {
  tokenFor, installIdForUser, randomInstallId, verifyToken,
  signedInUser, clientIp, allow,
};
