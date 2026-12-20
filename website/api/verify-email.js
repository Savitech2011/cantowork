/*
 * CantoWork — email verification gateway (Vercel serverless function)
 *
 * Canto Prospector checks whether a prospect's mailbox exists before any
 * email is sent to it. The verification service key (ZEROBOUNCE_API_KEY) is
 * held only here as an encrypted Vercel env var — never in the desktop app,
 * its installer or .env.
 *
 *   POST /api/verify-email   { email }   Authorization: Bearer <install token>
 *   → { email, reach: "verified" | "accept_all" | "bad" | "unknown", note }
 *
 * Install tokens are the same signed tokens the Plugins gateway issues
 * (POST /api/composio/register, HMAC with PLUGINS_TOKEN_SECRET). Each install
 * gets a daily allowance, and there is a cap for everyone together, so no one
 * can drain the shared credits. Counts live in Supabase (see _gate.js).
 */
"use strict";

const gate = require("./_gate");
const { verifyToken } = gate;

const DAILY_PER_INSTALL = Number(process.env.VERIFY_DAILY_PER_INSTALL || 60);   // checks per install per day
const DAILY_TOTAL = Number(process.env.VERIFY_DAILY_TOTAL || 300);              // all installs together
const EMAIL_RE = /^[A-Za-z0-9._%+\-]{1,64}@[A-Za-z0-9.\-]{1,190}\.[A-Za-z]{2,24}$/;

function send(res, status, body) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify(body));
}
const fail = (res, status, message) => send(res, status, { error: { message, status } });

/* ZeroBounce status → Prospector reach. Only the verdict leaves this
   function; ZeroBounce's other fields (names, location…) are dropped. */
const REACH = {
  valid: ["verified", "mailbox confirmed"],
  "catch-all": ["accept_all", "domain accepts every address, can't confirm the mailbox"],
  invalid: ["bad", "mailbox doesn't exist"],
  spamtrap: ["bad", "spam trap"],
  abuse: ["bad", "known complainer address"],
  do_not_mail: ["bad", "do-not-mail address"],
};

module.exports = async (req, res) => {
  if (!process.env.ZEROBOUNCE_API_KEY || !process.env.PLUGINS_TOKEN_SECRET) {
    return fail(res, 503, "Email verification isn't configured.");
  }
  if (req.method !== "POST") return fail(res, 405, "Use POST.");
  const installId = verifyToken(req.headers.authorization);
  if (!installId) return fail(res, 401, "Missing or invalid install token.");

  let body = req.body;
  if (typeof body === "string") { try { body = JSON.parse(body); } catch { body = {}; } }
  const email = String((body && body.email) || "").trim().toLowerCase();
  if (!EMAIL_RE.test(email)) return fail(res, 400, "Send one valid email address.");
  if (!(await gate.allow(`verify:${installId}`, DAILY_PER_INSTALL)) ||
      !(await gate.allow("verify:all", DAILY_TOTAL))) {
    return fail(res, 429, "Daily verification allowance used up. Try again tomorrow.");
  }

  try {
    const url = new URL("https://api.zerobounce.net/v2/validate");
    url.searchParams.set("api_key", process.env.ZEROBOUNCE_API_KEY);
    url.searchParams.set("email", email);
    const r = await fetch(url, { method: "GET" });
    const data = await r.json().catch(() => ({}));
    if (!r.ok || data.error) {
      return send(res, 200, { email, reach: "unknown", note: "verification service unavailable" });
    }
    const status = String(data.status || "").toLowerCase();
    const [reach, note] = REACH[status] || ["unknown", `not confirmed (${status || "no answer"})`];
    return send(res, 200, { email, reach, note });
  } catch (e) {
    return send(res, 200, { email, reach: "unknown", note: "verification service unreachable" });
  }
};
