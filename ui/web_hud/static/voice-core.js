/* ═══════════════════════════════════════════════════════════════════════
   Voice core — shared by CantoWork (chat-extras.js) and CantoCode (cc-voice.js)
   Microphone, voice activity detection, transcription, text-for-speech.
   Needs the page's globals: API (server base URL) and toast().
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";

/* ── shared audio plumbing ───────────────────────────────────────────── */
const Audio2 = {
  ctx: null,
  get() {
    if (!this.ctx) this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (this.ctx.state === "suspended") this.ctx.resume().catch(() => {});
    return this.ctx;
  },
};
async function openMic() {
  const stream = await navigator.mediaDevices.getUserMedia({
    audio: { echoCancellation: true, noiseSuppression: true, autoGainControl: true, channelCount: 1 },
  });
  const ctx = Audio2.get();
  const src = ctx.createMediaStreamSource(stream);
  const an = ctx.createAnalyser();
  an.fftSize = 1024;
  src.connect(an);
  const buf = new Float32Array(an.fftSize);
  const level = () => {
    an.getFloatTimeDomainData(buf);
    let sum = 0;
    for (let i = 0; i < buf.length; i++) sum += buf[i] * buf[i];
    return Math.sqrt(sum / buf.length);
  };
  const close = () => { stream.getTracks().forEach((t) => t.stop()); try { src.disconnect(); } catch { /* gone */ } };
  return { stream, level, close };
}
function micError(e) {
  const name = e?.name || "";
  toast(name === "NotAllowedError" ? "Microphone access was blocked. Allow it in Windows Settings → Privacy → Microphone."
    : name === "NotFoundError" ? "No microphone was found." : "Couldn't open the microphone.", true);
}
function recorderFor(stream) {
  const type = ["audio/webm;codecs=opus", "audio/ogg;codecs=opus", "audio/webm"].find((t) => window.MediaRecorder?.isTypeSupported?.(t)) || "";
  return new MediaRecorder(stream, type ? { mimeType: type, audioBitsPerSecond: 32000 } : undefined);
}
async function transcribe(blob) {
  const r = await fetch(`${API}/api/voice/transcribe`, { method: "POST", body: blob, headers: { "Content-Type": blob.type.split(";")[0] || "audio/webm" } });
  const j = await r.json().catch(() => ({}));
  if (!r.ok) throw new Error(j.error || `Transcription failed (${r.status})`);
  return (j.text || "").trim();
}

/* Wake the app's voice before a voice chat starts. The local voice loads with the
   app (~15-20 s); if someone starts talking sooner, show a "Waking up voice chat"
   screen until it's ready, so even the first reply is spoken straight away.
   → true to go ahead, false if the person cancelled. */
async function wakeVoice() {
  const get = async (path, opts) => (await fetch(`${API}${path}`, opts)).json();
  let st;
  try { st = await get("/api/voice/warm", { method: "POST" }); } catch { return true; }
  if (!st.local || st.ready) return true;           // no local voice, or already awake
  let cancelled = false;
  const el = document.createElement("div");
  el.className = "vwake";
  el.setAttribute("role", "status");
  el.innerHTML = `<div class="vwake-card">
      <div class="vwake-orb" aria-hidden="true"><i></i><i></i><i></i></div>
      <div class="vwake-title">Waking up voice chat</div>
      <div class="vwake-sub">Getting the voice ready so it can talk back. This only happens once after the app opens.</div>
      <div class="vwake-bar" aria-hidden="true"><span></span></div>
      <button type="button" class="vwake-cancel">Cancel</button>
    </div>`;
  el.querySelector(".vwake-cancel").onclick = () => { cancelled = true; };
  const onKey = (e) => { if (e.key === "Escape") cancelled = true; };
  document.addEventListener("keydown", onKey);
  document.body.appendChild(el);
  const end = Date.now() + 60000;
  let retried = false;
  try {
    while (!cancelled && Date.now() < end) {
      await new Promise((r) => setTimeout(r, 350));
      try { st = await get("/api/voice/status"); } catch { continue; }
      if (st.ready) break;
      if (!st.starting) {                            // the load failed: try once more, then go on with the online voice
        if (retried) break;
        retried = true;
        try { await get("/api/voice/warm", { method: "POST" }); } catch { break; }
      }
    }
  } finally {
    document.removeEventListener("keydown", onKey);
    el.classList.add("out");
    setTimeout(() => el.remove(), 200);
  }
  return !cancelled;
}

/* Voice activity: adapts to the room's noise floor, reports speech start/end */
function makeVad(level, { onStart, onEnd, silenceMs = 650, minSpeechMs = 160 }) {
  let floor = 0.006, speaking = false, above = 0, below = 0, timer = null, last = performance.now();
  const tick = () => {
    const now = performance.now(), dt = now - last; last = now;
    const lv = level();
    if (!speaking) floor = floor * 0.97 + Math.min(lv, 0.05) * 0.03;
    const thr = Math.max(0.012, floor * 2.6);
    if (lv > thr) { above += dt; below = 0; } else { below += dt; above = Math.max(0, above - dt * 0.5); }
    if (!speaking && above >= minSpeechMs) { speaking = true; onStart?.(); }
    if (speaking && below >= silenceMs) { speaking = false; above = 0; onEnd?.(); }
    VADLevel = lv;
  };
  timer = setInterval(tick, 30);
  return { stop: () => clearInterval(timer), get speaking() { return speaking; } };
}
let VADLevel = 0;

const SPEAK_STRIP = (t) => String(t || "")
  .replace(/```[\s\S]*?```/g, " ")
  .replace(/`([^`]+)`/g, "$1")
  .replace(/!?\[([^\]]+)\]\([^)]+\)/g, "$1")
  .replace(/https?:\/\/\S+/g, "")
  .replace(/[*_#>|~]+/g, "")
  .replace(/^\s*[-•]\s+/gm, "")
  .replace(/\s+/g, " ").trim();
