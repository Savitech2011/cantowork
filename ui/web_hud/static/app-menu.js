/* ═══════════════════════════════════════════════════════════════════════
   CantoWork app menu + Help, Troubleshoot and Developer settings.
   The ☰ button (and Alt / F10) opens File · Edit · View · Go · Developer ·
   Help, like other desktop apps. Backed by /api/support/* in web_server.py.
   Loaded after app.js and uses its globals (api, go, toast, modal, icon…).
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
(() => {
  ICONS.menu = '<path d="M4 6h16M4 12h16M4 18h16"/>';
  ICONS.bug = '<path d="M8 2l1.9 1.9M16 2l-1.9 1.9"/><rect x="7" y="6" width="10" height="14" rx="5"/><path d="M12 20v-9M7 13H3m18 0h-4M4 7l3 2m13-2-3 2M4 19l3-2m13 2-3-2"/>';
  ICONS.folder = '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>';
  ICONS.download = '<path d="M12 3v12m0 0-4-4m4 4 4-4M4 19h16"/>';
  ICONS.power = '<path d="M12 2v10"/><path d="M18.4 6.6a9 9 0 1 1-12.8 0"/>';
  ICONS.keyboard = '<rect x="2" y="6" width="20" height="12" rx="2"/><path d="M6 10h.01M10 10h.01M14 10h.01M18 10h.01M7 14h10"/>';
  ICONS.zoomIn = '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M11 8v6M8 11h6"/>';
  ICONS.zoomOut = '<circle cx="11" cy="11" r="7"/><path d="m20 20-3.5-3.5M8 11h6"/>';
  ICONS.maximize = '<path d="M8 3H5a2 2 0 0 0-2 2v3m18 0V5a2 2 0 0 0-2-2h-3m0 18h3a2 2 0 0 0 2-2v-3M3 16v3a2 2 0 0 0 2 2h3"/>';
  ICONS.undo = '<path d="M9 14 4 9l5-5"/><path d="M4 9h11a5 5 0 0 1 0 10h-3"/>';
  ICONS.redo = '<path d="m15 14 5-5-5-5"/><path d="M20 9H9a5 5 0 0 0 0 10h3"/>';
  ICONS.arrowLeft = '<path d="M19 12H5m7 7-7-7 7-7"/>';
  ICONS.lifebuoy = '<circle cx="12" cy="12" r="9"/><circle cx="12" cy="12" r="4"/><path d="m5.6 5.6 3.6 3.6m5.6 5.6 3.6 3.6m0-12.8-3.6 3.6m-5.6 5.6-3.6 3.6"/>';

  const SITE = "https://cantowork.vercel.app/";
  const native = () => window.pywebview?.api;
  const IN_APP = () => !!native();

  /* ── actions ─────────────────────────────────────────────────────────── */
  const ZOOM_STEPS = [0.67, 0.75, 0.8, 0.9, 1, 1.1, 1.25, 1.5, 1.75, 2];
  function applyZoom() {
    const z = prefs.get("zoom", 1);
    document.documentElement.style.zoom = z === 1 ? "" : String(z);
  }
  function zoom(dir) {
    const cur = prefs.get("zoom", 1);
    let i = ZOOM_STEPS.findIndex((s) => s >= cur - 0.001);
    if (i < 0) i = 4;
    const next = dir === 0 ? 1 : ZOOM_STEPS[Math.max(0, Math.min(ZOOM_STEPS.length - 1, i + dir))];
    prefs.set("zoom", next);
    applyZoom();
    toast(`Zoom ${Math.round(next * 100)}%`);
  }
  function editCmd(cmd) {
    // the menu took focus away from the field; give it back first
    if (lastFocus && document.contains(lastFocus)) lastFocus.focus();
    try {
      if (cmd === "paste" && navigator.clipboard?.readText) {
        navigator.clipboard.readText().then((t) => document.execCommand("insertText", false, t)).catch(() => toast("Press Ctrl V to paste", true));
        return;
      }
      if (!document.execCommand(cmd)) throw new Error();
    } catch { toast(`Press ${{ undo: "Ctrl Z", redo: "Ctrl Y", cut: "Ctrl X", copy: "Ctrl C", selectAll: "Ctrl A" }[cmd] || ""} instead`, true); }
  }
  let lastFocus = null;
  document.addEventListener("focusin", (e) => {
    if (!e.target.closest?.(".appmenu")) lastFocus = e.target;
  });

  async function restartApp() {
    if (!IN_APP()) { toast("Restart works in the CantoWork desktop app. Reloading this page instead."); setTimeout(() => location.reload(), 900); return; }
    toast("Restarting CantoWork…");
    await sleep(400);
    try { await native().restart_app(); } catch (err) { toast("Couldn't restart: " + err.message, true); }
  }
  async function quitApp() {
    if (IN_APP()) native().quit(); else window.close();
  }
  async function toggleFullscreen() {
    if (IN_APP() && native().toggle_fullscreen) return native().toggle_fullscreen();
    if (document.fullscreenElement) document.exitFullscreen(); else document.documentElement.requestFullscreen?.();
  }
  async function openFolder(what) {
    try { await api("/api/support/open", { method: "POST", body: JSON.stringify({ what }) }); }
    catch (err) { toast("Couldn't open the folder (" + err.message + ")", true); }
  }
  async function copyDiagnostics() {
    try {
      const r = await api("/api/support/diagnostics", { timeout: 10000 });
      await navigator.clipboard.writeText(r.text);
      toast("Diagnostics copied — no keys or passwords included");
    } catch (err) { toast("Couldn't copy diagnostics (" + err.message + ")", true); }
  }
  async function exportBundle() {
    toast("Building a support bundle…");
    try {
      const r = await api("/api/support/bundle", { method: "POST", timeout: 30000 });
      const m = modal(`<h4>Support bundle saved</h4>
        <p>It's in your Downloads folder:\n<code>${esc(r.path)}</code>\n\nIt holds diagnostics and recent logs. Keys, tokens and passwords were removed, and your chats and files aren't included. Attach it when you contact support.</p>
        <div class="actions"><button class="btn btn-secondary btn-sm" data-x>Close</button><button class="btn btn-primary btn-sm" id="sb-site">Contact support</button></div>`);
      m.el.querySelector("#sb-site").onclick = () => { openExternal(SITE); m.close(); };
    } catch (err) { toast("Couldn't build the bundle (" + err.message + ")", true); }
  }
  async function checkUpdates(quiet = false) {
    try {
      const r = await api("/api/support/update", { timeout: 12000 });
      if (r.update_available) {
        const m = modal(`<h4>CantoWork ${esc(r.latest)} is available</h4><p>You have ${esc(r.current)}. Download the new installer to update — your chats and settings stay.</p>
          <div class="actions"><button class="btn btn-secondary btn-sm" data-x>Later</button><button class="btn btn-primary btn-sm" id="up-go">Download</button></div>`);
        m.el.querySelector("#up-go").onclick = () => { openExternal(r.download_url); m.close(); };
      } else if (!quiet) toast(`You're up to date (version ${r.current})`);
      return r;
    } catch (err) {
      if (!quiet) toast("Couldn't check for updates right now. Try again later.", true);
      return null;
    }
  }
  function openExternal(url) { window.open(url, "_blank", "noopener"); }
  function resetPrefs() {
    const m = modal(`<h4>Reset app preferences?</h4><p>Theme, zoom, sidebar layout, and on/off switches in this window go back to their defaults. Your chats, files, keys, memory and account are not touched.</p>
      <div class="actions"><button class="btn btn-secondary btn-sm" data-x>Cancel</button><button class="btn btn-danger btn-sm" id="rp-go">Reset</button></div>`);
    m.el.querySelector("#rp-go").onclick = () => {
      try {
        Object.keys(localStorage).filter((k) => k.startsWith("cw:") || k.startsWith("cw-")).forEach((k) => localStorage.removeItem(k));
      } catch { /* storage blocked */ }
      location.reload();
    };
  }
  function devToolsHint() {
    if (devState.active) toast("Press F12, or right-click anywhere and choose Inspect");
    else {
      toast("Turn on Developer mode first, then restart", false, () => go("#/settings/developer"));
    }
  }
  function shortcuts() {
    const rows = [
      ["New chat", "Ctrl N"], ["Search chats, tools and settings", "Ctrl K"], ["Toggle sidebar", "Ctrl B"],
      ["Settings", "Ctrl ,"], ["Open the app menu", "Alt or F10"], ["Zoom in / out / reset", "Ctrl + · Ctrl − · Ctrl 0"],
      ["Reload window", "Ctrl R"], ["Full screen", "F11"], ["Back / forward", "Alt ← · Alt →"],
      ["DevTools (Developer mode)", "F12"], ["Close menus and dialogs", "Esc"],
    ];
    modal(`<h4>Keyboard shortcuts</h4><div class="am-keys">${rows.map(([a, b]) => `<div><span>${esc(a)}</span><span class="kbd">${esc(b)}</span></div>`).join("")}</div>
      <div class="actions"><button class="btn btn-secondary btn-sm" data-x>Close</button></div>`);
  }
  function about() {
    modal(`<div class="am-about"><img src="logo.svg" alt=""><div><h4>CantoWork</h4><p>Version ${esc(S.version || "—")}<br>Your AI coworker.</p></div></div>
      <div class="actions"><button class="btn btn-secondary btn-sm" id="ab-up">Check for updates</button><button class="btn btn-primary btn-sm" data-x>Close</button></div>`)
      .el.querySelector("#ab-up").onclick = () => checkUpdates();
  }

  /* ── menu model ─────────────────────────────────────────────────────── */
  function menus() {
    const studios = Object.entries(MODULES).slice(0, 12).map(([id, m]) => ({ label: m.title, icon: m.icon, run: () => openModule(id) }));
    return [
      ["File", [
        { label: "New chat", icon: "edit", kbd: "Ctrl N", run: () => newChat() },
        { label: "Search", icon: "search", kbd: "Ctrl K", run: () => palette() },
        { sep: true },
        { label: "Settings", icon: "settings", kbd: "Ctrl ,", run: () => go("#/settings/general") },
        { sep: true },
        { label: "Restart CantoWork", icon: "refresh", run: restartApp },
        { label: "Quit", icon: "power", run: quitApp },
      ]],
      ["Edit", [
        { label: "Undo", icon: "undo", kbd: "Ctrl Z", run: () => editCmd("undo") },
        { label: "Redo", icon: "redo", kbd: "Ctrl Y", run: () => editCmd("redo") },
        { sep: true },
        { label: "Cut", kbd: "Ctrl X", run: () => editCmd("cut") },
        { label: "Copy", icon: "copy", kbd: "Ctrl C", run: () => editCmd("copy") },
        { label: "Paste", kbd: "Ctrl V", run: () => editCmd("paste") },
        { label: "Select all", kbd: "Ctrl A", run: () => editCmd("selectAll") },
      ]],
      ["View", [
        { label: "Toggle sidebar", icon: "sidebar", kbd: "Ctrl B", run: () => toggleSidebar() },
        { label: "Full screen", icon: "maximize", kbd: "F11", run: toggleFullscreen },
        { sep: true },
        { label: "Zoom in", icon: "zoomIn", kbd: "Ctrl +", run: () => zoom(1) },
        { label: "Zoom out", icon: "zoomOut", kbd: "Ctrl −", run: () => zoom(-1) },
        { label: "Actual size", kbd: "Ctrl 0", run: () => zoom(0) },
        { sep: true },
        { label: "Light", icon: "sun", checked: themePref() === "light", run: () => setTheme("light") },
        { label: "Dark", icon: "moon", checked: themePref() === "dark", run: () => setTheme("dark") },
        { label: "Match system", icon: "monitor", checked: themePref() === "system", run: () => setTheme("system") },
        { sep: true },
        { label: "Reload window", icon: "refresh", kbd: "Ctrl R", run: () => location.reload() },
      ]],
      ["Go", [
        { label: "Home", icon: "home", run: () => go("#/home") },
        { label: "Back", icon: "arrowLeft", kbd: "Alt ←", run: () => history.back() },
        { label: "Forward", icon: "arrowRight", kbd: "Alt →", run: () => history.forward() },
        { sep: true },
        { label: "CantoCode", icon: "code", run: () => openProduct("code") },
        { label: "Canto Design", icon: "design", run: () => openProduct("design") },
        { sep: true },
        ...studios,
      ]],
      ["Developer", [
        { label: devState.enabled ? "Developer mode is on" : "Turn on Developer mode", icon: "terminal", checked: devState.enabled, run: () => go("#/settings/developer") },
        { label: "Open DevTools", icon: "code", kbd: "F12", run: devToolsHint },
        { sep: true },
        { label: "View logs", icon: "list", run: () => go("#/settings/developer") },
        { label: "Show log file", icon: "file", run: () => openFolder("logs") },
        { label: "Open data folder", icon: "folder", run: () => openFolder("data") },
        { label: "Open config (.env)", icon: "key", run: () => openFolder("config") },
        { sep: true },
        { label: "Copy diagnostics", icon: "copy", run: copyDiagnostics },
        { label: "Reload window", icon: "refresh", kbd: "Ctrl R", run: () => location.reload() },
        { label: "Restart CantoWork", icon: "power", run: restartApp },
      ]],
      ["Help", [
        { label: "Set up CantoWork", icon: "key", run: () => window.CantoSetup?.open(0) },
        { label: "Show me around", icon: "compass", run: () => window.CantoTour?.start() },
        { label: "Tour steps", icon: "listChecks", run: () => window.CantoTour?.steps() },
        { sep: true },
        { label: "Troubleshooting", icon: "lifebuoy", run: () => go("#/settings/troubleshoot") },
        { label: "Keyboard shortcuts", icon: "keyboard", run: shortcuts },
        { label: "Help center", icon: "external", run: () => openExternal(SITE) },
        { sep: true },
        { label: "Report a problem", icon: "bug", run: exportBundle },
        { label: "Check for updates", icon: "download", run: () => checkUpdates() },
        { sep: true },
        { label: "About CantoWork", icon: "info", run: about },
      ]],
    ];
  }

  /* ── cascading menu ─────────────────────────────────────────────────── */
  let root = null, sub = null, subFor = -1, rootSel = 0;
  function closeAppMenu() {
    root?.remove(); sub?.remove(); root = sub = null; subFor = -1;
    $("am-btn")?.classList.remove("on");
  }
  function itemEl(it) {
    const b = document.createElement("button");
    b.className = "menu-item";
    b.innerHTML = `<span class="am-ic">${it.icon ? icon(it.icon) : ""}</span><span class="am-l">${esc(it.label)}</span>`
      + (it.checked ? icon("check", "sm check") : "") + (it.kbd ? `<span class="am-k">${esc(it.kbd)}</span>` : "")
      + (it.children ? `<span class="am-k">${icon("chevRight", "sm")}</span>` : "");
    return b;
  }
  function openSub(i) {
    if (subFor === i && sub) return;
    sub?.remove();
    rootSel = i;
    root.querySelectorAll(":scope > .menu-item").forEach((x, j) => x.classList.toggle("sel", j === i));
    const [, items] = menus()[i];
    sub = document.createElement("div");
    sub.className = "menu appmenu am-sub";
    for (const it of items) {
      if (it.sep) { sub.insertAdjacentHTML("beforeend", '<div class="menu-sep"></div>'); continue; }
      const b = itemEl(it);
      b.onclick = (e) => { e.stopPropagation(); closeAppMenu(); it.run?.(); };
      sub.appendChild(b);
    }
    document.body.appendChild(sub);
    const r = root.querySelectorAll(":scope > .menu-item")[i].getBoundingClientRect();
    const rr = root.getBoundingClientRect();
    let left = rr.right + 4;
    if (left + sub.offsetWidth > innerWidth - 8) left = Math.max(8, rr.left - sub.offsetWidth - 4);
    let top = r.top - 6;
    if (top + sub.offsetHeight > innerHeight - 8) top = Math.max(8, innerHeight - sub.offsetHeight - 8);
    sub.style.left = left + "px"; sub.style.top = top + "px";
    subFor = i;
  }
  function openAppMenu(anchor, at = 0) {
    if (root) { closeAppMenu(); return; }
    closeMenus();
    refreshDev();
    root = document.createElement("div");
    root.className = "menu appmenu am-root";
    menus().forEach(([name], i) => {
      const b = itemEl({ label: name, children: true });
      b.onmouseenter = () => openSub(i);
      b.onclick = (e) => { e.stopPropagation(); openSub(i); };
      root.appendChild(b);
    });
    document.body.appendChild(root);
    const r = (anchor || $("am-btn") || document.body).getBoundingClientRect();
    root.style.left = Math.max(8, r.left) + "px";
    root.style.top = (anchor ? r.bottom + 6 : 8) + "px";
    $("am-btn")?.classList.add("on");
    openSub(at);
  }
  document.addEventListener("mousedown", (e) => {
    if (root && !root.contains(e.target) && !sub?.contains(e.target) && !e.target.closest("#am-btn")) closeAppMenu();
  });
  window.addEventListener("blur", closeAppMenu);
  /* right-click ☰ → straight to Help (tour steps, troubleshooting…) */
  document.addEventListener("contextmenu", (e) => {
    const b = e.target.closest?.("#am-btn");
    if (!b) return;
    e.preventDefault();
    closeAppMenu();
    openAppMenu(b, menus().findIndex(([n]) => n === "Help"));
  });
  window.addEventListener("resize", closeAppMenu);

  /* keyboard: Alt / F10 opens, arrows move, plus app-wide shortcuts */
  let altAlone = false;
  document.addEventListener("keydown", (e) => {
    if (e.key === "Alt") { altAlone = true; return; }
    altAlone = false;
    const k = e.key;
    if (root) {
      const n = menus().length;
      const items = sub ? [...sub.querySelectorAll(".menu-item")] : [];
      const cur = items.findIndex((x) => x.classList.contains("sel"));
      if (k === "Escape") { e.preventDefault(); closeAppMenu(); return; }
      if (k === "ArrowRight") { e.preventDefault(); subFor = -1; openSub((rootSel + 1) % n); return; }
      if (k === "ArrowLeft") { e.preventDefault(); subFor = -1; openSub((rootSel - 1 + n) % n); return; }
      if (k === "ArrowDown" || k === "ArrowUp") {
        e.preventDefault();
        const nx = cur < 0 ? (k === "ArrowDown" ? 0 : items.length - 1) : (cur + (k === "ArrowDown" ? 1 : -1) + items.length) % items.length;
        items.forEach((x, j) => x.classList.toggle("sel", j === nx));
        return;
      }
      if (k === "Enter" && cur >= 0) { e.preventDefault(); items[cur].click(); return; }
    }
    if (k === "F10") { e.preventDefault(); openAppMenu($("am-btn")); }
    else if (k === "F11") { e.preventDefault(); toggleFullscreen(); }
    else if (k === "F12" && !devState.active) { devToolsHint(); }
    else if (e.ctrlKey && (k === "=" || k === "+")) { e.preventDefault(); zoom(1); }
    else if (e.ctrlKey && k === "-") { e.preventDefault(); zoom(-1); }
    else if (e.ctrlKey && k === "0") { e.preventDefault(); zoom(0); }
    else if (e.ctrlKey && !e.shiftKey && k.toLowerCase() === "r") { e.preventDefault(); location.reload(); }
    else if (e.altKey && k === "ArrowLeft") { e.preventDefault(); history.back(); }
    else if (e.altKey && k === "ArrowRight") { e.preventDefault(); history.forward(); }
  }, true);
  document.addEventListener("keyup", (e) => {
    if (e.key === "Alt" && altAlone) { e.preventDefault(); altAlone = false; openAppMenu($("am-btn")); }
  });
  document.addEventListener("mousedown", () => { altAlone = false; }, true);

  /* ── settings: Troubleshoot + Developer ─────────────────────────────── */
  const devState = { enabled: false, active: false };
  async function refreshDev() {
    try { Object.assign(devState, await api("/api/support/devmode", { timeout: 3000 })); } catch { /* offline */ }
    renderDev();
  }
  function renderDev() {
    const sw = $("sw-dev");
    if (!sw) return;
    sw.classList.toggle("on", devState.enabled);
    const note = $("dev-note");
    const pending = devState.enabled !== devState.active;
    note.textContent = pending
      ? (devState.enabled ? "Restart CantoWork to turn DevTools on." : "Restart CantoWork to turn DevTools off.")
      : devState.active ? "DevTools are on: press F12 or right-click → Inspect." : "Off.";
    $("dev-restart").classList.toggle("hidden", !pending);
    document.querySelectorAll(".dev-only").forEach((el) => el.classList.toggle("hidden", !devState.enabled));
  }

  let logLevel = "all", logTimer = null;
  async function loadLogs() {
    const box = $("dev-logs");
    if (!box) return;
    try {
      const r = await api(`/api/support/logs?lines=400&level=${logLevel}`, { timeout: 8000 });
      const atBottom = box.scrollTop + box.clientHeight >= box.scrollHeight - 30;
      box.textContent = r.lines.length ? r.lines.join("\n") : (logLevel === "error" ? "No errors logged." : "The log is empty. It fills up as CantoWork runs.");
      if (atBottom) box.scrollTop = box.scrollHeight;
      $("dev-logpath").textContent = r.path;
    } catch (err) { box.textContent = "Couldn't read the log (" + err.message + "). Is the CantoWork core running?"; }
  }
  async function loadDiag() {
    const host = $("diag-kv");
    if (!host) return;
    try {
      const { diagnostics: d } = await api("/api/support/diagnostics", { timeout: 10000 });
      const rows = [
        ["Version", d.app_version], ["Build", d.build], ["System", d.os], ["Core", d.core_running ? "Running" : "Not running"],
        ["Model", d.active_model], ["Port", d.port], ["Uptime", d.uptime], ["App memory", d.process_memory],
        ["Disk", d.disk_free], ["Errors in log", String(d.recent_errors)],
      ];
      host.innerHTML = rows.map(([k, v]) => `<div><span>${esc(k)}</span><b title="${esc(v)}">${esc(v ?? "—")}</b></div>`).join("");
      renderChecks(d);
    } catch (err) { host.innerHTML = `<div><span>Diagnostics</span><b>Unavailable (${esc(err.message)})</b></div>`; }
  }
  function renderChecks(d) {
    const out = $("ts-checks");
    if (!out) return;
    const checks = [
      [S.online, "Connected to the CantoWork core", "Can't reach the CantoWork core — try Restart CantoWork below."],
      [d.core_running, "The assistant is running", "The assistant hasn't started. Restart CantoWork; if it keeps happening, send a support bundle."],
      [(d.keys_set || []).length > 0, `AI provider keys found (${(d.keys_set || []).length})`, "No AI provider key found — add one in Providers & keys."],
      [!d.low_disk, "Enough free disk space", `Low disk space: ${d.disk_free}. Videos and downloads may fail.`],
      [d.recent_errors < 25, d.recent_errors ? `${d.recent_errors} error line${d.recent_errors === 1 ? "" : "s"} in the recent log` : "No recent errors in the log", `${d.recent_errors} error lines in the recent log — Report a problem saves them for support.`],
    ];
    out.innerHTML = checks.map(([ok, good, bad]) => `<div class="ts-check ${ok ? "ok" : "bad"}">${icon(ok ? "check" : "info", "sm")}<span>${esc(ok ? good : bad)}</span></div>`).join("");
    if (!(d.keys_set || []).length) {
      const a = document.createElement("button");
      a.className = "btn btn-secondary btn-sm"; a.textContent = "Add a key"; a.style.marginLeft = "auto";
      a.onclick = () => go("#/settings/providers");
      out.querySelectorAll(".ts-check.bad")[0]?.appendChild(a);
    }
  }

  function onTab(tab) {
    clearInterval(logTimer); logTimer = null;
    if (tab === "developer") {
      refreshDev(); loadDiag(); loadLogs();
      logTimer = setInterval(() => { if (S.view === "settings" && $("dev-autoref")?.classList.contains("on")) loadLogs(); }, 3000);
    }
    if (tab === "troubleshoot") loadDiag();
  }

  function wire() {
    const bind = (id, fn) => { const el = $(id); if (el) el.onclick = fn; };
    bind("am-btn", (e) => { e.stopPropagation(); openAppMenu(e.currentTarget); });
    bind("sw-dev", async () => {
      try {
        Object.assign(devState, await api("/api/support/devmode", { method: "POST", body: JSON.stringify({ enabled: !devState.enabled }) }));
        renderDev();
      } catch (err) { toast("Couldn't save (" + err.message + ")", true); }
    });
    bind("dev-restart", restartApp);
    bind("dev-autoref", (e) => e.currentTarget.classList.toggle("on"));
    bind("dev-refresh", loadLogs);
    bind("dev-copylogs", async () => { try { await navigator.clipboard.writeText($("dev-logs").textContent); toast("Log copied"); } catch { toast("Couldn't copy", true); } });
    bind("dev-openlog", () => openFolder("logs"));
    bind("dev-data", () => openFolder("data"));
    bind("dev-config", () => openFolder("config"));
    bind("dev-copydiag", copyDiagnostics);
    document.querySelectorAll("[data-loglevel]").forEach((b) => b.onclick = () => {
      logLevel = b.dataset.loglevel;
      document.querySelectorAll("[data-loglevel]").forEach((x) => x.classList.toggle("on", x === b));
      loadLogs();
    });
    bind("ts-reload", () => location.reload());
    bind("ts-restart", restartApp);
    bind("ts-reset", resetPrefs);
    bind("ts-bundle", exportBundle);
    bind("ts-copy", copyDiagnostics);
    bind("ts-recheck", loadDiag);
    bind("ts-help", () => openExternal(SITE));
    bind("about-update", () => checkUpdates());
    applyZoom();
    refreshDev();
  }

  window.CantoSupport = { onTab, openAppMenu, closeAppMenu, checkUpdates, exportBundle, restartApp };
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", wire); else wire();
})();
