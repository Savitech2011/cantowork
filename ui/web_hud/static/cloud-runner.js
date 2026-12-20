/* ═══════════════════════════════════════════════════════════════════════
   Cloud runner set-up: the pop-up that turns on "Run in the cloud" with
   the person's OWN keys (open-source CantoWork never pays for anyone's runs).
     CloudRunner.ensure()        → true once the runner is set up (opens the pop-up if needed)
     CloudRunner.open()          → the pop-up, to set up or change the keys
     CloudRunner.mountCard(el)   → the "Cloud runner" card in Settings → Set up
   Backend: /api/cloud-runner (core/cloud_automations.py → Edge Function cloud-runner-keys).
   Self-contained: brings its own styles (secrets-ui.css look) and helpers.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
(() => {
  const API = `${location.protocol}//${location.hostname}:${location.port || 5000}`;
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  async function call(method, body) {
    const r = await fetch(API + "/api/cloud-runner", { method, headers: { "Content-Type": "application/json" },
      body: body ? JSON.stringify(body) : undefined, signal: AbortSignal.timeout(45000) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || "CantoWork isn't responding.");
    return j;
  }
  const KEY_URLS = { openrouter: "https://openrouter.ai/keys", google_gemini: "https://aistudio.google.com/apikey",
    groq: "https://console.groq.com/keys", zai: "https://z.ai/manage-apikey/apikey-list" };
  const KEY_STEPS = {
    openrouter: "sign up or sign in → Create Key → Create → copy the key (starts with sk-or-) → paste it above.",
    google_gemini: "sign in with Google → Create API key → copy the key (starts with AIza) → paste it above.",
    groq: "sign in → Create API Key → copy it (starts with gsk_) → paste it above.",
    zai: "sign in → Add new API key → copy it → paste it above.",
  };

  const CSS = `
  dialog.cr { margin: auto; border: 0; border-radius: 20px; padding: 0; width: min(560px, 94vw); max-height: 90vh; background: var(--card, #fff); color: var(--ink, #16161b);
    box-shadow: 0 30px 80px -20px rgba(20,20,40,.35); font-family: inherit; }
  .cr-steps { display: block; margin-top: 6px; line-height: 1.5; }
  .cr-steps a { color: #5546e8; font-weight: 500; }
  dialog.cr::backdrop { background: rgba(15,14,22,.32); backdrop-filter: blur(3px); }
  .cr-in { padding: 24px 24px 18px; display: flex; flex-direction: column; gap: 16px; overflow: auto; max-height: 90vh; box-sizing: border-box; }
  .cr-in h2 { margin: 0; font-size: 19px; font-weight: 600; letter-spacing: -0.02em; }
  .cr-lead { margin: -8px 0 0; font-size: 13.5px; color: var(--ink-2, #3a3a46); line-height: 1.6; }
  .cr-step { display: flex; gap: 12px; align-items: flex-start; }
  .cr-n { width: 24px; height: 24px; flex: none; border-radius: 50%; display: grid; place-items: center; font-size: 12px; font-weight: 600;
    background: var(--paper-2, #f3f3f6); box-shadow: inset 0 0 0 1px var(--line-2, #e2e2e8); }
  .cr-n.ok { background: #10b981; color: #fff; box-shadow: none; }
  .cr-b { flex: 1; min-width: 0; display: flex; flex-direction: column; gap: 7px; }
  .cr-b b { font-size: 13.5px; font-weight: 600; }
  .cr-b small { font-size: 12.5px; color: var(--muted, #6b6b78); line-height: 1.5; }
  .cr-b a { color: #5546e8; }
  .cr-row { display: flex; gap: 8px; flex-wrap: wrap; }
  .cr-row select, .cr-row input { height: 36px; border-radius: 10px; border: 1px solid var(--line-2, #e2e2e8); background: var(--paper, #fafafb);
    padding: 0 10px; font: inherit; font-size: 13px; color: inherit; outline: none; }
  .cr-row input { flex: 1; min-width: 180px; }
  .cr-row input:focus, .cr-row select:focus { border-color: #6b5cff; box-shadow: 0 0 0 3px rgba(107,92,255,.15); }
  .cr-opt { display: flex; align-items: center; gap: 8px; font-size: 13px; cursor: pointer; }
  .cr-note { font-size: 12px; color: var(--faint, #8a8a96); line-height: 1.55; padding: 10px 12px; border-radius: 11px; background: var(--paper-2, #f3f3f6); }
  .cr-msg { font-size: 13px; color: var(--danger, #c0392b); }
  .cr-msg:empty { display: none; }
  .cr-acts { display: flex; justify-content: flex-end; gap: 8px; }
  .cr-btn { height: 36px; padding: 0 16px; border-radius: 999px; border: 0; font: inherit; font-size: 13.5px; font-weight: 500; cursor: pointer;
    background: var(--paper-2, #f3f3f6); color: inherit; box-shadow: inset 0 0 0 1px var(--line-2, #e2e2e8); }
  .cr-btn.pri { background: #6b5cff; color: #fff; box-shadow: 0 8px 20px -10px rgba(107,92,255,.8); }
  .cr-btn.pri:hover:not(:disabled) { background: #5546e8; }
  .cr-btn:disabled { opacity: .6; cursor: default; }
  .cr-card { background: var(--card, #fff); border-radius: 16px; box-shadow: var(--shadow-card, 0 1px 3px rgba(0,0,0,.08)); padding: 16px 18px; display: flex; gap: 14px; align-items: center; }
  .cr-card .t { flex: 1; min-width: 0; }
  .cr-card b { display: block; font-size: 15px; font-weight: 600; }
  .cr-card small { display: block; font-size: 12.5px; color: var(--muted, #6b6b78); margin-top: 3px; line-height: 1.5; }
  .cr-pill { height: 24px; padding: 0 10px; border-radius: 999px; font-size: 12px; font-weight: 500; display: inline-flex; align-items: center; gap: 6px;
    background: var(--paper-2, #f3f3f6); color: var(--muted, #6b6b78); flex: none; }
  .cr-pill.on { background: rgba(16,185,129,.12); color: #0b8a63; }
  [data-theme="dark"] .cr-b a { color: #a49bff; }
  `;
  function styles() {
    if (document.getElementById("cr-css")) return;
    const s = document.createElement("style"); s.id = "cr-css"; s.textContent = CSS; document.head.appendChild(s);
  }

  /** Resolves true when the runner ends up set up, false if the person cancels. */
  async function open() {
    styles();
    let st;
    try { st = await call("GET"); } catch (e) { alert(e.message); return false; }
    return new Promise((resolve) => {
      const d = document.createElement("dialog");
      d.className = "cr";
      document.body.appendChild(d);
      const done = (v) => { d.close(); d.remove(); resolve(v); };
      d.addEventListener("cancel", (e) => { e.preventDefault(); done(false); });
      render();

      function render() {
        if (!st.signed_in) {
          d.innerHTML = `<div class="cr-in">
            <h2>Run automations in the cloud</h2>
            <p class="cr-lead">The cloud runs your automations even when this PC is off. It needs a free CantoWork account so it knows whose tasks it's running, and your own AI key.</p>
            <div class="cr-step"><span class="cr-n">1</span><div class="cr-b"><b>Create a free account or sign in</b>
              <small>CantoWork restarts and opens your browser. Your chats, settings and keys on this PC stay as they are. Then press “Run in the cloud” again.</small></div></div>
            <div class="cr-acts"><button class="cr-btn" data-x>Not now</button><button class="cr-btn pri" data-signin>Sign up or sign in</button></div></div>`;
          d.querySelector("[data-x]").onclick = () => done(false);
          d.querySelector("[data-signin]").onclick = () => {
            const pw = (window.top || window).pywebview?.api;
            if (pw?.switch_account) { done(false); pw.switch_account(); }
            else { alert("Open Settings → General → Sign up or sign in."); done(false); }
          };
          if (!d.open) d.showModal();
          return;
        }
        const saved = st.local_ai || [];
        const first = (st.configured && st.ai_provider) || saved[0]?.id || "openrouter";
        d.innerHTML = `<div class="cr-in">
          <h2>${st.configured ? "Cloud runner keys" : "Set up the cloud runner"}</h2>
          <p class="cr-lead">Cloud automations run on <b>your own keys</b>, so you stay in control of what's used and what it costs. Most providers have a free tier.</p>
          <div class="cr-step"><span class="cr-n ok">✓</span><div class="cr-b"><b>Signed in</b><small>Your cloud tasks belong to your CantoWork account.</small></div></div>
          <div class="cr-step"><span class="cr-n">2</span><div class="cr-b"><b>Your AI key</b>
            <small>Writes the results. ${st.configured ? `Now using ${esc((st.providers.find((p) => p.id === st.ai_provider) || {}).name || st.ai_provider)}.` : ""}</small>
            <div class="cr-row"><select id="cr-prov">${st.providers.map((p) => `<option value="${p.id}" ${p.id === first ? "selected" : ""}>${esc(p.name)}</option>`).join("")}</select></div>
            <label class="cr-opt" id="cr-use-wrap"><input type="checkbox" id="cr-use"> <span id="cr-use-l"></span></label>
            <div class="cr-row" id="cr-key-row"><input id="cr-key" type="password" autocomplete="off" spellcheck="false" placeholder="Paste your AI key"></div>
            <small class="cr-steps">Visit <a id="cr-get" target="_blank" rel="noopener"></a> → <span id="cr-steps"></span></small></div></div>
          <div class="cr-step"><span class="cr-n">3</span><div class="cr-b"><b>Web search key (optional)</b>
            <small>Without a key, research tasks still search for free: news works well, general web results are basic. A free Tavily key (1,000 searches a month) gives much better web results. ${st.has_search ? "A Tavily key is saved." : ""}</small>
            ${st.local_search ? `<label class="cr-opt"><input type="checkbox" id="cr-suse" checked> Use the Tavily key saved in this app</label>` : ""}
            <div class="cr-row" id="cr-skey-row" ${st.local_search ? "hidden" : ""}><input id="cr-skey" type="password" autocomplete="off" spellcheck="false" placeholder="${st.has_search ? "Saved · paste a new one to replace it" : "Paste your Tavily key (optional)"}"></div>
            <small class="cr-steps">Visit <a href="https://app.tavily.com" target="_blank" rel="noopener">app.tavily.com</a> → sign up or sign in → Overview → copy your API key (starts with tvly-) → paste it above.</small></div></div>
          <div class="cr-note">Your keys are checked, then encrypted in the CantoWork cloud and used only for your cloud automations, never shown again or shared. Emails are sent through the apps you connected. Remove the keys any time in Settings → Set up.</div>
          <div class="cr-msg" id="cr-msg"></div>
          <div class="cr-acts"><button class="cr-btn" data-x>Cancel</button><button class="cr-btn pri" id="cr-save">${st.configured ? "Save keys" : "Turn on the cloud runner"}</button></div></div>`;
        const $ = (id) => d.querySelector("#" + id);
        const sync = () => {
          const pid = $("cr-prov").value, has = saved.some((p) => p.id === pid);
          $("cr-use-wrap").hidden = !has;
          $("cr-use").checked = has && $("cr-use").dataset.touched !== "1" ? true : $("cr-use").checked && has;
          $("cr-use-l").textContent = `Use the ${(st.providers.find((p) => p.id === pid) || {}).name} key saved in this app`;
          $("cr-key-row").hidden = has && $("cr-use").checked;
          $("cr-get").href = KEY_URLS[pid] || "#";
          $("cr-get").textContent = (KEY_URLS[pid] || "").replace(/^https?:\/\//, "");
          $("cr-steps").textContent = KEY_STEPS[pid] || "";
        };
        $("cr-prov").onchange = sync;
        $("cr-use").onchange = () => { $("cr-use").dataset.touched = "1"; sync(); };
        if ($("cr-suse")) $("cr-suse").onchange = () => { $("cr-skey-row").hidden = $("cr-suse").checked; };
        sync();
        d.querySelector("[data-x]").onclick = () => done(false);
        $("cr-save").onclick = async () => {
          const b = $("cr-save"); b.disabled = true; b.textContent = "Checking your keys…"; $("cr-msg").textContent = "";
          const pid = $("cr-prov").value, useSaved = !$("cr-use-wrap").hidden && $("cr-use").checked;
          const useSearch = !!$("cr-suse")?.checked;
          try {
            st = await call("POST", { ai_provider: pid, use_saved_ai: useSaved, ai_key: useSaved ? "" : $("cr-key").value,
              use_saved_search: useSearch, search_key: useSearch ? "" : ($("cr-skey")?.value || "") });
            done(true);
          } catch (e) {
            $("cr-msg").textContent = e.message;
            b.disabled = false; b.textContent = st.configured ? "Save keys" : "Turn on the cloud runner";
          }
        };
        if (!d.open) d.showModal();
      }
    });
  }

  /** "Run in the cloud": make sure the runner is set up first. */
  async function ensure() {
    try {
      const st = await call("GET");
      if (st.signed_in && st.configured) return true;
    } catch { /* fall through to the pop-up, which shows the error */ }
    return open();
  }

  async function mountCard(el) {
    if (!el) return;
    styles();
    let st;
    try { st = await call("GET"); } catch (e) { el.innerHTML = ""; return; }
    const name = (st.providers.find((p) => p.id === st.ai_provider) || {}).name || st.ai_provider;
    el.innerHTML = `<div class="cr-card"><div class="t"><b>Cloud runner</b>
      <small>${st.configured ? `On, using your ${esc(name)} key${st.has_search ? " and your Tavily key" : ""}. Runs your cloud automations with this PC off.`
        : st.signed_in ? "Off. Turn it on to run automations with this PC off, on your own AI key."
        : "Off. Needs a free CantoWork account and your own AI key, so automations can run with this PC off."}</small></div>
      <span class="cr-pill ${st.configured ? "on" : ""}">${st.configured ? "On" : "Off"}</span>
      <button class="cr-btn ${st.configured ? "" : "pri"}" data-set>${st.configured ? "Change keys" : "Set up"}</button>
      ${st.configured ? `<button class="cr-btn" data-off>Turn off</button>` : ""}</div>`;
    el.querySelector("[data-set]").onclick = async () => { await open(); mountCard(el); };
    const off = el.querySelector("[data-off]");
    if (off) off.onclick = async () => {
      if (!confirm("Turn off the cloud runner? Your keys are deleted from the CantoWork cloud and your cloud automations move back to this PC.")) return;
      off.disabled = true;
      try { const r = await call("DELETE"); alert(`Cloud runner off. ${r.moved || 0} automation(s) moved back to this PC.`); }
      catch (e) { alert(e.message); }
      mountCard(el);
    };
  }

  window.CloudRunner = { open, ensure, mountCard };
})();
