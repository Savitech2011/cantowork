// Canto Meetings bot — runs inside the meeting page before the page's own scripts.
// 1. Hears the meeting: taps every incoming WebRTC audio track (Meet, Teams, most
//    web meeting apps) and, as a fallback, whatever the page plays through Web Audio
//    (Zoom's web client decodes audio itself). Mixed to mono 16 kHz PCM and handed to
//    CantoWork through window.cantoAudio(base64) every ~250 ms.
// 2. Gives the bot a microphone that is silent (Stage 3 will speak through it), so the
//    meeting never hears a fake-device beep.
// 3. Reports caption lines (speaker + text) when the page shows captions.
(() => {
  if (window.__cantoBot) return;
  window.__cantoBot = { tracks: 0, webaudio: 0, sent: 0, level: 0 };
  const S = window.__cantoBot;
  const RATE = 16000;
  let ctx = null, mix = null, proc = null, buf = [], bufLen = 0, lastFlush = 0;

  function ensure() {
    if (ctx) return;
    ctx = new (window.__cantoOrigAC || window.AudioContext)({ sampleRate: 48000 });
    window.__cantoCtx = ctx;
    mix = ctx.createGain();
    proc = ctx.createScriptProcessor(4096, 1, 1);
    const ratio = ctx.sampleRate / RATE;
    proc.onaudioprocess = (e) => {
      const x = e.inputBuffer.getChannelData(0);
      const n = Math.floor(x.length / ratio), out = new Int16Array(n);
      let sum = 0;
      for (let i = 0; i < n; i++) {
        const v = Math.max(-1, Math.min(1, x[Math.floor(i * ratio)]));
        out[i] = v * 32767; sum += v * v;
      }
      S.level = Math.sqrt(sum / Math.max(1, n));
      buf.push(out); bufLen += n;
      const now = performance.now();
      if (now - lastFlush > 250 && window.cantoAudio) {
        const all = new Int16Array(bufLen); let o = 0;
        for (const b of buf) { all.set(b, o); o += b.length; }
        buf = []; bufLen = 0; lastFlush = now;
        let s = ""; const u8 = new Uint8Array(all.buffer);
        for (let i = 0; i < u8.length; i += 0x8000) s += String.fromCharCode.apply(null, u8.subarray(i, i + 0x8000));
        try { window.cantoAudio(btoa(s)); S.sent++; } catch (err) { /* binding not ready */ }
      }
    };
    mix.connect(proc);
    const sink = ctx.createGain(); sink.gain.value = 0;     // keep the processor running, play nothing
    proc.connect(sink); sink.connect(ctx.destination);
    const resume = () => ctx.state !== "running" && ctx.resume().catch(() => {});
    resume(); setInterval(resume, 2000);
  }

  // ── incoming WebRTC audio ──────────────────────────────────────────
  const seen = new WeakSet();
  function tapTrack(track) {
    if (!track || track.kind !== "audio" || seen.has(track)) return;
    seen.add(track);
    ensure();
    try {
      const src = ctx.createMediaStreamSource(new MediaStream([track]));
      src.connect(mix);
      S.tracks++;
      track.addEventListener("ended", () => { try { src.disconnect(); } catch (e) {} S.tracks--; });
    } catch (e) { /* track not usable */ }
  }
  const OrigPC = window.RTCPeerConnection;
  if (OrigPC) {
    window.RTCPeerConnection = function (...args) {
      const pc = new OrigPC(...args);
      pc.addEventListener("track", (e) => tapTrack(e.track));
      return pc;
    };
    window.RTCPeerConnection.prototype = OrigPC.prototype;
    Object.setPrototypeOf(window.RTCPeerConnection, OrigPC);
  }

  // ── fallback: audio the page plays itself through Web Audio ───────
  const OrigAC = window.AudioContext;
  window.__cantoOrigAC = OrigAC;
  const origConnect = AudioNode.prototype.connect;
  AudioNode.prototype.connect = function (dest, ...rest) {
    const r = origConnect.call(this, dest, ...rest);
    try {
      if (dest instanceof AudioDestinationNode && this.context !== ctx && S.tracks === 0) {
        // route a copy into our mixer through a MediaStream bridge in the page's own context
        if (!this.context.__cantoBridge) {
          const d = this.context.createMediaStreamDestination();
          this.context.__cantoBridge = d;
          const t = d.stream.getAudioTracks()[0];
          if (t) { ensure(); ctx.createMediaStreamSource(d.stream).connect(mix); S.webaudio++; }
        }
        origConnect.call(this, this.context.__cantoBridge);
      }
    } catch (e) { /* ignore */ }
    return r;
  };

  // ── a silent microphone for the bot ────────────────────────────────
  if (navigator.mediaDevices && navigator.mediaDevices.getUserMedia) {
    const origGUM = navigator.mediaDevices.getUserMedia.bind(navigator.mediaDevices);
    navigator.mediaDevices.getUserMedia = async (c) => {
      const want = c || {};
      const out = new MediaStream();
      if (want.audio) {
        ensure();
        const dst = ctx.createMediaStreamDestination();
        window.__cantoMic = dst;           // Stage 3 plays speech into this
        dst.stream.getAudioTracks().forEach((t) => out.addTrack(t));
      }
      if (want.video) {
        try { (await origGUM({ video: want.video })).getVideoTracks().forEach((t) => out.addTrack(t)); } catch (e) { /* no camera */ }
      }
      return out;
    };
  }

  // ── captions (speaker + text), when the page shows them ───────────
  const capSel = window.__cantoCaptionSel || "";
  let lastCap = "";
  setInterval(() => {
    const sel = window.__cantoCaptionSel;
    if (!sel || !window.cantoCaption) return;
    try {
      const rows = [...document.querySelectorAll(sel.row)].slice(-4);
      for (const r of rows) {
        const who = (r.querySelector(sel.name)?.textContent || "").trim();
        const text = (r.querySelector(sel.text)?.textContent || r.textContent || "").trim();
        const key = who + "|" + text;
        if (text && key !== lastCap) { lastCap = key; window.cantoCaption(JSON.stringify({ who, text })); }
      }
    } catch (e) { /* layout changed */ }
  }, 700);
})();

// Stage 3: say something through the bot's microphone. Resolves with the length in seconds,
// or a reason string when there's no microphone in the call.
window.__cantoSay = async (b64) => {
  if (!window.__cantoMic || !window.__cantoCtx) return "nomic";
  const ctx = window.__cantoCtx;
  if (ctx.state !== "running") { try { await ctx.resume(); } catch (e) {} }
  const bin = atob(b64), u8 = new Uint8Array(bin.length);
  for (let i = 0; i < bin.length; i++) u8[i] = bin.charCodeAt(i);
  let buf;
  try { buf = await ctx.decodeAudioData(u8.buffer); } catch (e) { return "decode"; }
  if (window.__cantoSpeaking) { try { window.__cantoSpeaking.stop(); } catch (e) {} }
  const src = ctx.createBufferSource();
  src.buffer = buf; src.connect(window.__cantoMic);
  window.__cantoSpeaking = src;
  return await new Promise((res) => { src.onended = () => { window.__cantoSpeaking = null; res(buf.duration); }; src.start(); });
};
window.__cantoHush = () => { if (window.__cantoSpeaking) { try { window.__cantoSpeaking.stop(); } catch (e) {} window.__cantoSpeaking = null; } };
