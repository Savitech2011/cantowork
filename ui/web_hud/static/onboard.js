/* ═══════════════════════════════════════════════════════════════════════
   CantoWork first-run set-up.
   CantoWork is open source and uses the person's own keys, so the first time
   the app opens with no AI key it walks them through it:
     1. what's needed (one free AI key)
     2. the AI key: OpenRouter or Google Gemini, tested before it's saved
     3. optional extras (search, voice, images, video), each skippable
     4. quality AI images and video (fal, Higgsfield, MiniMax, Kling…), optional
     5. connecting apps (no key: sign in through CantoWork's gateway)
     6. done → the spotlight tour (tour.js)
   Every step can be skipped. Help → "Set up CantoWork" opens it again.
   Keys go to the backend, which keeps them in the encrypted Wallet.
   Loaded after app.js and uses its globals ($, S, api, go, prefs, esc, toast).
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
(() => {
  const DONE = "setupWizardDone";
  const PROVIDERS = [
    { id: "openrouter", name: "OpenRouter", url: "https://openrouter.ai/keys", host: "openrouter.ai/keys",
      steps: "sign up or sign in → Create Key → give it any name → Create → copy the key (starts with sk-or-) → paste it below.",
      blurb: "One key for many models, including free ones. Sign up, then press “Create key”." },
    { id: "google_gemini", name: "Google Gemini", url: "https://aistudio.google.com/apikey", host: "aistudio.google.com/apikey",
      steps: "sign in with Google → Create API key → pick or create a project → copy the key (starts with AIza) → paste it below.",
      blurb: "Google's free tier with a big daily allowance. Sign in with Google, then “Create API key”." },
  ];
  const EXTRAS = ["TAVILY_API_KEY", "GROQ_API_KEY", "NVIDIA_NIM_API_KEY", "HF_TOKEN"];
  const steps = (it) => it.steps ? `<p class="ob-steps">${esc(it.steps).replace("{link}",
    `<a href="${esc(it.url)}" target="_blank" rel="noopener">${esc(it.link_text || it.url)}</a>`)}</p>` : "";

  const css = `
  .ob { width: min(600px, 100%); background: var(--card); border-radius: 22px; box-shadow: var(--shadow-float); padding: 26px 28px 22px; animation: pop .22s var(--ease); max-height: calc(100vh - 48px); overflow: auto; }
  .ob-dots { display: flex; gap: 6px; margin-bottom: 16px; }
  .ob-dots i { height: 4px; flex: 1; border-radius: 4px; background: var(--paper-2); }
  .ob-dots i.on { background: #6b5cff; }
  .ob h2 { margin: 0 0 6px; font-size: 21px; font-weight: 600; letter-spacing: -0.025em; }
  .ob p.lead { margin: 0 0 18px; color: var(--ink-2); font-size: 14px; line-height: 1.6; }
  .ob-list { display: grid; gap: 10px; margin: 0 0 18px; padding: 0; list-style: none; }
  .ob-list li { display: flex; gap: 10px; font-size: 13.5px; color: var(--ink-2); line-height: 1.5; }
  .ob-list li b { color: var(--ink); font-weight: 600; }
  .ob-list li::before { content: ""; flex: none; width: 7px; height: 7px; margin-top: 7px; border-radius: 50%; background: #6b5cff; }
  .ob-pick { display: grid; grid-template-columns: 1fr 1fr; gap: 10px; margin-bottom: 14px; }
  .ob-pick button { text-align: left; padding: 14px; border: 0; border-radius: 14px; background: var(--paper-2); box-shadow: inset 0 0 0 1px var(--line); cursor: pointer; font: inherit; color: var(--ink); }
  .ob-pick button.on { background: var(--card); box-shadow: inset 0 0 0 1.5px #6b5cff, 0 8px 20px -12px rgba(107,92,255,.5); }
  .ob-pick b { display: block; font-size: 14px; font-weight: 600; }
  .ob-pick small { display: block; margin-top: 4px; color: var(--muted); font-size: 12.5px; line-height: 1.45; }
  .ob-pick .free { display: inline-block; margin-top: 8px; padding: 1px 8px; border-radius: 999px; background: var(--mint-soft); color: #0b8a63; font-size: 11.5px; font-weight: 500; }
  .ob-key { display: flex; gap: 8px; }
  .ob-key input, .ob-x input { flex: 1; min-width: 0; height: 40px; border: 0; outline: 0; border-radius: 11px; padding: 0 12px; background: var(--paper-2); box-shadow: inset 0 0 0 1px var(--line-2); font: inherit; font-size: 13.5px; color: var(--ink); }
  .ob-key input:focus, .ob-x input:focus { box-shadow: inset 0 0 0 1.5px #6b5cff; }
  .ob-steps { margin: 8px 0 0; font-size: 12.5px; line-height: 1.5; color: var(--ink-3); }
  .ob-steps a { color: #5546e8; font-weight: 500; }
  .ob-free { margin: 0 0 12px; padding: 9px 12px; border-radius: 12px; background: rgba(34,170,110,.08); color: #17633f; font-size: 13px; }
  [data-theme="dark"] .ob-steps a { color: #a49bff; }
  [data-theme="dark"] .ob-free { background: rgba(60,200,140,.1); color: #8fe0b8; }
  .ob-get { display: inline-block; margin: 8px 0 0; font-size: 13px; color: #5546e8; }
  .ob-msg { margin-top: 8px; font-size: 13px; min-height: 18px; }
  .ob-msg.ok { color: #0b8a63; } .ob-msg.bad { color: var(--danger); }
  .ob-x { display: grid; gap: 12px; margin-bottom: 8px; }
  .ob-x .row b { font-size: 13.5px; font-weight: 600; }
  .ob-x .row small { display: block; color: var(--muted); font-size: 12.5px; margin: 1px 0 6px; }
  .ob-x .row a { font-size: 12.5px; color: #5546e8; margin-left: 6px; }
  .ob-x .line { display: flex; gap: 8px; }
  .ob-x .done { color: #0b8a63; font-size: 12.5px; font-weight: 500; }
  .ob-media { max-height: 46vh; overflow-y: auto; padding-right: 6px; }
  .ob-rmsg { font-size: 12px; margin-top: 4px; }
  .ob-rmsg.ok { color: #0b8a63; } .ob-rmsg.bad { color: #c2413b; }
  .ob-foot { display: flex; align-items: center; gap: 8px; margin-top: 20px; }
  .ob-foot .sp { flex: 1; }
  .ob-skip { border: 0; background: none; color: var(--muted); font: inherit; font-size: 13px; cursor: pointer; padding: 6px 4px; }
  .ob-skip:hover { color: var(--ink); }
  .ob-note { font-size: 12px; color: var(--faint); line-height: 1.5; margin-top: 12px; }
  [data-theme="dark"] .ob-get, [data-theme="dark"] .ob-x .row a { color: #a49bff; }
  `;

  // POST helper that keeps the server's error text (app.js api() only gives the status)
  async function post(path, body) {
    const r = await fetch(API + path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body),
      signal: AbortSignal.timeout(20000) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || (typeof j.detail === "string" ? j.detail : "") || "Something went wrong. Try again.");
    return j;
  }

  let scrim = null, step = 0, chosen = PROVIDERS[0], hasKey = false, setup = null;

  function card(html, n) {
    const dots = [0, 1, 2, 3, 4, 5].map((i) => `<i class="${i <= n ? "on" : ""}"></i>`).join("");
    scrim.innerHTML = `<div class="ob" role="dialog" aria-modal="true"><div class="ob-dots">${dots}</div>${html}</div>`;
    return scrim.firstElementChild;
  }
  const foot = (next, { back = true, skip = "", nextLabel = "Continue" } = {}) =>
    `<div class="ob-foot">${back ? `<button class="btn btn-ghost" data-back>Back</button>` : ""}<span class="sp"></span>
      ${skip ? `<button class="ob-skip" data-skip>${skip}</button>` : ""}
      <button class="btn btn-primary" data-next ${next ? "" : "disabled"}>${nextLabel}</button></div>`;

  function wire(el, { onNext, onSkip } = {}) {
    el.querySelector("[data-back]")?.addEventListener("click", () => show(step - 1));
    el.querySelector("[data-next]")?.addEventListener("click", () => (onNext ? onNext() : show(step + 1)));
    el.querySelector("[data-skip]")?.addEventListener("click", () => (onSkip ? onSkip() : show(step + 1)));
  }

  function show(n) {
    step = Math.max(0, n);
    [welcome, aiKey, extras, media, apps, done][step]?.();
  }

  function welcome() {
    const el = card(`<h2>Let's get CantoWork ready</h2>
      <p class="lead">CantoWork is free and open source. It runs on your own AI keys, so you pay the AI companies directly (most have a free tier), or nothing at all.</p>
      <ul class="ob-list">
        <li><span><b>One AI key</b> is all you need to start. The free ones take about a minute to get.</span></li>
        <li><span><b>Extras</b> such as web search, voice and images are optional. Add them now or later.</span></li>
        <li><span>Everything is <b>encrypted on this PC</b>. Change it any time in Settings.</span></li>
      </ul>${foot(true, { back: false, nextLabel: "Let's go" })}`, 0);
    wire(el);
  }

  function aiKey() {
    const el = card(`<h2>Add your AI key</h2>
      <p class="lead">Pick where your AI comes from. Both have a free tier.</p>
      <div class="ob-pick">${PROVIDERS.map((p) => `<button data-p="${p.id}" class="${p.id === chosen.id ? "on" : ""}">
        <b>${p.name}</b><small>${p.blurb}</small><span class="free">Free tier</span></button>`).join("")}</div>
      <div class="ob-key"><input id="ob-key" type="password" autocomplete="off" spellcheck="false" placeholder="Paste your ${esc(chosen.name)} key">
        <button class="btn btn-secondary" id="ob-test">Test &amp; save</button></div>
      <p class="ob-steps">Visit <a href="${chosen.url}" target="_blank" rel="noopener">${chosen.host}</a> → ${esc(chosen.steps)}</p>
      <div class="ob-msg ${hasKey ? "ok" : ""}" id="ob-msg">${hasKey ? "An AI key is saved. You're ready to chat." : ""}</div>
      <p class="ob-note">Using another provider, such as Anthropic, OpenAI or your own server? Add it later in Settings → Providers &amp; keys.</p>
      ${foot(hasKey, { skip: hasKey ? "" : "Skip for now" })}`, 1);
    el.querySelectorAll("[data-p]").forEach((b) => b.onclick = () => { chosen = PROVIDERS.find((p) => p.id === b.dataset.p); aiKey(); });
    const msg = el.querySelector("#ob-msg"), inp = el.querySelector("#ob-key"), btn = el.querySelector("#ob-test");
    const say = (t, ok) => { msg.textContent = t; msg.className = "ob-msg " + (ok ? "ok" : "bad"); };
    btn.onclick = async () => {
      const key = inp.value.trim();
      if (!key) return say("Paste your key first.", false);
      btn.disabled = true; say("Checking the key…", true);
      try {
        const check = await post("/api/providers/check_key", { provider_id: chosen.id, api_key: key });
        if (!check.ok) throw new Error(check.error || "That key didn't work.");
        const cur = ((await api("/api/providers")).providers || []).find((p) => p.id === chosen.id) || {};
        await post("/api/providers", { id: chosen.id, name: cur.name || chosen.name, base_url: cur.base_url || "", api_key: key,
          models: cur.models || [], enabled_models: cur.enabled_models || [] });
        hasKey = true; say("It works. Your key is saved and encrypted.", true);
        el.querySelector("[data-next]").disabled = false;
        el.querySelector("[data-skip]")?.remove();
        window.checkSetup?.(); window.loadModels?.();
      } catch (e) { say(e.message || "That key didn't work.", false); }
      btn.disabled = false;
    };
    inp.onkeydown = (e) => { if (e.key === "Enter") btn.click(); };
    wire(el);
    setTimeout(() => inp.focus(), 50);
  }

  async function extras() {
    if (!setup) { try { setup = await api("/api/setup"); } catch { setup = { groups: [] }; } }
    const items = setup.groups.flatMap((g) => g.items).filter((i) => EXTRAS.includes(i.env));
    const el = card(`<h2>Optional extras</h2>
      <p class="lead">Each key turns on one thing. Skip any you don't need; they're all in Settings → Set up later.</p>
      <p class="ob-free">Web search already works free with no key (DuckDuckGo). A Tavily key is optional and just gives sharper results.</p>
      <div class="ob-x">${items.map((i) => `<div class="row" data-env="${i.env}">
        <b>${esc(i.label)}</b>${i.url ? `<a href="${esc(i.url)}" target="_blank" rel="noopener">Get a key ↗</a>` : ""}
        <small>${esc(i.what)}${i.free ? ` · ${esc(i.free)}` : ""}</small>
        ${i.set ? `<span class="done">✓ Saved</span>` : `<div class="line"><input type="password" autocomplete="off" spellcheck="false" placeholder="Paste key (optional)">
        <button class="btn btn-secondary btn-sm">Save</button></div>${steps(i)}`}</div>`).join("")}</div>
      ${foot(true, { skip: "Skip extras" })}`, 2);
    el.querySelectorAll(".row").forEach((r) => {
      const b = r.querySelector("button"), inp = r.querySelector("input");
      if (!b) return;
      b.onclick = async () => {
        if (!inp.value.trim()) return;
        b.disabled = true;
        try {
          await post("/api/setup", { env: r.dataset.env, value: inp.value });
          r.querySelector(".line").outerHTML = `<span class="done">✓ Saved</span>`;
          setup = null;
        } catch (e) { toast(e.message, true); b.disabled = false; }
      };
    });
    wire(el);
  }

  // Quality images and video: the person's own fal / Higgsfield / MiniMax / Kling… key (core/media_gen.py)
  async function media() {
    if (!setup) { try { setup = await api("/api/setup"); } catch { setup = { groups: [] }; } }
    const items = (setup.groups.find((g) => g.id === "quality") || { items: [] }).items;
    const el = card(`<h2>Quality images and video</h2>
      <p class="lead">Optional. Pictures and AI video clips already work with free models. For sharper, more realistic results in marketing, Canto Design and chat, add a key from any one of these.</p>
      <p class="ob-free">One key is enough. CantoWork uses it for every picture and clip, and falls back to the free models if it runs out.</p>
      <div class="ob-x ob-media">${items.map((i) => `<div class="row" data-env="${i.env}">
        <b>${esc(i.label)}</b>${i.url ? `<a href="${esc(i.url)}" target="_blank" rel="noopener">Get a key ↗</a>` : ""}
        <small>${esc(i.what)}${i.kinds && !i.kinds.includes("video") ? " · pictures only" : ""}</small>
        ${i.set ? `<span class="done">✓ Saved</span>` : `<div class="line"><input type="password" autocomplete="off" spellcheck="false" placeholder="Paste key (optional)">
        <button class="btn btn-secondary btn-sm">Test &amp; save</button></div>${steps(i)}<div class="ob-rmsg"></div>`}</div>`).join("")}</div>
      <p class="ob-note">Have your own image or video server, or a gateway? Connect it by base URL in Settings → Set up → AI images and video.</p>
      ${foot(true, { skip: "Skip" })}`, 3);
    el.querySelectorAll(".row").forEach((r) => {
      const b = r.querySelector("button"), inp = r.querySelector("input"), m = r.querySelector(".ob-rmsg");
      if (!b) return;
      const say = (t, ok) => { m.textContent = t; m.className = "ob-rmsg " + (ok ? "ok" : "bad"); };
      b.onclick = async () => {
        const v = inp.value.trim();
        if (!v) return say("Paste a key first.", false);
        b.disabled = true; say("Checking…", true);
        try {
          const t = await post("/api/setup/test", { env: r.dataset.env, value: v });
          if (!t.ok) throw new Error(t.message || "That key didn't work.");
          await post("/api/setup", { env: r.dataset.env, value: v });
          r.querySelector(".line").outerHTML = `<span class="done">✓ Saved</span>`;
          m.remove(); r.querySelector(".ob-steps")?.remove();
          setup = null;
        } catch (e) { say(e.message, false); b.disabled = false; }
      };
      inp.onkeydown = (e) => { if (e.key === "Enter") b.click(); };
    });
    wire(el);
  }

  function apps() {
    const el = card(`<h2>Connect your apps</h2>
      <p class="lead">Gmail, Slack, Notion, Google Drive and hundreds more connect with a normal sign-in. No keys needed: CantoWork's connection service handles it, and your app logins stay with you.</p>
      <ul class="ob-list">
        <li><span>Open <b>Plugins</b>, pick an app, and sign in on the app's own page.</span></li>
        <li><span>CantoWork always asks before it sends, posts or deletes anything for you.</span></li>
      </ul>
      ${foot(true, { skip: "Later", nextLabel: "Open Plugins" })}`, 4);
    wire(el, { onNext: () => { finish(false); go("#/plugins"); }, onSkip: () => show(5) });
  }

  function done() {
    const el = card(`<h2>${hasKey ? "You're all set" : "Almost there"}</h2>
      <p class="lead">${hasKey ? "Ask CantoWork for anything: research, emails, a website, a video. Want a one-minute look around first?"
        : "CantoWork needs an AI key before it can chat. Add one any time in Settings → Providers & keys, or from the card on the home screen."}</p>
      <div class="ob-foot"><button class="btn btn-ghost" data-back>Back</button><span class="sp"></span>
        <button class="ob-skip" data-close>Start using CantoWork</button>
        <button class="btn btn-primary" data-tour>Show me around</button></div>`, 5);
    el.querySelector("[data-back]").onclick = () => show(4);
    el.querySelector("[data-close]").onclick = () => finish(false);
    el.querySelector("[data-tour]").onclick = () => finish(true);
  }

  function finish(tour) {
    prefs.set(DONE, true);
    scrim?.remove(); scrim = null;
    window.checkSetup?.();
    if (tour) setTimeout(() => window.CantoTour?.start(), 250);
  }

  async function open(at = 0) {
    if (scrim) return;
    if (!document.getElementById("ob-css")) {
      const st = document.createElement("style"); st.id = "ob-css"; st.textContent = css; document.head.appendChild(st);
    }
    try { hasKey = ((await api("/api/providers", { timeout: 5000 })).providers || []).some((p) => p.has_key); } catch { /* offline */ }
    scrim = document.createElement("div");
    scrim.className = "scrim ob-scrim";
    document.body.appendChild(scrim);
    show(at);
  }

  /* first run: no AI key yet and the set-up never finished */
  async function maybeOpen() {
    if (prefs.get(DONE, false)) return;
    let providers;
    try { providers = (await api("/api/providers", { timeout: 6000 })).providers || []; } catch { return; }
    if (providers.some((p) => p.has_key || !p.is_default)) { prefs.set(DONE, true); return; }   // already set up
    open(0);
  }

  window.CantoSetup = { open, reset: () => prefs.set(DONE, false) };
  window.addEventListener("DOMContentLoaded", () => setTimeout(maybeOpen, 250));
})();
