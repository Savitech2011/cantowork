/* ═══════════════════════════════════════════════════════════════════════
   Canto Notebook — page script (part 3: phase 2)
   Practice exams (timed paper → AI marking against the mark scheme),
   study plans (sessions, ticks, reminders, calendar export), the
   "Your progress" weak-topics card, and sharing (notebook file, offline
   study pack, import). Loaded after notebook-studio.js.
   ═══════════════════════════════════════════════════════════════════════ */
"use strict";

/* ═══ weak topics ═══ */
function weakTopics(nb = S.nb) {
  const rows = (nb.progress && nb.progress.topics) || {};
  return Object.entries(rows).map(([t, r]) => ({ t, n: r.right + r.wrong, acc: (r.right + r.wrong) ? r.right / (r.right + r.wrong) : 1, wrong: r.wrong }))
    .filter((x) => x.n && x.wrong && x.acc < 0.75).sort((a, b) => a.acc - b.acc || b.wrong - a.wrong);
}
function postProgress(results, source) {
  if (!results.length || !S.nb) return;
  api(`/api/notebooks/${S.nb.id}/progress`, { body: { results, source } }).then((r) => { S.nb.progress = r.progress; renderOutputs(); }).catch(() => {});
}
function progressCardHtml() {
  const rows = (S.nb.progress && S.nb.progress.topics) || {};
  const all = Object.values(rows);
  if (!all.length) return "";
  const weak = weakTopics().slice(0, 5);
  const right = all.reduce((a, r) => a + r.right, 0), tot = all.reduce((a, r) => a + r.right + r.wrong, 0);
  const pct = tot ? Math.round(right / tot * 100) : 0;
  return `<div class="prog-card"><div class="pc-head">${icon("trend", "sm")}<b>Your progress</b><span class="flex"></span><span class="pc-pct">${pct}% correct · ${tot} answers</span></div>
    ${weak.length ? `<div class="pc-sub">Topics to work on</div><div class="pc-topics">${weak.map((w) => `<span class="wt" title="${w.n} answers"><i style="--p:${Math.round(w.acc * 100)}"></i>${esc(w.t)} <small>${Math.round(w.acc * 100)}%</small></span>`).join("")}</div>
      <div class="pc-acts"><button class="btn btn-secondary btn-sm" data-pw="quiz">${icon("quiz", "sm")}Quiz me on these</button><button class="btn btn-ghost btn-sm" data-pw="flashcards">${icon("flashcards", "sm")}Flashcards</button><button class="btn btn-ghost btn-sm" data-pw="explain">${icon("sparkle", "sm")}Explain</button></div>`
      : `<div class="pc-sub">No weak spots yet — keep practising with quizzes, flashcards and exams.</div>`}</div>`;
}
function wireProgressCard(box) {
  box.querySelectorAll("[data-pw]").forEach((b) => b.onclick = () => {
    const topics = weakTopics().slice(0, 5).map((w) => w.t);
    if (!topics.length) return;
    const focus = `Only these weak topics: ${topics.join(", ")}`;
    if (b.dataset.pw === "explain") return ask(`I keep getting these topics wrong: ${topics.join(", ")}. Explain each one clearly from the sources, with the key facts I need to remember.`);
    generate(b.dataset.pw, { focus, count: "fewer", difficulty: "medium" });
  });
}

/* ═══ customise: practice exam ═══ */
function customizeExam() {
  const t = tileOf("exam");
  const st = { style: "mixed", count: "standard", difficulty: "medium", language: "auto", minutes: "auto" };
  const srcOpts = ready().map((s) => `<option value="${s.id}">${esc(s.title)}</option>`).join("");
  const d = dialog({ title: "Create a practice exam", icon: "exam", color: t.c, wide: true, body: `
    <p class="v-note" style="margin-bottom:4px">A full exam paper with a mark scheme. Write your answers, then Canto Notebook marks them like an examiner and shows your weak topics.</p>
    <div class="field"><span class="lab">Question style</span>${optCards("style", [
      { v: "mixed", b: "Mixed paper", s: "Multiple choice, short answer, structured and an essay" },
      { v: "short", b: "Short answer", s: "Quick 1–4 mark questions" },
      { v: "structured", b: "Structured", s: "Multi-part (a), (b), (c) questions" },
      { v: "essay", b: "Essay", s: "Extended, argued answers" },
      { v: "mcq", b: "Multiple choice", s: "Marked instantly" }], st.style)}</div>
    <div class="field" style="display:flex;gap:24px;flex-wrap:wrap"><div><span class="lab">Length</span>${pills("count", [["fewer", "Short"], ["standard", "Standard"], ["more", "Long"]], st.count)}</div>
      <div><span class="lab">Difficulty</span>${pills("difficulty", [["easy", "Easy"], ["medium", "Medium"], ["hard", "Hard"]], st.difficulty)}</div>
      <div><span class="lab">Time limit</span>${pills("minutes", [["auto", "Auto"], ["0", "None"], ["30", "30 min"], ["60", "1 hour"]], st.minutes)}</div></div>
    <div class="field" style="display:flex;gap:24px;flex-wrap:wrap"><div><span class="lab">Match the style of a past paper <span class="sublab">· optional</span></span>
      <select class="sel" data-f="match_source"><option value="">No — use a standard exam style</option>${srcOpts}</select></div><div><span class="lab">Language</span>${langSelect()}</div></div>
    ${focusField("What should the exam cover?", "e.g. Chapters 3–5 only, or the A-level biology spec for photosynthesis.")}`,
    foot: `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${icon("sparkle", "sm")}Create exam</button>` });
  wireOpts(d.el, st);
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = () => {
    collectFields(d.el, st);
    if (st.minutes === "auto") delete st.minutes;
    d.close(); generate("exam", st);
  };
}

/* ═══ customise: study plan ═══ */
function customizePlan() {
  const t = tileOf("plan");
  const inTwo = new Date(Date.now() + 14 * 864e5).toISOString().slice(0, 10);
  const minDate = new Date(Date.now() + 864e5).toISOString().slice(0, 10);
  const st = { minutes: "45", days: [0, 1, 2, 3, 4, 5, 6], language: "auto" };
  const DAY = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
  const d = dialog({ title: "Make a study plan", icon: "calendar", color: t.c, body: `
    <p class="v-note" style="margin-bottom:4px">A day-by-day revision plan built from your sources${weakTopics().length ? " and your weak topics" : ""}. Tick sessions off as you go; CantoWork can remind you on study days.</p>
    <div class="field" style="display:flex;gap:24px;flex-wrap:wrap"><div><label>Exam date</label><input type="date" class="inp" data-f="exam_date" value="${inTwo}" min="${minDate}" style="width:190px"></div>
      <div><label>Remind me at</label><input type="time" class="inp" data-f="time" value="18:00" style="width:140px"></div></div>
    <div class="field"><span class="lab">Study days</span><div class="pills" id="pl-days">${DAY.map((x, k) => `<button data-d="${k}" class="on">${x}</button>`).join("")}</div></div>
    <div class="field"><span class="lab">Time per session</span>${pills("minutes", [["25", "25 min"], ["45", "45 min"], ["60", "1 hour"], ["90", "90 min"]], st.minutes)}</div>
    ${focusField("Anything to plan around?", "e.g. I'm weakest at the Calvin cycle. Keep weekends light.")}`,
    foot: `<button class="btn btn-ghost" data-c>Cancel</button><button class="btn btn-primary" data-ok>${icon("sparkle", "sm")}Make plan</button>` });
  wireOpts(d.el, st);
  d.qa("#pl-days button").forEach((b) => b.onclick = () => {
    const k = +b.dataset.d, on = st.days.includes(k);
    st.days = on ? st.days.filter((x) => x !== k) : [...st.days, k].sort();
    b.classList.toggle("on", !on);
  });
  d.q("[data-c]").onclick = d.close;
  d.q("[data-ok]").onclick = () => {
    collectFields(d.el, st);
    if (!st.days.length) return toast("Pick at least one study day.", true);
    if (!st.exam_date || st.exam_date < minDate) return toast("Pick an exam date in the future.", true);
    d.close(); generate("plan", st);
  };
}

/* ═══ viewer: practice exam ═══ */
const examDrafts = new Map();          // item id -> {answers, started}
function viewExam(v, it) {
  const d = it.data || {}, qs = d.questions || [];
  const attempts = (it.review && it.review.attempts) || [];
  const draft = examDrafts.get(it.id);
  if (!draft && attempts.length && !v.dataset.retake) return examResult(v, it, attempts[attempts.length - 1], attempts);
  examPaper(v, it, draft || { answers: qs.map(() => ""), started: 0 });
}
function examPaper(v, it, draft) {
  const d = it.data || {}, qs = d.questions || [];
  const L = "ABCD";
  examDrafts.set(it.id, draft);
  if (!draft.started) {
    v.innerHTML = `<div class="ex-cover"><div class="ex-badge">${icon("exam", "lg")}</div><h2>${esc(it.title)}</h2>
      <p class="v-note">${qs.length} questions · ${d.total} marks${d.minutes ? ` · ${d.minutes} minutes` : " · untimed"} · ${esc(d.difficulty || "")}</p>
      ${d.instructions ? `<p class="ex-ins">${esc(d.instructions)}</p>` : ""}
      <button class="btn btn-primary" id="ex-start">${icon("play", "sm")}Start exam</button>
      ${(it.review?.attempts || []).length ? `<button class="btn btn-ghost" id="ex-last">See last result</button>` : ""}</div>`;
    $("ex-start").onclick = () => { draft.started = Date.now(); examPaper(v, it, draft); };
    if ($("ex-last")) $("ex-last").onclick = () => { examDrafts.delete(it.id); delete v.dataset.retake; viewExam(v, it); };
    return;
  }
  v.innerHTML = `<div class="ex-bar"><span>${icon("clock", "sm")}<b id="ex-clock">0:00</b>${d.minutes ? ` / ${d.minutes}:00` : ""}</span><span class="flex"></span>
      <span class="v-note" id="ex-done"></span><button class="btn btn-primary btn-sm" id="ex-submit">Submit for marking</button></div>
    <div class="ex-paper">${d.instructions ? `<p class="ex-ins">${esc(d.instructions)}</p>` : ""}${qs.map((q, k) => `<div class="ex-q" data-k="${k}">
      <div class="ex-qh"><b>${k + 1}.</b><div class="ex-qt">${esc(q.q).replace(/\n/g, "<br>")}</div><span class="ex-m">${q.marks} mark${q.marks > 1 ? "s" : ""}</span></div>
      ${q.type === "mcq" ? `<div class="qz-opts">${q.options.map((o, j) => `<button class="qz-opt ${String(draft.answers[k]) === String(j) ? "sel" : ""}" data-o="${j}"><span class="let">${L[j]}</span><span>${esc(o)}</span></button>`).join("")}</div>`
        : `<textarea class="ta ex-a" rows="${q.type === "essay" ? 9 : q.type === "structured" ? 6 : 3}" placeholder="Write your answer…">${esc(draft.answers[k] || "")}</textarea>`}</div>`).join("")}</div>`;
  const tick = () => {
    if (!document.body.contains(v) || !$("ex-clock")) return clearInterval(timer);
    const s = Math.floor((Date.now() - draft.started) / 1000);
    $("ex-clock").textContent = clock(s);
    if (d.minutes && s >= d.minutes * 60 && !draft.warned) { draft.warned = true; toast("Time's up — submit when you're ready."); $("ex-clock").style.color = "var(--danger)"; }
    $("ex-done").textContent = `${draft.answers.filter((a) => String(a).trim()).length} / ${qs.length} answered`;
  };
  const timer = setInterval(tick, 1000); tick();
  v.querySelectorAll(".ex-q").forEach((w) => {
    const k = +w.dataset.k;
    w.querySelectorAll("[data-o]").forEach((b) => b.onclick = () => { draft.answers[k] = b.dataset.o; w.querySelectorAll("[data-o]").forEach((x) => x.classList.toggle("sel", x === b)); tick(); });
    const ta = w.querySelector("textarea"); if (ta) ta.oninput = () => { draft.answers[k] = ta.value; };
  });
  $("ex-submit").onclick = async () => {
    const left = draft.answers.filter((a) => !String(a).trim()).length;
    const go = async () => {
      clearInterval(timer);
      v.innerHTML = `<div class="ex-cover"><div class="ex-badge spin-badge">${icon("exam", "lg")}</div><h2 class="shimmer-text">Marking your answers…</h2><p class="v-note">Checking each answer against the mark scheme.</p></div>`;
      try {
        const att = await api(`/api/notebooks/${S.nb.id}/studio/${it.id}/mark`, { body: { answers: draft.answers, seconds: Math.floor((Date.now() - draft.started) / 1000) } });
        it.review = it.review || {}; it.review.attempts = [...(it.review.attempts || []).filter((a) => a.at !== att.at), att];
        examDrafts.delete(it.id); delete v.dataset.retake;
        examResult(v, it, att, it.review.attempts);
      } catch (e) { toast(e.message, true); examPaper(v, it, draft); }
    };
    if (left) confirmBox("Submit with unanswered questions?", `${left} question${left > 1 ? "s are" : " is"} still blank and will score 0.`, "Submit anyway", go); else go();
  };
}
function examResult(v, it, att, attempts) {
  const qs = (it.data || {}).questions || [];
  const L = "ABCD";
  const prev = attempts.length > 1 ? attempts[attempts.length - 2] : null;
  v.innerHTML = `<div class="qz"><div class="score"><div class="ring" style="--p:${att.pct}"><b>${att.grade}</b></div>
      <h3>${att.score} / ${att.total} marks · ${att.pct}%</h3><p>${att.seconds ? `Finished in ${clock(att.seconds)}. ` : ""}${prev ? (att.pct >= prev.pct ? `Up ${att.pct - prev.pct} points on your last attempt.` : `Down ${prev.pct - att.pct} points on your last attempt.`) : "Grades are a rough guide based on the percentage."}</p>
      ${(att.weak || []).length ? `<div class="pc-topics" style="justify-content:center;margin-top:12px">${att.weak.map((w) => `<span class="wt">${esc(w)}</span>`).join("")}</div>` : ""}
      <div class="row-c"><button class="btn btn-primary" id="ex-retake">${icon("refresh", "sm")}Retake</button>${(att.weak || []).length ? `<button class="btn btn-secondary" id="ex-weak">${icon("flashcards", "sm")}Practise weak topics</button>` : ""}<button class="btn btn-ghost" id="ex-teach">${icon("sparkle", "sm")}Go through it with me</button></div></div>
    <div class="ex-review">${qs.map((q, k) => {
      const r = att.results[k] || { score: 0, max: q.marks }, full = r.score >= r.max, zero = r.score === 0;
      const ans = q.type === "mcq" ? (att.answers[k] !== "" && att.answers[k] != null ? `${L[+att.answers[k]]}. ${q.options[+att.answers[k]] || ""}` : "—") : (att.answers[k] || "—");
      return `<div class="ex-r ${full ? "full" : zero ? "zero" : "part"}"><div class="ex-qh"><b>${k + 1}.</b><div class="ex-qt">${esc(q.q).replace(/\n/g, "<br>")}</div><span class="ex-s">${r.score}/${r.max}</span></div>
        <div class="ex-ans"><small>Your answer</small>${esc(ans).replace(/\n/g, "<br>")}</div>
        ${r.feedback ? `<div class="ex-fb">${esc(r.feedback)}</div>` : ""}
        ${(r.good || []).length ? `<ul class="ex-good">${r.good.map((g) => `<li>${esc(g)}</li>`).join("")}</ul>` : ""}
        ${(r.missing || []).length ? `<ul class="ex-miss">${r.missing.map((g) => `<li>${esc(g)}</li>`).join("")}</ul>` : ""}
        <details class="ex-ms"><summary>Mark scheme and model answer</summary><ul>${(q.mark_scheme || []).map((m) => `<li>${esc(m)}</li>`).join("")}</ul>${q.model_answer ? `<p><b>Model answer:</b> ${esc(q.model_answer)}</p>` : ""}</details></div>`;
    }).join("")}</div>
    ${attempts.length > 1 ? `<div class="sub-head" style="padding-left:0"><span>Attempts</span></div><div class="ex-hist">${attempts.map((a, k) => `<span>${k + 1}. ${a.pct}% <small>${ago(a.at)}</small></span>`).join("")}</div>` : ""}</div>`;
  $("ex-retake").onclick = () => { v.dataset.retake = "1"; examDrafts.delete(it.id); examPaper(v, it, { answers: qs.map(() => ""), started: 0 }); };
  if ($("ex-weak")) $("ex-weak").onclick = () => generate("flashcards", { focus: `Only these weak topics: ${att.weak.join(", ")}`, count: "fewer" });
  $("ex-teach").onclick = () => ask("Go through my practice exam with me. For each question I lost marks on, explain what the examiner wanted and how to get full marks:\n" +
    qs.map((q, k) => ({ q, r: att.results[k], a: att.answers[k] })).filter((x) => x.r && x.r.score < x.r.max).map((x) => `- ${x.q.q} (${x.r.score}/${x.r.max}; missed: ${(x.r.missing || []).join("; ")})`).join("\n"));
}

/* ═══ viewer: study plan ═══ */
function viewPlan(v, it) {
  const d = it.data || {}, ss = d.sessions || [];
  const today = new Date().toISOString().slice(0, 10);
  const done = ss.filter((s) => s.done).length;
  const days = Math.max(0, Math.round((new Date(d.exam_date) - new Date(today)) / 864e5));
  const byWeek = [];
  for (const s of ss) {
    const dt = new Date(s.date + "T12:00:00"), monday = new Date(dt); monday.setDate(dt.getDate() - ((dt.getDay() + 6) % 7));
    const key = monday.toISOString().slice(0, 10);
    let w = byWeek.find((x) => x.key === key); if (!w) byWeek.push(w = { key, items: [] });
    w.items.push(s);
  }
  v.innerHTML = `<div class="plan-top"><div class="plan-stat"><b>${days}</b><small>day${days === 1 ? "" : "s"} to the exam</small></div>
      <div class="plan-stat"><b>${done}/${ss.length}</b><small>sessions done</small></div><div class="plan-stat"><b>${d.minutes}m</b><small>per session</small></div>
      <div class="plan-prog"><i style="width:${ss.length ? done / ss.length * 100 : 0}%"></i></div></div>
    <div class="v-bar"><span class="plan-rem">${icon("bell", "sm")}Remind me at <input type="time" id="pl-time" value="${esc(d.remind_at || "")}"> on study days</span><span class="flex"></span>
      <button class="btn btn-secondary" id="pl-ics">${icon("calendar", "sm")}Add to calendar</button></div>
    ${(d.weak || []).length ? `<div class="v-pad v-note" style="padding-bottom:0">Extra time on your weak topics: ${d.weak.map(esc).join(", ")}</div>` : ""}
    <div class="plan">${byWeek.map((w, wi) => `<div class="plan-week"><div class="pw-head">Week ${wi + 1} · ${new Date(w.key + "T12:00:00").toLocaleDateString([], { month: "short", day: "numeric" })}</div>
      ${w.items.map((s) => { const dt = new Date(s.date + "T12:00:00"); const past = s.date < today, now = s.date === today;
        return `<div class="ps ${s.done ? "done" : ""} ${now ? "today" : ""} ${past && !s.done ? "missed" : ""}"><input type="checkbox" class="cb" data-s="${s.id}" ${s.done ? "checked" : ""}>
          <div class="ps-date"><b>${dt.getDate()}</b><small>${dt.toLocaleDateString([], { weekday: "short" })}</small></div>
          <div class="ps-body"><div class="ps-topic">${esc(s.topic)}${now ? '<span class="tag-today">Today</span>' : ""}</div>${s.goal ? `<div class="ps-goal">${esc(s.goal)}</div>` : ""}
          <div class="ps-tasks">${s.tasks.map((t) => `<button class="ps-task" data-task="${esc(t)}" data-topic="${esc(s.topic)}">${icon(/flashcard/i.test(t) ? "flashcards" : /quiz/i.test(t) ? "quiz" : /exam/i.test(t) ? "exam" : /audio|listen/i.test(t) ? "audio" : "book", "sm")}${esc(t)}</button>`).join("")}</div></div></div>`; }).join("")}</div>`).join("")}
      <div class="plan-exam">${icon("target", "sm")}Exam day · ${new Date(d.exam_date + "T12:00:00").toLocaleDateString([], { weekday: "long", month: "long", day: "numeric" })}</div></div>`;
  v.querySelectorAll("[data-s]").forEach((c) => c.onchange = async () => {
    const s = ss.find((x) => x.id === c.dataset.s); s.done = c.checked;
    viewPlan(v, it);
    if (s.done) toast(`Nice — “${s.topic}” done`);
    await api(`/api/notebooks/${S.nb.id}/studio/${it.id}`, { method: "PATCH", body: { session: { id: s.id, done: s.done } } }).catch((e) => toast(e.message, true));
  });
  v.querySelectorAll("[data-task]").forEach((b) => b.onclick = () => {
    const t = b.dataset.task, topic = b.dataset.topic, focus = `Only this topic: ${topic}`;
    if (/flashcard/i.test(t)) generate("flashcards", { focus, count: "fewer" });
    else if (/quiz/i.test(t)) generate("quiz", { focus, count: "fewer" });
    else if (/exam/i.test(t)) customizeExam();
    else if (/audio|listen/i.test(t)) generate("audio", { format: "brief", focus });
    else ask(`Teach me “${topic}” from the sources. ${t}.`);
  });
  $("pl-time").onchange = async (e) => { d.remind_at = e.target.value; await api(`/api/notebooks/${S.nb.id}/studio/${it.id}`, { method: "PATCH", body: { remind_at: e.target.value } }).catch(() => {}); toast(e.target.value ? `Reminders at ${e.target.value} on study days` : "Reminders off"); };
  $("pl-ics").onclick = () => downloadIcs(it);
}
function downloadIcs(it) {
  const d = it.data || {}, [hh, mm] = (d.remind_at || "18:00").split(":").map(Number);
  const pad = (n) => String(n).padStart(2, "0");
  const stamp = (date, h, m) => date.replace(/-/g, "") + "T" + pad(h) + pad(m) + "00";
  const endH = hh + Math.floor((mm + d.minutes) / 60), endM = (mm + d.minutes) % 60;
  const escI = (s) => String(s).replace(/[\\;,]/g, (c) => "\\" + c).replace(/\n/g, "\\n");
  const ev = (d.sessions || []).map((s) => ["BEGIN:VEVENT", `UID:${s.id}@canto-notebook`, `DTSTAMP:${stamp(new Date().toISOString().slice(0, 10), 0, 0)}`,
    `DTSTART:${stamp(s.date, hh, mm)}`, `DTEND:${stamp(s.date, Math.min(endH, 23), endH > 23 ? 59 : endM)}`, `SUMMARY:${escI("Study: " + s.topic)}`,
    `DESCRIPTION:${escI((s.goal ? s.goal + "\n" : "") + s.tasks.map((t) => "• " + t).join("\n"))}`,
    "BEGIN:VALARM", "TRIGGER:-PT10M", "ACTION:DISPLAY", `DESCRIPTION:${escI(s.topic)}`, "END:VALARM", "END:VEVENT"].join("\r\n"));
  ev.push(["BEGIN:VEVENT", `UID:exam-${it.id}@canto-notebook`, `DTSTAMP:${stamp(new Date().toISOString().slice(0, 10), 0, 0)}`,
    `DTSTART;VALUE=DATE:${d.exam_date.replace(/-/g, "")}`, `SUMMARY:${escI("Exam: " + S.nb.title)}`, "END:VEVENT"].join("\r\n"));
  const ics = ["BEGIN:VCALENDAR", "VERSION:2.0", "PRODID:-//CantoWork//Canto Notebook//EN", "CALSCALE:GREGORIAN", ...ev, "END:VCALENDAR"].join("\r\n");
  const a = document.createElement("a");
  a.href = URL.createObjectURL(new Blob([ics], { type: "text/calendar" }));
  a.download = `${it.title}.ics`; a.click();
  setTimeout(() => URL.revokeObjectURL(a.href), 4000);
  toast("Calendar file downloaded — open it to add the sessions to Google, Outlook or Apple Calendar");
}

/* ═══ sharing ═══ */
function shareDialog() {
  const nb = S.nb;
  const made = (nb.studio || []).filter((i) => i.status === "ready");
  const count = (t) => made.filter((i) => i.type === t).length;
  const d = dialog({ title: "Share with classmates", icon: "share", wide: true, foot: false, body: `
    <p class="v-note" style="margin-bottom:12px">Send either file over WhatsApp, email or Google Drive.</p>
    <div class="share-opts">
      <button class="share-opt" id="sh-pack"><span class="so-ico" style="--tc:#0ea5c4">${icon("globe")}</span><b>Study pack</b>
        <small>One web page that opens in any browser, even offline — no CantoWork needed. Includes ${[count("flashcards") && `${count("flashcards")} flashcard deck${count("flashcards") > 1 ? "s" : ""}`, count("quiz") && `${count("quiz")} quiz${count("quiz") > 1 ? "zes" : ""}`, count("exam") && `${count("exam")} exam${count("exam") > 1 ? "s" : ""}`, count("report") && `${count("report")} report${count("report") > 1 ? "s" : ""}`, "the overview and notes"].filter(Boolean).join(", ")}.</small>
        <span class="so-go">${icon("download", "sm")}Download .html</span></button>
      <button class="share-opt" id="sh-file"><span class="so-ico" style="--tc:#6b5cff">${icon("package")}</span><b>Notebook file</b>
        <small>The whole notebook — sources, chat-ready text, notes and every Studio item (audio, video, slides). Classmates open it in Canto Notebook with “Import”.</small>
        <span class="so-go">${icon("download", "sm")}Download .cantonb</span></button>
    </div>
    <p class="v-note" style="margin-top:12px">Your chat history isn't included in the study pack. Original uploaded files stay on your computer; their text travels with the notebook file.</p>` });
  d.q("#sh-pack").onclick = () => { location.href = `${API}/api/notebooks/${nb.id}/studypack`; toast("Study pack downloaded"); };
  d.q("#sh-file").onclick = () => { location.href = `${API}/api/notebooks/${nb.id}/package`; toast("Preparing the notebook file…"); };
}
function importNotebook() {
  const f = $("file-in");
  f.accept = ".cantonb,.zip"; f.value = ""; f.multiple = false;
  f.onchange = async () => {
    const file = f.files[0]; f.multiple = true;
    if (!file) return;
    toast(`Importing ${file.name}…`);
    try {
      const r = await api("/api/notebooks/import", { body: file, raw: true });
      toast(`Imported “${r.title}”`);
      location.hash = "#/n/" + r.id;
    } catch (e) { toast(e.message, true); }
  };
  f.click();
}
