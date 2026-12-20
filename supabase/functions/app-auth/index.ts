/*
 * CantoWork — account gateway (Supabase Edge Function "app-auth")
 *
 * The website signs people in with Supabase Auth; this function carries that
 * sign-in over to the desktop app and stores the onboarding survey.
 *
 *   GET  /status       Bearer <user jwt>         → { onboarded, profile }
 *   POST /onboarding   Bearer <user jwt>  {...}   → { ok }
 *   POST /handoff      Bearer <user jwt>  { state?, challenge? } → { code, expires_in }
 *   POST /redeem       { code, state?, verifier?, app_version?, os? } → session
 *   POST /delete       Bearer <user jwt>  { confirm: email } → { ok }  (deletes the account)
 *
 * Hand-off codes are random, single-use, stored only as a SHA-256 hash and
 * expire after two minutes. When the app started the sign-in it sent a PKCE
 * challenge, and /redeem then also needs the matching verifier, which never
 * leaves the user's computer. /redeem mints a fresh session for the app
 * (admin magic-link token, verified server-side) so the browser and the app
 * never share a refresh token.
 */
import { createClient } from "npm:@supabase/supabase-js@2.45.4";

const SUPABASE_URL = Deno.env.get("SUPABASE_URL")!;
const SERVICE_KEY = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
const ANON_KEY = Deno.env.get("SUPABASE_ANON_KEY")!;
const opts = { auth: { persistSession: false, autoRefreshToken: false } };
const admin = createClient(SUPABASE_URL, SERVICE_KEY, opts);

const HANDOFF_TTL_S = 120;
const ORIGINS = new Set([
  "https://cantowork.vercel.app",
  "http://127.0.0.1:8080",
  "http://localhost:8080",
]);

// Survey answers are stored only when they are one of these values.
const CHOICES = {
  role: ["founder", "freelancer", "marketing", "sales", "developer", "designer", "creator", "operations", "student", "other"],
  team_size: ["solo", "2-10", "11-50", "51-200", "200+"],
  industry: ["agency", "saas", "ecommerce", "consulting", "education", "finance", "healthcare", "real-estate", "media", "other"],
  use_cases: ["clients", "content", "coding", "research", "automations", "business", "documents", "music", "other"],
  heard_from: ["youtube", "tiktok", "instagram", "x", "reddit", "linkedin", "friend", "search", "newsletter", "other"],
  current_tools: ["chatgpt", "claude", "gemini", "copilot", "zapier", "make", "canva", "notion", "hubspot", "none", "other"],
  budget_band: ["free", "under-10", "10-30", "30-100", "100+"],
};

function cors(req: Request): Record<string, string> {
  const origin = req.headers.get("origin") || "";
  return ORIGINS.has(origin)
    ? {
      "Access-Control-Allow-Origin": origin,
      "Access-Control-Allow-Headers": "authorization, content-type, apikey, x-client-info",
      "Access-Control-Allow-Methods": "GET, POST, OPTIONS",
      "Vary": "Origin",
    }
    : {};
}
function json(req: Request, status: number, body: unknown) {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", "Cache-Control": "no-store", ...cors(req) },
  });
}
const fail = (req: Request, status: number, error: string) => json(req, status, { error });

const b64url = (bytes: Uint8Array) =>
  btoa(String.fromCharCode(...bytes)).replace(/\+/g, "-").replace(/\//g, "_").replace(/=+$/, "");
async function sha256(text: string): Promise<Uint8Array> {
  return new Uint8Array(await crypto.subtle.digest("SHA-256", new TextEncoder().encode(text)));
}
const hex = (bytes: Uint8Array) => Array.from(bytes, (b) => b.toString(16).padStart(2, "0")).join("");
const clip = (v: unknown, n: number) => (typeof v === "string" ? v.trim().slice(0, n) : "");
const pick = (v: unknown, allowed: string[]) => (typeof v === "string" && allowed.includes(v) ? v : null);
const pickMany = (v: unknown, allowed: string[]) =>
  Array.isArray(v) ? [...new Set(v.filter((x) => typeof x === "string" && allowed.includes(x)))] : [];

async function userFrom(req: Request) {
  const m = /^Bearer\s+(\S+)$/.exec(req.headers.get("authorization") || "");
  if (!m) return null;
  const { data, error } = await admin.auth.getUser(m[1]);
  return error ? null : data.user;
}
async function body(req: Request): Promise<Record<string, unknown>> {
  try {
    const b = await req.json();
    return b && typeof b === "object" ? b : {};
  } catch {
    return {};
  }
}
async function logEvent(user_id: string, event: string, meta: Record<string, unknown> = {}) {
  await admin.from("signup_events").insert({ user_id, event, meta });
}

/* ── routes ─────────────────────────────────────────────────────────────── */
async function status(req: Request) {
  const user = await userFrom(req);
  if (!user) return fail(req, 401, "not_signed_in");
  const { data: profile } = await admin.from("profiles").select("full_name, email, onboarded_at").eq("id", user.id).maybeSingle();
  return json(req, 200, { onboarded: !!profile?.onboarded_at, profile });
}

async function onboarding(req: Request) {
  const user = await userFrom(req);
  if (!user) return fail(req, 401, "not_signed_in");
  const b = await body(req);
  const first_name = clip(b.first_name, 60);
  const answers = {
    user_id: user.id,
    first_name: first_name || null,
    role: pick(b.role, CHOICES.role),
    team_size: pick(b.team_size, CHOICES.team_size),
    industry: pick(b.industry, CHOICES.industry),
    use_cases: pickMany(b.use_cases, CHOICES.use_cases),
    heard_from: pick(b.heard_from, CHOICES.heard_from),
    referral_code: clip(b.referral_code, 40) || null,
    current_tools: pickMany(b.current_tools, CHOICES.current_tools),
    budget_band: pick(b.budget_band, CHOICES.budget_band),
    marketing_opt_in: b.marketing_opt_in === true,
    completed_at: new Date().toISOString(),
  };
  const { error } = await admin.from("onboarding_responses").upsert(answers);
  if (error) return fail(req, 500, "save_failed");

  const utm: Record<string, string> = {};
  if (b.utm && typeof b.utm === "object") {
    for (const k of ["source", "medium", "campaign", "term", "content", "ref"]) {
      const v = clip((b.utm as Record<string, unknown>)[k], 100);
      if (v) utm[k] = v;
    }
  }
  const country = clip(b.country, 2).toUpperCase();
  const patch: Record<string, unknown> = {
    onboarded_at: new Date().toISOString(),
    marketing_opt_in: answers.marketing_opt_in,
    os: clip(b.os, 40) || null,
    utm,
  };
  if (/^[A-Z]{2}$/.test(country)) patch.country = country;
  const { data: prof } = await admin.from("profiles").select("full_name").eq("id", user.id).maybeSingle();
  if (first_name && !prof?.full_name) patch.full_name = first_name;
  await admin.from("profiles").update(patch).eq("id", user.id);
  await logEvent(user.id, "onboarded");
  return json(req, 200, { ok: true });
}

async function handoff(req: Request) {
  const user = await userFrom(req);
  if (!user) return fail(req, 401, "not_signed_in");
  const b = await body(req);
  const state = typeof b.state === "string" && /^[A-Za-z0-9_-]{16,128}$/.test(b.state) ? b.state : null;
  const challenge = typeof b.challenge === "string" && /^[A-Za-z0-9_-]{43}$/.test(b.challenge) ? b.challenge : null;
  if ((state && !challenge) || (challenge && !state)) return fail(req, 400, "bad_request");

  const code = b64url(crypto.getRandomValues(new Uint8Array(32)));
  const now = Date.now();
  await admin.from("app_handoffs").delete().eq("user_id", user.id).lt("expires_at", new Date(now).toISOString());
  const { error } = await admin.from("app_handoffs").insert({
    code_hash: hex(await sha256(code)),
    user_id: user.id,
    state,
    challenge,
    expires_at: new Date(now + HANDOFF_TTL_S * 1000).toISOString(),
  });
  if (error) return fail(req, 500, "handoff_failed");
  return json(req, 200, { code, expires_in: HANDOFF_TTL_S });
}

async function redeem(req: Request) {
  const b = await body(req);
  const code = typeof b.code === "string" && /^[A-Za-z0-9_-]{43}$/.test(b.code) ? b.code : "";
  if (!code) return fail(req, 400, "invalid_code");
  const now = new Date().toISOString();
  // Atomic claim: only the first redeem of an unexpired code gets a row back.
  const { data: row } = await admin.from("app_handoffs")
    .update({ used_at: now })
    .eq("code_hash", hex(await sha256(code)))
    .is("used_at", null)
    .gt("expires_at", now)
    .select("user_id, state, challenge")
    .maybeSingle();
  if (!row) return fail(req, 400, "invalid_or_expired");
  if (row.challenge) {
    const verifier = typeof b.verifier === "string" ? b.verifier : "";
    if (b.state !== row.state || !verifier || b64url(await sha256(verifier)) !== row.challenge) {
      return fail(req, 400, "verifier_mismatch");
    }
  }

  const { data: u, error: uErr } = await admin.auth.admin.getUserById(row.user_id);
  if (uErr || !u.user?.email) return fail(req, 400, "account_unavailable");
  const { data: link, error: lErr } = await admin.auth.admin.generateLink({ type: "magiclink", email: u.user.email });
  if (lErr || !link.properties?.hashed_token) return fail(req, 500, "session_failed");
  const anon = createClient(SUPABASE_URL, ANON_KEY, opts);
  const { data: s, error: vErr } = await anon.auth.verifyOtp({ token_hash: link.properties.hashed_token, type: "magiclink" });
  if (vErr || !s.session) return fail(req, 500, "session_failed");

  await admin.from("profiles").update({
    last_app_login_at: now,
    app_version: clip(b.app_version, 20) || null,
  }).eq("id", row.user_id);
  await logEvent(row.user_id, "app_login", { os: clip(b.os, 40) });
  // show this session as the desktop app on the account page
  try {
    const claims = JSON.parse(atob(s.session.access_token.split(".")[1].replace(/-/g, "+").replace(/_/g, "/")));
    if (claims.session_id) {
      await admin.from("session_meta").upsert({
        session_id: claims.session_id, user_id: row.user_id,
        client: `Desktop app${clip(b.os, 30) ? " · " + clip(b.os, 30) : ""}`,
        // the session itself was created from this server, so keep the app's own IP
        ip: clip((req.headers.get("x-forwarded-for") || "").split(",")[0], 45) || null,
      });
    }
  } catch (e) {
    console.warn("session tag", e);
  }

  const meta = u.user.user_metadata || {};
  const { data: prof } = await admin.from("profiles").select("full_name, avatar_url").eq("id", row.user_id).maybeSingle();
  return json(req, 200, {
    access_token: s.session.access_token,
    refresh_token: s.session.refresh_token,
    expires_at: s.session.expires_at,
    user: {
      id: u.user.id,
      email: u.user.email,
      name: prof?.full_name || meta.full_name || meta.name || "",
      avatar_url: prof?.avatar_url || meta.avatar_url || "",
      provider: u.user.app_metadata?.provider || "email",
    },
  });
}

async function deleteAccount(req: Request) {
  const user = await userFrom(req);
  if (!user) return fail(req, 401, "not_signed_in");
  const b = await body(req);
  if (typeof b.confirm !== "string" || b.confirm.trim().toLowerCase() !== (user.email || "").toLowerCase()) {
    return fail(req, 400, "confirm_mismatch");
  }
  const { error } = await admin.auth.admin.deleteUser(user.id);   // profile, answers, events cascade
  if (error) return fail(req, 500, "delete_failed");
  return json(req, 200, { ok: true });
}

Deno.serve(async (req: Request) => {
  if (req.method === "OPTIONS") return new Response(null, { status: 204, headers: cors(req) });
  const route = new URL(req.url).pathname.split("/").filter(Boolean).pop();
  try {
    if (route === "status" && req.method === "GET") return await status(req);
    if (req.method !== "POST") return fail(req, 405, "method_not_allowed");
    if (route === "onboarding") return await onboarding(req);
    if (route === "handoff") return await handoff(req);
    if (route === "redeem") return await redeem(req);
    if (route === "delete") return await deleteAccount(req);
    return fail(req, 404, "not_found");
  } catch (e) {
    console.error(route, e);
    return fail(req, 500, "server_error");
  }
});
