/*
 * CantoWork — rough visitor location (Vercel serverless).
 * Returns only what Vercel already derived from the IP — for the onboarding
 * survey (country) and the account page's sessions list (city, region).
 * The IP itself is never read or stored.
 *
 *   GET /api/geo → { country: "LK", region: "Western", city: "Gampaha" }
 */
"use strict";

const clean = (v, n) => {
  try { v = decodeURIComponent(String(v || "")); } catch { v = String(v || ""); }
  return v.replace(/[^\p{L}\p{N} .,'-]/gu, "").slice(0, n);
};

module.exports = (req, res) => {
  const c = String(req.headers["x-vercel-ip-country"] || "").toUpperCase();
  res.statusCode = 200;
  res.setHeader("Content-Type", "application/json; charset=utf-8");
  res.setHeader("Cache-Control", "no-store");
  res.end(JSON.stringify({
    country: /^[A-Z]{2}$/.test(c) ? c : "",
    region: clean(req.headers["x-vercel-ip-country-region"], 40),
    city: clean(req.headers["x-vercel-ip-city"], 60),
  }));
};
