/*
 * CantoWork — the person's own keys for the cloud runner (Edge Function "cloud-runner-keys").
 *
 * Called by the desktop app with the signed-in person's Supabase session:
 *   GET    /   → { configured, ai_provider, ai_model, has_search }
 *   POST   /   { ai_provider, ai_key, ai_model?, search_key? } → checks the keys work, encrypts, stores
 *   DELETE /   → forgets the keys and pauses the person's cloud automations
 *
 * Keys are checked against the provider before they're stored, encrypted with
 * AES-GCM (see ../_shared/runner_keys.ts), and never sent back out.
 */
import { createClient } from "jsr:@supabase/supabase-js@2";
import { PROVIDERS, seal } from "../_shared/runner_keys.ts";

const db = createClient(Deno.env.get("SUPABASE_URL")!, Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!, {
  auth: { persistSession: false },
});
const json = (status: number, body: unknown) =>
  new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json", "Cache-Control": "no-store" } });

async function userId(req: Request): Promise<string | null> {
  const jwt = (req.headers.get("authorization") || "").replace(/^Bearer\s+/i, "");
  if (!jwt) return null;
  const { data } = await db.auth.getUser(jwt);
  return data?.user?.id || null;
}

async function checkAi(provider: string, key: string): Promise<string> {
  const p = PROVIDERS[provider];
  const r = await fetch(p.models, { headers: { Authorization: `Bearer ${key}` }, signal: AbortSignal.timeout(15_000) })
    .catch(() => null);
  if (!r) return "Couldn't reach the AI provider to check the key. Try again.";
  if (r.status === 401 || r.status === 403) return "The AI provider rejected that key.";
  if (!r.ok) return `The AI provider answered with an error (${r.status}).`;
  return "";
}

async function checkSearch(key: string): Promise<string> {
  const r = await fetch("https://api.tavily.com/search", {
    method: "POST", headers: { Authorization: `Bearer ${key}`, "Content-Type": "application/json" },
    body: JSON.stringify({ query: "test", max_results: 1 }), signal: AbortSignal.timeout(15_000),
  }).catch(() => null);
  if (!r) return "Couldn't reach Tavily to check the search key. Try again.";
  if (r.status === 401 || r.status === 403) return "Tavily rejected that search key.";
  if (!r.ok) return `Tavily answered with an error (${r.status}).`;
  return "";
}

Deno.serve(async (req) => {
  const uid = await userId(req);
  if (!uid) return json(401, { error: "Sign in to your CantoWork account first." });

  if (req.method === "GET") {
    const { data } = await db.from("cloud_runner_keys").select("ai_provider, ai_model, search_key_enc, updated_at")
      .eq("user_id", uid).maybeSingle();
    return json(200, data ? { configured: true, ai_provider: data.ai_provider, ai_model: data.ai_model,
      has_search: !!data.search_key_enc, updated_at: data.updated_at } : { configured: false });
  }

  if (req.method === "DELETE") {
    await db.from("cloud_runner_keys").delete().eq("user_id", uid);
    await db.from("cloud_automations").update({ paused: true, last_delivery: "paused: cloud runner turned off" })
      .eq("user_id", uid);
    return json(200, { ok: true });
  }

  if (req.method !== "POST") return json(405, { error: "method not allowed" });
  let body: Record<string, unknown>;
  try { body = await req.json(); } catch { return json(400, { error: "bad request" }); }
  const provider = String(body.ai_provider || "");
  const aiKey = String(body.ai_key || "").trim();
  const searchKey = String(body.search_key || "").trim();
  const model = String(body.ai_model || "").trim().slice(0, 120);
  if (!PROVIDERS[provider]) return json(400, { error: "Pick OpenRouter, Google Gemini, Groq or Z.ai for the cloud." });
  if (!aiKey || aiKey.length > 400) return json(400, { error: "Add your AI key." });
  if (searchKey.length > 400) return json(400, { error: "That search key is too long." });

  const [aiErr, searchErr] = await Promise.all([checkAi(provider, aiKey), searchKey ? checkSearch(searchKey) : ""]);
  if (aiErr || searchErr) return json(400, { error: aiErr || searchErr });

  const row: Record<string, unknown> = {
    user_id: uid, ai_provider: provider, ai_model: model, ai_key_enc: await seal(aiKey, uid),
    updated_at: new Date().toISOString(),
  };
  if (searchKey) row.search_key_enc = await seal(searchKey, uid);
  else if (body.clear_search) row.search_key_enc = null;
  const { error } = await db.from("cloud_runner_keys").upsert(row);
  if (error) return json(500, { error: "Couldn't save the keys. Try again." });
  // tasks paused because the runner had no keys can run again
  await db.from("cloud_automations").update({ paused: false, last_delivery: "" })
    .eq("user_id", uid).in("last_delivery", ["paused: finish cloud set-up in the app", "paused: cloud runner turned off"]);
  return json(200, { ok: true });
});
