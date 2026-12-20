/* CantoWork — sign-in, onboarding survey and desktop-app hand-off.
   Accounts live in Supabase Auth; the survey and the one-time "Open
   CantoWork" codes go through the app-auth Edge Function. */
import { sb, fn, geo, osName, tagSession, escapeHtml, APP_SCHEME } from "./cw-auth.js?v=1.0.0";

const $ = (id) => document.getElementById(id);
const store = {
  get(k, s = localStorage) { try { return JSON.parse(s.getItem(k) || "null"); } catch { return null; } },
  set(k, v, s = localStorage) { try { s.setItem(k, JSON.stringify(v)); } catch { /* private mode */ } },
  del(k, s = localStorage) { try { s.removeItem(k); } catch { /* ignore */ } },
};

/* ═══ the crew ═══════════════════════════════════════════════════════════ */
let crew = null;
const NOTES = {
  idle: "Echo, Pixel and Tempo are waiting for you.",
  code: "They promise not to peek. Pixel might.",
  sad: "Hmm, that didn't work. Let's try again.",
  survey: "Tell us a little about you.",
  done: "Welcome to the crew!",
};
function note(key) { const el = $("stage-note"); if (el) el.textContent = NOTES[key] || ""; }
let sadTimer = 0;
function mood(m) {
  if (!crew) return;
  clearTimeout(sadTimer);
  crew.setMood(m);
}
function oops(msg) {
  setMsg(msg, true);
  if (!crew) return;
  crew.setMood("sad"); note("sad");
  sadTimer = setTimeout(() => { crew.setMood("idle"); note(current === "v-code" ? "code" : "idle"); }, 2400);
}

/* ═══ views ══════════════════════════════════════════════════════════════ */
let current = "v-start";
function show(id) {
  for (const v of document.querySelectorAll(".view")) v.classList.toggle("on", v.id === id);
  current = id;
  setMsg("");
}
function setMsg(t, err = false) { const m = $("msg"); m.textContent = t || ""; m.className = "msg" + (err ? " err" : ""); }
function busy(on, txt) { $("busy").hidden = !on; if (txt) $("busy-txt").textContent = txt; if (on) mood("think"); }

/* ═══ app + campaign context ═════════════════════════════════════════════ */
const qs = new URLSearchParams(location.search);
(function captureContext() {
  const state = qs.get("state"), challenge = qs.get("challenge");
  if (qs.get("app") === "1" && /^[A-Za-z0-9_-]{16,128}$/.test(state || "") && /^[A-Za-z0-9_-]{43}$/.test(challenge || "")) {
    store.set("cw_app", { state, challenge, t: Date.now() }, sessionStorage);
  }
  const utm = {};
  for (const k of ["source", "medium", "campaign", "term", "content"]) if (qs.get("utm_" + k)) utm[k] = qs.get("utm_" + k).slice(0, 100);
  if (qs.get("ref")) utm.ref = qs.get("ref").slice(0, 100);
  if (Object.keys(utm).length && !store.get("cw_utm")) store.set("cw_utm", utm);   // first touch wins
})();
function appRequest() {
  const a = store.get("cw_app", sessionStorage);
  return a && Date.now() - a.t < 20 * 60 * 1000 ? a : null;
}
$("app-chip").hidden = !appRequest();
const SIGNUP = qs.get("mode") === "signup";
if (SIGNUP) {
  document.title = "Create your account · CantoWork";
  $("v-start").querySelector("h1").textContent = "Sign up";
}
/** after sign-in on the website itself (not for the app): the account page */
const goAccount = () => location.replace("account.html");

/* ═══ 1 · sign in ════════════════════════════════════════════════════════ */
const PROVIDER_NAMES = { google: "Google", azure: "Microsoft", github: "GitHub" };
for (const b of document.querySelectorAll(".oauth-btn[data-provider]")) {
  b.addEventListener("click", async () => {
    if (b.disabled) return;  // Google and Microsoft are coming soon
    const provider = b.dataset.provider;
    busy(true, `Opening ${PROVIDER_NAMES[provider]}…`);
    const { error } = await sb.auth.signInWithOAuth({
      provider,
      options: {
        redirectTo: location.origin + location.pathname,
        scopes: provider === "azure" ? "email openid profile" : undefined,
        queryParams: provider === "google" ? { prompt: "select_account" } : undefined,
      },
    });
    if (error) { busy(false); oops(friendly(error)); }
  });
}

const emailEl = $("email");
let pendingEmail = "";
emailEl.addEventListener("focus", () => crew?.watch(emailEl, emailEl.value.length));
emailEl.addEventListener("input", () => { $("f-email").querySelector(".field").classList.remove("err"); crew?.watch(emailEl, emailEl.value.length); });
emailEl.addEventListener("blur", () => mood("idle"));

$("f-email").addEventListener("submit", async (e) => {
  e.preventDefault();
  if ($("b-email").disabled) return;  // email sign-in is coming soon
  const email = emailEl.value.trim().toLowerCase();
  if (!/^[^\s@]+@[^\s@]+\.[^\s@]{2,}$/.test(email)) {
    $("f-email").querySelector(".field").classList.add("err");
    emailEl.focus();
    return oops("Enter a valid email address.");
  }
  const fix = suggestDomain(email);
  if (fix && emailEl.dataset.warned !== email) {
    // one nudge per address; submitting the same address again sends anyway
    emailEl.dataset.warned = email;
    oops("");
    const m = $("msg");
    m.textContent = "Did you mean ";
    const b = document.createElement("button");
    b.type = "button"; b.className = "link fix-email"; b.textContent = fix;
    b.onclick = () => { emailEl.value = fix; emailEl.dataset.warned = ""; setMsg(""); emailEl.focus(); };
    m.append(b, "? Press Continue again to use the address as typed.");
    return;
  }
  await sendCode(email);
});

/* catch "gmial.com"-style typos before an email goes nowhere */
const DOMAINS = ["gmail.com", "googlemail.com", "outlook.com", "hotmail.com", "live.com", "yahoo.com", "icloud.com", "proton.me", "protonmail.com", "aol.com", "msn.com"];
function editDistance(a, b) {
  const d = Array.from({ length: a.length + 1 }, (_, i) => [i, ...Array(b.length).fill(0)]);
  for (let j = 1; j <= b.length; j++) d[0][j] = j;
  for (let i = 1; i <= a.length; i++) for (let j = 1; j <= b.length; j++) {
    d[i][j] = Math.min(d[i - 1][j] + 1, d[i][j - 1] + 1, d[i - 1][j - 1] + (a[i - 1] === b[j - 1] ? 0 : 1));
    if (i > 1 && j > 1 && a[i - 1] === b[j - 2] && a[i - 2] === b[j - 1]) d[i][j] = Math.min(d[i][j], d[i - 2][j - 2] + 1);
  }
  return d[a.length][b.length];
}
function suggestDomain(email) {
  const [user, domain] = email.split("@");
  if (!domain || DOMAINS.includes(domain)) return null;
  let best = null, bestD = 3;
  for (const dom of DOMAINS) { const dist = editDistance(domain, dom); if (dist < bestD) { best = dom; bestD = dist; } }
  return best && bestD <= 2 ? `${user}@${best}` : null;
}

let resendAt = 0, resendTimer = 0;
async function sendCode(email) {
  busy(true, "Sending your code…");
  const { error } = await sb.auth.signInWithOtp({ email, options: { shouldCreateUser: true, emailRedirectTo: location.origin + "/signin" } });
  busy(false);
  if (error) return oops(friendly(error));
  pendingEmail = email;
  $("code-email").textContent = email;
  show("v-code"); note("code");
  clearCode();
  digits[0].focus();
  resendAt = Date.now() + 60_000; tickResend();
}
function tickResend() {
  clearTimeout(resendTimer);
  const left = Math.ceil((resendAt - Date.now()) / 1000);
  const b = $("b-resend");
  b.disabled = left > 0;
  b.textContent = left > 0 ? `Resend code in ${left}s` : "Resend code";
  if (left > 0) resendTimer = setTimeout(tickResend, 1000);
}

/* ═══ 2 · code ═══════════════════════════════════════════════════════════ */
const row = $("code-row");
const digits = [...row.querySelectorAll("input")];
function clearCode() { digits.forEach((d) => (d.value = "")); row.classList.remove("err"); }
digits.forEach((d, i) => {
  d.addEventListener("focus", () => { if (crew) { crew.watch(row); crew.setMood("shy"); } d.select(); });
  d.addEventListener("input", () => {
    const v = d.value.replace(/\D/g, "");
    if (v.length > 1) { fillFrom(v, i); return; }
    d.value = v;
    row.classList.remove("err");
    if (v && i < digits.length - 1) digits[i + 1].focus();
    if (digits.every((x) => x.value)) verify();
  });
  d.addEventListener("keydown", (e) => {
    if (e.key === "Backspace" && !d.value && i > 0) { digits[i - 1].focus(); digits[i - 1].value = ""; }
    if (e.key === "ArrowLeft" && i > 0) digits[i - 1].focus();
    if (e.key === "ArrowRight" && i < digits.length - 1) digits[i + 1].focus();
  });
  d.addEventListener("paste", (e) => { e.preventDefault(); fillFrom((e.clipboardData.getData("text") || "").replace(/\D/g, ""), 0); });
});
row.addEventListener("focusout", (e) => { if (!row.contains(e.relatedTarget)) mood("idle"); });
function fillFrom(v, start) {
  for (let k = 0; k < v.length && start + k < digits.length; k++) digits[start + k].value = v[k];
  digits[Math.min(start + v.length, digits.length - 1)].focus();
  if (digits.every((x) => x.value)) verify();
}
let verifying = false;
async function verify() {
  if (verifying) return;
  const token = digits.map((d) => d.value).join("");
  if (token.length !== digits.length) return oops("Enter all 6 digits.");
  verifying = true;
  busy(true, "Checking your code…");
  const { data, error } = await sb.auth.verifyOtp({ email: pendingEmail, token, type: "email" });
  busy(false); verifying = false;
  if (error || !data.session) {
    row.classList.add("err");
    clearCode(); digits[0].focus();
    return oops("That code didn't work. Check your latest email, or resend a new code.");
  }
  await afterSignIn();
}
$("f-code").addEventListener("submit", (e) => { e.preventDefault(); verify(); });
$("b-resend").addEventListener("click", () => sendCode(pendingEmail));
$("b-other").addEventListener("click", () => { show("v-start"); note("idle"); mood("idle"); emailEl.focus(); });

/* ═══ after sign-in: survey once, then hand-off ══════════════════════════ */
async function afterSignIn() {
  busy(true, "Signing you in…");
  let st = null;
  try { st = await fn("status"); } catch (e) { console.warn(e); }
  tagSession();
  busy(false);
  crew?.cheer();
  if (st && !st.onboarded) startSurvey(st.profile);
  else if (appRequest()) showDone();
  else goAccount();
}

/* ═══ 3 · survey ═════════════════════════════════════════════════════════ */
const OPTIONS = {
  role: [["founder", "Founder / owner"], ["freelancer", "Freelancer"], ["marketing", "Marketing"], ["sales", "Sales"], ["developer", "Developer"], ["designer", "Designer"], ["creator", "Content creator"], ["operations", "Operations"], ["student", "Student"], ["other", "Something else"]],
  team_size: [["solo", "Just me"], ["2-10", "2–10"], ["11-50", "11–50"], ["51-200", "51–200"], ["200+", "200+"]],
  industry: [["agency", "Agency"], ["saas", "Software / SaaS"], ["ecommerce", "E-commerce"], ["consulting", "Consulting"], ["education", "Education"], ["finance", "Finance"], ["healthcare", "Healthcare"], ["real-estate", "Real estate"], ["media", "Media"], ["other", "Other"]],
  use_cases: [["clients", "Finding clients"], ["content", "Content & video"], ["coding", "Coding"], ["research", "Research"], ["automations", "Automating routines"], ["business", "Building a business"], ["documents", "Documents & reports"], ["music", "Music"], ["other", "Something else"]],
  heard_from: [["youtube", "YouTube"], ["tiktok", "TikTok"], ["instagram", "Instagram"], ["x", "X (Twitter)"], ["reddit", "Reddit"], ["linkedin", "LinkedIn"], ["friend", "A friend or colleague"], ["search", "Google / search"], ["newsletter", "Newsletter or blog"], ["other", "Somewhere else"]],
  current_tools: [["chatgpt", "ChatGPT"], ["claude", "Claude"], ["gemini", "Gemini"], ["copilot", "Copilot"], ["zapier", "Zapier"], ["make", "Make"], ["canva", "Canva"], ["notion", "Notion"], ["hubspot", "HubSpot"], ["none", "None yet"], ["other", "Other"]],
  budget_band: [["free", "Free only"], ["under-10", "Under $10"], ["10-30", "$10–30"], ["30-100", "$30–100"], ["100+", "$100+"]],
};
const answers = { use_cases: [], current_tools: [] };
const qs_ = [...document.querySelectorAll(".q")];
let step = 0;

for (const box of document.querySelectorAll(".chips")) {
  const key = box.dataset.key, single = box.hasAttribute("data-single");
  // screen readers: name each group of choices after its question
  const prev = box.previousElementSibling;
  const q = prev && (prev.classList.contains("qlabel") || (prev.classList.contains("sub") && prev.textContent.trim().endsWith("?"))) ? prev : box.closest(".q")?.querySelector("h1");
  box.setAttribute("role", "group");
  if (q) box.setAttribute("aria-label", q.textContent.trim());
  for (const [val, label] of OPTIONS[key]) {
    const b = document.createElement("button");
    b.type = "button"; b.className = "chip-opt"; b.textContent = label; b.setAttribute("aria-pressed", "false");
    b.addEventListener("click", () => {
      if (single) {
        const on = answers[key] === val;
        answers[key] = on ? null : val;
        box.querySelectorAll(".chip-opt").forEach((x) => x.setAttribute("aria-pressed", "false"));
        b.setAttribute("aria-pressed", String(!on));
      } else {
        const list = answers[key];
        const i = list.indexOf(val);
        if (i >= 0) list.splice(i, 1); else list.push(val);
        if (val === "none" && i < 0) { list.length = 0; list.push("none"); }
        else if (val !== "none") { const n = list.indexOf("none"); if (n >= 0) list.splice(n, 1); }
        box.querySelectorAll(".chip-opt").forEach((x, k) => x.setAttribute("aria-pressed", String(list.includes(OPTIONS[key][k][0]))));
      }
    });
    box.appendChild(b);
  }
}
$("steps").innerHTML = qs_.map(() => "<i></i>").join("");

function startSurvey(profile) {
  const first = (profile?.full_name || "").trim().split(/\s+/)[0] || "";
  if (first && !$("q-name").value) $("q-name").value = first;
  step = 0; renderStep();
  show("v-survey"); note("survey"); mood("idle");
}
function renderStep() {
  qs_.forEach((q, i) => q.classList.toggle("on", i === step));
  [...$("steps").children].forEach((d, i) => d.classList.toggle("on", i <= step));
  $("b-back").style.visibility = step ? "visible" : "hidden";
  $("b-next").textContent = step === qs_.length - 1 ? "Finish" : "Continue";
}
$("b-back").addEventListener("click", () => { if (step) { step--; renderStep(); } });
$("b-next").addEventListener("click", () => nextStep());
$("b-skip").addEventListener("click", () => nextStep());
function nextStep() {
  if (step < qs_.length - 1) { step++; renderStep(); crew?.setMood("idle"); return; }
  submitSurvey();
}
async function submitSurvey() {
  busy(true, "Saving…");
  const body = {
    ...answers,
    first_name: $("q-name").value.trim(),
    referral_code: $("q-ref").value.trim(),
    marketing_opt_in: $("q-optin").checked,
    os: osName(),
    country: (await geo()).country || "",
    utm: store.get("cw_utm") || {},
  };
  try { await fn("onboarding", { method: "POST", body }); }
  catch (e) { busy(false); return oops("We couldn't save that. Check your connection and try again."); }
  busy(false);
  if (appRequest()) showDone();
  else goAccount();
}

/* ═══ 4 · done + open the app ════════════════════════════════════════════ */
let autoOpened = false;
async function showDone() {
  const { data } = await sb.auth.getUser();
  const u = data.user;
  if (!u) return show("v-start");
  const meta = u.user_metadata || {};
  const name = ($("q-name").value.trim() || meta.full_name || meta.name || "").split(/\s+/)[0];
  $("done-title").innerHTML = name ? `You're all set, <span class="serif">${escapeHtml(name)}</span>` : `You're all <span class="serif">set</span>`;
  $("who-name").textContent = meta.full_name || meta.name || name || "Your account";
  $("who-email").textContent = u.email || "";
  const av = $("who-av");
  const pic = meta.avatar_url || meta.picture;
  if (pic && /^https:\/\//.test(pic)) { av.style.backgroundImage = `url("${pic.replace(/"/g, "")}")`; av.textContent = ""; }
  else av.textContent = (name || u.email || "?").charAt(0).toUpperCase();
  const app = appRequest();
  $("done-sub").textContent = app
    ? "Head back to CantoWork — it will open signed in."
    : "Open the CantoWork app — you'll be signed in automatically.";
  show("v-done"); note("done");
  crew?.cheer();
  setTimeout(() => mood("idle"), 2600);
  if (app && !autoOpened) { autoOpened = true; openApp(); }
}
let helpTimer = 0;
async function openApp() {
  const app = appRequest();
  const btn = $("b-open");
  btn.disabled = true;
  try {
    const { code } = await fn("handoff", { method: "POST", body: app ? { state: app.state, challenge: app.challenge } : {} });
    const url = `${APP_SCHEME}?code=${encodeURIComponent(code)}${app ? `&state=${encodeURIComponent(app.state)}` : ""}`;
    location.href = url;
    setMsg("Opening CantoWork…");
    clearTimeout(helpTimer);
    helpTimer = setTimeout(() => { $("open-help").hidden = false; setMsg(""); }, 2600);
  } catch (e) {
    oops(e.message === "not_signed_in" ? "Your session ended. Please sign in again." : "Couldn't reach CantoWork's servers. Try again in a moment.");
    if (e.message === "not_signed_in") show("v-start");
  } finally {
    setTimeout(() => (btn.disabled = false), 1500);
  }
}
$("b-open").addEventListener("click", openApp);
$("b-signout").addEventListener("click", async () => {
  busy(true, "Signing out…");
  await sb.auth.signOut();
  busy(false);
  autoOpened = false;
  show("v-start"); note("idle"); mood("idle");
});

/* ═══ helpers ════════════════════════════════════════════════════════════ */
function friendly(err) {
  const m = String(err?.message || err || "");
  // project-wide cap on outgoing auth emails, not the user's fault — waiting a minute won't help
  if (err?.code === "over_email_send_rate_limit" || /email rate limit/i.test(m))
    return "Our sign-in emails are busy right now. Please use GitHub above for now.";
  if (/rate limit|too many|security purposes/i.test(m)) return "Too many tries — please wait a minute and try again.";
  if (/provider is not enabled|unsupported provider/i.test(m)) return "That sign-in option isn't switched on yet. Please use GitHub for now.";
  if (/signups not allowed/i.test(m)) return "New sign-ups are paused right now.";
  if (/fetch|network/i.test(m)) return "Couldn't connect. Check your internet and try again.";
  return m || "Something went wrong. Please try again.";
}

/* ═══ boot ═══════════════════════════════════════════════════════════════ */
// The email link opens in a new tab; supabase-js tells this tab when it signs in.
sb.auth.onAuthStateChange((event) => {
  if (event === "SIGNED_IN" && current === "v-code" && !verifying) afterSignIn();
});
(async () => {
  // OAuth providers come back here with ?code= (handled by supabase-js) or ?error=
  const err = qs.get("error_description") || qs.get("error");
  const { data } = await sb.auth.getSession();
  if (location.search) history.replaceState(null, "", location.pathname);
  if (err) oops(friendly(err.replace(/\+/g, " ")));
  if (data.session) await afterSignIn();
})();

// test hooks
window._signin = () => ({ view: current, step, mood: crew?.mood ?? "2d", app: !!appRequest() });
window._crew = () => crew;
