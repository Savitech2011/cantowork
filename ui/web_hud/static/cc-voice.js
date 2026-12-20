/* ═══════════════════════════════════════════════════════════════════════
   CantoCode voice chat — talk to the coding agent hands-free.
   Listen (voice activity) → transcribe → send as a prompt → when the turn
   ends, read the final answer aloud → listen again. Talk over it to
   interrupt. While it's on, a blue light rises under the prompt box and
   follows the voice (--vl on <html>, styled in canto-glass.css).
   Uses voice-core.js (openMic, makeVad, transcribe, SPEAK_STRIP) and the
   globals from cantocode.js (S, $, api, API, icon, toast, send).
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";

const CCVoice = {
  active: false, muted: false, quiet: false, state: "idle", tid: null,
  mic: null, vad: null, rec: null, chunks: [], heard: false, recStarted: 0,
  queue: [], playing: null, outAn: null, bargeMs: 0, raf: 0, clock: 0, started: 0,
  speed: 1, el: null, glow: null,

  async toggle() { if (this.active) this.stop(); else await this.start(); },

  async start() {
    if (this.active) return;
    if (S.st?.engine?.status !== "ready") { toast(S.st?.engine?.detail || "CantoCode isn't ready yet.", true); return; }
    if (!S.cur && !S.project) { toast("Choose a project folder first, then start voice chat.", true); pickProject(); return; }
    if (this.waking) return;
    this.waking = true;                // the voice loads with the app; wait for it on a "Waking up" screen
    const go = await wakeVoice().finally(() => { this.waking = false; });
    if (!go || this.active) return;
    try { this.mic = await openMic(); } catch (e) { micError(e); return; }
    this.active = true; this.muted = false; this.tid = S.cur || null; this.started = Date.now();
    this.mount();
    this.listen();
    this.loop();
  },

  stop() {
    this.active = false;
    cancelAnimationFrame(this.raf); clearInterval(this.clock);
    this.vad?.stop(); this.vad = null;
    try { this.rec?.state !== "inactive" && this.rec?.stop(); } catch { /* done */ }
    this.rec = null;
    this.mic?.close(); this.mic = null;
    this.hush();
    this.el?.remove(); this.el = null;
    this.glow?.remove(); this.glow = null;
    document.querySelector(".composer-wrap")?.classList.remove("voice-lit");
    document.documentElement.style.removeProperty("--vl");
    $("btn-voice")?.classList.remove("on");
    this.state = "idle";
  },

  mount() {
    const wrap = document.querySelector(".composer-wrap");
    wrap.classList.add("voice-lit");
    this.glow = document.createElement("div"); this.glow.className = "vglow"; this.glow.setAttribute("aria-hidden", "true");
    wrap.prepend(this.glow);
    this.el = document.createElement("div");
    this.el.className = "vpanel";
    this.el.innerHTML = `
      <div class="vp-head">
        <span class="vp-dots" aria-hidden="true"><i></i><i></i><i></i></span><b>CantoCode</b><span class="vp-time">0:00</span>
        <span class="spacer"></span>
        <button class="vp-btn" data-v="mic" title="Mute microphone">${icon("mic", "sm")}</button>
        <button class="vp-btn" data-v="quiet" title="Don't read answers aloud">${icon("volume", "sm")}</button>
        <button class="vp-btn vp-speed" data-v="speed" title="Voice speed">${icon("gauge", "sm")}<span>1x</span></button>
        <button class="vp-btn" data-v="fold" title="Hide the transcript">${icon("chevDown", "sm")}</button>
        <button class="vp-end" data-v="end" title="End voice chat">${icon("x", "sm")}End</button>
      </div>
      <div class="vp-body"><div class="vp-state">Listening. Ask anything.</div><div class="vp-said"></div></div>`;
    $("voice-slot").appendChild(this.el);
    const q = (k) => this.el.querySelector(`[data-v="${k}"]`);
    q("mic").onclick = () => this.setMuted(!this.muted);
    q("quiet").onclick = () => {
      this.quiet = !this.quiet;
      q("quiet").innerHTML = icon(this.quiet ? "volumeOff" : "volume", "sm");
      q("quiet").classList.toggle("on", this.quiet);
      q("quiet").title = this.quiet ? "Read answers aloud" : "Don't read answers aloud";
      if (this.quiet && this.state === "speaking") { this.hush(); this.listen(); }
    };
    q("speed").onclick = () => {
      const steps = [1, 1.25, 1.5, 1.75, 2];
      this.speed = steps[(steps.indexOf(this.speed) + 1) % steps.length];
      q("speed").querySelector("span").textContent = this.speed + "x";
      if (this.playing?.audio) this.playing.audio.playbackRate = this.speed;
    };
    q("fold").onclick = () => { this.el.classList.toggle("folded"); q("fold").innerHTML = icon(this.el.classList.contains("folded") ? "chevRight" : "chevDown", "sm"); };
    q("end").onclick = () => this.stop();
    $("btn-voice").classList.add("on");
    this.clock = setInterval(() => {
      const s = Math.floor((Date.now() - this.started) / 1000);
      const t = this.el?.querySelector(".vp-time"); if (t) t.textContent = `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`;
    }, 1000);
  },

  setMuted(m) {
    this.muted = m;
    this.mic?.stream.getAudioTracks().forEach((t) => { t.enabled = !m; });
    const b = this.el?.querySelector('[data-v="mic"]');
    if (b) { b.innerHTML = icon(m ? "micOff" : "mic", "sm"); b.classList.toggle("on", m); b.title = m ? "Unmute microphone" : "Mute microphone"; }
    if (this.state === "listening" || this.state === "muted") this.setState(m ? "muted" : "listening");
  },

  setState(st, text) {
    this.state = st;
    if (!this.el) return;
    this.el.dataset.state = st;
    this.el.querySelector(".vp-state").textContent = text || {
      listening: "Listening. Ask anything.", hearing: "Listening…", transcribing: "Got it…",
      working: "Working on it. I'll tell you when it's done.", speaking: "Speaking. Talk over me to interrupt.",
      muted: "Microphone muted.",
    }[st] || "";
  },
  said(text, who) {
    const box = this.el?.querySelector(".vp-said"); if (!box) return;
    box.innerHTML = "";
    if (!text) return;
    const p = document.createElement("p"); p.className = who; p.textContent = text; box.appendChild(p);
  },

  /* one utterance at a time; voice activity decides when you've finished */
  listen() {
    if (!this.active) return;
    this.setState(this.muted ? "muted" : "listening");
    this.newRecorder();
    this.vad?.stop();
    this.vad = makeVad(this.mic.level, {
      onStart: () => { if (this.state === "listening") { this.heard = true; this.setState("hearing"); } },
      onEnd: () => { if (this.state === "hearing") this.finishUtterance(); },
      silenceMs: 800,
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
    this.setState("transcribing");
    rec.onstop = async () => {
      let text = "";
      try { text = await transcribe(new Blob(chunks, { type: rec.mimeType || "audio/webm" })); } catch (e) { toast(e.message, true); }
      if (!this.active) return;
      if (!text) { this.listen(); return; }
      this.said(text, "you");
      // the voice thread is the one that's open; a new thread starts in the chosen project
      $("input").value = text; fit();
      S.voiceNext = true;
      await send();
      if (!this.active) return;
      // a brand-new thread is only in the URL yet (opened on the next hashchange)
      this.tid = (location.hash.match(/^#\/t\/(.+)$/) || [])[1] || S.cur || this.tid;
      this.setState("working");
    };
    try { rec.stop(); } catch { this.listen(); }
  },

  onTurnStart(tid) { if (this.active && tid === this.tid && this.state !== "speaking") this.setState("working"); },

  /* the turn finished: read its final answer aloud, then listen again */
  async onTurnEnd(tid) {
    if (!this.active || tid !== this.tid) return;
    let text = "";
    try {
      const msgs = S.cur === tid && S.th ? [...S.th.msgs.values()].map((m) => ({ role: m.info.role, parts: [...m.parts.values()] }))
        : ((await api(`/api/cantocode/threads/${tid}`)).messages || []).map((m) => ({ role: m.role || m.info?.role, parts: m.parts || [] }));
      const last = msgs.filter((m) => m.role === "assistant").pop();
      const texts = (last?.parts || []).filter((p) => p.type === "text" && (p.text || "").trim());
      text = texts.length ? texts[texts.length - 1].text : "";
    } catch { /* thread gone */ }
    if (S.questions.get(tid)?.length) text = "I have a question for you. It's on the screen.";
    if (S.errors.has(tid)) text = "That didn't work. The error is on the screen.";
    const spoken = this.trim(SPEAK_STRIP(text));
    if (!spoken) { this.listen(); return; }
    this.said(spoken, "canto");
    if (this.quiet) { this.listen(); return; }
    for (const s of spoken.match(/[^.!?]+[.!?]*["')\]]?\s*/g) || [spoken]) this.say(s);
  },
  trim(t) {
    if (t.length <= 700) return t;
    const cut = t.slice(0, 700), end = Math.max(cut.lastIndexOf(". "), cut.lastIndexOf("! "), cut.lastIndexOf("? "));
    return end > 200 ? cut.slice(0, end + 1) : cut + "…";
  },
  say(text) {
    const t = text.trim();
    if (!t || !/[a-z0-9]/i.test(t)) return;
    const audio = new Audio(`${API}/api/voice/tts?text=${encodeURIComponent(t)}`);
    audio.preload = "auto"; audio.crossOrigin = "anonymous";
    this.queue.push({ text: t, audio, t0: performance.now() });
    if (!this.playing) this.playNext();
  },
  playNext() {
    const item = this.queue.shift();
    if (!item) { this.playing = null; if (this.active) this.listen(); return; }
    this.playing = item;
    this.setState("speaking");
    this.bargeMs = 0;
    const a = item.audio;
    let settled = false;
    const fallback = () => {
      if (settled) return; settled = true;
      try { a.pause(); a.removeAttribute("src"); a.load(); } catch { /* gone */ }
      const synth = window.speechSynthesis;
      if (!synth) { this.playNext(); return; }
      const u = new SpeechSynthesisUtterance(item.text);
      const vs = synth.getVoices();
      u.voice = vs.find((v) => /natural/i.test(v.name) && /en-US/i.test(v.lang)) || vs.find((v) => /en-US/i.test(v.lang)) || null;
      u.rate = 1.05 * this.speed;
      u.onend = u.onerror = () => this.playNext();
      this.outAn = null; synth.speak(u);
    };
    const start = () => {
      if (settled) return; settled = true;
      try {
        const ctx = Audio2.get(), src = ctx.createMediaElementSource(a);
        this.outAn = ctx.createAnalyser(); this.outAn.fftSize = 512;
        src.connect(this.outAn); this.outAn.connect(ctx.destination);
      } catch { this.outAn = null; }
      a.playbackRate = this.speed;
      a.onended = () => this.playNext();
      a.play().catch(() => { settled = false; fallback(); });
    };
    a.onerror = fallback;
    if (a.readyState >= 2) start();
    else {
      this.setState("speaking", "Getting the voice ready…");
      a.addEventListener("canplay", () => { this.setState("speaking"); start(); }, { once: true });
      setTimeout(fallback, Math.max(150, 30000 - (performance.now() - item.t0)));
    }
  },
  hush() {
    this.queue = [];
    if (this.playing?.audio) { try { this.playing.audio.pause(); } catch { /* done */ } }
    this.playing = null;
    try { window.speechSynthesis?.cancel(); } catch { /* none */ }
  },

  /* the glow follows the voice; talking over the reply interrupts it */
  loop() {
    const out = new Uint8Array(256);
    let smooth = 0, last = performance.now();
    const root = document.documentElement.style;
    const frame = () => {
      if (!this.active) return;
      const now = performance.now(), dt = now - last; last = now;
      let lv = 0;
      if (this.state === "speaking") {
        if (this.outAn) { this.outAn.getByteTimeDomainData(out); let s = 0; for (const v of out) s += ((v - 128) / 128) ** 2; lv = Math.sqrt(s / out.length) * 3.2; }
        else lv = 0.3 + 0.2 * Math.sin(now / 130);
        if (!this.muted && VADLevel > 0.06) this.bargeMs += dt; else this.bargeMs = Math.max(0, this.bargeMs - dt);
        if (this.bargeMs > 380) { this.hush(); this.listen(); this.heard = true; this.setState("hearing"); }
      } else if (this.state === "hearing" || this.state === "listening") lv = VADLevel * 9;
      else if (this.state === "working" || this.state === "transcribing") lv = 0.12 + 0.08 * Math.sin(now / 420);
      smooth += (Math.min(lv, 1) - smooth) * 0.22;
      root.setProperty("--vl", smooth.toFixed(3));
      if (this.state === "listening" && this.rec && now - this.recStarted > 12000) this.newRecorder();
      this.raf = requestAnimationFrame(frame);
    };
    this.raf = requestAnimationFrame(frame);
  },
};
window.CCVoice = CCVoice;
window.speechSynthesis?.getVoices?.();
document.addEventListener("DOMContentLoaded", () => { const b = $("btn-voice"); if (b) b.onclick = () => CCVoice.toggle(); });
