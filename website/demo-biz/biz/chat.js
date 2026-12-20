/* Business Builder — chat with Canto (slide-in drawer), styled like CantoWork's
   Ask Canto chat: avatar + name + time on replies, right-aligned bubbles for
   you, a shimmering "Thinking" while Canto works, a live step timeline (search,
   read, task added) that folds into "Worked for 6s", sources as chips, copy
   on hover, and starter prompts. The conversation belongs to the business, so
   Canto remembers it across sessions. */
(function () {
  const { $, h, esc, icon, favicon } = Biz;
  let built = false, busy = false, live = null;   // live = { steps, started }

  const STARTERS = ["How is it going so far?", "What should we focus on this week?", "Find 10 more potential customers", "What did you do today?"];
  const timeOf = (ts) => { try { return new Date((ts || Date.now() / 1000) * 1000).toLocaleTimeString([], { hour: "numeric", minute: "2-digit" }); } catch { return ""; } };
  const dur = (s) => (s < 60 ? `${Math.max(1, s | 0)}s` : `${Math.floor(s / 60)}m ${s % 60 | 0}s`);
  const host = (u) => { try { return new URL(u).hostname.replace(/^www\./, ""); } catch { return u; } };

  function build() {
    const d = $("chat");
    d.innerHTML = `<div class="ch-head"><span class="av" data-canto></span><div style="flex:1;min-width:0"><b>Canto</b><small id="ch-st"><span class="dot-live"></span>Your AI employee</small></div>
        <button class="ib" id="ch-x" title="Close (Esc)">${icon("x")}</button></div>
      <div class="ch-log" id="ch-log"></div>
      <div class="ch-foot"><form class="ch-composer" id="ch-form"><textarea id="ch-in" rows="1" placeholder="Ask Canto anything, or give it a task…"></textarea>
        <div class="ch-bar"><span class="ch-hint">Enter to send · Shift+Enter for a new line</span><button class="send" id="ch-send" title="Send" disabled>${icon("up")}</button></div></form></div>`;
    Biz.paintAvatars(d);
    $("ch-x").onclick = close;
    $("scrim").onclick = close;
    const inp = $("ch-in");
    inp.oninput = () => { inp.style.height = "auto"; inp.style.height = Math.min(180, inp.scrollHeight) + "px"; $("ch-send").disabled = !inp.value.trim() || busy; };
    inp.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey) { e.preventDefault(); $("ch-form").requestSubmit(); } };
    $("ch-form").onsubmit = (e) => { e.preventDefault(); sendMsg(inp.value.trim()); };
    addEventListener("keydown", (e) => { if (e.key === "Escape" && $("chat").classList.contains("open")) close(); });
    built = true;
  }

  function sourcesHtml(list) {
    const s = (list || []).filter((x) => x && x.url);
    if (!s.length) return "";
    return `<div class="ch-srcs">${s.slice(0, 4).map((x) => `<a class="ch-src" href="${esc(x.url)}" target="_blank" rel="noopener"><img src="${favicon(x.url)}" alt=""><span>${esc(x.title || host(x.url))}</span></a>`).join("")}${s.length > 4 ? `<span class="ch-src more">+${s.length - 4}</span>` : ""}</div>`;
  }
  function stepsHtml(steps, isLive) {
    return `<div class="ch-steps">${(steps || []).map((st) => {
      const run = isLive && st.status === "running";
      return `<div class="ch-step ${run ? "running" : "done"}"><div class="ch-step-ico">${icon(st.icon || "check", "sm")}</div><div class="ch-step-body">
        <div class="ch-step-label${run ? " shimmer-text" : ""}">${esc(st.label)}</div>${st.detail ? `<div class="ch-step-detail" title="${esc(st.detail)}">${esc(st.detail)}</div>` : ""}${sourcesHtml(st.sources)}</div></div>`;
    }).join("")}</div>`;
  }
  function cantoShell(ts) {
    return h(`<div class="ch-msg canto"><span class="av" data-canto></span><div class="ch-content"><div class="ch-name">Canto <time>${esc(timeOf(ts))}</time></div></div></div>`);
  }
  function bubble(m) {
    if (m.from === "me") return h(`<div class="ch-msg me"><div class="ch-bubble">${esc(m.text)}</div></div>`);
    if (m.from === "note") return h(`<div class="ch-note">${esc(m.text)}</div>`);
    const el = cantoShell(m.ts), c = el.querySelector(".ch-content");
    const steps = m.steps || [];
    if (steps.length) {
      const act = h(`<div class="ch-act done"><button class="ch-sum">Worked for ${dur(m.duration || 1)}${icon("chevRight", "sm")}</button>${stepsHtml(steps, false)}</div>`);
      act.querySelector(".ch-sum").onclick = () => act.classList.toggle("open");
      c.appendChild(act);
    }
    c.appendChild(h(`<div class="md">${window.CantoMd ? CantoMd.render(m.text || "") : esc(m.text || "")}</div>`));
    const tools = h(`<div class="ch-tools"><button class="ib" title="Copy">${icon("copy", "sm")}</button></div>`);
    tools.firstChild.onclick = async () => { try { await navigator.clipboard.writeText(m.text || ""); Biz.toast("Copied"); } catch { /* ignore */ } };
    c.appendChild(tools);
    return el;
  }
  function pendingEl() {
    const el = cantoShell(live ? live.started : null), c = el.querySelector(".ch-content");
    const steps = (live && live.steps) || [];
    const act = h(`<div class="ch-act">${stepsHtml(steps, true)}</div>`);
    if (!steps.some((s) => s.status === "running")) act.appendChild(h(`<div class="ch-thinking"><span class="shimmer-text">Thinking</span></div>`));
    c.appendChild(act);
    el.id = "ch-pending";
    return el;
  }

  function paint() {
    if (!built) return;
    const log = $("ch-log");
    const msgs = (Biz.state && Biz.state.chat) || [];
    const atBottom = log.scrollHeight - log.scrollTop - log.clientHeight < 60;
    log.innerHTML = "";
    if (!msgs.length && !busy) {
      const empty = h(`<div class="ch-empty"><span class="av big" data-canto></span><b>Ask Canto anything</b><p>Tell Canto what to focus on, ask how things are going, or hand it a task. Canto remembers this conversation.</p><div class="ch-starters"></div></div>`);
      for (const s of STARTERS) { const b = h(`<button class="ch-starter">${esc(s)}</button>`); b.onclick = () => sendMsg(s); empty.querySelector(".ch-starters").appendChild(b); }
      log.appendChild(empty);
    }
    for (const m of msgs) log.appendChild(bubble(m));
    if (busy) log.appendChild(pendingEl());
    Biz.paintAvatars(log);
    if (atBottom || busy) log.scrollTop = log.scrollHeight;
  }
  function paintPending() {
    const old = $("ch-pending");
    if (!old) return paint();
    const fresh = pendingEl();
    old.replaceWith(fresh);
    Biz.paintAvatars(fresh);
    $("ch-log").scrollTop = $("ch-log").scrollHeight;
  }

  function sendMsg(text) {
    if (!text || busy) return;
    const S = Biz.state; if (!S) return;
    (S.chat = S.chat || []).push({ from: "me", text, ts: Date.now() / 1000 });
    $("ch-in").value = ""; $("ch-in").style.height = "auto"; $("ch-send").disabled = true;
    const ok = Biz.send({ type: "chat", content: text });
    if (ok === false || ok === undefined && !Biz.demo) {
      S.chat.push({ from: "note", text: "Not connected to CantoWork right now — reconnecting. Try again in a moment.", ts: Date.now() / 1000 });
    } else { busy = true; live = { steps: [], started: Date.now() / 1000 }; }
    paint();
    $("ch-log").scrollTop = $("ch-log").scrollHeight;
  }

  function open(prefill) {
    if (!built) build();
    paint();
    $("chat").classList.add("open"); $("chat").setAttribute("aria-hidden", "false");
    $("scrim").classList.add("on");
    const inp = $("ch-in");
    if (prefill) { inp.value = prefill; inp.dispatchEvent(new Event("input")); }
    setTimeout(() => { inp.focus(); inp.setSelectionRange(inp.value.length, inp.value.length); $("ch-log").scrollTop = $("ch-log").scrollHeight; }, 250);
  }
  function close() { $("chat").classList.remove("open"); $("chat").setAttribute("aria-hidden", "true"); $("scrim").classList.remove("on"); }

  Biz.on("chat_step", (m) => {
    if (!m.step) return;
    busy = true; live = live || { steps: [], started: Date.now() / 1000 };
    const i = live.steps.findIndex((x) => x.id === m.step.id);
    if (i >= 0) live.steps[i] = m.step; else live.steps.push(m.step);
    paintPending();
  });
  Biz.on("chat_reply", (m) => {
    busy = false; live = null;
    const S = Biz.state;
    if (S) (S.chat = S.chat || []).push({ from: "canto", text: m.content, steps: m.steps || [], duration: m.duration || 0, ts: Date.now() / 1000 });
    paint();
    $("ch-send") && ($("ch-send").disabled = !$("ch-in").value.trim());
  });
  Biz.on("chat_busy", (m) => { busy = !!m.busy; if (busy && !live) live = { steps: [], started: Date.now() / 1000 }; paint(); });
  Biz.on("state", () => { if (!busy) paint(); });
  Biz.chat = { open, close };
})();
