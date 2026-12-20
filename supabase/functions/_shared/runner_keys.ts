/*
 * Encrypting the keys people give the cloud runner (AES-GCM, 256-bit).
 * The key comes from the RUNNER_KEYS_SECRET function secret, or else from the
 * 'runner_keys_secret' Vault secret (read through a service-role-only RPC); the user's id is the
 * additional data, so a value only decrypts for the person it was saved for.
 * Stored as base64(iv ‖ ciphertext).
 */
const enc = new TextEncoder();
let cached: CryptoKey | null = null;

async function key(): Promise<CryptoKey> {
  if (cached) return cached;
  let secret = Deno.env.get("RUNNER_KEYS_SECRET") || "";
  if (!secret) {
    const url = Deno.env.get("SUPABASE_URL")!, sr = Deno.env.get("SUPABASE_SERVICE_ROLE_KEY")!;
    const r = await fetch(`${url}/rest/v1/rpc/runner_keys_secret`, {
      method: "POST", headers: { apikey: sr, Authorization: `Bearer ${sr}`, "Content-Type": "application/json" }, body: "{}",
    });
    if (r.ok) secret = String(await r.json() || "");
  }
  if (!secret || secret.length < 32) throw new Error("The cloud runner's encryption secret is missing (RUNNER_KEYS_SECRET or Vault 'runner_keys_secret')");
  const raw = await crypto.subtle.digest("SHA-256", enc.encode(secret));
  cached = await crypto.subtle.importKey("raw", raw, "AES-GCM", false, ["encrypt", "decrypt"]);
  return cached;
}

const b64 = (b: Uint8Array) => btoa(String.fromCharCode(...b));
const unb64 = (s: string) => Uint8Array.from(atob(s), (c) => c.charCodeAt(0));

export async function seal(plain: string, userId: string): Promise<string> {
  const iv = crypto.getRandomValues(new Uint8Array(12));
  const ct = new Uint8Array(await crypto.subtle.encrypt({ name: "AES-GCM", iv, additionalData: enc.encode(userId) },
    await key(), enc.encode(plain)));
  const out = new Uint8Array(iv.length + ct.length);
  out.set(iv); out.set(ct, iv.length);
  return b64(out);
}

export async function open(sealed: string, userId: string): Promise<string> {
  const all = unb64(sealed);
  const pt = await crypto.subtle.decrypt({ name: "AES-GCM", iv: all.slice(0, 12), additionalData: enc.encode(userId) },
    await key(), all.slice(12));
  return new TextDecoder().decode(pt);
}

/* The AI providers the cloud runner can use: OpenAI-compatible chat endpoints. */
export const PROVIDERS: Record<string, { url: string; model: string; models: string }> = {
  openrouter: { url: "https://openrouter.ai/api/v1/chat/completions", model: "openrouter/free",
    models: "https://openrouter.ai/api/v1/key" },
  google_gemini: { url: "https://generativelanguage.googleapis.com/v1beta/openai/chat/completions",
    model: "gemini-2.5-flash", models: "https://generativelanguage.googleapis.com/v1beta/openai/models" },
  groq: { url: "https://api.groq.com/openai/v1/chat/completions", model: "llama-3.3-70b-versatile",
    models: "https://api.groq.com/openai/v1/models" },
  zai: { url: "https://api.z.ai/api/paas/v4/chat/completions", model: "glm-4.7-flash",
    models: "https://api.z.ai/api/paas/v4/models" },
};
