/* ═══════════════════════════════════════════════════════════════════════
   Canto Notebook — page script (part 2: Studio)
   Tiles + customise dialogs, the outputs list, and a viewer per type:
   audio (player, transcript, join the conversation), video (chapters),
   slides (viewer, themes, revise a slide, present, PPTX/PDF), mind map
   (pan/zoom/collapse, click a node to ask), reports, flashcards (flip +
   spaced repetition), quiz (hints, per-option explanations, score),
   infographic, data table — plus the note editor.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";
const TILES = [
  { type: "audio", label: "Audio overview", c: "#6b5cff" },
  { type: "slides", label: "Slide deck", c: "#e5484d" },
  { type: "video", label: "Video overview", c: "#10b981" },
  { type: "mindmap", label: "Mind map", c: "#8b5cf6" },
  { type: "report", label: "Reports", c: "#f59e0b", isNew: true },
  { type: "flashcards", label: "Flashcards", c: "#ef4444" },
  { type: "quiz", label: "Quiz", c: "#0ea5c4" },
  { type: "infographic", label: "Infographic", c: "#d4a106" },
  { type: "table", label: "Data table", c: "#3b82f6" },
  { type: "exam", label: "Practice exam", c: "#16a34a", isNew: true },
  { type: "plan", label: "Study plan", c: "#db2777", isNew: true },
];
const TILE_SHORT = {"audio": "Audio", "slides": "Slides", "video": "Video", "mindmap": "Mind map", "report": "Reports", "flashcards": "Flashcards", "quiz": "Quiz", "infographic": "Graphic", "table": "Table", "exam": "Exam", "plan": "Plan"};
const tileOf = (t) => TILES.find((x) => x.type === t) || TILES[0];
const TYPE_NOUN = { audio: "Audio overview", video: "Video overview", slides: "Slide deck", mindmap: "Mind map", report: "Report", flashcards: "Flashcards", quiz: "Quiz", infographic: "Infographic", table: "Data table", exam: "Practice exam", plan: "Study plan" };

function renderStudioPane() {
  const p = $("p-studio");
  const closed = $("panes").classList.contains("studio-closed");
  p.classList.toggle("closed", closed);
  $("panes").classList.toggle("studio-wide", !!S.studioView && !closed);
  if (S.studioView && !closed) return S.studioView.kind === "note" ? renderNoteEditor() : renderItemViewer();
  p.innerHTML = paneHead("Studio", "studio") + `<div class="rail">${TILES.map((t) => `<button class="icon-btn" data-rail-t="${t.type}" title="${esc(t.label)}" style="color:${t.c}">${icon(t.type)}</button>`).join("")}</div>
    <div class="pane-body" id="studio-body"><div class="tiles" id="tiles"></div><div class="studio-sep"></div><div class="outs" id="outs"></div></div>`;
  wireCollapse(p);
  p.querySelectorAll("[data-rail-t]").forEach((b) => b.onclick = () => { $("panes").classList.remove("studio-closed"); prefs.set("studioClosed", false); renderStudioPane(); customize(b.dataset.railT); });
  renderStudioTiles();
  renderOutputs();
}
/* For your business: ready-made Studio jobs for founders, shown when the notebook has business sources */
const BIZ_RULE = " Use only figures that appear in the sources; where a number isn't there, say it is unknown instead of estimating.";
const BIZ_PRESETS = [
  { type: "mindmap", label: "Business map", sub: "Offer, customers, channels, results, risks",
    options: { focus: "Map the business for its founder: the offer, who buys, the channels, what has happened so far, risks and the next moves." + BIZ_RULE } },
  { type: "audio", label: "Weekly debrief", sub: "A short podcast on how the business is doing",
    options: { focus: "A weekly business debrief for the founder: what happened, what is working, what isn't, and three priorities for next week." + BIZ_RULE } },
  { type: "video", label: "Investor explainer", sub: "The business explained to a backer",
    options: { focus: "Explain this business to a potential investor, lender or partner: the problem, the offer, the customer, traction so far and the plan." + BIZ_RULE } },
  { type: "report", label: "SWOT analysis", sub: "Strengths, weaknesses, opportunities, threats",
    options: { kind: "custom", title: "SWOT analysis", prompt: "A SWOT analysis of this business for its founder: strengths, weaknesses, opportunities and threats, each point tied to evidence in the sources, then the three actions that matter most." + BIZ_RULE } },
  { type: "report", label: "What's working", sub: "Marketing and sales: keep, fix, stop",
    options: { kind: "custom", title: "What's working and what isn't", prompt: "Review the business's marketing and sales activity: what is working, what isn't, and what to keep doing, change or stop, with the evidence for each." + BIZ_RULE } },
  { type: "flashcards", label: "Pitch practice", sub: "Questions backers and customers will ask",
    options: { focus: "Questions an investor, lender or big customer would ask about this business, each answered from the sources." + BIZ_RULE } },
];
function renderBizPresets(box) {
  const old = document.getElementById("biz-presets");
  if (old) old.remove();
  const biz = (S.nb.sources || []).filter((s) => s.kind === "business" && s.status === "ready" && s.enabled);
  if (!biz.length) return;
  const wrap = document.createElement("div");
  wrap.id = "biz-presets";
  wrap.className = "biz-presets";
  wrap.innerHTML = `<div class="bp-head">${icon("briefcase", "sm")}For your business</div>
    <div class="bp-list">${BIZ_PRESETS.map((p, i) => `<button class="bp-item" data-bp="${i}" style="--tc:${tileOf(p.type).c}"><span class="t-ico">${icon(p.type)}</span><span><b>${esc(p.label)}</b><small>${esc(p.sub)}</small></span></button>`).join("")}</div>`;
  box.parentNode.insertBefore(wrap, box);
  wrap.querySelectorAll("[data-bp]").forEach((b) => b.onclick = () => { const p = BIZ_PRESETS[+b.dataset.bp]; generate(p.type, { ...p.options, preset: p.label }); });
}
function renderStudioTiles() {
  const box = $("tiles");
  if (!box || !S.nb) return;
  renderBizPresets(box);
  const has = selected().length > 0;
  box.innerHTML = TILES.map((t) => `<button class="tile ${has ? "" : "disabled"}" data-t="${t.type}" style="--tc:${t.c}" title="${has ? "Create " + esc(t.label.toLowerCase()) : "Add or select a source first"}">
      <span class="t-ico">${icon(t.type)}</span><span class="t-lbl"><span class="full">${esc(t.label)}</span><span class="short">${esc(TILE_SHORT[t.type] || t.label)}</span></span>${t.isNew ? '<span class="new-tag" title="New"></span>' : ""}
      <span class="t-edit" data-edit="${t.type}" title="Customise">${icon("edit")}</span></button>`).join("");
  box.querySelectorAll(".tile").forEach((b) => b.onclick = (e) => {
    const type = b.dataset.t;
    if (!selected().length) return toast("Add or select at least one source first.", true);
    if (e.target.closest("[data-edit]") || ["report", "exam", "plan"].includes(type)) return customize(type);
    generate(type, {});
  });
}
function renderOutputs() {
  const box = $("outs");
  if (!box || !S.nb) return;
  const items = S.nb.studio || [];
  const pc = progressCardHtml();
  if (!items.length && !pc) {
    box.innerHTML = `<div class="studio-empty"><div class="ico">${icon("wand", "lg")}</div><b>Studio output will be saved here.</b>After adding sources, click to add an audio overview, study guide, mind map, and more!</div>`;
    return;
  }
  box.innerHTML = pc + items.map((it) => {
    const t = tileOf(it.type);
    const run = it.status === "queued" || it.status === "running";
    const sub = run ? `${esc(it.label || "Working")}…` : it.status === "error" ? esc(it.error || "Failed") :
      `${esc(TYPE_NOUN[it.type])} · ${(it.sources || []).length} source${(it.sources || []).length === 1 ? "" : "s"} · ${ago(it.finished || it.created)}${it.duration ? " · " + clock(it.duration) : ""}`;
    return `<div class="out ${run ? "running" : ""} ${it.status === "error" ? "error" : ""}" data-item="${it.id}" style="--tc:${t.c}">
      <span class="o-ico">${icon(it.type)}</span><div class="o-txt"><b>${run ? "Generating " + esc(TYPE_NOUN[it.type].toLowerCase()) : esc(it.title)}</b><small>${sub}</small>
      ${run ? `<div class="o-bar"><i style="width:${Math.max(4, it.progress || 0)}%"></i></div>` : ""}</div>
      ${it.status === "ready" && it.type === "audio" ? `<button class="icon-btn sm play" data-qplay="${it.id}" title="Play">${icon("play", "sm")}</button>` : ""}
      <button class="icon-btn sm menu-btn" data-imenu="${it.id}" title="More">${icon("more", "sm")}</button></div>`;
  }).join("");
  wireProgressCard(box);
  box.querySelectorAll("[data-item]").forEach((r) => r.onclick = (e) => {
    if (e.target.closest("button")) return;
    const it = S.nb.studio.find((x) => x.id === r.dataset.item);
    if (it.status === "ready") openItem(it.id);
  });
  box.querySelectorAll("[data-qplay]").forEach((b) => b.onclick = () => { openItem(b.dataset.qplay); setTimeout(() => document.querySelector(".p-play")?.click(), 150); });
  box.querySelectorAll("[data-imenu]").forEach((b) => b.onclick = (e) => { e.stopPropagation(); itemMenu(b, S.nb.studio.find((x) => x.id === b.dataset.imenu)); });
}
function itemMenu(anchor, it) {
  const items = [];
  if (it.status === "ready") items.push({ icon: "expand", label: "Open", run: () => openItem(it.id) });
  items.push({ icon: "edit", label: "Rename", run: () => promptBox("Rename", it.title, "Rename", async (v) => { it.title = v; renderOutputs(); await api(`/api/notebooks/${S.nb.id}/studio/${it.id}`, { method: "PATCH", body: { title: v } }); }) });
  if (it.status === "ready") items.push(...downloadItems(it));
  if (it.status === "error") items.push({ icon: "refresh", label: "Try again", run: () => generate(it.type, it.options || {}) });
  items.push("-", { icon: "trash", label: "Delete", danger: true, run: () => confirmBox("Delete this item?", `“${it.title}” will be deleted.`, "Delete", async () => {
    S.nb.studio = S.nb.studio.filter((x) => x.id !== it.id); if (S.studioView && S.studioView.id === it.id) S.studioView = null; renderStudioPane();
    await api(`/api/notebooks/${S.nb.id}/studio/${it.id}`, { method: "DELETE" }).catch(() => {});
  }) });
  menu(anchor, items);
}
function exportUrl(it, fmt, extra = "") { return `${API}/api/notebooks/${S.nb.id}/studio/${it.id}/export?fmt=${fmt}${extra}`; }
function downloadItems(it) {
  const dl = (label, fmt, sub) => ({ icon: "download", label, sub, run: () => (location.href = exportUrl(it, fmt)) });
  switch (it.type) {
    case "audio": return [dl("Download audio", "mp3", "MP3")];
    case "video": return [dl("Download video", "mp4", "MP4")];
    case "infographic": return [dl("Download image", "png", "PNG")];
    case "slides": return [dl("Download PowerPoint", "pptx", ".pptx"), dl("Download PDF", "pdf")];
    case "report": return [dl("Download Word", "docx", ".docx"), dl("Download PDF", "pdf"), dl("Download Markdown", "md")];
    case "table": return [dl("Download Excel", "xlsx", ".xlsx"), dl("Download CSV", "csv")];
    case "flashcards": return [dl("Export for Anki", "csv", "CSV with front / back")];
    case "quiz": return [dl("Export quiz", "csv", "CSV")];
    case "mindmap": return [dl("Export outline", "md", "Markdown")];
    case "exam": return [{ icon: "share", label: "Share as a study pack", sub: "Offline web page with the mark scheme", run: () => (location.href = `${API}/api/notebooks/${S.nb.id}/studypack`) }];
    case "plan": return [{ icon: "calendar", label: "Add to calendar", sub: ".ics for Google, Outlook or Apple", run: () => downloadIcs(it) }];
  }
  return [];
}
async function generate(type, options) {
  try {
    const it = await api(`/api/notebooks/${S.nb.id}/studio`, { body: { type, options } });
    if (!S.nb.studio.some((x) => x.id === it.id)) S.nb.studio.unshift(it);
    S.studioView = null;
    $("panes").classList.remove("studio-closed");
    renderStudioPane();
    setPane("studio");
  } catch (e) { toast(e.message, true); }
}

/* ═══ customise dialogs ═══ */
function langSelect(v = "auto") {
  const langs = (S.meta && S.meta.languages) || ["English"];
  return `<select class="sel" data-f="language"><option value="auto"${v === "auto" ? " selected" : ""}>Same as the sources</option>${langs.map((l) => `<option${l === v ? " selected" : ""}>${esc(l)}</option>`).join("")}</select>`;
}
function optCards(field, list, cur, cls = "") {
  return `<div class="opts ${cls}" data-group="${field}">${list.map((o) => `<button class="opt ${o.v === cur ? "on" : ""} ${o.cls || ""}" data-v="${o.v}">${o.pre || ""}<b>${esc(o.b)}</b>${o.s ? `<small>${esc(o.s)}</small>` : ""}</button>`).join("")}</div>`;
}
function pills(field, list, cur) {
  return `<div class="pills" data-group="${field}">${list.map(([v, l]) => `<button data-v="${v}" class="${v === cur ? "on" : ""}">${esc(l)}</button>`).join("")}</div>`;
}
function focusField(label, ph) { return `<div class="field"><label>${esc(label)}</label><textarea class="ta" data-f="focus" placeholder="${esc(ph)}"></textarea></div>`; }
const IG_PREV = { editorial: ["#f7f5f0", "#16161b", "#6b5cff"], bold: ["#111114", "#fff", "#d7ff3a"], pastel: ["#fdf2f8", "#3b2b46", "#f472b6"], dark: ["#0b1020", "#e8ecff", "#38bdf8"],
  sketch: ["#fffdf6", "#222", "#e5484d"], blueprint: ["#0f3a6b", "#eaf4ff", "#7dd3fc"], retro: ["#f3e3c3", "#2a1d12", "#c8461b"], minimal: ["#fff", "#111", "#111"], magazine: ["#fff8ef", "#1b1b1b", "#ff4d2e"], playful: ["#fff4c7", "#2a0f2e", "#7c3aed"] };
const DECK_SW = { paper: ["#fbfaf7", "#6b5cff"], night: ["#0f1117", "#8b7fff"], ocean: ["#f2f8fb", "#0ea5c4"], classic: ["#fffdf7", "#b4541f"], forest: ["#f3f7f2", "#15803d"] };
const VID_STYLES = [["classic", "Classic", "Clean editorial illustrations"], ["whiteboard", "Whiteboard", "Hand-drawn marker sketches"], ["watercolor", "Watercolor", "Soft painted look"],
  ["anime", "Anime", "Vibrant illustrated scenes"], ["cinematic", "Cinematic", "Dramatic photographic look"], ["retro", "Retro", "1970s print style"]];

function customize(type) {
  if (type === "exam") return customizeExam();
  if (type === "plan") return customizePlan();
  const t = tileOf(type);
  const st = { language: "auto" };
  let body = "", title = `Customise ${t.label.toLowerCase()}`;
  if (type === "audio") {
    Object.assign(st, { format: "deep_dive", length: "default" });
    body = `<div class="field"><span class="lab">Format</span>${optCards("format", [
      { v: "deep_dive", b: "Deep dive", s: "A lively conversation between two hosts, unpacking and connecting topics in your sources" },
      { v: "brief", b: "Brief", s: "A bite-sized overview to help you grasp the core ideas quickly" },
      { v: "critique", b: "Critique", s: "An expert review of your sources, offering constructive feedback" },
      { v: "debate", b: "Debate", s: "A thoughtful debate between two hosts, illuminating different perspectives" }], st.format, "two")}</div>
      <div class="field" style="display:flex;gap:24px;flex-wrap:wrap"><div><span class="lab">Language</span>${langSelect()}</div><div><span class="lab">Length</span>${pills("length", [["short", "Shorter"], ["default", "Default"], ["long", "Longer"]], st.length)}</div></div>
      ${focusField("What should the AI hosts focus on in this episode?", "Things to try: focus on a specific source or topic, explain it for a beginner, or target a specific audience (e.g. “explain to first-year medical students”).")}`;
  } else if (type === "video") {
    Object.assign(st, { format: "explainer", style: "classic" });
    body = `<div class="field"><span class="lab">Format</span>${optCards("format", [{ v: "explainer", b: "Explainer", s: "A structured, comprehensive video (about 2–3 minutes) that connects the ideas" }, { v: "brief", b: "Brief", s: "A bite-sized video (under a minute) that covers the core idea" }], st.format, "two")}</div>
      <div class="field"><span class="lab">Visual style</span>${optCards("style", VID_STYLES.map(([v, b, s]) => ({ v, b, s })), st.style)}</div>
      <div class="field"><span class="lab">Language</span>${langSelect()}</div>
      ${focusField("What should the video focus on?", "e.g. Focus on the causes, not the timeline. Use simple examples for a 14-year-old.")}
      <p class="v-note">Videos use AI pictures when an image provider is set up (Settings › Providers); otherwise they use animated graphics. Rendering takes a few minutes.</p>`;
  } else if (type === "slides") {
    Object.assign(st, { format: "detailed", length: "default", theme: "paper" });
    body = `<div class="field"><span class="lab">Format</span>${optCards("format", [{ v: "detailed", b: "Detailed deck", s: "A comprehensive deck with full text and details, perfect for emailing or reading on its own" }, { v: "presenter", b: "Presenter slides", s: "Clean visual slides with key talking points and full speaker notes" }], st.format, "two")}</div>
      <div class="field" style="display:flex;gap:24px;flex-wrap:wrap"><div><span class="lab">Length</span>${pills("length", [["short", "Short"], ["default", "Default"], ["long", "Long"]], st.length)}</div><div><span class="lab">Language</span>${langSelect()}</div></div>
      <div class="field"><span class="lab">Theme</span><div class="swatches" data-group="theme">${Object.entries(DECK_SW).map(([k, [bg, ac]]) => `<button class="swatch ${k === st.theme ? "on" : ""}" data-v="${k}" title="${k}" style="background:linear-gradient(135deg,${bg} 50%,${ac} 50%)"></button>`).join("")}</div></div>
      ${focusField("Describe the slide deck you want to create", "Add a high-level outline, or guide the audience, style and focus: “A deck for beginners using a bold and playful style with a focus on step-by-step instructions.”")}`;
  } else if (type === "mindmap") {
    body = `<div class="field"><span class="lab">Language</span>${langSelect()}</div>${focusField("What should the mind map focus on?", "e.g. Only chapter 3, or organise it by causes and effects.")}`;
  } else if (type === "flashcards" || type === "quiz") {
    Object.assign(st, { count: "standard", difficulty: "medium" });
    body = `<div class="field" style="display:flex;gap:24px;flex-wrap:wrap"><div><span class="lab">Number of ${type === "quiz" ? "questions" : "cards"}</span>${pills("count", [["fewer", "Fewer"], ["standard", "Standard (default)"], ["more", "More"]], st.count)}</div>
      <div><span class="lab">Level of difficulty</span>${pills("difficulty", [["easy", "Easy"], ["medium", "Medium (default)"], ["hard", "Hard"]], st.difficulty)}</div></div>
      <div class="field"><span class="lab">Language</span>${langSelect()}</div>
      ${focusField("What should the topic be?", "Things to try: the flashcards must be restricted to a specific source (e.g. the article about Italy); only cover key definitions; make them like exam questions.")}`;
  } else if (type === "infographic") {
    Object.assign(st, { style: "editorial", orientation: "portrait", detail: "standard" });
    const styles = (S.meta && S.meta.infographic_styles) || {};
    body = `<div class="field"><span class="lab">Choose a style</span>${optCards("style", Object.entries(styles).map(([v, b]) => {
        const [bg, fg, ac] = IG_PREV[v] || ["#fff", "#111", "#6b5cff"];
        return { v, b, cls: "ig-style", pre: `<div class="prev" style="background:${bg};color:${fg}"><span style="border-bottom:3px solid ${ac};padding-bottom:2px">Aa · 72%</span></div>` };
      }), st.style)}</div>
      <div class="field" style="display:flex;gap:24px;flex-wrap:wrap"><div><span class="lab">Orientation</span>${pills("orientation", [["landscape", "Landscape"], ["portrait", "Portrait"], ["square", "Square"]], st.orientation)}</div>
      <div><span class="lab">Level of detail</span>${pills("detail", [["concise", "Concise"], ["standard", "Standard"], ["detailed", "Detailed"]], st.detail)}</div><div><span class="lab">Language</span>${langSelect()}</div></div>
      ${focusField("Describe the infographic you want to create", "e.g. Show the stages of the process and the key numbers.")}`;
  } else if (type === "table") {
    body = `<div class="field"><span class="lab">Language</span>${langSelect()}</div>${focusField("Describe the data table you want", "e.g. Compare every treatment by cost, side effects and success rate. Or: all dates and events in order.")}`;
  } else if (type === "report") {
    return reportDialog();
  }
  const d = dialog({ title, icon: type, color: t.c, wide: type === "infographic" || type === "audio", body,
    foot: `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${icon("sparkle", "sm")}Generate</button>` });
  wireOpts(d.el, st);
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = () => { collectFields(d.el, st); d.close(); generate(type, st); };
}
function wireOpts(root, st) {
  root.querySelectorAll("[data-group]").forEach((g) => g.querySelectorAll("[data-v]").forEach((b) => b.onclick = () => {
    st[g.dataset.group] = b.dataset.v;
    g.querySelectorAll("[data-v]").forEach((x) => x.classList.toggle("on", x === b));
  }));
}
function collectFields(root, st) { root.querySelectorAll("[data-f]").forEach((f) => { if (f.value.trim()) st[f.dataset.f] = f.value.trim(); }); }
const REPORT_BLURB = {
  briefing: "An overview of your sources featuring key insights and quotes",
  study_guide: "A short-answer quiz, suggested essay questions, and a glossary of key terms",
  blog: "Insightful takeaways distilled into a highly readable article",
  faq: "The questions a learner would ask, each with a clear answer",
  timeline: "Events in order, plus a cast of the people involved",
  summary: "Everything important, clearly organised with headings",
};
function reportDialog() {
  const reps = (S.meta && S.meta.reports) || {};
  const t = tileOf("report");
  const d = dialog({ title: "Create report", icon: "report", color: t.c, wide: true, foot: false, body: `
    <div class="field"><span class="lab">Format</span><div class="opts" id="rp-fixed">
      <button class="opt" data-k="custom"><b>${icon("edit", "sm")} Create your own</b><small>Craft reports your way by specifying structure, style, tone, and more</small></button>
      ${Object.entries(reps).map(([k, r]) => `<button class="opt" data-k="${k}"><b>${esc(r.title)}</b><small>${esc(REPORT_BLURB[k] || r.description.split(":")[0])}</small></button>`).join("")}</div></div>
    <div class="field"><span class="lab">Suggested formats <span class="sublab">· based on your sources</span></span><div class="opts" id="rp-sugg"><div class="guide-skel" style="grid-column:1/-1"><i></i><i></i></div></div></div>` });
  const pick = (k, title, description) => { d.close(); reportStep2(k, title, description); };
  d.qa("#rp-fixed [data-k]").forEach((b) => b.onclick = () => { const k = b.dataset.k; pick(k, k === "custom" ? "Custom report" : reps[k].title, k === "custom" ? "" : reps[k].description); });
  api(`/api/notebooks/${S.nb.id}/studio/report-ideas`).then((r) => {
    const box = d.q("#rp-sugg"); if (!box) return;
    const sug = r.suggestions || [];
    box.innerHTML = sug.length ? sug.map((s, k) => `<button class="opt" data-s="${k}"><b>${esc(s.title)}</b><small>${esc(s.description)}</small></button>`).join("") : `<span class="v-note">No suggestions right now.</span>`;
    box.querySelectorAll("[data-s]").forEach((b) => b.onclick = () => { const s = sug[+b.dataset.s]; pick("custom", s.title, s.prompt); });
  }).catch(() => { const box = d.q("#rp-sugg"); if (box) box.innerHTML = `<span class="v-note">No suggestions right now.</span>`; });
}
function reportStep2(kind, title, description) {
  const st = { kind, title, language: "auto" };
  const d = dialog({ title: kind === "custom" ? "Create your own report" : title, icon: "report", color: tileOf("report").c, body: `
    ${kind === "custom" ? `<div class="field"><label>Title</label><input class="inp" data-f="title" value="${esc(title)}"></div>` : ""}
    <div class="field"><label>Describe the report you want to create</label><textarea class="ta" data-f="prompt" style="min-height:140px" placeholder="For example: Create a formal competitive review of the 2026 energy drink market based on the provided market research. Use a professional tone.">${esc(description)}</textarea></div>
    <div class="field"><span class="lab">Language</span>${langSelect()}</div>`,
    foot: `<button class="btn btn-ghost" data-c>Back</button><button class="btn btn-primary" data-ok>${icon("sparkle", "sm")}Generate</button>` });
  d.q("[data-c]").onclick = () => { d.close(); reportDialog(); };
  d.q("[data-ok]").onclick = () => {
    collectFields(d.el, st);
    if (kind !== "custom" && st.prompt === description) delete st.prompt; else if (kind !== "custom") st.kind = "custom";
    if (st.kind === "custom" && !st.prompt) return toast("Describe the report first.", true);
    d.close(); generate("report", st);
  };
}

/* ═══ viewers ═══ */
let audioEl = null;
function openItem(id, refresh) {
  const it = S.nb.studio.find((x) => x.id === id);
  if (!it) return;
  if (refresh && S.studioView && S.studioView.id === id && it.type !== "slides") return;
  S.studioView = { kind: "item", id };
  $("panes").classList.remove("studio-closed");
  setPane("studio");
  renderStudioPane();
}
window.openItem = openItem;
function viewerHead(it) {
  return `<div class="pane-head"><button class="icon-btn sm" id="iv-back" title="Back to Studio">${icon("back", "sm")}</button><h3><span class="crumb">Studio › </span>${esc(it.title)}</h3>
    <button class="icon-btn sm" id="iv-dl" title="Download">${icon("download", "sm")}</button><button class="icon-btn sm" id="iv-menu" title="More">${icon("more", "sm")}</button></div>`;
}
function renderItemViewer() {
  const it = S.nb.studio.find((x) => x.id === S.studioView.id);
  const p = $("p-studio");
  if (!it) { S.studioView = null; return renderStudioPane(); }
  p.classList.remove("closed");
  $("panes").classList.add("studio-wide");
  if (audioEl && (!S.studioView || it.type !== "audio")) { audioEl.pause(); audioEl = null; }
  p.innerHTML = viewerHead(it) + `<div class="pane-body"><div class="viewer" id="viewer"></div></div>`;
  $("iv-back").onclick = () => { if (audioEl) { audioEl.pause(); audioEl = null; } S.studioView = null; renderStudioPane(); };
  $("iv-menu").onclick = (e) => itemMenu(e.currentTarget, it);
  const dls = downloadItems(it);
  $("iv-dl").onclick = (e) => dls.length === 1 ? dls[0].run() : menu(e.currentTarget, dls);
  const v = $("viewer");
  ({ audio: viewAudio, video: viewVideo, slides: viewSlides, mindmap: viewMindmap, report: viewReport, flashcards: viewFlashcards, quiz: viewQuiz, infographic: viewInfographic, table: viewTable, exam: viewExam, plan: viewPlan })[it.type](v, it);
}

/* audio */
function viewAudio(v, it) {
  const d = it.data || {}, lines = d.lines || [], hosts = d.hosts || ["Alex", "Maya"];
  const fmt = { deep_dive: "Deep dive", brief: "Brief", critique: "Critique", debate: "Debate" }[d.format] || "Audio overview";
  v.innerHTML = `<div class="player"><div class="p-title">${esc(it.title)}</div><div class="p-sub">${esc(fmt)} · ${hosts.join(" & ")} · ${clock(it.duration)}</div>
      <div class="bars" id="bars">${Array.from({ length: 64 }, () => "<i></i>").join("")}</div>
      <div class="scrub" id="scrub"><i></i><b></b></div>
      <div class="p-controls"><button class="icon-btn" id="a-back" title="Back 10 seconds">${icon("chevLeft")}</button><button class="p-play" id="a-play" title="Play">${icon("play")}</button>
        <button class="icon-btn" id="a-fwd" title="Forward 10 seconds">${icon("chevRight")}</button><span class="p-time" id="a-time">0:00 / ${clock(it.duration)}</span><button class="p-speed" id="a-speed">1×</button></div></div>
    <div class="join" id="join"><div class="join-head">${icon("phone", "sm")}Join the conversation <small>· ask the hosts a question</small><span class="flex"></span></div>
      <div class="join-in"><input id="j-q" placeholder="Ask ${esc(hosts[0])} and ${esc(hosts[1])} anything about your sources…"><button class="btn btn-primary btn-sm" id="j-go">Ask</button></div><div id="j-live"></div></div>
    <div class="transcript" id="tr">${lines.map((l, k) => `<div class="tr-line ${l.s === "B" ? "h2" : ""}" data-k="${k}" data-t="${l.start || 0}"><b>${esc(l.s === "B" ? hosts[1] : hosts[0])}</b><span>${esc(l.t)}</span></div>`).join("")}</div>`;
  const a = new Audio(API + it.file);
  audioEl = a;
  const bars = [...v.querySelectorAll("#bars i")];
  let seed = 7; bars.forEach((b) => { seed = (seed * 9301 + 49297) % 233280; b.dataset.h = 18 + (seed / 233280) * 78; b.style.height = b.dataset.h * 0.5 + "%"; });
  const playBtn = $("a-play"), sc = $("scrub"), time = $("a-time");
  const dur = () => a.duration || it.duration || 1;
  let lastK = -1, raf = 0;
  const tick = () => {
    const f = a.currentTime / dur();
    sc.querySelector("i").style.width = f * 100 + "%"; sc.querySelector("b").style.left = f * 100 + "%";
    time.textContent = `${clock(a.currentTime)} / ${clock(dur())}`;
    bars.forEach((b, k) => { const past = k / bars.length <= f; b.classList.toggle("past", past); b.style.height = (a.paused ? b.dataset.h * 0.5 : b.dataset.h * (0.55 + Math.random() * 0.45)) + "%"; });
    let k = -1; for (let i = 0; i < lines.length; i++) if ((lines[i].start || 0) <= a.currentTime + 0.05) k = i;
    if (k !== lastK) { lastK = k; v.querySelectorAll(".tr-line").forEach((l) => l.classList.toggle("on", +l.dataset.k === k)); const on = v.querySelector(".tr-line.on"); if (on && !a.paused) on.scrollIntoView({ block: "nearest", behavior: "smooth" }); }
    if (!a.paused) raf = requestAnimationFrame(tick);
  };
  a.onplay = () => { playBtn.innerHTML = icon("pause"); playBtn.title = "Pause"; cancelAnimationFrame(raf); raf = requestAnimationFrame(tick); };
  a.onpause = () => { playBtn.innerHTML = icon("play"); playBtn.title = "Play"; tick(); };
  a.onended = a.onpause;
  a.ontimeupdate = () => { if (a.paused) tick(); };
  playBtn.onclick = () => a.paused ? a.play().catch((e) => toast("Couldn't play the audio: " + e.message, true)) : a.pause();
  $("a-back").onclick = () => { a.currentTime = Math.max(0, a.currentTime - 10); tick(); };
  $("a-fwd").onclick = () => { a.currentTime = Math.min(dur(), a.currentTime + 10); tick(); };
  const speeds = [1, 1.25, 1.5, 2, 0.75];
  $("a-speed").onclick = (e) => { const i = (speeds.indexOf(a.playbackRate) + 1) % speeds.length; a.playbackRate = speeds[i]; e.currentTarget.textContent = speeds[i] + "×"; };
  sc.onclick = (e) => { const r = sc.getBoundingClientRect(); a.currentTime = dur() * Math.min(1, Math.max(0, (e.clientX - r.left) / r.width)); tick(); };
  v.querySelectorAll(".tr-line").forEach((l) => l.onclick = () => { a.currentTime = +l.dataset.t; if (a.paused) a.play().catch(() => {}); tick(); });
  // interactive: ask the hosts
  const jq = $("j-q"), live = $("j-live");
  const doJoin = async () => {
    const q = jq.value.trim(); if (!q) return;
    const resumeAt = a.currentTime, wasPlaying = !a.paused;
    a.pause(); jq.value = ""; jq.disabled = true; $("j-go").disabled = true;
    live.innerHTML = `<div class="join-live"><span class="shimmer-text">The hosts are thinking about your question…</span></div>`;
    try {
      const r = await api(`/api/notebooks/${S.nb.id}/studio/${it.id}/join`, { body: { question: q, at: resumeAt } });
      live.innerHTML = `<div class="transcript" style="padding:8px 0 0"><div class="tr-line caller on"><b>You</b><span>${esc(q)}</span></div>${r.lines.map((l) => `<div class="tr-line ${l.s === "B" ? "h2" : ""}"><b>${esc(l.s === "B" ? hosts[1] : hosts[0])}</b><span>${esc(l.t)}</span></div>`).join("")}</div>`;
      const reply = new Audio(API + r.url);
      reply.onended = () => { if (audioEl === a) { a.currentTime = resumeAt; if (wasPlaying || true) a.play().catch(() => {}); } };
      reply.play().catch(() => toast("Couldn't play the hosts' answer.", true));
    } catch (e) { live.innerHTML = `<div class="join-live" style="color:var(--danger)">${esc(e.message)}</div>`; }
    jq.disabled = false; $("j-go").disabled = false;
  };
  $("j-go").onclick = doJoin;
  jq.onkeydown = (e) => { if (e.key === "Enter") doJoin(); };
  tick();
}

/* video */
function viewVideo(v, it) {
  const d = it.data || {}, ch = d.chapters || [];
  v.innerHTML = `<div class="vid"><video id="vid" controls preload="metadata" ${it.thumb ? `poster="${API + it.thumb}"` : ""} src="${API + it.file}"></video></div>
    ${ch.length ? `<div class="sub-head"><span>Chapters</span></div><div class="chapters">${ch.map((c) => `<div class="chap" data-t="${c.t}"><time>${clock(c.t)}</time><span>${esc(c.label)}</span></div>`).join("")}</div>` : ""}
    ${d.script ? `<div class="sub-head"><span>Script</span></div><div class="v-pad md" style="font-size:14px">${md([d.script.hook, ...(d.script.scenes || []).map((s) => `**${s.heading}** — ${s.narration}`), d.script.outro].filter(Boolean).join("\n\n"))}</div>` : ""}`;
  const vid = $("vid");
  v.querySelectorAll(".chap").forEach((c) => c.onclick = () => { vid.currentTime = +c.dataset.t; vid.play().catch(() => {}); });
}

/* slides */
function viewSlides(v, it) {
  const d = it.data || {}, n = (d.slides || []).length;
  let cur = 0, theme = d.theme || "paper";
  v.innerHTML = `<div class="v-bar"><div class="swatches" id="sw">${Object.entries(DECK_SW).map(([k, [bg, ac]]) => `<button class="swatch ${k === theme ? "on" : ""}" data-v="${k}" title="${k}" style="background:linear-gradient(135deg,${bg} 50%,${ac} 50%)"></button>`).join("")}</div>
      <span class="flex"></span><button class="btn btn-ghost" id="sl-present">${icon("present", "sm")}Present</button><button class="btn btn-secondary" id="sl-pptx">${icon("download", "sm")}PowerPoint</button><button class="btn btn-ghost" id="sl-pdf">PDF</button></div>
    <iframe class="deck-frame" id="deck" title="Slides"></iframe>
    <div class="deck-nav"><button class="icon-btn" id="sl-prev" title="Previous slide">${icon("chevLeft")}</button><span class="count" id="sl-count">1 / ${n}</span><button class="icon-btn" id="sl-next" title="Next slide">${icon("chevRight")}</button>
      <span class="flex"></span><span class="v-note">${d.format === "presenter" ? "Presenter slides · speaker notes in the PowerPoint" : "Detailed deck"}</span></div>
    <div class="revise"><input id="sl-fb" placeholder="Revise this slide — e.g. “make it simpler”, “add an example”, “turn into a comparison”"><button class="btn btn-primary btn-sm" id="sl-rev">${icon("wand", "sm")}Revise slide</button></div>
    ${(d.slides || []).some((s) => s.notes) ? `<div class="sub-head"><span>Speaker notes</span></div><div class="v-pad" id="sl-notes" style="font-size:14px;line-height:1.6;color:var(--ink-2)"></div>` : ""}`;
  const fr = $("deck");
  const load = () => { fr.src = `${API}/api/notebooks/${S.nb.id}/studio/${it.id}/deck?theme=${theme}&viewer=1&t=${Date.now()}`; };
  const go = (i) => { cur = Math.max(0, Math.min(n - 1, i)); fr.contentWindow?.postMessage({ type: "goto", i: cur }, "*"); paint(); };
  const paint = () => { $("sl-count").textContent = `${cur + 1} / ${n}`; const nt = $("sl-notes"); if (nt) nt.textContent = (d.slides[cur] || {}).notes || "No notes for this slide."; };
  const onMsg = (e) => { if (e.source === fr.contentWindow && e.data && e.data.type === "slide") { cur = e.data.i; paint(); } };
  window.removeEventListener("message", window.__nbDeckMsg || (() => {}));
  window.__nbDeckMsg = onMsg; window.addEventListener("message", onMsg);
  $("sl-prev").onclick = () => go(cur - 1); $("sl-next").onclick = () => go(cur + 1);
  v.querySelectorAll("#sw .swatch").forEach((b) => b.onclick = () => { theme = b.dataset.v; v.querySelectorAll("#sw .swatch").forEach((x) => x.classList.toggle("on", x === b)); load(); });
  $("sl-pptx").onclick = () => (location.href = exportUrl(it, "pptx", `&theme=${theme}`));
  $("sl-pdf").onclick = () => (location.href = exportUrl(it, "pdf", `&theme=${theme}`));
  $("sl-present").onclick = () => { if (fr.requestFullscreen) fr.requestFullscreen().catch(() => window.open(fr.src, "_blank")); };
  const rev = async () => {
    const fb = $("sl-fb").value.trim(); if (!fb) return $("sl-fb").focus();
    const b = $("sl-rev"); b.disabled = true; b.innerHTML = `<span class="shimmer-text" style="color:#fff">Revising…</span>`;
    try { const upd = await api(`/api/notebooks/${S.nb.id}/studio/${it.id}/revise`, { body: { index: cur, feedback: fb } }); Object.assign(it, upd); $("sl-fb").value = ""; const keep = cur; load(); fr.onload = () => setTimeout(() => go(keep), 120); toast(`Slide ${keep + 1} revised`); }
    catch (e) { toast(e.message, true); }
    b.disabled = false; b.innerHTML = `${icon("wand", "sm")}Revise slide`;
  };
  $("sl-rev").onclick = rev; $("sl-fb").onkeydown = (e) => { if (e.key === "Enter") rev(); };
  load(); paint();
}

/* mind map */
function viewMindmap(v, it) {
  const root = JSON.parse(JSON.stringify((it.data || {}).root || { title: it.title, children: [] }));
  const PAL = ["#6b5cff", "#0ea5c4", "#10b981", "#f59e0b", "#ef4444", "#ec4899", "#8b5cf6", "#14b8a6", "#f97316"];
  (function prep(n, depth, color, path) { n.depth = depth; n.color = color; n.path = path; n.open = depth < 1; (n.children || []).forEach((c, k) => prep(c, depth + 1, depth === 0 ? PAL[k % PAL.length] : color, [...path, n.title])); })(root, 0, "#16161b", []);
  v.innerHTML = `<div class="v-bar"><button class="btn btn-ghost" id="mm-exp">${icon("expand", "sm")}Expand all</button><button class="btn btn-ghost" id="mm-col">Collapse all</button><span class="flex"></span>
      <button class="btn btn-ghost" id="mm-png">${icon("download", "sm")}PNG</button></div>
    <div class="mm" id="mm"><svg id="mm-svg"></svg><div class="mm-tools"><button class="icon-btn sm" id="mm-in" title="Zoom in">${icon("zoomIn", "sm")}</button><button class="icon-btn sm" id="mm-out" title="Zoom out">${icon("zoomOut", "sm")}</button><button class="icon-btn sm" id="mm-fit" title="Fit">${icon("expand", "sm")}</button></div>
    <div class="mm-hint">Click a topic to ask about it · drag to move · scroll to zoom</div></div>`;
  const box = $("mm"), svg = $("mm-svg");
  const dark = document.documentElement.dataset.theme === "dark";
  let tx = 30, ty = 0, k = 1;
  const measure = document.createElement("canvas").getContext("2d");
  measure.font = "500 13.5px Inter, Segoe UI, sans-serif";
  const W = (n) => Math.min(250, Math.ceil(measure.measureText(n.title).width) + (n.depth === 0 ? 36 : 26));
  const H = 34, GX = 64, GY = 12;
  function layout() {
    let y = 0;
    (function place(n, x) {
      n.x = x; n.w = W(n);
      const kids = n.open ? (n.children || []) : [];
      if (!kids.length) { n.y = y; y += H + GY; return; }
      kids.forEach((c) => place(c, x + n.w + GX));
      n.y = (kids[0].y + kids[kids.length - 1].y) / 2;
    })(root, 0);
    return y;
  }
  function draw() {
    const total = layout();
    let links = "", nodes = "";
    (function walk(n) {
      const kids = n.open ? (n.children || []) : [];
      kids.forEach((c) => {
        const x1 = n.x + n.w + ((n.children || []).length ? 14 : 0), y1 = n.y + H / 2, x2 = c.x, y2 = c.y + H / 2, mx = (x1 + x2) / 2;
        links += `<path class="mm-link" stroke="${c.color}" d="M${x1},${y1} C${mx},${y1} ${mx},${y2} ${x2},${y2}"/>`;
        walk(c);
      });
      const fill = n.depth === 0 ? (dark ? "#f1f1f4" : "#16161b") : n.depth === 1 ? n.color : (dark ? "#18191f" : "#fff");
      const txt = n.depth === 0 ? (dark ? "#16161b" : "#fff") : n.depth === 1 ? "#fff" : (dark ? "#f1f1f4" : "#16161b");
      const stroke = n.depth >= 2 ? `stroke="${n.color}" stroke-width="1.5"` : "";
      const label = n.title.length > 34 ? n.title.slice(0, 33) + "…" : n.title;
      const hasKids = (n.children || []).length;
      nodes += `<g class="mm-node" transform="translate(${n.x},${n.y})"><g class="lab" data-path="${esc(JSON.stringify([...n.path, n.title]))}"><title>${esc(n.title)}</title><rect width="${n.w}" height="${H}" fill="${fill}" ${stroke}/><text x="${n.depth === 0 ? 18 : 13}" y="${H / 2}" fill="${txt}" font-weight="${n.depth < 2 ? 600 : 500}">${esc(label)}</text></g>
        ${hasKids ? `<g class="tog" data-tog="${esc(JSON.stringify([...n.path, n.title]))}" transform="translate(${n.w + 14},${H / 2})"><circle r="10" fill="${dark ? "#18191f" : "#fff"}" stroke="${n.depth === 0 ? (dark ? "#f1f1f4" : "#16161b") : n.color}"/><text y="1" fill="${n.depth === 0 ? (dark ? "#f1f1f4" : "#16161b") : n.color}">${n.open ? "‹" : "›"}</text></g>` : ""}</g>`;
    })(root);
    svg.innerHTML = `<g id="mm-g" transform="translate(${tx},${ty}) scale(${k})">${links}${nodes}</g>`;
    svg.setAttribute("width", 4000); svg.setAttribute("height", Math.max(total, 1000));
    svg.querySelectorAll("[data-tog]").forEach((g) => g.onclick = (e) => { e.stopPropagation(); const n = find(JSON.parse(g.dataset.tog)); n.open = !n.open; draw(); });
    svg.querySelectorAll(".lab").forEach((g) => g.onclick = (e) => {
      if (moved) return;
      const path = JSON.parse(g.dataset.path), topic = path[path.length - 1];
      const ctx = path.slice(0, -1).join(" › ");
      ask(ctx ? `Discuss what these sources say about “${topic}”, in the larger context of ${ctx}.` : `Give me an overview of “${topic}” from these sources.`);
    });
  }
  function find(path) { let n = root; for (const t of path.slice(1)) n = (n.children || []).find((c) => c.title === t) || n; return n; }
  function fit() {
    draw();
    const g = $("mm-g").getBBox(), bw = box.clientWidth, bh = box.clientHeight;
    k = Math.min(1.2, Math.max(0.35, Math.min((bw - 60) / (g.width || 1), (bh - 60) / (g.height || 1))));
    tx = (bw - g.width * k) / 2 - g.x * k; ty = (bh - g.height * k) / 2 - g.y * k; draw();
  }
  let drag = null, moved = false;
  box.onpointerdown = (e) => { if (e.target.closest(".mm-tools")) return; drag = { x: e.clientX, y: e.clientY, tx, ty }; moved = false; box.classList.add("grabbing"); };
  box.onpointermove = (e) => { if (!drag) return; const dx = e.clientX - drag.x, dy = e.clientY - drag.y; if (Math.abs(dx) + Math.abs(dy) > 4) moved = true; tx = drag.tx + dx; ty = drag.ty + dy; $("mm-g")?.setAttribute("transform", `translate(${tx},${ty}) scale(${k})`); };
  addEventListener("pointerup", () => { drag = null; box.classList.remove("grabbing"); setTimeout(() => (moved = false), 0); });
  box.onwheel = (e) => { e.preventDefault(); const r = box.getBoundingClientRect(), mx = e.clientX - r.left, my = e.clientY - r.top, nk = Math.max(0.25, Math.min(2.5, k * (e.deltaY < 0 ? 1.1 : 0.9))); tx = mx - (mx - tx) * nk / k; ty = my - (my - ty) * nk / k; k = nk; $("mm-g")?.setAttribute("transform", `translate(${tx},${ty}) scale(${k})`); };
  $("mm-in").onclick = () => { k = Math.min(2.5, k * 1.2); draw(); };
  $("mm-out").onclick = () => { k = Math.max(0.25, k / 1.2); draw(); };
  $("mm-fit").onclick = fit;
  const setAll = (on) => { (function w(n) { if (n.depth > 0 || !on) n.open = on || n.depth === 0; (n.children || []).forEach(w); })(root); root.open = true; fit(); };
  $("mm-exp").onclick = () => setAll(true);
  $("mm-col").onclick = () => setAll(false);
  $("mm-png").onclick = () => {
    const g = $("mm-g").getBBox();
    const clone = svg.cloneNode(true);
    clone.querySelector("#mm-g").setAttribute("transform", `translate(${-g.x + 30},${-g.y + 30})`);
    clone.setAttribute("width", g.width + 60); clone.setAttribute("height", g.height + 60);
    clone.setAttribute("xmlns", "http://www.w3.org/2000/svg");
    clone.insertAdjacentHTML("afterbegin", `<style>text{font-family:Inter,Segoe UI,sans-serif;font-size:13.5px;dominant-baseline:middle}.mm-link{fill:none;stroke-width:2;opacity:.55}.tog text{font-size:12px;font-weight:700;text-anchor:middle}</style><rect width="100%" height="100%" fill="${dark ? "#0f1014" : "#fbfaf7"}"/>`);
    const img = new Image();
    img.onload = () => { const c = document.createElement("canvas"); c.width = (g.width + 60) * 2; c.height = (g.height + 60) * 2; const cx = c.getContext("2d"); cx.scale(2, 2); cx.drawImage(img, 0, 0); const a = document.createElement("a"); a.download = `${it.title}.png`; a.href = c.toDataURL("image/png"); a.click(); };
    img.src = "data:image/svg+xml;charset=utf-8," + encodeURIComponent(new XMLSerializer().serializeToString(clone));
  };
  requestAnimationFrame(fit);
}

/* report */
function viewReport(v, it) {
  const mdText = (it.data || {}).markdown || "";
  v.innerHTML = `<div class="v-bar"><button class="btn btn-ghost" id="rp-copy">${icon("copy", "sm")}Copy</button><button class="btn btn-ghost" id="rp-note">${icon("pin", "sm")}Save to note</button>
      <button class="btn btn-ghost" id="rp-src">${icon("plus", "sm")}Add as source</button><span class="flex"></span><button class="btn btn-secondary" id="rp-docx">${icon("download", "sm")}Word</button><button class="btn btn-ghost" id="rp-pdf">PDF</button></div>
    <div class="report"><div class="md">${md(mdText)}</div></div>`;
  $("rp-copy").onclick = (e) => copy(mdText, e.currentTarget);
  $("rp-note").onclick = () => newNote(mdText, it.title);
  $("rp-src").onclick = async () => { try { await api(`/api/notebooks/${S.nb.id}/sources/text`, { body: { text: mdText, title: it.title } }); toast("Added as a source"); } catch (e) { toast(e.message, true); } };
  $("rp-docx").onclick = () => (location.href = exportUrl(it, "docx"));
  $("rp-pdf").onclick = () => (location.href = exportUrl(it, "pdf"));
}

/* flashcards with spaced repetition (SM-2 style, minutes/days) */
function viewFlashcards(v, it) {
  const cards = (it.data || {}).cards || [];
  const rev = it.review = it.review || {};
  const now = () => Date.now() / 1000;
  const isDue = (k) => !rev[k] || (rev[k].due || 0) <= now();
  let mode = cards.some((_, k) => isDue(k)) ? "study" : "browse";
  let order = cards.map((_, k) => k), pos = 0, flipped = false, showHint = false;
  const queue = () => mode === "study" ? order.filter(isDue) : order;
  const save = () => api(`/api/notebooks/${S.nb.id}/studio/${it.id}`, { method: "PATCH", body: { review: rev } }).catch(() => {});
  function rate(q) {          // 0 again, 1 hard, 2 good, 3 easy
    const k = queue()[pos]; const r = rev[k] || { ease: 2.5, interval: 0, reps: 0 };
    if (q === 0) { r.reps = 0; r.interval = 0; r.due = now() + 60; }
    else {
      r.ease = Math.max(1.3, r.ease + [-0.2, -0.15, 0, 0.15][q]);
      r.interval = r.reps === 0 ? [0, 0.5, 1, 3][q] : r.reps === 1 ? [0, 2, 3, 6][q] : r.interval * r.ease * [0, 0.8, 1, 1.3][q];
      r.reps += 1; r.due = now() + r.interval * 86400;
    }
    r.last = now(); rev[k] = r; save();
    postProgress([{ topic: cards[k].topic || "General", ok: q >= 2 }], "flashcards");
    flipped = false; showHint = false;
    if (mode === "browse") pos = Math.min(pos + 1, cards.length - 1);
    paint();
  }
  const nextLabel = (q) => { const k = queue()[pos], r = rev[k] || { ease: 2.5, interval: 0, reps: 0 }; if (q === 0) return "1 min"; const d = r.reps === 0 ? [0, 0.5, 1, 3][q] : r.reps === 1 ? [0, 2, 3, 6][q] : r.interval * Math.max(1.3, r.ease + [-0.2, -0.15, 0, 0.15][q]) * [0, 0.8, 1, 1.3][q]; return d < 1 ? `${Math.round(d * 24)}h` : `${Math.round(d)}d`; };
  function paint() {
    const qd = queue();
    const learned = cards.filter((_, k) => rev[k] && rev[k].reps > 0 && !isDue(k)).length;
    if (!qd.length) {
      v.innerHTML = `<div class="fc"><div class="fc-done"><div class="big cw-tile">${CantoIcon("check")}</div><h3>${mode === "study" ? "All caught up!" : "No cards"}</h3><p>${learned} of ${cards.length} cards learned. Come back later for the next review, or browse the whole deck.</p>
        <button class="btn btn-primary" id="fc-browse">Browse all cards</button></div></div>`;
      $("fc-browse").onclick = () => { mode = "browse"; pos = 0; paint(); };
      return;
    }
    pos = Math.min(pos, qd.length - 1);
    const c = cards[qd[pos]];
    v.innerHTML = `<div class="fc"><div class="fc-mode">${pills("mode", [["study", `Study due (${cards.filter((_, k) => isDue(k)).length})`], ["browse", `Browse all (${cards.length})`]], mode)}</div>
      <div class="fc-top"><span>${pos + 1} / ${qd.length}</span><div class="fc-progress"><i style="width:${cards.length ? learned / cards.length * 100 : 0}%"></i></div><span>${learned} learned</span>
        <button class="icon-btn sm" id="fc-shuf" title="Shuffle">${icon("shuffle", "sm")}</button></div>
      <div class="card3d ${flipped ? "flip" : ""}" id="fc-card" tabindex="0"><div class="inner">
        <div class="face front"><span class="tag">${esc(c.topic || "Question")}</span><div class="q">${esc(c.front)}</div><span class="flip-hint">Click or press space to see the answer</span></div>
        <div class="face back"><span class="tag">Answer</span><div class="a">${esc(c.back)}</div></div></div></div>
      <div class="fc-hint">${showHint && c.hint ? CantoIcon("bulb") + esc(c.hint) : ""}</div>
      ${flipped ? `<div class="fc-rate"><button class="again" data-r="0">Again<small>${nextLabel(0)}</small></button><button class="hard" data-r="1">Hard<small>${nextLabel(1)}</small></button><button class="good" data-r="2">Good<small>${nextLabel(2)}</small></button><button class="easy" data-r="3">Easy<small>${nextLabel(3)}</small></button></div>`
        : `<div class="fc-nav"><button class="icon-btn" id="fc-prev" title="Previous">${icon("chevLeft")}</button>${c.hint ? `<button class="btn btn-ghost" id="fc-hint">${icon("bulb", "sm")}Hint</button>` : ""}<button class="btn btn-secondary" id="fc-flip">Show answer</button><button class="btn btn-ghost" id="fc-explain">${icon("sparkle", "sm")}Explain</button><button class="icon-btn" id="fc-next" title="Next">${icon("chevRight")}</button></div>`}</div>`;
    v.querySelector("[data-group=mode]").querySelectorAll("[data-v]").forEach((b) => b.onclick = () => { mode = b.dataset.v; pos = 0; flipped = false; paint(); });
    $("fc-card").onclick = () => { flipped = !flipped; paint(); };
    $("fc-shuf").onclick = () => { order.sort(() => Math.random() - 0.5); pos = 0; flipped = false; paint(); toast("Shuffled"); };
    v.querySelectorAll("[data-r]").forEach((b) => b.onclick = () => rate(+b.dataset.r));
    if ($("fc-flip")) $("fc-flip").onclick = () => { flipped = true; paint(); };
    if ($("fc-hint")) $("fc-hint").onclick = () => { showHint = !showHint; paint(); };
    if ($("fc-prev")) $("fc-prev").onclick = () => { pos = Math.max(0, pos - 1); flipped = false; showHint = false; paint(); };
    if ($("fc-next")) $("fc-next").onclick = () => { pos = Math.min(qd.length - 1, pos + 1); flipped = false; showHint = false; paint(); };
    if ($("fc-explain")) $("fc-explain").onclick = () => ask(`Explain this flashcard in more depth, using the sources.\nQuestion: ${c.front}\nAnswer: ${c.back}`);
  }
  v.onkeydown = null;
  const key = (e) => {
    if (!document.body.contains(v) || !S.studioView || S.studioView.id !== it.id) return document.removeEventListener("keydown", key);
    if (/input|textarea/i.test(document.activeElement?.tagName)) return;
    if (e.key === " ") { e.preventDefault(); flipped = !flipped; paint(); }
    else if (e.key === "ArrowRight" && !flipped) $("fc-next")?.click();
    else if (e.key === "ArrowLeft" && !flipped) $("fc-prev")?.click();
    else if (flipped && /^[1-4]$/.test(e.key)) rate(+e.key - 1);
  };
  document.addEventListener("keydown", key);
  paint();
}

/* quiz */
function viewQuiz(v, it) {
  const qs = (it.data || {}).questions || [];
  let i = 0, picked = null, hint = false;
  const answers = [];
  const L = "ABCD";
  function paint() {
    if (i >= qs.length) return summary();
    const q = qs[i];
    v.innerHTML = `<div class="qz"><div class="qz-top"><span>Question ${i + 1} of ${qs.length}</span><div class="fc-progress" style="flex:1"><i style="width:${i / qs.length * 100}%"></i></div><span>${answers.filter((a) => a.ok).length} correct</span></div>
      <div class="qz-q">${esc(q.q)}</div><div class="qz-opts">${q.options.map((o, k) => {
        const cls = picked === null ? "" : k === q.answer ? "right" : k === picked ? "wrong" : "";
        const why = picked !== null && (k === q.answer || k === picked) && q.explanations[k] ? `<span class="why">${esc(q.explanations[k])}</span>` : "";
        return `<button class="qz-opt ${cls}" data-o="${k}" ${picked !== null ? "disabled" : ""}><span class="let">${L[k]}</span><span>${esc(o)}${why}</span></button>`;
      }).join("")}</div>
      ${hint && q.hint && picked === null ? `<div class="qz-hint">${CantoIcon("bulb")}${esc(q.hint)}</div>` : ""}
      <div class="qz-foot">${picked === null && q.hint ? `<button class="btn btn-ghost" id="qz-hint">${icon("bulb", "sm")}Hint</button>` : ""}${picked !== null ? `<button class="btn btn-ghost" id="qz-explain">${icon("sparkle", "sm")}Explain more</button>` : ""}<span class="flex"></span>
        ${picked !== null ? `<button class="btn btn-primary" id="qz-next">${i === qs.length - 1 ? "See results" : "Next"}${icon("arrowRight", "sm")}</button>` : ""}</div></div>`;
    v.querySelectorAll("[data-o]").forEach((b) => b.onclick = () => { picked = +b.dataset.o; answers[i] = { picked, ok: picked === q.answer }; paint(); });
    if ($("qz-hint")) $("qz-hint").onclick = () => { hint = true; paint(); };
    if ($("qz-next")) $("qz-next").onclick = () => { i++; picked = null; hint = false; paint(); };
    if ($("qz-explain")) $("qz-explain").onclick = () => ask(`Explain this quiz question using the sources, including why the right answer is right.\nQuestion: ${q.q}\nCorrect answer: ${q.options[q.answer]}`);
  }
  function summary() {
    const ok = answers.filter((a) => a && a.ok).length, pct = Math.round(ok / Math.max(1, qs.length) * 100);
    const missed = qs.map((q, k) => ({ q, a: answers[k] })).filter((x) => x.a && !x.a.ok);
    const best = Math.max(pct, (it.review && it.review.best) || 0);
    it.review = { best, last: pct, at: Date.now() / 1000 };
    postProgress(qs.map((q, k) => answers[k] ? { topic: q.topic || "General", ok: answers[k].ok } : null).filter(Boolean), "quiz");
    api(`/api/notebooks/${S.nb.id}/studio/${it.id}`, { method: "PATCH", body: { review: it.review } }).catch(() => {});
    v.innerHTML = `<div class="qz"><div class="score"><div class="ring" style="--p:${pct}"><b>${pct}%</b></div><h3>${pct >= 90 ? "Outstanding!" : pct >= 70 ? "Great work!" : pct >= 50 ? "Good effort" : "Keep practising"}</h3>
      <p>You got ${ok} of ${qs.length} right${best > pct ? ` · your best is ${best}%` : ""}.</p>
      <div style="display:flex;gap:8px;justify-content:center;margin-top:16px"><button class="btn btn-primary" id="qz-again">${icon("refresh", "sm")}Retake quiz</button>${missed.length ? `<button class="btn btn-secondary" id="qz-teach">${icon("sparkle", "sm")}Explain my mistakes</button>` : ""}</div></div>
      ${missed.length ? `<div class="missed"><div class="sub-head" style="padding-left:0"><span>Review these</span></div><ol>${missed.map((x) => `<li><b>${esc(x.q.q)}</b><br>Your answer: ${esc(x.q.options[x.a.picked])}<br>Correct: <b style="color:var(--mint)">${esc(x.q.options[x.q.answer])}</b></li>`).join("")}</ol></div>` : ""}</div>`;
    $("qz-again").onclick = () => { i = 0; picked = null; answers.length = 0; paint(); };
    if ($("qz-teach")) $("qz-teach").onclick = () => ask("I got these quiz questions wrong. Explain each one clearly from the sources so I understand:\n" + missed.map((x) => `- ${x.q.q} (I said “${x.q.options[x.a.picked]}”, correct is “${x.q.options[x.q.answer]}”)`).join("\n"));
  }
  paint();
}

/* infographic */
function viewInfographic(v, it) {
  v.innerHTML = `<div class="v-bar"><span class="v-note">${esc((S.meta?.infographic_styles || {})[(it.data || {}).style] || "")} · ${esc((it.data || {}).orientation || "")}</span><span class="flex"></span>
      <button class="btn btn-ghost" id="ig-redo">${icon("refresh", "sm")}Another style</button><button class="btn btn-secondary" id="ig-dl">${icon("download", "sm")}Download PNG</button></div>
    <div class="ig"><img src="${API + it.file}?t=${it.finished || 0}" alt="${esc(it.title)}" id="ig-img"></div>`;
  $("ig-img").onclick = () => { const lb = document.createElement("div"); lb.className = "lightbox"; lb.innerHTML = `<img src="${API + it.file}">`; lb.onclick = () => lb.remove(); document.body.appendChild(lb); };
  $("ig-dl").onclick = () => (location.href = exportUrl(it, "png"));
  $("ig-redo").onclick = () => customize("infographic");
}

/* data table */
function viewTable(v, it) {
  const d = it.data || {}, cols = d.columns || [];
  let rows = (d.rows || []).slice(), sortC = -1, dir = 1, q = "";
  v.innerHTML = `<div class="v-bar"><button class="btn btn-ghost" id="tb-copy">${icon("copy", "sm")}Copy as Markdown</button><span class="flex"></span><button class="btn btn-secondary" id="tb-xlsx">${icon("download", "sm")}Excel</button><button class="btn btn-ghost" id="tb-csv">CSV</button></div>
    ${d.description ? `<div class="v-pad v-note" style="padding-bottom:0">${esc(d.description)}</div>` : ""}<input class="tbl-search" id="tb-q" placeholder="Filter rows"><div class="tbl-wrap"><table class="tbl" id="tb"></table></div>`;
  const paint = () => {
    let r = rows.filter((x) => !q || x.join(" ").toLowerCase().includes(q));
    if (sortC >= 0) r = r.slice().sort((a, b) => { const x = a[sortC] || "", y = b[sortC] || ""; const nx = parseFloat(x.replace(/[^\d.-]/g, "")), ny = parseFloat(y.replace(/[^\d.-]/g, "")); return (!isNaN(nx) && !isNaN(ny) ? nx - ny : x.localeCompare(y)) * dir; });
    $("tb").innerHTML = `<thead><tr>${cols.map((c, k) => `<th data-c="${k}">${esc(c)}${k === sortC ? (dir > 0 ? " ↑" : " ↓") : ""}</th>`).join("")}</tr></thead><tbody>${r.map((x) => `<tr>${x.map((c) => `<td>${esc(c)}</td>`).join("")}</tr>`).join("")}</tbody>`;
    $("tb").querySelectorAll("th").forEach((th) => th.onclick = () => { const c = +th.dataset.c; dir = sortC === c ? -dir : 1; sortC = c; paint(); });
  };
  $("tb-q").oninput = (e) => { q = e.target.value.toLowerCase(); paint(); };
  $("tb-copy").onclick = (e) => copy(`| ${cols.join(" | ")} |\n| ${cols.map(() => "---").join(" | ")} |\n` + rows.map((r) => `| ${r.join(" | ")} |`).join("\n"), e.currentTarget);
  $("tb-xlsx").onclick = () => (location.href = exportUrl(it, "xlsx"));
  $("tb-csv").onclick = () => (location.href = exportUrl(it, "csv"));
  paint();
}

/* ═══ note editor (opens in the Studio pane) ═══ */
function showNoteEditor(id, edit) {
  S.studioView = { kind: "note", id, edit: !!edit };
  $("panes").classList.remove("studio-closed");
  setPane("studio");
  renderStudioPane();
}
window.showNoteEditor = showNoteEditor;
function renderNoteEditor() {
  const n = (S.nb.notes || []).find((x) => x.id === S.studioView.id);
  const p = $("p-studio");
  if (!n) { S.studioView = null; return renderStudioPane(); }
  p.classList.remove("closed");
  $("panes").classList.add("studio-wide");
  const edit = S.studioView.edit;
  p.innerHTML = `<div class="pane-head"><button class="icon-btn sm" id="ne-back" title="Back to Studio">${icon("back", "sm")}</button><h3><span class="crumb">Studio › </span>Note</h3>
      <button class="btn btn-ghost btn-sm" id="ne-mode">${edit ? "Preview" : `${icon("edit", "sm")}Edit`}</button><button class="icon-btn sm" id="ne-menu" title="More">${icon("more", "sm")}</button></div>
    <div class="pane-body"><div class="note-ed"><input id="ne-t" value="${esc(n.title)}" ${edit ? "" : "readonly"}>
      ${edit ? `<textarea id="ne-b" placeholder="Write your note… Markdown works: **bold**, - lists, ## headings">${esc(n.body)}</textarea>` : `<div class="md">${citeHtml(md(n.body || "*Empty note*"), "note-" + n.id)}</div>`}</div></div>`;
  if (n.citations) S.cites.set("note-" + n.id, n.citations);
  let timer = null;
  const persist = () => { clearTimeout(timer); timer = setTimeout(() => api(`/api/notebooks/${S.nb.id}/notes/${n.id}`, { method: "PATCH", body: { title: n.title, body: n.body } }).then(() => renderSources()).catch(() => {}), 500); };
  const t = $("ne-t"), b = $("ne-b");
  if (edit) {
    t.oninput = () => { n.title = t.value || "Untitled note"; persist(); };
    b.oninput = () => { n.body = b.value; persist(); };
    setTimeout(() => (n.body ? b : t).focus(), 40);
  } else p.querySelector(".md")?.addEventListener("click", (e) => { const c = e.target.closest(".cite"); if (c) { const ci = (n.citations || []).find((x) => String(x.n) === c.dataset.cite); if (ci) openSource(ci.sid, ci); } });
  $("ne-back").onclick = () => { S.studioView = null; renderStudioPane(); renderSources(); };
  $("ne-mode").onclick = () => { S.studioView.edit = !edit; renderNoteEditor(); };
  $("ne-menu").onclick = (e) => menu(e.currentTarget, [
    { icon: "plus", label: "Convert to source", sub: "Chat and Studio can use it", run: async () => { try { await api(`/api/notebooks/${S.nb.id}/notes/${n.id}/to-source`, { body: {} }); toast("Note added as a source"); } catch (er) { toast(er.message, true); } } },
    { icon: "copy", label: "Copy", run: () => copy(n.body) },
    "-",
    { icon: "trash", label: "Delete note", danger: true, run: () => confirmBox("Delete this note?", `“${n.title}” will be deleted.`, "Delete", async () => {
      S.nb.notes = S.nb.notes.filter((x) => x.id !== n.id); S.studioView = null; renderStudioPane(); renderSources();
      await api(`/api/notebooks/${S.nb.id}/notes/${n.id}`, { method: "DELETE" }).catch(() => {});
    }) },
  ]);
}
