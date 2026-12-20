/* ═══════════════════════════════════════════════════════════════════════
   CantoWork desktop app — chat extras
   · Dictation (mic button): speak, and the words land in the message box
   · Voice mode (waveform button): talk with CantoWork hands-free
   · Highlight part of an answer → "Side chat" or "Reply"
   The microphone only opens after you click one of these, never at startup.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";

/* mic, voice activity, transcription and speech clean-up live in voice-core.js (shared with CantoCode) */

/* ═══ DICTATION (mic button in the message box) ═══════════════════════ */
const Dictation = {
  busy: null,
  async toggle(c, btn) {
    if (this.busy) { this.busy.finish(); return; }
    if (window.VoiceMode?.active) { toast("Voice chat is on — just talk."); return; }
    let mic;
    try { mic = await openMic(); } catch (e) { micError(e); return; }
    const rec = recorderFor(mic.stream);
    const chunks = [];
    rec.ondataavailable = (e) => e.data.size && chunks.push(e.data);
    let heard = false;
    const vad = makeVad(mic.level, { onStart: () => { heard = true; }, onEnd: () => heard && finish(), silenceMs: 1600 });
    const cap = setTimeout(() => finish(), 90000);
    btn.classList.add("rec"); btn.innerHTML = icon("stop"); btn.title = "Stop dictating";
    const finish = () => {
      if (!this.busy) return;
      this.busy = null;
      clearTimeout(cap); vad.stop();
      rec.onstop = async () => {
        mic.close();
        btn.classList.remove("rec"); btn.classList.add("working"); btn.innerHTML = icon("mic");
        try {
          const text = heard ? await transcribe(new Blob(chunks, { type: rec.mimeType || "audio/webm" })) : "";
          if (text) {
            const ta = c.ta, at = ta.selectionStart ?? ta.value.length;
            const before = ta.value.slice(0, at), after = ta.value.slice(at);
            const sep = before && !/\s$/.test(before) ? " " : "";
            ta.value = before + sep + text + after;
            c.fit(); ta.focus();
          } else toast("Didn't catch anything — try again a little closer to the mic.");
        } catch (e) { toast(e.message, true); }
        btn.classList.remove("working"); btn.title = "Dictate — speak and it's typed for you";
      };
      rec.stop();
    };
    this.busy = { finish };
    rec.start(250);
  },
};
window.Dictation = Dictation;

/* ═══ VOICE MODE ═══════════════════════════════════════════════════════ */

const VoiceMode = {
  active: false, muted: false, state: "idle", chatId: null,
  mic: null, vad: null, rec: null, chunks: [], heard: false,
  buf: "", spokenTo: 0, queue: [], playing: null, el: null, raf: 0, bargeMs: 0,

  async start() {
    if (this.active || this.waking) return;
    if (!S.online) { toast("The CantoWork core isn't connected yet.", true); return; }
    // the voice loads with the app; if it isn't awake yet, wait on a "Waking up" screen
    this.waking = true;
    const go = await wakeVoice().finally(() => { this.waking = false; });
    if (!go || this.active) return;
    try { this.mic = await openMic(); } catch (e) { micError(e); return; }
    this.active = true; this.muted = false;
    // voice chats live in a chat like any other — open one if we're not in one
    if (!(S.view === "chat" && S.chatId)) {
      try {
        const chat = await api("/api/chats", { method: "POST", body: JSON.stringify({ title: "Voice chat" }) });
        S.chat = chat;
        S.chats.unshift({ id: chat.id, title: chat.title || "Voice chat", updated: chat.created, created: chat.created, pinned: false, count: 0 });
        this.chatId = chat.id;            // before the route change, so it isn't read as "left the chat"
        location.hash = "#/chat/" + chat.id;
        await sleep(120);
      } catch { this.stop(); toast("Couldn't start a chat for voice.", true); return; }
    }
    this.chatId = S.chatId;
    this.mount();
    this.listen();
    this.loop();
  },

  stop() {
    this.active = false;
    cancelAnimationFrame(this.raf);
    this.vad?.stop(); this.vad = null;
    try { this.rec?.state !== "inactive" && this.rec?.stop(); } catch { /* done */ }
    this.rec = null;
    this.mic?.close(); this.mic = null;
    this.hush();
    this.el?.remove(); this.el = null;
    this.glow?.remove(); this.glow = null;
    document.documentElement.style.removeProperty("--vl");
    document.body.classList.remove("voice-on");
    composers.forEach((c) => c.host.classList.remove("voice-on"));
    this.state = "idle";
  },

  mount() {
    document.body.classList.add("voice-on");
    const c = composers[1];
    c.host.classList.add("voice-on");
    // the blue light under the prompt box (canto-glass.css .vglow), following the voice
    this.glow = document.createElement("div"); this.glow.className = "vglow"; this.glow.setAttribute("aria-hidden", "true");
    c.host.parentElement.style.position ||= "relative";
    c.host.before(this.glow);
    if (!c.host.querySelector(".vm-end")) {
      const bar = c.host.querySelector(".composer-bar");
      bar.insertAdjacentHTML("beforeend", `<button class="icon-btn vm-mute" title="Mute microphone">${icon("mic")}</button><button class="vm-end" title="End voice chat">${icon("x")}</button>`);
      bar.querySelector(".vm-mute").onclick = () => this.setMuted(!this.muted);
      bar.querySelector(".vm-end").onclick = () => this.stop();
    }
    c.ta.placeholder = "Type";
    this.el = document.createElement("div");
    this.el.className = "vm-layer";
    this.el.innerHTML = `<div class="vm-orb" title="Click to interrupt"><div class="vm-cloud a"></div><div class="vm-cloud b"></div><div class="vm-shine"></div></div><div class="vm-state">Listening</div>`;
    this.el.querySelector(".vm-orb").onclick = () => { if (this.state === "speaking") { this.hush(); this.setState("listening"); } };
    $("view-chat").appendChild(this.el);
    this.setMuted(false);
  },

  setMuted(m) {
    this.muted = m;
    this.mic?.stream.getAudioTracks().forEach((t) => { t.enabled = !m; });
    const b = composers[1].host.querySelector(".vm-mute");
    if (b) { b.innerHTML = icon(m ? "micOff" : "mic"); b.classList.toggle("on", m); b.title = m ? "Unmute microphone" : "Mute microphone"; }
    if (this.state === "listening" || this.state === "muted") this.setState(m ? "muted" : "listening");
  },

  setState(st) {
    this.state = st;
    if (!this.el) return;
    this.el.dataset.state = st;
    this.el.querySelector(".vm-state").textContent =
      { listening: "Listening", hearing: "Listening", thinking: "Thinking", speaking: "Speaking — click the orb to interrupt", muted: "Microphone muted" }[st] || "";
  },

  /* record one utterance at a time; VAD decides when you've finished */
  listen() {
    if (!this.active) return;
    this.forceLocal = false;
    this.setState(this.muted ? "muted" : "listening");
    this.newRecorder();
    this.vad?.stop();
    this.vad = makeVad(this.mic.level, {
      onStart: () => {
        if (this.state === "speaking") return;        // handled by barge-in
        if (this.state === "listening") { this.heard = true; this.setState("hearing"); }
      },
      onEnd: () => { if (this.state === "hearing") this.finishUtterance(); },
      silenceMs: 650,
    });
  },
  newRecorder() {
    try { this.rec?.state !== "inactive" && this.rec?.stop(); } catch { /* done */ }
    this.chunks = []; this.heard = false;
    this.rec = recorderFor(this.mic.stream);
    this.rec.ondataavailable = (e) => e.data.size && this.chunks.push(e.data);
    this.rec.start(200);
    this.recStarted = performance.now();
  },
  finishUtterance() {
    const rec = this.rec, chunks = this.chunks;
    this.setState("thinking");
    rec.onstop = async () => {
      const blob = new Blob(chunks, { type: rec.mimeType || "audio/webm" });
      let text = "";
      try { text = await transcribe(blob); } catch (e) { toast(e.message, true); }
      if (!this.active) return;
      if (!text) { this.listen(); return; }
      this.buf = ""; this.spokenTo = 0;
      if (S.pending.has(this.chatId)) { toast("Still working on your last message."); this.listen(); return; }
      if (!(S.view === "chat" && S.chatId === this.chatId)) go("#/chat/" + this.chatId);
      await sendMessage(text, { voice: true });
      this.setState("thinking");
    };
    try { rec.stop(); } catch { this.listen(); }
  },

  /* ── speaking: sentence by sentence, as the reply streams in ── */
  onDraft(msg) {
    if (!this.active || msg.chat_id !== this.chatId || msg.reset) return;
    this.buf += String(msg.delta || "");
    this.flushSentences(false);
  },
  onReply(msg) {
    if (!this.active || msg.chat_id !== this.chatId) return;
    const reply = String(msg.content || "");
    if (!this.buf.trim() || !this.queueStarted) { this.buf = reply; this.spokenTo = 0; }
    else if (reply.startsWith(this.buf.slice(0, 20)) && reply.length > this.buf.length) this.buf = reply;
    this.flushSentences(true);
    this.queueStarted = false;
    if (!this.queue.length && !this.playing) this.listen();
  },
  flushSentences(all) {
    const rest = this.buf.slice(this.spokenTo);
    const re = /[^.!?\n]*?[.!?]+["')\]]?(?=\s|$)|[^\n]+\n/g;
    let m, end = 0;
    while ((m = re.exec(rest))) {
      if (m[0].trim().length < 2 && !all) continue;
      this.say(m[0]);
      end = re.lastIndex;
    }
    if (all && rest.slice(end).trim()) { this.say(rest.slice(end)); end = rest.length; }
    this.spokenTo += end;
  },
  say(text) {
    const t = SPEAK_STRIP(text);
    if (!t || !/[a-z0-9]/i.test(t)) return;
    this.queueStarted = true;
    const item = { text: t, audio: null, t0: performance.now() };
    // start fetching right away so the next sentence is ready when this one ends
    item.audio = new Audio(`${API}/api/voice/tts?text=${encodeURIComponent(t)}`);
    item.audio.preload = "auto";
    item.audio.crossOrigin = "anonymous";
    this.queue.push(item);
    if (!this.playing) this.playNext();
  },
  playNext() {
    const item = this.queue.shift();
    if (!item) {
      this.playing = null;
      if (!this.active) return;
      if (S.pending.has(this.chatId)) this.setState("thinking");   // spoke a "let me check…" line; still working
      else this.listen();
      return;
    }
    this.playing = item;
    this.setState("speaking");
    this.bargeMs = 0;
    if (this.forceLocal) { this.fallbackSpeak(item.text); return; }
    const a = item.audio;
    let settled = false;
    const useFallback = () => {
      if (settled) return; settled = true;
      try { a.pause(); a.removeAttribute("src"); a.load(); } catch { /* gone */ }
      this.forceLocal = true;          // keep one voice for the rest of this reply
      this.fallbackSpeak(item.text);
    };
    const start = () => {
      if (settled) return; settled = true;
      try {
        const ctx = Audio2.get();
        const src = ctx.createMediaElementSource(a);
        this.outAn = ctx.createAnalyser(); this.outAn.fftSize = 512;
        src.connect(this.outAn); this.outAn.connect(ctx.destination);
      } catch { this.outAn = null; }
      a.onended = () => this.playNext();
      a.play().catch(() => { settled = false; useFallback(); });
    };
    a.onerror = useFallback;
    // wait for the app's voice (local Paradee, then online voices). Paradee is
    // normally awake already (it loads with the app); the Windows voice is only
    // the last resort, when the server has no voice at all or never answers
    if (a.readyState >= 2) start();
    else {
      const label = this.el?.querySelector(".vm-state");
      if (label) label.textContent = "Getting the voice ready…";
      a.addEventListener("canplay", () => { this.setState("speaking"); start(); }, { once: true });
      setTimeout(useFallback, Math.max(150, 40000 - (performance.now() - item.t0)));
    }
  },
  /* the voices built into Windows, when the online voice can't be reached */
  fallbackSpeak(text) {
    const synth = window.speechSynthesis;
    if (!synth) { this.playNext(); return; }
    const u = new SpeechSynthesisUtterance(text);
    const vs = synth.getVoices();
    u.voice = vs.find((v) => /natural/i.test(v.name) && /en-US/i.test(v.lang)) || vs.find((v) => /en-US/i.test(v.lang)) || null;
    u.rate = 1.05;
    u.onend = () => this.playNext();
    u.onerror = () => this.playNext();
    this.outAn = null;
    synth.speak(u);
  },
  hush() {
    this.queue = [];
    if (this.playing?.audio) { try { this.playing.audio.pause(); } catch { /* done */ } }
    this.playing = null;
    try { window.speechSynthesis?.cancel(); } catch { /* none */ }
  },

  /* orb animation + barge-in (talk over it to interrupt) */
  loop() {
    const orb = this.el?.querySelector(".vm-orb");
    const out = new Uint8Array(256);
    let smooth = 0, last = performance.now();
    const frame = () => {
      if (!this.active) return;
      const now = performance.now(), dt = now - last; last = now;
      let lv = 0;
      if (this.state === "speaking") {
        if (this.outAn) { this.outAn.getByteTimeDomainData(out); let s = 0; for (const v of out) s += ((v - 128) / 128) ** 2; lv = Math.sqrt(s / out.length) * 3; }
        else lv = 0.15 + 0.1 * Math.sin(now / 140);
        // barge-in: a clear, sustained voice while it's talking stops it
        if (!this.muted && VADLevel > 0.06) this.bargeMs += dt; else this.bargeMs = Math.max(0, this.bargeMs - dt);
        if (this.bargeMs > 380) { this.hush(); this.listen(); this.heard = true; this.setState("hearing"); }
      } else if (this.state === "hearing" || this.state === "listening") lv = VADLevel * 9;
      else if (this.state === "thinking") lv = 0.08 + 0.06 * Math.sin(now / 320);
      smooth += (Math.min(lv, 1) - smooth) * 0.25;
      if (orb) orb.style.setProperty("--lvl", smooth.toFixed(3));
      document.documentElement.style.setProperty("--vl", smooth.toFixed(3));
      // keep the waiting recorder short so each utterance uploads fast
      if (this.state === "listening" && this.rec && now - this.recStarted > 12000) this.newRecorder();
      this.raf = requestAnimationFrame(frame);
    };
    this.raf = requestAnimationFrame(frame);
  },
};
window.VoiceMode = VoiceMode;
window.addEventListener("hashchange", () => {
  if (VoiceMode.active && !(location.hash === "#/chat/" + VoiceMode.chatId)) VoiceMode.stop();
});
window.speechSynthesis?.getVoices?.();

/* ═══ HIGHLIGHT → SIDE CHAT / REPLY ═══════════════════════════════════ */
let selPop = null;
function hideSelPop() { selPop?.remove(); selPop = null; }
document.addEventListener("mouseup", (e) => {
  if (e.target.closest?.(".sel-pop")) return;
  setTimeout(() => {
    const sel = window.getSelection();
    const text = sel ? sel.toString().trim() : "";
    hideSelPop();
    if (!text || text.length < 2 || !sel.rangeCount) return;
    const node = sel.anchorNode?.nodeType === 1 ? sel.anchorNode : sel.anchorNode?.parentElement;
    const host = node?.closest?.(".msg.assistant .md, .sc-msg.assistant .md");
    if (!host) return;
    const inSide = !!host.closest(".side-chat");
    const r = sel.getRangeAt(0).getBoundingClientRect();
    selPop = document.createElement("div");
    selPop.className = "sel-pop";
    selPop.innerHTML = (inSide ? "" : `<button data-a="side">${icon("sidechat", "sm")}Side chat</button><span class="sep"></span>`) +
      `<button data-a="reply">${icon("reply", "sm")}Reply</button>`;
    document.body.appendChild(selPop);
    const w = selPop.offsetWidth;
    selPop.style.left = Math.max(8, Math.min(innerWidth - w - 8, r.left + r.width / 2 - w / 2)) + "px";
    selPop.style.top = Math.max(8, r.top - selPop.offsetHeight - 8) + "px";
    selPop.onmousedown = (ev) => ev.preventDefault();
    selPop.querySelector('[data-a="reply"]').onclick = () => {
      hideSelPop(); sel.removeAllRanges();
      if (inSide) { SideChat.quote(text); return; }
      const c = composers[1];
      setQuote(c, text); c.focus();
    };
    selPop.querySelector('[data-a="side"]')?.addEventListener("click", () => { hideSelPop(); sel.removeAllRanges(); SideChat.open(text); });
  }, 0);
});
document.addEventListener("mousedown", (e) => { if (!e.target.closest?.(".sel-pop")) hideSelPop(); });
$("thread")?.addEventListener("scroll", hideSelPop, { passive: true });

/* the side-chat panel: a separate conversation about the highlighted text */
const SideChat = {
  el: null, chatId: null, ctx: "", pendingQuote: "", msgs: [], draft: "", busy: false,
  owns(id) { return !!id && id === this.chatId; },
  open(text) {
    this.close();
    this.ctx = text; this.pendingQuote = text; this.chatId = null; this.msgs = []; this.draft = ""; this.busy = false;
    this.sourceTitle = S.chat?.title || "";
    this.el = document.createElement("div");
    this.el.className = "side-chat";
    this.el.innerHTML = `
      <div class="sc-head"><b>${icon("sidechat", "sm")}Side chat</b><div class="spacer"></div>
        <button class="icon-btn" data-a="full" title="Open as a full chat">${icon("external", "sm")}</button>
        <button class="icon-btn" data-a="close" title="Close">${icon("x", "sm")}</button></div>
      <div class="sc-body"><div class="sc-ctx">${icon("quote", "sm")}<span></span></div><div class="sc-msgs"></div></div>
      <div class="sc-compose"><textarea rows="1" placeholder="Ask about this…"></textarea><button class="send-btn" title="Send">${icon("up")}</button></div>`;
    this.el.querySelector(".sc-ctx span").textContent = text;
    document.body.appendChild(this.el);
    const ta = this.el.querySelector("textarea"), send = this.el.querySelector(".send-btn");
    const fit = () => { ta.style.height = "auto"; ta.style.height = Math.min(ta.scrollHeight, 140) + "px"; send.disabled = !ta.value.trim() || this.busy; };
    ta.oninput = fit;
    ta.onkeydown = (e) => { if (e.key === "Enter" && !e.shiftKey && !e.isComposing) { e.preventDefault(); this.send(ta.value.trim()); ta.value = ""; fit(); } };
    send.onclick = () => { this.send(ta.value.trim()); ta.value = ""; fit(); };
    this.el.querySelector('[data-a="close"]').onclick = () => this.close();
    this.el.querySelector('[data-a="full"]').onclick = () => { if (this.chatId) { const id = this.chatId; this.close(); go("#/chat/" + id); } else toast("Ask something first."); };
    this.fit = fit; fit();
    setTimeout(() => ta.focus(), 40);
  },
  quote(text) { this.pendingQuote = text; const ta = this.el?.querySelector("textarea"); ta?.focus(); toast("Replying to the highlighted part"); },
  close() { this.el?.remove(); this.el = null; this.chatId = null; },
  async send(text) {
    if (!text || this.busy || !this.el) return;
    if (!S.online) { toast("The CantoWork core isn't connected yet.", true); return; }
    if (!this.chatId) {
      try {
        const chat = await api("/api/chats", { method: "POST", body: JSON.stringify({ title: "Side chat · " + this.ctx.slice(0, 40) }) });
        this.chatId = chat.id;
      } catch { toast("Couldn't start the side chat.", true); return; }
    }
    const quote = this.pendingQuote;
    this.pendingQuote = "";
    const first = !this.msgs.length;
    const content = first && this.sourceTitle ? `${text}\n\n(Context: this is about a highlighted part of my chat “${this.sourceTitle}”.)` : text;
    this.busy = true; this.draft = "";
    sendMessage(content, { chatId: this.chatId, quote });
    this.render();
  },
  onLocal(id, m) { if (this.owns(id)) { m.content = m.content.replace(/\n\n\(Context: this is about a highlighted part of my chat “.*”\.\)$/, ""); this.msgs.push(m); this.render(); } },
  onEvent(msg) {
    if (!this.owns(msg.chat_id)) return;
    if (msg.type === "draft") { this.draft = msg.reset ? "" : this.draft + String(msg.delta || ""); this.render(); }
    else if (msg.type === "reply") { this.busy = false; this.draft = ""; this.msgs.push({ role: "assistant", content: String(msg.content || "") }); this.render(); this.fit?.(); }
  },
  render() {
    if (!this.el) return;
    const box = this.el.querySelector(".sc-msgs");
    box.innerHTML = "";
    for (const m of this.msgs) {
      const d = document.createElement("div");
      d.className = "sc-msg " + m.role;
      if (m.role === "user") {
        if (m.meta?.quote && m.meta.quote !== this.ctx) d.insertAdjacentHTML("beforeend", `<div class="bubble-quote">${icon("reply", "sm")}<span>${esc(m.meta.quote)}</span></div>`);
        d.insertAdjacentHTML("beforeend", `<div class="bubble">${esc(m.content)}</div>`);
      } else d.innerHTML = `<div class="md" data-cui-side="1" data-cui-key="side:${esc(this.chatId || "")}">${renderMarkdown(m.content)}</div>`;
      box.appendChild(d);
    }
    if (this.busy) box.insertAdjacentHTML("beforeend", this.draft ? `<div class="sc-msg assistant"><div class="md caret">${renderMarkdown(this.draft)}</div></div>` : `<div class="sc-msg assistant"><span class="shimmer-text">Thinking</span></div>`);
    const body = this.el.querySelector(".sc-body");
    body.scrollTop = body.scrollHeight;
  },
};
window.SideChat = SideChat;
