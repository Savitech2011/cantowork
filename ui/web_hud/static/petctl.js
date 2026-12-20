/* ═══════════════════════════════════════════════════════════════════════
   Pet controls shared by CantoWork (app.html) and CantoCode (cantocode.html)
   window.CantoPet:
     state()            → {visible, character, speak, desktop}
     toggle()           → show (choosing a character first time) / hide
     choose(opts)       → character chooser with live 3D previews
     mountPicker(el)    → inline 3-character picker (settings page)
   Needs the three.js importmap in the page <head>.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  const API = `${location.protocol}//${location.hostname}:${location.port || 5000}`;
  const CHARS = [
    { id: "echo",  name: "Echo",  blurb: "Friendly and chatty. Loves a good conversation." },
    { id: "pixel", name: "Pixel", blurb: "Curious and sharp-eyed. Notices everything." },
    { id: "tempo", name: "Tempo", blurb: "Upbeat and creative. Always in rhythm." },
  ];
  let st = { visible: false, wanted: false, character: "", speak: true, desktop: true };
  const listeners = new Set();

  const css = `
  .pet-scrim { position: fixed; inset: 0; z-index: 200; display: grid; place-items: center; padding: 24px; background: rgba(10,10,14,.55); backdrop-filter: blur(6px); animation: pet-fade .15s; }
  @keyframes pet-fade { from { opacity: 0; } }
  .pet-modal { width: min(760px, 100%); padding: 28px; border-radius: 22px; background: var(--raised, var(--card, #fff)); color: var(--ink, #16161b);
    box-shadow: 0 0 0 1px rgba(127,127,140,.18), 0 30px 80px -24px rgba(0,0,0,.55); animation: pet-pop .22s cubic-bezier(.2,.8,.2,1); font-family: var(--sans, "Inter", "Segoe UI", system-ui, sans-serif); }
  @keyframes pet-pop { from { opacity: 0; transform: translateY(8px) scale(.98); } }
  .pet-modal h3 { margin: 0 0 6px; font-size: 21px; font-weight: 600; letter-spacing: -.02em; }
  .pet-modal p.sub { margin: 0 0 20px; color: var(--muted, #6d6d78); font-size: 14px; line-height: 1.55; }
  .pet-grid { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
  .pet-card { display: flex; flex-direction: column; align-items: stretch; padding: 0 0 14px; border: 0; border-radius: 18px; text-align: left; cursor: pointer;
    background: var(--hover, rgba(127,127,140,.08)); color: inherit; box-shadow: inset 0 0 0 1px rgba(127,127,140,.18); transition: box-shadow .15s, transform .15s; font: inherit; }
  .pet-card:hover { transform: translateY(-2px); }
  .pet-card.sel { box-shadow: inset 0 0 0 2px var(--iris, #6b5cff), 0 10px 26px -14px rgba(107,92,255,.7); }
  .pet-card canvas { width: 100%; height: 190px; display: block; }
  .pet-card b { display: block; padding: 0 14px; font-size: 15px; font-weight: 600; }
  .pet-card small { display: block; padding: 2px 14px 0; color: var(--muted, #6d6d78); font-size: 12.5px; line-height: 1.45; }
  .pet-actions { display: flex; justify-content: flex-end; gap: 8px; margin-top: 20px; }
  .pet-btn { height: 38px; padding: 0 16px; border: 0; border-radius: 10px; font: 500 13.5px var(--sans, "Inter", system-ui); cursor: pointer;
    background: var(--hover, rgba(127,127,140,.12)); color: inherit; }
  .pet-btn.primary { background: var(--ink, #16161b); color: var(--bg, var(--paper, #fff)); }
  .pet-btn.primary:hover { background: var(--iris, #6b5cff); color: #fff; }
  .pet-note { margin-top: 12px; font-size: 12.5px; color: var(--muted, #6d6d78); }
  .pet-inline { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 10px; }
  .pet-inline .pet-card canvas { height: 150px; }
  @media (max-width: 640px) { .pet-grid, .pet-inline { grid-template-columns: 1fr; } .pet-card canvas { height: 150px; } }`;
  const style = document.createElement("style"); style.textContent = css; document.head.appendChild(style);

  async function call(path, body) {
    const r = await fetch(API + path, body === undefined ? {} : { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
    const j = await r.json().catch(() => ({}));
    if (!r.ok) throw new Error(j.error || "Something went wrong.");
    return j;
  }
  function set(next) { st = { ...st, ...next }; listeners.forEach((f) => { try { f(st); } catch {} }); }
  async function refresh() { try { set(await call("/api/pet/state")); } catch {} return st; }

  let pet3d = null;
  async function three() {
    if (window.PixelCrew?.on) return window.PixelCrew; // pixel-preview
    pet3d = pet3d || (await import("./pet3d.js")); return pet3d; }

  function cards(host, selected, onPick) {
    const pets = [];
    let disposed = false;
    host.innerHTML = "";
    three().then(({ createPet }) => {
      if (disposed) return;
      for (const c of CHARS) {
        const b = document.createElement("button");
        b.type = "button";
        b.className = "pet-card" + (c.id === selected ? " sel" : "");
        b.innerHTML = `<canvas></canvas><b>${c.name}</b><small>${c.blurb}</small>`;
        host.appendChild(b);
        const p = createPet(b.querySelector("canvas"), c.id, { distance: 5.2 });
        pets.push(p);
        b.onmouseenter = () => p.react("hover");
        b.onclick = () => {
          host.querySelectorAll(".pet-card").forEach((x) => x.classList.remove("sel"));
          b.classList.add("sel"); p.react("happy"); onPick(c.id);
        };
      }
    }).catch(() => {
      if (!disposed) host.textContent = "Couldn't load the character previews. Close and try again.";
    });
    return () => { disposed = true; pets.forEach((p) => p.dispose()); };
  }

  function choose({ title = "Choose your pet", confirm = "Show pet" } = {}) {
    return new Promise((resolve) => {
      let pick = st.character || "echo";
      const scrim = document.createElement("div"); scrim.className = "pet-scrim";
      scrim.innerHTML = `<div class="pet-modal" role="dialog" aria-modal="true">
        <h3>${title}</h3>
        <p class="sub">Your pet lives on your desktop. Hover over it to say hi, chat with it, or just talk — it can do anything CantoWork and CantoCode can, and every conversation is saved here.</p>
        <div class="pet-grid"></div>
        <div class="pet-actions"><button class="pet-btn" data-x>Cancel</button><button class="pet-btn primary" data-ok>${confirm}</button></div>
        <div class="pet-note">You can change your pet any time in Settings.</div></div>`;
      document.body.appendChild(scrim);
      const dispose = cards(scrim.querySelector(".pet-grid"), pick, (id) => { pick = id; });
      const close = (v) => { dispose(); scrim.remove(); document.removeEventListener("keydown", onKey); resolve(v); };
      const onKey = (e) => { if (e.key === "Escape") close(null); };
      document.addEventListener("keydown", onKey);
      scrim.addEventListener("mousedown", (e) => { if (e.target === scrim) close(null); });
      scrim.querySelector("[data-x]").onclick = () => close(null);
      scrim.querySelector("[data-ok]").onclick = () => close(pick);
    });
  }

  async function show(character) {
    const r = await call("/api/pet/show", character ? { character } : {});
    if (r.need_character) {
      const c = await choose();
      if (!c) return st;
      return show(c);
    }
    set(r);
    return st;
  }
  async function hide() { set(await call("/api/pet/hide", {})); return st; }
  async function toggle() { await refresh(); return st.visible ? hide() : show(); }

  function mountPicker(host) {
    let dispose = null;
    const render = () => { dispose?.(); dispose = cards(host, st.character || "echo", async (id) => { try { set(await call("/api/pet/settings", { character: id })); } catch (e) { alert(e.message); } }); };
    refresh().then(render);
    host.classList.add("pet-inline");
    return () => dispose?.();
  }

  window.CantoPet = {
    state: () => st, refresh, show, hide, toggle, choose, mountPicker,
    setSpeak: async (v) => set(await call("/api/pet/settings", { speak: !!v })),
    onChange: (f) => { listeners.add(f); return () => listeners.delete(f); },
    _apply: set,
  };
  refresh();
})();
