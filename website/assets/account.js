/* CantoWork — account page: profile, active sessions, desktop app, answers. */
import { sb, fn, tagSession, escapeHtml as esc, APP_SCHEME } from "./cw-auth.js?v=1.0.0";

const $ = (id) => document.getElementById(id);
let user = null, profile = null;

/* ── small UI helpers ── */
let toastT = 0;
function toast(text, bad = false) {
  const t = $("toast");
  t.textContent = text; t.className = "toast-cw on" + (bad ? " bad" : "");
  clearTimeout(toastT); toastT = setTimeout(() => t.classList.remove("on"), 2600);
}
function ask({ title, text, ok = "Confirm", input = null }) {
  return new Promise((resolve) => {
    $("dlg-title").textContent = title; $("dlg-text").textContent = text; $("dlg-ok").textContent = ok;
    const inp = $("dlg-input");
    inp.hidden = !input; inp.value = ""; inp.placeholder = input?.placeholder || "";
    const okBtn = $("dlg-ok");
    okBtn.disabled = !!input;
    inp.oninput = () => { okBtn.disabled = input && inp.value.trim().toLowerCase() !== input.match.toLowerCase(); };
    $("dlg").hidden = false;
    (input ? inp : okBtn).focus();
    const done = (v) => { $("dlg").hidden = true; document.removeEventListener("keydown", onKey); resolve(v); };
    const onKey = (e) => { if (e.key === "Escape") done(false); };
    document.addEventListener("keydown", onKey);
    okBtn.onclick = () => done(true);
    $("dlg-cancel").onclick = () => done(false);
    $("dlg").onclick = (e) => { if (e.target === $("dlg")) done(false); };
  });
}
function setAvatar(el, name, pic) {
  if (pic && /^https:\/\//.test(pic)) { el.style.backgroundImage = `url("${pic.replace(/"/g, "")}")`; el.textContent = ""; }
  else { el.style.backgroundImage = ""; el.textContent = (name || "?").trim().charAt(0).toUpperCase(); }
}
const fmtDate = (iso, withTime = true) => {
  if (!iso) return "—";
  const d = new Date(iso);
  return d.toLocaleDateString([], { month: "short", day: "numeric", year: d.getFullYear() !== new Date().getFullYear() ? "numeric" : undefined }) +
    (withTime ? ", " + d.toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }) : "");
};
const PROVIDERS = { google: "Google", azure: "Microsoft", github: "GitHub", email: "Email code" };

/* ── tabs ── */
function route() {
  const tab = (location.hash || "#profile").slice(1);
  const ok = ["profile", "app", "about", "security"].includes(tab) ? tab : "profile";
  document.querySelectorAll(".tab").forEach((t) => t.classList.toggle("on", t.id === "t-" + ok));
  document.querySelectorAll(".side-nav a").forEach((a) => a.classList.toggle("on", a.dataset.tab === ok));
}
addEventListener("hashchange", route);

/* ── profile ── */
function renderProfile() {
  const meta = user.user_metadata || {};
  const name = profile?.full_name || meta.full_name || meta.name || "";
  const pic = profile?.avatar_url || meta.avatar_url || meta.picture || "";
  $("side-name").textContent = name || user.email.split("@")[0];
  $("side-email").textContent = user.email;
  setAvatar($("p-av"), name || user.email, pic);
  setAvatar($("nav-av"), name || user.email, pic);
  $("p-name").value = name;
  $("p-email").textContent = user.email;
  const prov = user.app_metadata?.provider || profile?.signup_provider || "email";
  $("p-provider").textContent = PROVIDERS[prov] || prov;
  $("p-since").textContent = fmtDate(profile?.created_at || user.created_at, false);
  $("app-status").textContent = profile?.last_app_login_at
    ? `Last signed in to the app on ${fmtDate(profile.last_app_login_at)}${profile.app_version ? ` · version ${profile.app_version}` : ""}.`
    : "You haven't opened the app with this account yet.";
}
$("p-name").addEventListener("input", () => { $("b-save").hidden = $("p-name").value.trim() === (profile?.full_name || ""); });
$("f-name").addEventListener("submit", async (e) => {
  e.preventDefault();
  const v = $("p-name").value.trim();
  const { error } = await sb.rpc("update_my_name", { p_name: v });
  if (error) return toast("Couldn't save your name.", true);
  profile = { ...profile, full_name: v || null };
  $("b-save").hidden = true;
  renderProfile();
  toast("Name saved");
});
$("b-copy").onclick = async () => {
  try { await navigator.clipboard.writeText(user.email); toast("Email copied"); } catch { toast("Couldn't copy", true); }
};

/* ── sessions ── */
async function loadSessions() {
  const { data, error } = await sb.rpc("my_sessions");
  const body = $("sessions");
  if (error) { body.innerHTML = `<tr><td colspan="5" class="empty">Couldn't load sessions.</td></tr>`; return; }
  const others = data.filter((s) => !s.is_current).length;
  $("b-revoke-others").disabled = $("b-revoke-others-2").disabled = !others;
  body.innerHTML = data.map((s) => `
    <tr>
      <td><span class="client">${esc(s.client || "Web")}${s.is_current ? ' <span class="badge-now">Current</span>' : ""}</span></td>
      <td>${esc(s.location || "—")}</td>
      <td class="ip">${esc(s.ip || "—")}</td>
      <td>${fmtDate(s.created_at)}</td>
      <td class="act">${s.is_current ? "" : `<button class="icon-btn" data-revoke="${esc(s.id)}" title="Revoke this session" aria-label="Revoke this session"><svg viewBox="0 0 20 20" aria-hidden="true"><path d="M5 5l10 10M15 5 5 15"/></svg></button>`}</td>
    </tr>`).join("") || `<tr><td colspan="5" class="empty">No active sessions.</td></tr>`;
  body.querySelectorAll("[data-revoke]").forEach((b) => b.onclick = async () => {
    if (!await ask({ title: "Revoke this session?", text: "That device will be signed out within an hour.", ok: "Revoke" })) return;
    const { error: e } = await sb.rpc("revoke_my_session", { p_session: b.dataset.revoke });
    if (e) return toast("Couldn't revoke that session.", true);
    toast("Session revoked"); loadSessions();
  });
}
async function revokeOthers() {
  if (!await ask({ title: "Sign out everywhere else?", text: "Every other browser and CantoWork app signed in to this account will be signed out within an hour. This browser stays signed in.", ok: "Revoke others" })) return;
  const { data, error } = await sb.rpc("revoke_other_sessions");
  if (error) return toast("Couldn't revoke sessions.", true);
  toast(data ? `Signed out ${data} other session${data === 1 ? "" : "s"}` : "No other sessions");
  loadSessions();
}
$("b-revoke-others").onclick = revokeOthers;
$("b-revoke-others-2").onclick = revokeOthers;

/* ── about you ── */
const LABELS = {
  role: { founder: "Founder / owner", freelancer: "Freelancer", marketing: "Marketing", sales: "Sales", developer: "Developer", designer: "Designer", creator: "Content creator", operations: "Operations", student: "Student", other: "Something else" },
  team_size: { solo: "Just me", "2-10": "2–10", "11-50": "11–50", "51-200": "51–200", "200+": "200+" },
  industry: { agency: "Agency", saas: "Software / SaaS", ecommerce: "E-commerce", consulting: "Consulting", education: "Education", finance: "Finance", healthcare: "Healthcare", "real-estate": "Real estate", media: "Media", other: "Other" },
  use_cases: { clients: "Finding clients", content: "Content & video", coding: "Coding", research: "Research", automations: "Automating routines", business: "Building a business", documents: "Documents & reports", music: "Music", other: "Something else" },
  heard_from: { youtube: "YouTube", tiktok: "TikTok", instagram: "Instagram", x: "X (Twitter)", reddit: "Reddit", linkedin: "LinkedIn", friend: "A friend or colleague", search: "Google / search", newsletter: "Newsletter or blog", other: "Somewhere else" },
  current_tools: { chatgpt: "ChatGPT", claude: "Claude", gemini: "Gemini", copilot: "Copilot", zapier: "Zapier", make: "Make", canva: "Canva", notion: "Notion", hubspot: "HubSpot", none: "None yet", other: "Other" },
  budget_band: { free: "Free only", "under-10": "Under $10", "10-30": "$10–30", "30-100": "$30–100", "100+": "$100+" },
};
async function loadAbout() {
  const { data: a } = await sb.from("onboarding_responses").select("*").eq("user_id", user.id).maybeSingle();
  const rows = [
    ["What you do", a?.role && LABELS.role[a.role]],
    ["Team size", a?.team_size && LABELS.team_size[a.team_size]],
    ["Industry", a?.industry && LABELS.industry[a.industry]],
    ["You'll use CantoWork for", a?.use_cases?.map((x) => LABELS.use_cases[x])],
    ["Tools you use today", a?.current_tools?.map((x) => LABELS.current_tools[x])],
    ["How you found us", a?.heard_from && LABELS.heard_from[a.heard_from]],
    ["Monthly budget", a?.budget_band && LABELS.budget_band[a.budget_band]],
    ["Product emails", a ? (a.marketing_opt_in ? "Yes, send me updates" : "No thanks") : null],
  ];
  $("about-rows").innerHTML = rows.map(([k, v]) => {
    const val = Array.isArray(v) ? (v.length ? `<span class="tags">${v.filter(Boolean).map((x) => `<span>${esc(x)}</span>`).join("")}</span>` : "") : v ? esc(v) : "";
    return `<div class="row"><span class="k">${esc(k)}</span><span class="v${val ? "" : " muted"}">${val || "Not answered"}</span></div>`;
  }).join("");
}

/* ── desktop app hand-off ── */
let helpT = 0;
$("b-open").onclick = async () => {
  const b = $("b-open"); b.disabled = true;
  try {
    const { code } = await fn("handoff", { method: "POST", body: {} });
    location.href = `${APP_SCHEME}?code=${encodeURIComponent(code)}`;
    clearTimeout(helpT); helpT = setTimeout(() => ($("open-help").hidden = false), 2600);
  } catch (e) {
    toast(e.message === "not_signed_in" ? "Your session ended. Please sign in again." : "Couldn't reach CantoWork's servers.", true);
  } finally { setTimeout(() => (b.disabled = false), 1500); }
};

/* ── sign out / delete ── */
let leaving = false;
async function signOut() {
  leaving = true;
  await sb.auth.signOut({ scope: "local" });
  location.replace("index.html");
}
$("b-signout").onclick = signOut;
$("b-signout-2").onclick = signOut;
$("me-chip").onclick = () => { location.hash = "#profile"; };
$("b-delete").onclick = async () => {
  const yes = await ask({ title: "Delete your account?", text: `This can't be undone. Type ${user.email} to confirm.`, ok: "Delete account", input: { placeholder: user.email, match: user.email } });
  if (!yes) return;
  try { await fn("delete", { method: "POST", body: { confirm: user.email } }); }
  catch { return toast("Couldn't delete your account. Please try again.", true); }
  leaving = true;
  await sb.auth.signOut({ scope: "local" }).catch(() => {});
  location.replace("index.html?deleted=1");
};

/* ── boot ── */
(async () => {
  const { data } = await sb.auth.getSession();
  if (!data.session) { location.replace("signin.html?next=account"); return; }
  user = data.session.user;
  const { data: p } = await sb.from("profiles").select("*").eq("id", user.id).maybeSingle();
  profile = p;
  renderProfile(); route();
  $("loading").hidden = true; $("shell").hidden = false;
  loadSessions(); loadAbout();
  tagSession().then(loadSessions);
})();
sb.auth.onAuthStateChange((event) => { if (event === "SIGNED_OUT" && !leaving) location.replace("signin.html"); });
