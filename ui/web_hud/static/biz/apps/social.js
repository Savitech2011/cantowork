/* Social — posts for the owner's accounts. A queue and a two-week calendar;
   an editor with the picture or video (from the Library), a per-network
   character count and a phone preview styled like the network. Posts go out
   through approvals (Post now / Post at… with good default times). A network
   that isn't connected — or refuses app posts — always has "Post it yourself":
   caption copied, media downloaded, the network's composer opened. */
(function () {
  const { h, esc, icon, ago, api, toast } = Biz;
  const A = BizApps;
  const NETS = ["instagram", "facebook", "linkedin", "twitter", "tiktok", "youtube"];
  const LIMIT = { instagram: 2200, facebook: 5000, linkedin: 3000, twitter: 280, tiktok: 2200, youtube: 5000 };
  const COMPOSE = { twitter: (t) => `https://x.com/intent/post?text=${encodeURIComponent(t)}`, linkedin: (t) => `https://www.linkedin.com/feed/?shareActive=true&text=${encodeURIComponent(t)}`,
    facebook: () => "https://www.facebook.com/", instagram: () => "https://www.instagram.com/", tiktok: () => "https://www.tiktok.com/upload", youtube: () => "https://studio.youtube.com/" };
  const ST = { waiting: ["Needs your OK", "amber"], scheduled: ["Scheduled", "iris"], posted: ["Posted", "mint"], set_aside: ["Set aside", ""], failed: ["Didn't post", "red"], draft: ["Draft", ""] };
  const FILTERS = [["all", "All posts"], ["waiting", "Needs your OK"], ["scheduled", "Scheduled"], ["posted", "Posted"], ["failed", "Didn't post"]];
  const nn = (n) => (A.NET[n] || {}).n || n;
  const req = (path, opts) => api(`/api/biz/${Biz.bizId}${path}`, { timeout: 60000, ...opts });
  const when = (ts) => { const d = new Date(ts * 1000); return `${d.toLocaleDateString([], { weekday: "short", day: "numeric", month: "short" })}, ${d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}`; };

  A.register("social", {
    badge(S) { return (S.posts || []).filter((p) => p.status === "waiting").length; },
    title(S, w) { return `Social${w.data.view === "cal" ? ' <span class="sub">· Calendar</span>' : ""}`; },
    render(w, S) {
      const posts = (S.posts || []).slice().sort((a, b) => (b.created || 0) - (a.created || 0));
      const conn = S.connections || {};
      const f = w.data.f || "all";
      const list = posts.filter((p) => f === "all" || p.status === f);
      const cur = w.data.compose ? null : posts.find((p) => p.id === w.data.sel) || list.find((p) => p.status === "waiting") || list[0];
      w.body.innerHTML = "";
      const el = h(`<div class="ap">
        <div class="ap-side so-side" style="width:236px">
          <button class="btn btn-primary sm so-new" data-act="social.new">${icon("plus", "sm")}New post</button>
          <div class="seg so-view"><button class="${w.data.view !== "cal" ? "on" : ""}" data-v="list">${icon("list", "sm")}Posts</button><button class="${w.data.view === "cal" ? "on" : ""}" data-v="cal">${icon("calendar", "sm")}Calendar</button></div>
          ${FILTERS.map(([k, n]) => { const c = k === "all" ? posts.length : posts.filter((p) => p.status === k).length; return k !== "all" && !c ? "" : `<button class="nav-i ${k === f ? "on" : ""}" data-f="${k}">${esc(n)}<span class="n">${c || ""}</span></button>`; }).join("")}
          <div class="nav-h">Accounts</div>
          ${NETS.map((n) => `<div class="nav-i so-acc">${A.netBadge(n, 22)}<span>${esc(nn(n))}</span><span class="n">${conn[n] ? '<span class="dot-live" title="Connected"></span>' : `<button class="btn sm btn-ghost so-conn" data-connect="${n}">Connect</button>`}</span></div>`).join("")}
          <p class="so-fine">Not connected? Canto still writes the posts — you post them yourself in one click.</p>
        </div>
        <div class="ap-main so-main"></div></div>`);
      el.querySelector('[data-act="social.new"]').onclick = () => { w.data.compose = { nets: NETS.filter((n) => conn[n]).slice(0, 1).concat(NETS.some((n) => conn[n]) ? [] : ["instagram"]), caption: "", asset: null }; w.data.view = "list"; Biz.ws.WM.render(w); };
      el.querySelectorAll("[data-v]").forEach((b) => (b.onclick = () => { w.data.view = b.dataset.v; Biz.ws.WM.render(w); }));
      el.querySelectorAll("[data-f]").forEach((b) => (b.onclick = () => { w.data.f = b.dataset.f; w.data.view = "list"; w.data.compose = null; w.data.sel = null; Biz.ws.WM.render(w); }));
      el.querySelectorAll("[data-connect]").forEach((b) => (b.onclick = () => Biz.connectApp(b.dataset.connect)));
      const main = el.querySelector(".so-main");
      if (w.data.view === "cal") calendar(w, main, posts);
      else {
        const wrap = h(`<div class="so-split"><div class="so-list"></div><div class="so-stage"></div></div>`);
        const lp = wrap.querySelector(".so-list");
        if (!list.length) lp.innerHTML = `<p class="faint" style="padding:16px;font-size:13px">${posts.length ? "Nothing here." : "No posts yet."}</p>`;
        for (const p of list) {
          const [sn, sc] = ST[p.status] || ST.draft;
          const m = (p.media || [])[0];
          const row = h(`<button class="so-item ${p === cur ? "on" : ""}">${m ? (m.kind === "video" ? `<span class="so-th">${icon("video", "sm")}</span>` : `<span class="so-th" style="background-image:url('${esc(m.url)}')"></span>`) : `<span class="so-th">${icon("docText", "sm")}</span>`}
            <span class="so-it"><span class="so-it1">${A.netBadge(p.network, 16)}<b>${esc((p.caption || "No caption").slice(0, 60))}</b></span>
            <span class="chip ${sc}">${sn}${p.status === "scheduled" && p.post_at ? " · " + esc(when(p.post_at)) : p.status === "posted" ? " · " + esc(ago(p.posted_at || p.created)) + " ago" : ""}</span></span></button>`);
          row.onclick = () => { w.data.sel = p.id; w.data.compose = null; Biz.ws.WM.render(w); };
          lp.appendChild(row);
        }
        const stage = wrap.querySelector(".so-stage");
        if (w.data.compose) composer(w, stage, conn, S);
        else if (cur) editor(w, stage, cur, conn);
        else stage.appendChild(h(A.empty("heart", "No posts yet", "Canto plans posts around your audience, makes the picture or video, and asks before anything goes out. Or press New post to write one.")));
        main.appendChild(wrap);
      }
      w.body.appendChild(el);
    },
    apply(ev, w) { if (w.busy) return; if (ev.payload && ev.payload.post) { w.data.sel = ev.payload.post; w.data.compose = null; } Biz.ws.WM.render(w); },
  });

  /* phone preview, styled like the network */
  function preview(network, caption, media) {
    const b = Biz.state.business || {};
    const name = b.name || "Your business";
    const logo = Biz.logoHtml(b, "width:30px;height:30px;font-size:12px;border-radius:50%");
    const m = media;
    const mediaHtml = !m ? "" : m.kind === "video" ? `<video src="${esc(m.url)}" muted loop autoplay playsinline></video>` : `<img src="${esc(m.url)}" alt="">`;
    const cap = esc(caption || "").replace(/(#\w+)/g, '<span class="so-tag">$1</span>');
    let body;
    if (network === "twitter") body = `<div class="pv-x"><div class="pv-row">${logo}<div><b>${esc(name)}</b> <span class="pv-mut">@${esc(name.toLowerCase().replace(/[^a-z0-9]/g, "").slice(0, 15))} · now</span><div class="pv-text">${cap || '<span class="pv-mut">Your post</span>'}</div>${mediaHtml ? `<div class="pv-xmedia">${mediaHtml}</div>` : ""}
        <div class="pv-acts">${icon("chat", "sm")}${icon("refresh", "sm")}${icon("heart", "sm")}${icon("activity", "sm")}</div></div></div></div>`;
    else if (network === "linkedin") body = `<div class="pv-li"><div class="pv-row">${logo}<div><b>${esc(name)}</b><div class="pv-mut">Company · now</div></div></div><div class="pv-text">${cap}</div>${mediaHtml ? `<div class="pv-limedia">${mediaHtml}</div>` : ""}<div class="pv-acts pv-liacts"><span>👍 Like</span><span>💬 Comment</span><span>↗ Share</span></div></div>`;
    else body = `<div class="pv-ig"><div class="pv-row">${logo}<b>${esc(name.toLowerCase().replace(/\s+/g, ""))}</b><span class="pv-mut" style="margin-left:auto">•••</span></div>
        <div class="pv-igmedia">${mediaHtml || `<span class="pv-mut">${icon("image")}</span>`}</div><div class="pv-acts">${icon("heart", "sm")}${icon("chat", "sm")}${icon("send", "sm")}</div>
        <div class="pv-text"><b>${esc(name.toLowerCase().replace(/\s+/g, ""))}</b> ${cap}</div></div>`;
    return `<div class="so-phone"><div class="so-ph-top"><span>9:41</span><i></i><span>${A.netBadge(network, 16)}</span></div><div class="so-ph-scroll">${body}</div></div>`;
  }

  function mediaPicker(anchor, pick) {
    const items = (Biz.state.assets || []).filter((a) => (a.kind === "image" || a.kind === "video") && a.path && !(a.meta || {}).loading).slice(0, 30);
    const m = Biz.menu(anchor, [], { alignRight: true });
    m.classList.add("bd-pop", "so-pick");
    m.innerHTML = `<h4>Pick a picture or video</h4>${items.length ? `<div class="so-pick-grid">${items.map((a) => `<button data-a="${esc(a.id)}" title="${esc(a.title)}" style="${a.kind === "image" ? `background-image:url('${esc((a.meta || {}).url)}')` : ""}">${a.kind === "video" ? icon("video") : ""}</button>`).join("")}</div>`
      : `<p class="bd-hint" style="white-space:normal">Nothing yet. Make one in Image or Videos first.</p>`}
      <div class="bd-row"><button class="btn btn-sm btn-ghost" data-img>${icon("image", "sm")}Make a picture</button><button class="btn btn-sm btn-ghost" data-vid>${icon("video", "sm")}Make a video</button></div>`;
    m.onclick = (e) => e.stopPropagation();
    m.querySelectorAll("[data-a]").forEach((b) => (b.onclick = () => { Biz.closeMenu(); pick(b.dataset.a); }));
    m.querySelector("[data-img]").onclick = () => { Biz.closeMenu(); Biz.ws.WM.open("image", { by: "owner" }); };
    m.querySelector("[data-vid]").onclick = () => { Biz.closeMenu(); Biz.ws.WM.open("videos", { by: "owner" }); };
    const r = anchor.getBoundingClientRect();
    m.style.left = Math.max(8, Math.min(r.right - m.offsetWidth, innerWidth - m.offsetWidth - 8)) + "px";
    m.style.top = Math.max(8, Math.min(r.bottom + 6, innerHeight - m.offsetHeight - 8)) + "px";
  }
  const mediaOf = (aid) => { const a = (Biz.state.assets || []).find((x) => x.id === aid); return a ? { kind: a.kind === "video" ? "video" : "image", url: (a.meta || {}).url, asset: a.id } : null; };

  function counter(net, len) { const lim = LIMIT[net] || 2200; return `<span class="so-count ${len > lim ? "over" : ""}">${len.toLocaleString()}/${lim.toLocaleString()}</span>`; }

  function editor(w, box, p, conn) {
    const media = (p.media || [])[0];
    const [sn, sc] = ST[p.status] || ST.draft;
    const editable = ["waiting", "draft", "failed", "set_aside"].includes(p.status);
    box.innerHTML = "";
    const el = h(`<div class="so-ed">
      <div class="so-card">
        <div class="so-card-h">${A.netBadge(p.network, 22)}<b>${esc(nn(p.network))}</b><span class="flex"></span><span class="chip ${sc}">${sn}</span></div>
        ${p.status === "failed" && p.error ? `<div class="why-box so-err">${icon("zap", "sm")}<div><b>${esc(nn(p.network))} didn't take it</b><div>${esc(p.error)}</div></div></div>` : ""}
        ${p.status === "scheduled" ? `<div class="why-box">${icon("calendar", "sm")}<div><b>Goes out ${esc(when(p.post_at))}</b><div>${conn[p.network] ? "From your connected account." : `${esc(nn(p.network))} isn't connected — you'll get a reminder to post it yourself.`}</div></div></div>` : ""}
        ${p.status === "posted" ? `<div class="why-box">${icon("check", "sm")}<div><b>Posted ${esc(ago(p.posted_at || p.created))} ago${p.how === "manual" ? " by you" : ""}</b>${p.url ? `<div><a href="${esc(p.url)}" target="_blank" rel="noopener">Open the post</a></div>` : ""}</div></div>` : ""}
        <div class="so-media">${media ? `${media.kind === "video" ? `<video src="${esc(media.url)}" muted loop autoplay playsinline></video>` : `<img src="${esc(media.url)}" alt="">`}${editable ? `<div class="so-media-acts"><button class="btn btn-sm" data-pick>${icon("swap", "sm")}Change</button><button class="btn btn-sm" data-rm>${icon("x", "sm")}</button></div>` : ""}`
          : editable ? `<button class="so-addmedia" data-pick>${icon("image")}<span>Add a picture or video</span></button>` : `<span class="faint">No picture</span>`}</div>
        <textarea class="so-cap" ${editable ? "" : "readonly"} placeholder="Write the caption…">${esc(p.caption || "")}</textarea>
        <div class="so-card-f">${p.best_time ? `${icon("clock", "sm")}<span>${esc(p.best_time)}</span>` : ""}<span class="flex"></span><span data-count>${counter(p.network, (p.caption || "").length)}</span></div>
      </div>
      ${preview(p.network, p.caption, media)}
    </div>`);
    box.appendChild(el);
    const cap = el.querySelector(".so-cap");
    cap.onfocus = () => (w.busy = true);
    cap.oninput = () => { el.querySelector("[data-count]").innerHTML = counter(p.network, cap.value.length); el.querySelector(".pv-text") && (el.querySelector(".pv-text").innerHTML = esc(cap.value).replace(/(#\w+)/g, '<span class="so-tag">$1</span>')); };
    cap.onblur = async () => { w.busy = false; if (editable && cap.value !== (p.caption || "")) { try { await req(`/posts/${p.id}`, { method: "PATCH", body: { caption: cap.value } }); p.caption = cap.value; } catch (e) { toast(e.message, true); } } };
    el.querySelectorAll("[data-pick]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); mediaPicker(e.currentTarget, async (aid) => { try { await req(`/posts/${p.id}`, { method: "PATCH", body: { asset: aid } }); toast("Picture changed"); } catch (er) { toast(er.message, true); } }); }));
    const rm = el.querySelector("[data-rm]");
    if (rm) rm.onclick = async () => { try { await req(`/posts/${p.id}`, { method: "PATCH", body: { asset: null } }); } catch (er) { toast(er.message, true); } };

    const can = !!conn[p.network];
    const acts = [];
    if (["waiting", "draft", "failed"].includes(p.status)) {
      acts.push(`<button class="btn btn-ghost" data-aside>${icon("x", "sm")}Set aside</button>`);
      acts.push(`<button class="btn btn-ghost" data-self>${icon("external", "sm")}Post it yourself</button>`);
      if (can) acts.push(`<button class="btn btn-ghost" data-later>${icon("clock", "sm")}Post at…</button><button class="btn btn-primary" data-now>${icon("send", "sm")}${p.status === "failed" ? "Try again" : "Post now"}</button>`);
      else acts.push(`<button class="btn btn-primary" data-connect="${p.network}">${A.netBadge(p.network, 16)}Connect to post automatically</button>`);
    } else if (p.status === "scheduled") {
      acts.push(`<button class="btn btn-ghost" data-unsched>${icon("undo", "sm")}Don't post yet</button>`, `<button class="btn btn-ghost" data-self>${icon("external", "sm")}Post it yourself now</button>`);
      if (can) acts.push(`<button class="btn btn-primary" data-now>${icon("send", "sm")}Post now</button>`);
    }
    acts.push(`<button class="ib" data-del title="Delete">${icon("trash", "sm")}</button>`);
    const bar = h(`<div class="act-bar so-bar"><div>${acts.join("")}</div></div>`);
    box.appendChild(bar);
    const decide = async (verdict, extra = {}) => { if (!p.approval) return toast("This post has no approval request", true); await Biz.approvals.decide(p.approval, verdict, { caption: cap.value, ...extra }); };
    const on = (sel, fn) => { const b = bar.querySelector(sel); if (b) b.onclick = fn; };
    on("[data-aside]", () => decide("decline"));
    on("[data-now]", () => decide("approve", { post_at: 0 }));
    on("[data-later]", async (e) => {
      const anchor = e.currentTarget;
      let slots = [];
      try { slots = (await req(`/social/best?network=${p.network}`)).slots || []; } catch { /* offline */ }
      Biz.menu(anchor, [{ head: "Post at" }, ...slots.map((s, i) => ({ label: s.label, sub: i === 0 ? `A common good time for ${nn(p.network)}` : "", run: () => decide("approve", { post_at: s.at }) })),
        { label: "Tomorrow 9:00", run: () => { const d = new Date(); d.setDate(d.getDate() + 1); d.setHours(9, 0, 0, 0); decide("approve", { post_at: d / 1000 }); } }], { alignRight: true });
    });
    on("[data-unsched]", async () => { try { await req(`/posts/${p.id}/unschedule`, { body: {} }); toast("Back in Needs your OK"); } catch (er) { toast(er.message, true); } });
    on("[data-self]", () => postYourself(w, p, cap.value, media));
    on("[data-connect]", () => Biz.connectApp(p.network));
    on("[data-del]", async () => { if (!confirm("Delete this post?")) return; try { await req(`/posts/${p.id}`, { method: "DELETE" }); Biz.state.posts = (Biz.state.posts || []).filter((x) => x.id !== p.id); w.data.sel = null; Biz.ws.WM.render(w); } catch (er) { toast(er.message, true); } });
  }

  async function postYourself(w, p, caption, media) {
    try { await navigator.clipboard.writeText(caption || ""); } catch { /* clipboard blocked: the text is still in the box */ }
    if (media && media.url) { const a = document.createElement("a"); a.href = media.url; a.download = ""; a.click(); }
    const url = (COMPOSE[p.network] || (() => ""))(caption || "");
    if (url) window.open(url, "_blank", "noopener");
    const ov = h(`<div class="md-view"><div class="so-self">
      <h3>${A.netBadge(p.network, 22)} Post it on ${esc(nn(p.network))}</h3>
      <ol><li>The caption is copied — paste it in.</li>${media ? `<li>The ${media.kind === "video" ? "video" : "picture"} downloaded to your Downloads folder — add it to the post.</li>` : ""}<li>Publish it on ${esc(nn(p.network))}.</li></ol>
      <label class="ld-lbl">Link to the post (optional)</label><input class="field" data-url placeholder="https://…">
      <div class="bd-row"><button class="btn btn-ghost btn-sm" data-cancel>Not yet</button><button class="btn btn-primary btn-sm" data-done>${icon("check", "sm")}I posted it</button></div></div></div>`);
    ov.querySelector("[data-cancel]").onclick = () => ov.remove();
    ov.onclick = (e) => { if (e.target === ov) ov.remove(); };
    ov.querySelector("[data-done]").onclick = async () => { try { await req(`/posts/${p.id}/manual`, { body: { url: ov.querySelector("[data-url]").value.trim() } }); ov.remove(); toast("Marked as posted"); } catch (e) { toast(e.message, true); } };
    w.el.appendChild(ov);
  }

  function composer(w, box, conn, S) {
    const c = w.data.compose;
    const media = c.asset ? mediaOf(c.asset) : null;
    const main = c.nets[0] || "instagram";
    box.innerHTML = "";
    const el = h(`<div class="so-ed"><div class="so-card">
      <div class="so-card-h"><b>New post</b></div>
      <div class="so-nets">${NETS.map((n) => `<button class="so-net ${c.nets.includes(n) ? "on" : ""}" data-n="${n}">${A.netBadge(n, 18)}${esc(nn(n))}${conn[n] ? "" : '<small>you post</small>'}</button>`).join("")}</div>
      <div class="so-media">${media ? `${media.kind === "video" ? `<video src="${esc(media.url)}" muted loop autoplay playsinline></video>` : `<img src="${esc(media.url)}" alt="">`}<div class="so-media-acts"><button class="btn btn-sm" data-pick>${icon("swap", "sm")}Change</button><button class="btn btn-sm" data-rm>${icon("x", "sm")}</button></div>` : `<button class="so-addmedia" data-pick>${icon("image")}<span>Add a picture or video</span></button>`}</div>
      <textarea class="so-cap" placeholder="Write the caption…">${esc(c.caption)}</textarea>
      <div class="so-card-f"><span class="flex"></span><span data-count>${c.nets.map((n) => counter(n, c.caption.length)).join(" ")}</span></div></div>
      ${preview(main, c.caption, media)}</div>`);
    box.appendChild(el);
    const cap = el.querySelector(".so-cap");
    cap.onfocus = () => (w.busy = true); cap.onblur = () => (w.busy = false);
    cap.oninput = () => { c.caption = cap.value; el.querySelector("[data-count]").innerHTML = c.nets.map((n) => counter(n, c.caption.length)).join(" "); const t = el.querySelector(".pv-text"); if (t) t.innerHTML = esc(c.caption); };
    el.querySelectorAll("[data-n]").forEach((b) => (b.onclick = () => { const n = b.dataset.n; c.nets = c.nets.includes(n) ? c.nets.filter((x) => x !== n) : [...c.nets, n]; Biz.ws.WM.render(w); }));
    el.querySelectorAll("[data-pick]").forEach((b) => (b.onclick = (e) => { e.stopPropagation(); mediaPicker(e.currentTarget, (aid) => { c.asset = aid; Biz.ws.WM.render(w); }); }));
    const rm = el.querySelector("[data-rm]"); if (rm) rm.onclick = () => { c.asset = null; Biz.ws.WM.render(w); };
    const bar = h(`<div class="act-bar so-bar"><div><button class="btn btn-ghost" data-cancel>Discard</button><button class="btn btn-primary" data-create>${icon("check", "sm")}Save ${c.nets.length > 1 ? `${c.nets.length} posts` : "post"}</button></div></div>`);
    box.appendChild(bar);
    bar.querySelector("[data-cancel]").onclick = () => { w.data.compose = null; w.busy = false; Biz.ws.WM.render(w); };
    bar.querySelector("[data-create]").onclick = async () => {
      if (!c.nets.length) return toast("Pick at least one network", true);
      try { const r = await req("/posts", { body: { networks: c.nets, caption: cap.value.trim(), asset: c.asset } }); w.data.compose = null; w.busy = false; w.data.sel = (r.posts || [])[0]; w.data.f = "all"; toast("Saved — post now, schedule it, or post it yourself"); Biz.ws.WM.render(w); }
      catch (e) { toast(e.message, true); }
    };
  }

  function calendar(w, box, posts) {
    const start = new Date(); start.setHours(0, 0, 0, 0);
    const days = Array.from({ length: 14 }, (_, i) => new Date(start.getTime() + i * 864e5));
    const at = (p) => p.status === "posted" ? (p.posted_at || p.created) : p.post_at;
    box.innerHTML = "";
    const el = h(`<div class="so-cal"><div class="so-cal-h"><b>Next two weeks</b><span class="faint">Scheduled and posted. Times without data use common good times for each network.</span></div>
      <div class="so-cal-grid">${days.map((d) => {
        const items = posts.filter((p) => { const t = at(p); return t && t * 1000 >= d.getTime() && t * 1000 < d.getTime() + 864e5; }).sort((a, b) => at(a) - at(b));
        return `<div class="so-day ${d.getDay() === 0 || d.getDay() === 6 ? "we" : ""}"><div class="so-day-h">${d.toLocaleDateString([], { weekday: "short" })} <b>${d.getDate()}</b></div>
          ${items.map((p) => `<button class="so-ev ${p.status}" data-p="${esc(p.id)}">${A.netBadge(p.network, 14)}<span>${new Date(at(p) * 1000).toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" })}</span><em>${esc((p.caption || "").slice(0, 34))}</em></button>`).join("")}</div>`;
      }).join("")}</div>
      ${posts.some((p) => p.status === "waiting") ? `<p class="so-fine" style="margin:12px 2px 0">${posts.filter((p) => p.status === "waiting").length} post(s) still need your OK — they appear here once scheduled.</p>` : ""}</div>`);
    el.querySelectorAll("[data-p]").forEach((b) => (b.onclick = () => { w.data.sel = b.dataset.p; w.data.view = "list"; w.data.f = "all"; Biz.ws.WM.render(w); }));
    box.appendChild(el);
  }
})();
