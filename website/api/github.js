/*
 * CantoWork — GitHub download gateway (Vercel serverless function)
 *
 * "Import from GitHub" on the Skills page reads public repos through GitHub's
 * API, which allows only 60 anonymous requests an hour per network. When a
 * user's network has used that up, the app sends its (at most two) API calls
 * per skill here instead. This function holds a GitHub token server-side
 * (GITHUB_TOKEN, a fine-grained token with read-only access to public
 * repositories) — never in the app — and only passes on the read-only calls
 * a skill download needs:
 *
 *   GET /api/github?path=/repos/{owner}/{repo}
 *   GET /api/github?path=/repos/{owner}/{repo}/git/trees/{ref}?recursive=1
 *   GET /api/github?path=/repos/{owner}/{repo}/contents/{path}?ref={ref}
 *   Authorization: Bearer <install token>   (issued by /api/composio/register)
 *
 * The files themselves come from raw.githubusercontent.com, which has no such
 * limit, so they never pass through here. Each install gets a daily allowance
 * and there is a cap for everyone together, well under GitHub's 5,000 an hour.
 */
"use strict";

const gate = require("./_gate");
const { verifyToken } = gate;

const DAILY_PER_INSTALL = Number(process.env.GITHUB_DAILY_PER_INSTALL || 200);
const DAILY_TOTAL = Number(process.env.GITHUB_DAILY_TOTAL || 20000);
const SEG = "[A-Za-z0-9_.-]{1,100}";
const ALLOWED = [
  new RegExp(`^/repos/${SEG}/${SEG}$`),
  new RegExp(`^/repos/${SEG}/${SEG}/git/trees/[^/?#\\s]{1,200}(\\?recursive=1)?$`),
  new RegExp(`^/repos/${SEG}/${SEG}/contents(/[^?#\\s]{0,400})?(\\?ref=[^&#\\s]{1,200})?$`),
];

function send(res, status, body, cache) {
  res.statusCode = status;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", cache || "no-store");
  res.end(typeof body === "string" ? body : JSON.stringify(body));
}
const fail = (res, status, message) => send(res, status, { error: { message, status } });

module.exports = async (req, res) => {
  if (!process.env.GITHUB_TOKEN || !process.env.PLUGINS_TOKEN_SECRET) {
    return fail(res, 503, "GitHub downloads aren't configured.");
  }
  if (req.method !== "GET") return fail(res, 405, "Use GET.");
  const installId = verifyToken(req.headers.authorization);
  if (!installId) return fail(res, 401, "Missing or invalid install token.");

  const path = String((req.query && req.query.path) || "");
  if (path.includes("..") || !ALLOWED.some((rx) => rx.test(path))) {
    return fail(res, 400, "Only repo info, file trees and folder listings of public repos can be read here.");
  }
  if (!(await gate.allow(`github:${installId}`, DAILY_PER_INSTALL)) ||
      !(await gate.allow("github:all", DAILY_TOTAL))) {
    return fail(res, 429, "Today's GitHub download allowance is used up. Try again tomorrow.");
  }

  try {
    const r = await fetch(`https://api.github.com${path}`, {
      headers: {
        Accept: "application/vnd.github+json",
        Authorization: `Bearer ${process.env.GITHUB_TOKEN}`,
        "User-Agent": "CantoWork-skills-gateway",
        "X-GitHub-Api-Version": "2022-11-28",
      },
    });
    const text = await r.text();
    if (r.status === 404) return fail(res, 404, "Not found (or not a public repo).");
    if (!r.ok) return fail(res, r.status === 403 || r.status === 429 ? 503 : 502, `GitHub answered ${r.status}.`);
    // repo trees and listings change rarely: let Vercel's edge cache them for a few minutes
    return send(res, 200, text, "public, s-maxage=300, stale-while-revalidate=600");
  } catch (e) {
    return fail(res, 502, "GitHub couldn't be reached.");
  }
};
