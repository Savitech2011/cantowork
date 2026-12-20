"""Canto Notebook — the study pack: one HTML file a classmate can open in
any browser, offline, without CantoWork. Overview, flip-card decks,
interactive quizzes, practice exams with mark schemes, reports, mind-map
outlines, tables and notes."""

from __future__ import annotations

import html as _h
import json

from core.notebook.exports import md_to_html


def _e(s) -> str:
    return _h.escape(str(s or "").strip())


def _outline(n: dict) -> str:
    kids = n.get("children") or []
    return "<li>" + _e(n.get("title")) + ("<ul>" + "".join(_outline(c) for c in kids) + "</ul>" if kids else "") + "</li>"


def build(nb: dict) -> str:
    items = [i for i in nb.get("studio", []) if i.get("status") == "ready" and isinstance(i.get("data"), dict)]
    d = {
        "title": nb["title"], "emoji": nb.get("emoji", "📘"),
        "overview": md_to_html((nb.get("guide") or {}).get("summary", "")),
        "sources": [s["title"] for s in nb.get("sources", []) if s.get("status") == "ready"],
        "decks": [{"title": i["title"], "cards": i["data"].get("cards", [])} for i in items if i["type"] == "flashcards"],
        "quizzes": [{"title": i["title"], "questions": i["data"].get("questions", [])} for i in items if i["type"] == "quiz"],
        "exams": [{"title": i["title"], "questions": [{k: q.get(k) for k in ("q", "type", "marks", "options", "answer",
                                                                             "mark_scheme", "model_answer")}
                                                       for q in i["data"].get("questions", [])]}
                  for i in items if i["type"] == "exam"],
        "reports": [{"title": i["title"], "html": md_to_html(i["data"].get("markdown", ""))} for i in items if i["type"] == "report"],
        "maps": [{"title": i["title"], "html": "<ul class='tree'>" + _outline(i["data"]["root"]) + "</ul>"}
                 for i in items if i["type"] == "mindmap" and i["data"].get("root")],
        "tables": [{"title": i["title"], "columns": i["data"].get("columns", []), "rows": i["data"].get("rows", [])}
                   for i in items if i["type"] == "table"],
        "notes": [{"title": n["title"], "html": md_to_html(n.get("body", ""))} for n in nb.get("notes", [])],
    }
    blob = json.dumps(d, ensure_ascii=False).replace("</", "<\\/")
    return TEMPLATE.replace("__TITLE__", _e(nb["title"])).replace("__DATA__", blob)


TEMPLATE = r"""<!doctype html><html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>__TITLE__ — study pack</title><style>
:root{--bg:#f6f5f1;--card:#fff;--ink:#16161b;--muted:#666673;--line:rgba(0,0,0,.09);--iris:#6b5cff}
@media (prefers-color-scheme:dark){:root{--bg:#0f1014;--card:#18191f;--ink:#f1f1f4;--muted:#9a9aa6;--line:rgba(255,255,255,.1)}}
*{box-sizing:border-box}body{margin:0;background:var(--bg);color:var(--ink);font:15px/1.6 "Segoe UI",Inter,system-ui,sans-serif}
header{max-width:900px;margin:0 auto;padding:36px 20px 8px}header .em{font-size:40px}h1{font-size:30px;letter-spacing:-.03em;margin:8px 0 4px}
.sub{color:var(--muted);font-size:13px}nav{position:sticky;top:0;z-index:2;background:var(--bg);border-bottom:1px solid var(--line)}
nav div{max-width:900px;margin:0 auto;padding:8px 20px;display:flex;gap:6px;overflow-x:auto}
nav button{border:0;background:none;padding:8px 14px;border-radius:999px;font:inherit;font-size:14px;color:var(--muted);cursor:pointer;white-space:nowrap}
nav button.on{background:var(--ink);color:var(--bg)}main{max-width:900px;margin:0 auto;padding:20px}
.card{background:var(--card);border-radius:18px;padding:20px 22px;margin-bottom:16px;box-shadow:0 0 0 1px var(--line)}
h2{font-size:19px;margin:0 0 12px;letter-spacing:-.02em}table{border-collapse:collapse;width:100%;font-size:14px}
th,td{border:1px solid var(--line);padding:7px 10px;text-align:left;vertical-align:top}th{background:rgba(107,92,255,.08)}
.fc{perspective:1200px;height:260px;cursor:pointer;margin:10px 0 14px}.fc .in{position:relative;height:100%;transition:transform .55s;transform-style:preserve-3d}
.fc.flip .in{transform:rotateY(180deg)}.fc .f{position:absolute;inset:0;backface-visibility:hidden;border-radius:18px;display:grid;place-items:center;
text-align:center;padding:24px;font-size:19px;font-weight:600;box-shadow:0 0 0 1px var(--line);background:var(--card)}
.fc .b{transform:rotateY(180deg);background:linear-gradient(140deg,#6b5cff,#3d8bff);color:#fff;font-weight:400;font-size:16px}
.row{display:flex;gap:8px;align-items:center;flex-wrap:wrap}.btn{border:0;border-radius:999px;padding:8px 16px;font:inherit;font-size:14px;cursor:pointer;background:var(--ink);color:var(--bg)}
.btn.g{background:rgba(127,127,127,.12);color:var(--ink)}select{font:inherit;padding:6px 10px;border-radius:10px;border:1px solid var(--line);background:var(--card);color:var(--ink)}
.opt{display:block;width:100%;text-align:left;border:0;border-radius:12px;padding:11px 14px;margin:6px 0;font:inherit;background:rgba(127,127,127,.09);color:var(--ink);cursor:pointer}
.opt.r{background:rgba(16,185,129,.2)}.opt.w{background:rgba(229,72,77,.16)}.why{display:block;font-size:13px;color:var(--muted);margin-top:3px}
.tree,.tree ul{list-style:none;padding-left:18px;border-left:2px solid rgba(107,92,255,.25);margin:4px 0}.tree{border:0;padding:0}
details{margin:8px 0}summary{cursor:pointer;color:var(--iris)}
textarea{width:100%;min-height:90px;border-radius:12px;border:1px solid var(--line);padding:10px;font:inherit;background:var(--bg);color:var(--ink);margin-top:6px}
footer{max-width:900px;margin:0 auto;padding:10px 20px 40px;color:var(--muted);font-size:12px}
</style></head><body>
<header><div class="em" id="em"></div><h1 id="t"></h1><div class="sub" id="s"></div></header>
<nav><div id="tabs"></div></nav><main id="m"></main>
<footer>Made with Canto Notebook · this file works offline in any browser</footer>
<script>
const D = __DATA__;
const $ = (s) => document.querySelector(s);
const E = (s) => String(s ?? "").replace(/[&<>"]/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;" }[c]));
$("#em").textContent = D.emoji; $("#t").textContent = D.title;
$("#s").textContent = D.sources.length + " sources · study pack";
const tabs = [["Overview", () => `<div class="card"><h2>Overview</h2>${D.overview || "<p>—</p>"}<h2 style="margin-top:18px">Sources</h2><ul>${D.sources.map((s) => `<li>${E(s)}</li>`).join("")}</ul></div>`]];
if (D.decks.length) tabs.push(["Flashcards", deck]);
if (D.quizzes.length) tabs.push(["Quizzes", quiz]);
if (D.exams.length) tabs.push(["Practice exams", exam]);
if (D.reports.length) tabs.push(["Reports", () => D.reports.map((r) => `<div class="card">${r.html}</div>`).join("")]);
if (D.maps.length) tabs.push(["Mind maps", () => D.maps.map((r) => `<div class="card"><h2>${E(r.title)}</h2>${r.html}</div>`).join("")]);
if (D.tables.length) tabs.push(["Tables", () => D.tables.map((t) => `<div class="card"><h2>${E(t.title)}</h2><div style="overflow:auto"><table><tr>${t.columns.map((c) => `<th>${E(c)}</th>`).join("")}</tr>${t.rows.map((r) => `<tr>${r.map((c) => `<td>${E(c)}</td>`).join("")}</tr>`).join("")}</table></div></div>`).join("")]);
if (D.notes.length) tabs.push(["Notes", () => D.notes.map((n) => `<div class="card"><h2>${E(n.title)}</h2>${n.html}</div>`).join("")]);
function show(i) {
  document.querySelectorAll("#tabs button").forEach((b, k) => b.classList.toggle("on", k === i));
  const r = tabs[i][1](); if (typeof r === "string") $("#m").innerHTML = r;
}
$("#tabs").innerHTML = tabs.map((t) => `<button>${t[0]}</button>`).join("");
document.querySelectorAll("#tabs button").forEach((b, k) => (b.onclick = () => show(k)));
function deck() {
  let d = 0, i = 0;
  const paint = () => {
    const dk = D.decks[d], c = dk.cards[i] || { front: "", back: "" };
    $("#m").innerHTML = `<div class="card"><div class="row"><b style="flex:1">${E(dk.title)}</b>${D.decks.length > 1 ? `<select id="dk">${D.decks.map((x, k) => `<option value="${k}" ${k === d ? "selected" : ""}>${E(x.title)}</option>`).join("")}</select>` : ""}<span class="sub">${i + 1} / ${dk.cards.length}</span></div>
      <div class="fc" id="fc"><div class="in"><div class="f">${E(c.front)}</div><div class="f b">${E(c.back)}</div></div></div>
      <div class="row"><button class="btn g" id="pv">Previous</button><button class="btn" id="fl">Flip</button><button class="btn g" id="nx">Next</button>${c.hint ? `<span class="sub" id="ht" style="cursor:pointer">💡 Show hint</span>` : ""}</div></div>`;
    $("#fc").onclick = $("#fl").onclick = () => $("#fc").classList.toggle("flip");
    $("#pv").onclick = () => { i = Math.max(0, i - 1); paint(); };
    $("#nx").onclick = () => { i = Math.min(dk.cards.length - 1, i + 1); paint(); };
    if ($("#ht")) $("#ht").onclick = (e) => (e.target.textContent = "💡 " + c.hint);
    if ($("#dk")) $("#dk").onchange = (e) => { d = +e.target.value; i = 0; paint(); };
  };
  paint();
}
function quiz() {
  $("#m").innerHTML = D.quizzes.map((z, zi) => `<div class="card"><h2>${E(z.title)}</h2>${z.questions.map((q, qi) => `<div style="margin:16px 0" data-q="${zi}-${qi}"><b>${qi + 1}. ${E(q.q)}</b>${q.options.map((o, k) => `<button class="opt" data-k="${k}">${E(o)}</button>`).join("")}</div>`).join("")}</div>`).join("");
  document.querySelectorAll("[data-q]").forEach((w) => {
    const [zi, qi] = w.dataset.q.split("-").map(Number), q = D.quizzes[zi].questions[qi];
    w.querySelectorAll(".opt").forEach((b) => (b.onclick = () => {
      w.querySelectorAll(".opt").forEach((x, k) => { x.disabled = true; if (k === q.answer) x.classList.add("r"); });
      const k = +b.dataset.k; if (k !== q.answer) b.classList.add("w");
      const ex = (q.explanations || [])[k]; if (ex) b.insertAdjacentHTML("beforeend", `<span class="why">${E(ex)}</span>`);
    }));
  });
}
function exam() {
  $("#m").innerHTML = D.exams.map((x) => `<div class="card"><h2>${E(x.title)}</h2>${x.questions.map((q, k) => `<div style="margin:18px 0"><b>${k + 1}. ${E(q.q).replace(/\n/g, "<br>")}</b> <span class="sub">[${q.marks} mark${q.marks > 1 ? "s" : ""}]</span>
    ${q.type === "mcq" ? (q.options || []).map((o) => `<div class="opt" style="cursor:default">${E(o)}</div>`).join("") : `<textarea placeholder="Your answer"></textarea>`}
    <details><summary>Mark scheme</summary><ul>${(q.mark_scheme || []).map((m) => `<li>${E(m)}</li>`).join("")}</ul>${q.model_answer ? `<p><b>Model answer:</b> ${E(q.model_answer)}</p>` : ""}${q.type === "mcq" ? `<p><b>Answer:</b> ${E((q.options || [])[q.answer])}</p>` : ""}</details></div>`).join("")}</div>`).join("");
}
show(0);
</script></body></html>"""
