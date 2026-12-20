/* Canto Design — the promo video builder on the landing page.
   Product photos + a few details + platform / length / style / voice → one
   brief for the design agent, which makes the video (and the other sizes).
   Uses design.js helpers: S, post, uploadFile, go, toast, esc, icon, artHTML, composers. */

const PV_PLATFORMS = [
  { k: "vertical", label: "TikTok · Reels · Shorts", hint: "9:16", w: 1080, h: 1920, ratio: "9:16", use: "TikTok, Instagram Reels and YouTube Shorts" },
  { k: "feed", label: "Instagram & Facebook feed", hint: "4:5", w: 1080, h: 1350, ratio: "4:5", use: "the Instagram and Facebook feed" },
  { k: "square", label: "Square", hint: "1:1", w: 1080, h: 1080, ratio: "1:1", use: "square placements and marketplaces" },
  { k: "wide", label: "YouTube · website", hint: "16:9", w: 1920, h: 1080, ratio: "16:9", use: "YouTube and your website" },
];
const PV_LENGTHS = [{ k: 6, label: "6 s", hint: "Bumper" }, { k: 15, label: "15 s", hint: "Best for ads" }, { k: 30, label: "30 s", hint: "Tell more" }];
const PV_STYLES = [
  { k: "bold", label: "Bold & punchy", a: { l: "video", bg: "#0b0b0f", fg: "#ffffff", ac: "#d7ff3a", hl: "Ice cold.<br>24 hours." },
    brief: "Bold and punchy: big kinetic headlines, fast cuts on the beat, high contrast, one loud accent colour, energetic pacing." },
  { k: "clean", label: "Clean & premium", a: { l: "video", bg: "linear-gradient(180deg,#f7f7f5,#e9e7e1)", fg: "#1d1d22", ac: "#1d1d22", hl: "Made to last." },
    brief: "Clean and premium, Apple-like: lots of white space, soft studio light, slow smooth push-ins, a calm sans-serif, restrained colour." },
  { k: "playful", label: "Bright & playful", a: { l: "video", bg: "linear-gradient(160deg,#ffd84d,#ff7ab6)", fg: "#2a0f2e", ac: "#ffffff", hl: "Say hi to fun!" },
    brief: "Bright and playful: saturated colours, bouncy pop-in motion, rounded type, stickers and shapes, cheerful pacing." },
  { k: "luxury", label: "Luxury", a: { l: "video", bg: "linear-gradient(180deg,#121014,#2a2119)", fg: "#f3e7cf", ac: "#c9a45c", hl: "Pure gold." },
    brief: "Luxury: dark backgrounds, gold accents, elegant serif headlines, slow cinematic camera moves and light sweeps, unhurried pacing." },
  { k: "creator", label: "Creator style", a: { l: "video", bg: "linear-gradient(160deg,#3b2b22,#8a6a52)", fg: "#ffffff", ac: "#ffffff", hl: "ok this changed my mornings", ui: 0 },
    brief: "Creator / UGC style like a TikTok review: a scroll-stopping hook line in the first second, casual lowercase captions, quick handheld-feel zooms, honest friendly tone." },
];
const PV_VOICES = [
  { k: "warm", label: "Warm", style: "warm, friendly and confident" },
  { k: "energetic", label: "Energetic", style: "upbeat, energetic, like a great ad read" },
  { k: "calm", label: "Calm", style: "calm, smooth and premium" },
  { k: "none", label: "No voice", style: "" },
];
const PV_EXTRAS = [{ k: "captions", label: "Captions" }, { k: "music", label: "Music" }, { k: "caption_post", label: "Post caption & hashtags" }];
const PV_EXAMPLES = [
  { t: "Skincare serum", d: "Beauty · 15 s · Clean", style: "clean", length: 15, name: "Dew Drop Serum",
    points: "Hyaluronic acid + vitamin C, glowing skin in 7 days, fragrance-free, dermatologist tested", offer: "$24 · free shipping", cta: "Shop now" },
  { t: "Coffee shop drink", d: "Food & drink · 15 s · Playful", style: "playful", length: 15, name: "Midnight Oat Cold Brew",
    points: "Slow-steeped 18 hours, creamy oat milk, only at our downtown shop", offer: "$4.50 this week", cta: "Order now" },
  { t: "Sneaker drop", d: "Fashion · 15 s · Bold", style: "bold", length: 15, name: "Aero Run 2",
    points: "Featherlight 210 g, cloud foam sole, recycled knit upper, three new colours", offer: "Launch day · 15% off", cta: "Shop the drop" },
  { t: "Smart gadget", d: "Tech · 30 s · Creator", style: "creator", length: 30, name: "Glow Bottle",
    points: "Keeps drinks ice-cold for 24 hours, glows to remind you to drink, tracks intake in the app", offer: "$29", cta: "Get yours" },
  { t: "Handmade jewellery", d: "Etsy · 15 s · Luxury", style: "luxury", length: 15, name: "Solene Gold Hoops",
    points: "Hand-finished 18k gold vermeil, hypoallergenic, gift box included", offer: "Free engraving", cta: "Shop the collection" },
  { t: "Fitness class", d: "Local business · 6 s · Bold", style: "bold", length: 6, name: "Sunrise HIIT",
    points: "45-minute high-energy class, all levels welcome, every weekday 6 am", offer: "First class free", cta: "Book now" },
];

const PV = { photos: [], platforms: new Set(["vertical"]), length: 15, style: "bold", voice: "warm",
  extras: new Set(["captions", "music", "caption_post"]), busy: false };
const pv$ = (id) => document.getElementById(id);
const pvVal = (id) => pv$(id).value.trim();

function pvRenderPhotos() {
  const box = pv$("pv-photos");
  const tiles = PV.photos.map((p, i) => `<div class="pv-ph"><img src="${p.url}" alt=""><button class="x" data-x="${i}" title="Remove">${icon("x")}</button></div>`).join("");
  box.classList.toggle("has", PV.photos.length > 0);
  box.innerHTML = PV.photos.length
    ? `<div class="pv-ph-grid">${tiles}${PV.photos.length < 6 ? `<button class="pv-ph-add" title="Add more photos">${icon("plus")}</button>` : ""}</div>
       <small>${PV.photos.length} photo${PV.photos.length === 1 ? "" : "s"} · the first is the hero shot</small>`
    : `<div class="pv-drop">${icon("upload")}<b>Drop product photos</b><span>1–6 photos · or click to choose</span>
       <em>No photos? We'll create realistic product shots for you.</em></div>`;
  box.querySelectorAll("[data-x]").forEach((b) => b.onclick = (e) => {
    e.stopPropagation();
    const [gone] = PV.photos.splice(+b.dataset.x, 1);
    URL.revokeObjectURL(gone.url);
    pvRenderPhotos(); pvSync();
  });
}
function pvAddFiles(files) {
  const imgs = [...files].filter((f) => f.type.startsWith("image/"));
  if (files.length && !imgs.length) toast("Add photos (JPG, PNG or WebP) of your product.", true);
  for (const f of imgs) {
    if (PV.photos.length >= 6) { toast("Up to 6 photos — the best ones work better than many.", true); break; }
    PV.photos.push({ file: f, url: URL.createObjectURL(f) });
  }
  pvRenderPhotos(); pvSync();
}
function pvPick() {
  const fi = pv$("file-input");
  fi.onchange = () => { pvAddFiles(fi.files); fi.value = ""; };
  fi.click();
}

function pvChips(host, items, isOn, toggle) {
  host.innerHTML = items.map((x) => `<button class="pv-chip ${isOn(x.k) ? "on" : ""}" data-k="${x.k}">
    <span class="ck">${icon("check", "sm")}</span>${esc(x.label)}${x.hint ? `<small>${esc(x.hint)}</small>` : ""}</button>`).join("");
  host.querySelectorAll("[data-k]").forEach((b) => b.onclick = () => { toggle(b.dataset.k); pvRenderOpts(); pvSync(); });
}
function pvSeg(host, items, cur, set) {
  host.innerHTML = items.map((x) => `<button class="${String(x.k) === String(cur) ? "on" : ""}" data-k="${x.k}">${esc(x.label)}${x.hint ? `<small>${esc(x.hint)}</small>` : ""}</button>`).join("");
  host.querySelectorAll("[data-k]").forEach((b) => b.onclick = () => { set(b.dataset.k); pvRenderOpts(); pvSync(); });
}
function pvRenderOpts() {
  pvChips(pv$("pv-platforms"), PV_PLATFORMS, (k) => PV.platforms.has(k), (k) => {
    if (PV.platforms.has(k)) { if (PV.platforms.size > 1) PV.platforms.delete(k); } else PV.platforms.add(k);
  });
  pvSeg(pv$("pv-length"), PV_LENGTHS, PV.length, (k) => { PV.length = +k; });
  pvSeg(pv$("pv-voice"), PV_VOICES, PV.voice, (k) => { PV.voice = k; });
  pvChips(pv$("pv-extras"), PV_EXTRAS, (k) => PV.extras.has(k), (k) => { PV.extras.has(k) ? PV.extras.delete(k) : PV.extras.add(k); });
  const st = pv$("pv-styles");
  st.innerHTML = PV_STYLES.map((s) => `<button class="pv-style ${s.k === PV.style ? "on" : ""}" data-k="${s.k}">
    <div class="pv-style-art">${artHTML(s.a)}</div><span>${esc(s.label)}</span></button>`).join("");
  st.querySelectorAll("[data-k]").forEach((b) => b.onclick = () => { PV.style = b.dataset.k; pvRenderOpts(); pvSync(); });
}

function pvSizes() { return PV_PLATFORMS.filter((p) => PV.platforms.has(p.k)); }
function pvSync() {
  const sizes = pvSizes();
  const style = PV_STYLES.find((s) => s.k === PV.style);
  const voice = PV_VOICES.find((v) => v.k === PV.voice);
  pv$("pv-sum").textContent = [`${PV.length} s`, sizes.map((s) => s.hint).join(" + "), style.label,
    voice.k === "none" ? "no voiceover" : `${voice.label.toLowerCase()} voice`].join(" · ");
  const ready = !!pvVal("pv-name") && (PV.photos.length > 0 || pvVal("pv-points").length > 3);
  pv$("pv-go").disabled = PV.busy || !ready;
  pv$("pv-go").title = ready ? "" : "Add the product name and a photo or a short description";
}

function pvBrief() {
  const [main, ...more] = pvSizes();
  const style = PV_STYLES.find((s) => s.k === PV.style);
  const voice = PV_VOICES.find((v) => v.k === PV.voice);
  const name = pvVal("pv-name"), points = pvVal("pv-points"), offer = pvVal("pv-offer");
  const cta = pvVal("pv-cta") || "Shop now", link = pvVal("pv-link");
  const L = [`Make a ${PV.length}-second product promo video ad for "${name}".`, ""];
  L.push(PV.photos.length
    ? `Product photos: the ${PV.photos.length} attached photo${PV.photos.length === 1 ? "" : "s"} (the first is the hero shot). Use them as the product shots and keep the product exactly as it looks — never redraw or replace it.`
    : "No product photos: first generate_image realistic, consistent product shots (unlabelled, no text) from the description, then use them.");
  if (points) L.push(`What makes it special: ${points}`);
  if (offer) L.push(`Price / offer: ${offer}`);
  L.push(`Call to action: "${cta}"${link ? ` — product link: ${link} (open it for extra details or visuals if useful; show the shop name or a short link on the end card)` : ""}.`);
  L.push(`Style: ${style.brief}`);
  L.push(`Structure: a scroll-stopping hook in the first 1.5 seconds, ${PV.length <= 6 ? "one key benefit" : PV.length <= 15 ? "2–3 benefit beats" : "3–4 benefit beats"}, ${offer ? "the offer, " : ""}and an end card with the product name and the call to action.`);
  L.push(voice.k === "none"
    ? "Voiceover: none — tell the story with on-screen text and music."
    : `Voiceover: yes, ${voice.style} (make_voiceover style "${voice.style}"), about 2.3 words per second.`);
  L.push(PV.extras.has("captions") ? "Captions: burned-in, large and easy to read with the sound off, synced to the voiceover." : "Captions: no burned-in captions.");
  L.push(PV.extras.has("music") ? "Music: a quiet upbeat music bed under the voice, if you can get a royalty-free track (stock media); skip it rather than fail." : "Music: none.");
  L.push(`Main size: ${main.w}x${main.h} (${main.ratio}) for ${main.use}.`);
  if (more.length) L.push(`Then also make ${more.map((s) => `${s.w}x${s.h} (${s.ratio}) for ${s.use}`).join(", and ")} — the same script and voiceover (reuse the voiceover item), re-composed for each shape.`);
  if (PV.extras.has("caption_post")) L.push("When it's done, also give me a ready-to-paste post caption (1–2 lines) with 5 relevant hashtags.");
  L.push(`Use make_promo_video with style "${PV.style}" for every size (not create_video).`);
  return L.join("\n");
}

async function pvMake() {
  if (PV.busy) return;
  const name = pvVal("pv-name");
  if (!name) { pv$("pv-name").focus(); return; }
  const [main] = pvSizes();
  const fmt = { kind: "video", width: main.w, height: main.h, ratio: main.ratio, duration: PV.length };
  PV.busy = true; pvSync();
  const btn = pv$("pv-go"), label = btn.innerHTML;
  btn.innerHTML = `${icon("film")}Starting…`;
  try {
    const p = await post("/api/design/projects", { title: `${name} promo`, fmt, model: composers.land?.model || "" });
    const atts = [];
    for (const ph of PV.photos) {
      try { const it = await uploadFile(p.id, ph.file); atts.push({ id: it.id, tag: it.tag, kind: it.kind, title: it.title, thumb: it.src }); }
      catch (e) { toast(`Couldn't add ${ph.file.name}: ${e.message}`, true); }
    }
    await post(`/api/design/projects/${p.id}/messages`, { text: pvBrief(), fmt, atts });
    composers.work?.setFmt(fmt);
    PV.photos.forEach((ph) => URL.revokeObjectURL(ph.url));
    PV.photos = []; pvRenderPhotos();
    go(`#/p/${p.id}`);
  } catch (e) { toast(`Couldn't start: ${e.message}`, true); }
  btn.innerHTML = label;
  PV.busy = false; pvSync();
}

function pvRenderExamples() {
  const host = pv$("pv-examples");
  host.innerHTML = PV_EXAMPLES.map((x, i) => {
    const s = PV_STYLES.find((y) => y.k === x.style);
    return `<button class="idea" data-i="${i}" style="animation-delay:${i * 40}ms">
      <div class="idea-art pv-ex-art">${artHTML({ ...s.a, hl: esc(x.name) })}<span class="idea-use">${icon("wand", "sm")}Use this</span></div>
      <div class="idea-meta"><b>${esc(x.t)}</b><small>${esc(x.d)}</small></div></button>`;
  }).join("");
  host.querySelectorAll(".idea").forEach((b) => b.onclick = () => {
    const x = PV_EXAMPLES[+b.dataset.i];
    pv$("pv-name").value = x.name; pv$("pv-points").value = x.points;
    pv$("pv-offer").value = x.offer; pv$("pv-cta").value = x.cta;
    PV.style = x.style; PV.length = x.length;
    pvRenderOpts(); pvSync();
    document.getElementById("landing").scrollTo({ top: 0, behavior: "smooth" });
    toast("Example filled in — add your own photos and details, then make it.");
  });
}

/* Auto (one prompt box + ideas) or Manual (this builder); remembered per viewer */
function pvSetMode(mode, focus = true) {
  mode = mode === "manual" ? "manual" : "auto";
  document.body.dataset.mode = mode;
  document.querySelectorAll("#modes .mode").forEach((b) => { const on = b.dataset.mode === mode; b.classList.toggle("on", on); b.setAttribute("aria-selected", on); });
  try { localStorage.setItem("cd-mode", mode); } catch { /* private window */ }
  if (focus) setTimeout(pvFocus, 30);
}
function pvFocus() {
  if (document.body.dataset.mode === "manual") pv$("pv-name").focus();
  else composers.land?.ta.focus();
}

function pvInit() {
  let saved = "auto";
  try { saved = localStorage.getItem("cd-mode") || "auto"; } catch { /* private window */ }
  pvSetMode(saved, false);
  document.querySelectorAll("#modes .mode").forEach((b) => b.onclick = () => pvSetMode(b.dataset.mode));
  const box = pv$("pv-photos");
  box.onclick = (e) => { if (!e.target.closest("[data-x]")) pvPick(); };
  box.onkeydown = (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); pvPick(); } };
  ["dragenter", "dragover"].forEach((ev) => box.addEventListener(ev, (e) => { if (e.dataTransfer?.types?.includes("Files")) { e.preventDefault(); box.classList.add("dropping"); } }));
  ["dragleave", "drop"].forEach((ev) => box.addEventListener(ev, () => box.classList.remove("dropping")));
  box.addEventListener("drop", (e) => { if (e.dataTransfer?.files?.length) { e.preventDefault(); pvAddFiles(e.dataTransfer.files); } });
  pv$("pv").addEventListener("paste", (e) => { const f = [...(e.clipboardData?.files || [])]; if (f.length) { e.preventDefault(); pvAddFiles(f); } });
  ["pv-name", "pv-points", "pv-offer", "pv-cta", "pv-link"].forEach((id) => pv$(id).addEventListener("input", pvSync));
  pv$("pv-name").addEventListener("keydown", (e) => { if (e.key === "Enter") { e.preventDefault(); pv$("pv-points").focus(); } });
  pv$("pv-go").innerHTML = `${icon("film")}Make my promo video`;
  pv$("pv-go").onclick = pvMake;
  pvRenderPhotos(); pvRenderOpts(); pvRenderExamples(); pvSync();
}
document.addEventListener("DOMContentLoaded", pvInit);
