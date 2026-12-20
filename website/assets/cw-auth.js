/* CantoWork — shared account client for the website (signin.html, account.html).
   Accounts live in Supabase Auth; app-auth is our Edge Function. */
import { createClient } from "https://cdn.jsdelivr.net/npm/@supabase/supabase-js@2.45.4/+esm";

export const SUPABASE_URL = "https://fcuouwgtblhgmrxngbha.supabase.co";
// Public (anon) key: safe in the browser, row-level security does the guarding.
export const SUPABASE_ANON_KEY = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJpc3MiOiJzdXBhYmFzZSIsInJlZiI6ImZjdW91d2d0YmxoZ21yeG5nYmhhIiwicm9sZSI6ImFub24iLCJpYXQiOjE3OTI1OTU1OTQsImV4cCI6MjEwODE3MTU5NH0.eRxn3RZYVM9kXpbbLcHRBH89BtdnUnR5rWjWU3s39H4";
export const FN = `${SUPABASE_URL}/functions/v1/app-auth`;
export const APP_SCHEME = "cantowork://auth";

export const sb = createClient(SUPABASE_URL, SUPABASE_ANON_KEY, {
  auth: { flowType: "pkce", detectSessionInUrl: true, persistSession: true, storageKey: "cw-auth" },
});

/** Call the app-auth function as the signed-in user. Throws Error(code). */
export async function fn(path, { method = "GET", body } = {}) {
  const { data } = await sb.auth.getSession();
  const token = data.session?.access_token;
  const r = await fetch(`${FN}/${path}`, {
    method,
    headers: { "Content-Type": "application/json", apikey: SUPABASE_ANON_KEY, ...(token ? { Authorization: `Bearer ${token}` } : {}) },
    body: body ? JSON.stringify(body) : undefined,
  });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `HTTP ${r.status}`);
  return j;
}

/** {country, region, city} from Vercel, or {} (local preview, offline). */
export async function geo() {
  try {
    const ctl = new AbortController(); setTimeout(() => ctl.abort(), 1500);
    const r = await fetch("/api/geo", { signal: ctl.signal });
    return r.ok ? await r.json() : {};
  } catch { return {}; }
}

export function osName() {
  const p = (navigator.userAgentData?.platform || navigator.platform || "").toLowerCase(), ua = navigator.userAgent;
  if (/android/i.test(ua)) return "Android";
  if (/iphone|ipad|ipod/i.test(ua)) return "iOS";
  if (p.includes("win")) return "Windows";
  if (p.includes("mac")) return "macOS";
  if (p.includes("linux")) return "Linux";
  return "Other";
}

export function browserName() {
  const ua = navigator.userAgent;
  if (/Edg\//.test(ua)) return "Edge";
  if (/OPR\//.test(ua)) return "Opera";
  if (/Firefox\//.test(ua)) return "Firefox";
  if (/Chrome\//.test(ua)) return "Chrome";
  if (/Safari\//.test(ua)) return "Safari";
  return "Browser";
}

/** Label this browser's session for the account page's sessions list. */
export async function tagSession() {
  const g = await geo();
  let country = g.country || "";
  try { if (country) country = new Intl.DisplayNames(["en"], { type: "region" }).of(country) || country; } catch { /* old browser */ }
  const location = [g.city, country].filter(Boolean).join(", ") || null;
  try { await sb.rpc("tag_my_session", { p_client: `Web · ${browserName()} on ${osName()}`, p_location: location }); }
  catch { /* the list just shows "Web" */ }
}

export const escapeHtml = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
