/* Image and Videos — what Canto makes through Canto Design (the business has its
   own linked Canto Design project). Make a picture or a designed graphic with
   text, or a motion-graphics video / AI footage clip; watch progress; open one
   to download it, change it, make more like it, or continue in Canto Design.
   Documents live in apps/docs.js. Also defines the shared KIND_ICON. */
(function () {
  const { h, esc, icon, ago, api, toast } = Biz;
  const A = BizApps;
  const KIND_ICON = { doc: "docText", sheet: "table", deck: "layers", report: "docText", image: "image", video: "video", site: "layout", post: "heart", ad: "megaphone", product: "box" };
  A.KIND_ICON = KIND_ICON;
  const IMG_FORMATS = [["square", "Square post", 1080, 1080], ["portrait", "Portrait post", 1080, 1350], ["story", "Story / reel", 1080, 1920], ["landscape", "Landscape", 1920, 1080], ["banner", "Ad banner", 1200, 628]];
  const VID_FORMATS = [["vertical", "Vertical (reels, TikTok)", 1080, 1920], ["square", "Square", 1080, 1080], ["landscape", "Landscape (YouTube)", 1920, 1080]];
  const post = (body) => (Biz.demo ? Promise.resolve({ ok: true }) : api(`/api/biz/${Biz.bizId}/media/make`, { body, timeout: 30000 }));
  const designUrl = () => { const pid = ((Biz.state.business || {}).profile || {}).design_project; return pid ? `design.html#/p/${pid}` : ""; };

  function assets(S, kind) { return (S.assets || []).filter((a) => a.kind === kind); }

  function makeBar(w, kind) {
    const vid = kind === "video";
    const fm = vid ? VID_FORMATS : IMG_FORMATS;
    w.data.mk = w.data.mk || { type: vid ? "video" : "graphic", fmt: fm[0][0], brief: "", secs: 15, voice: "" };
    const mk = w.data.mk;
    const types = vid ? [["video", "Motion graphics", "Animated video with text, optional voiceover"], ["ai_video", "AI footage", "A cinematic clip, no text"]]
      : [["graphic", "Designed graphic", "With headline and call to action, in your brand"], ["picture", "Picture", "A photo or illustration, no text"]];
    const el = h(`<div class="md-make">
      <div class="seg md-types">${types.map(([k, n, d]) => `<button class="${mk.type === k ? "on" : ""}" data-t="${k}" title="${esc(d)}">${n}</button>`).join("")}</div>
      <textarea rows="2" placeholder="${vid ? "e.g. A 15-second promo: tired nurse at 3am, then a NightShift meal, 'Real food for the night shift', join the waitlist" : "e.g. Instagram post: 'Real food for the night shift' — healthy meal prep delivered before your shift"}">${esc(mk.brief)}</textarea>
      <div class="md-row">
        <select class="field" data-f>${fm.map(([k, n]) => `<option value="${k}" ${k === mk.fmt ? "selected" : ""}>${n}</option>`).join("")}</select>
        ${vid && mk.type === "video" ? `<select class="field" data-s>${[10, 15, 30, 45].map((s) => `<option value="${s}" ${s === +mk.secs ? "selected" : ""}>${s} seconds</option>`).join("")}</select>
          <label class="md-vo"><input type="checkbox" data-v ${mk.voice ? "checked" : ""}> Voiceover</label>` : ""}
        <span class="flex"></span>
        ${designUrl() ? `<a class="btn sm btn-ghost" href="${designUrl()}" target="_blank" rel="noopener" title="Your business's project in Canto Design">${icon("palette", "sm")}Canto Design</a>` : ""}
        <button class="btn btn-primary sm" data-go>${icon("sparkle", "sm")}Make it</button>
      </div></div>`);
    const ta = el.querySelector("textarea");
    ta.oninput = () => (mk.brief = ta.value);
    ta.onfocus = () => (w.busy = true); ta.onblur = () => (w.busy = false);
    el.querySelectorAll("[data-t]").forEach((b) => (b.onclick = () => { mk.type = b.dataset.t; Biz.ws.WM.render(w); }));
    el.querySelector("[data-f]").onchange = (e) => (mk.fmt = e.target.value);
    const ss = el.querySelector("[data-s]"); if (ss) ss.onchange = (e) => (mk.secs = +e.target.value);
    const vv = el.querySelector("[data-v]"); if (vv) vv.onchange = (e) => (mk.voice = e.target.checked ? "auto" : "");
    el.querySelector("[data-go]").onclick = async () => {
      const brief = ta.value.trim();
      if (brief.length < 4) return toast("Describe what to make", true);
      const [, , wd, ht] = fm.find((f) => f[0] === mk.fmt) || fm[0];
      const body = { what: mk.type, brief, prompt: brief, width: wd, height: ht };
      if (mk.type === "video") Object.assign(body, { duration: mk.secs, auto_voiceover: !!mk.voice });
      try { await post(body); mk.brief = ""; w.busy = false; toast(vid ? "Making the video — this takes a few minutes" : "Making it…"); }
      catch (e) { toast(e.message, true); }
    };
    return el;
  }

  function card(a, vid) {
    const m = a.meta || {};
    if (m.loading) {
      const pct = Math.round(m.progress || 0);
      return h(`<div class="g-item md-card loading" data-id="${esc(a.id)}"><div class="g-th"><div class="skel" style="position:absolute;inset:0;border-radius:0"></div>
        <span class="md-prog">${icon("sparkle", "sm")}${pct ? `${pct}%` : "Making…"}</span>${pct ? `<i class="md-bar" style="width:${pct}%"></i>` : ""}</div>
        <div class="g-t">${esc(a.title)}<small>started ${ago(m.started || a.created)} ago</small></div></div>`);
    }
    if (m.failed) return h(`<div class="g-item md-card failed" data-id="${esc(a.id)}"><div class="g-th">${icon("x")}<small class="md-err">${esc((m.error || "Couldn't make it").slice(0, 120))}</small></div><div class="g-t">${esc(a.title)}<small>failed · <button class="md-dismiss" data-del="${esc(a.id)}">remove</button></small></div></div>`);
    const th = vid ? (m.url ? `<video src="${esc(m.url)}" muted loop playsinline preload="metadata" ${m.thumb ? `poster="${esc(m.thumb)}"` : ""}></video><span class="md-play">${icon("play", "sm")}</span>` : icon("video")) : "";
    return h(`<div class="g-item md-card" data-id="${esc(a.id)}"><div class="g-th" style="${!vid && m.url ? `background-image:url('${esc(m.url)}')` : ""}">${th}
      ${m.designed ? '<span class="lb-kind">Designed</span>' : ""}</div><div class="g-t">${esc(a.title)}<small>${esc(m.size || "")}${m.size ? " · " : ""}${ago(a.created)} ago</small></div></div>`);
  }

  function gallery(kind, title, text) {
    const vid = kind === "video";
    return {
      render(w, S) {
        const items = assets(S, kind);
        w.body.innerHTML = "";
        const el = h(`<div class="ap-col md-wrap"></div>`);
        el.appendChild(makeBar(w, kind));
        const scroll = h(`<div class="ap-scroll"></div>`);
        if (!items.length) scroll.innerHTML = A.empty(KIND_ICON[kind], title, text);
        else {
          const g = h(`<div class="grid-media"></div>`);
          for (const a of items) {
            const it = card(a, vid);
            const v = it.querySelector("video");
            if (v) { it.onmouseenter = () => v.play().catch(() => {}); it.onmouseleave = () => v.pause(); }
            const dm = it.querySelector("[data-del]");
            if (dm) dm.onclick = (e) => { e.stopPropagation(); remove(w, a); };
            if (!(a.meta || {}).loading && !(a.meta || {}).failed) it.onclick = () => viewer(w, a, vid);
            g.appendChild(it);
          }
          scroll.appendChild(g);
        }
        el.appendChild(scroll);
        w.body.appendChild(el);
      },
      apply(ev, w) { if (w.busy) return; Biz.ws.WM.render(w); const n = ev.payload && ev.payload.asset && w.body.querySelector(`[data-id="${ev.payload.asset}"]`); if (n) n.classList.add("row-in"); },
    };
  }

  async function remove(w, a) {
    try { await api(`/api/biz/${Biz.bizId}/assets/${a.id}`, { method: "DELETE" }); Biz.state.assets = (Biz.state.assets || []).filter((x) => x.id !== a.id); Biz.ws.WM.render(w); }
    catch (e) { toast(e.message, true); }
  }

  function viewer(w, a, vid) {
    const m = a.meta || {};
    const ov = h(`<div class="md-view"><div class="md-vin">
      <div class="md-vmedia">${vid ? `<video src="${esc(m.url)}" controls autoplay playsinline ${m.thumb ? `poster="${esc(m.thumb)}"` : ""}></video>` : `<img src="${esc(m.url)}" alt="">`}</div>
      <div class="md-vside"><div class="md-vh"><b>${esc(a.title)}</b><button class="ib" data-x title="Close">${icon("x", "sm")}</button></div>
        <small class="lb-meta" style="padding:0">${esc(m.size || "")} · ${ago(a.created)} ago${m.by === "owner" ? " · made by you" : ""}</small>
        ${m.prompt ? `<p class="md-prompt">${esc(m.prompt)}</p>` : ""}
        ${m.design_item ? `<label class="ld-lbl">Change it</label><textarea class="field" rows="3" data-ch placeholder="${vid ? "e.g. Make it faster and end on the logo" : "e.g. Warmer colours and a bigger headline"}"></textarea>
          <button class="btn btn-primary sm" data-edit style="margin-top:8px">${icon("sparkle", "sm")}Make the change</button>` : ""}
        <div class="md-vacts">
          <a class="btn sm" href="${esc(m.url)}" download>${icon("download", "sm")}Download</a>
          ${!vid && m.prompt ? `<button class="btn sm btn-ghost" data-more>${icon("layers", "sm")}More like this</button>` : ""}
          ${designUrl() ? `<a class="btn sm btn-ghost" href="${designUrl()}" target="_blank" rel="noopener">${icon("palette", "sm")}Open in Canto Design</a>` : ""}
          <button class="btn sm btn-ghost" data-del>${icon("trash", "sm")}Delete</button>
        </div></div></div></div>`);
    const close = () => ov.remove();
    ov.onclick = (e) => { if (e.target === ov) close(); };
    ov.querySelector("[data-x]").onclick = close;
    const ed = ov.querySelector("[data-edit]");
    if (ed) ed.onclick = async () => {
      const t = ov.querySelector("[data-ch]").value.trim();
      if (t.length < 3) return toast("Say what should change", true);
      try { await post({ what: "edit", asset: a.id, instruction: t }); toast("Making the new version — the original stays"); close(); } catch (e) { toast(e.message, true); }
    };
    const mo = ov.querySelector("[data-more]");
    if (mo) mo.onclick = async () => {
      const [wd, ht] = String(m.size || "1080×1080").split("×").map(Number);
      try { await post({ what: m.designed ? "graphic" : "picture", brief: m.prompt, prompt: m.prompt, width: wd, height: ht, count: 2 }); toast("Making more like it…"); close(); } catch (e) { toast(e.message, true); }
    };
    ov.querySelector("[data-del]").onclick = async () => { if (!confirm(`Delete “${a.title}”?`)) return; await remove(w, a); close(); };
    w.el.appendChild(ov);
  }

  A.register("image", gallery("image", "No pictures yet", "Make a designed graphic for a post or ad, or a picture without text. Canto makes them in your brand through Canto Design."));
  A.register("videos", gallery("video", "No videos yet", "Make a short promo, an explainer or an AI footage clip. Canto makes them through Canto Design; they take a few minutes."));
})();
