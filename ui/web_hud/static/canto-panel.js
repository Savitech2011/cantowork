/* CantoWork — panel helpers for custom tools (CantoTool.ui)
   Loaded into every custom tool panel after CantoTool (call) is defined.

   CantoTool.ui.toast(text, isError)            short message at the bottom
   CantoTool.ui.money(n, "USD")                  "$1,250.00" (any ISO currency)
   CantoTool.ui.num(n, digits)                   "1,250"
   CantoTool.ui.date("2026-12-03")               "3 Dec 2026"   .ago(iso) "2 days ago"
   CantoTool.ui.esc(text)                        HTML-escape
   CantoTool.ui.badge(text, "green")             '<span class="cp-badge green">…'
   CantoTool.ui.table(el, rows, columns, opts)   columns: [{key, label, num, render(row)}]
                                                 opts: {empty: "No clients yet", onRow(row)}
   CantoTool.ui.bars(el, [{label, value}], fmt)  vertical bar chart
   CantoTool.ui.hbars(el, [{label, value}], fmt) horizontal bars (top N lists)
   CantoTool.ui.confirm(text, okLabel)           → Promise<boolean>
   CantoTool.ui.values(formEl)                   → {name: value} (numbers as numbers)
   CantoTool.run(action, args, okText)           call + toast on error/success, returns result or null
*/
(function () {
  "use strict";
  const T = window.CantoTool || (window.CantoTool = {});
  const esc = (s) => String(s ?? "").replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" })[c]);
  let host = null;

  const ui = {
    esc,
    toast(text, err = false) {
      if (!host) { host = document.createElement("div"); host.className = "cp-toast-host"; document.body.appendChild(host); }
      const t = document.createElement("div");
      t.className = "cp-toast" + (err ? " err" : "");
      t.textContent = text;
      host.appendChild(t);
      setTimeout(() => t.remove(), err ? 6000 : 3200);
    },
    money(n, cur = "USD") {
      const v = Number(n) || 0;
      try { return new Intl.NumberFormat(undefined, { style: "currency", currency: (cur || "USD").toUpperCase(), maximumFractionDigits: 2 }).format(v); }
      catch { return `${(cur || "").toUpperCase()} ${v.toFixed(2)}`; }
    },
    num(n, digits = 0) { return new Intl.NumberFormat(undefined, { maximumFractionDigits: digits }).format(Number(n) || 0); },
    date(s) {
      if (!s) return "";
      const d = new Date(String(s).length === 10 ? s + "T00:00:00" : s);
      return isNaN(d) ? String(s) : d.toLocaleDateString(undefined, { day: "numeric", month: "short", year: "numeric" });
    },
    ago(s) {
      const d = new Date(s); if (isNaN(d)) return "";
      const days = Math.round((Date.now() - d) / 864e5);
      if (days <= 0) return "today"; if (days === 1) return "yesterday";
      if (days < 30) return `${days} days ago`; if (days < 365) return `${Math.round(days / 30)} months ago`;
      return `${Math.round(days / 365)} years ago`;
    },
    badge(text, color = "gray") { return `<span class="cp-badge ${esc(color)}">${esc(text)}</span>`; },
    table(el, rows, columns, opts = {}) {
      el = typeof el === "string" ? document.querySelector(el) : el;
      if (!rows || !rows.length) {
        el.innerHTML = `<div class="cp-empty"><b>${esc(opts.empty || "Nothing here yet")}</b>${opts.emptyHint ? `<span>${esc(opts.emptyHint)}</span>` : ""}</div>`;
        return;
      }
      const head = columns.map((c) => `<th class="${c.num ? "num" : ""}">${esc(c.label ?? c.key)}</th>`).join("");
      const body = rows.map((r, i) => `<tr data-i="${i}" class="${opts.onRow ? "clickable" : ""}">` + columns.map((c) => {
        const v = c.render ? c.render(r) : esc(r[c.key] ?? "");
        return `<td class="${[c.num ? "num" : "", c.strong ? "strong" : "", c.acts ? "acts" : ""].join(" ")}">${v}</td>`;
      }).join("") + "</tr>").join("");
      el.innerHTML = `<div class="cp-table-wrap"><table class="cp-table"><thead><tr>${head}</tr></thead><tbody>${body}</tbody></table></div>`;
      if (opts.onRow) el.querySelectorAll("tbody tr").forEach((tr) => tr.addEventListener("click", (e) => {
        if (e.target.closest("button, a, input, select")) return;
        opts.onRow(rows[+tr.dataset.i], e);
      }));
    },
    bars(el, data, fmt = (v) => ui.num(v)) {
      el = typeof el === "string" ? document.querySelector(el) : el;
      const max = Math.max(1, ...data.map((d) => Number(d.value) || 0));
      el.classList.add("cp-bars");
      el.innerHTML = data.map((d) => `<div class="cp-bar${d.dim ? " dim" : ""}"><i style="height:${Math.max(2, (Number(d.value) || 0) / max * 100)}%" data-v="${esc(fmt(d.value))}"></i><span title="${esc(d.label)}">${esc(d.label)}</span></div>`).join("");
    },
    hbars(el, data, fmt = (v) => ui.num(v)) {
      el = typeof el === "string" ? document.querySelector(el) : el;
      const max = Math.max(1, ...data.map((d) => Number(d.value) || 0));
      el.classList.add("cp-hbars");
      el.innerHTML = data.length ? data.map((d) => `<div class="cp-hbar"><span class="t" title="${esc(d.label)}">${esc(d.label)}</span><span class="track"><i style="width:${(Number(d.value) || 0) / max * 100}%"></i></span><span class="v">${esc(fmt(d.value))}</span></div>`).join("")
        : `<div class="cp-empty" style="padding:16px">No data yet</div>`;
    },
    confirm(text, okLabel = "Confirm") {
      return new Promise((resolve) => {
        const d = document.createElement("dialog");
        d.className = "cp-dialog";
        d.innerHTML = `<h2>${esc(text)}</h2><div class="cp-row" style="justify-content:flex-end;margin-top:16px"><button class="secondary" data-no>Cancel</button><button class="danger" data-yes>${esc(okLabel)}</button></div>`;
        document.body.appendChild(d);
        const done = (v) => { d.close(); d.remove(); resolve(v); };
        d.querySelector("[data-no]").onclick = () => done(false);
        d.querySelector("[data-yes]").onclick = () => done(true);
        d.addEventListener("cancel", () => done(false));
        d.showModal();
      });
    },
    values(form) {
      const out = {};
      form.querySelectorAll("[name]").forEach((f) => {
        if (f.type === "checkbox") out[f.name] = f.checked;
        else if (f.type === "number") out[f.name] = f.value === "" ? null : Number(f.value);
        else out[f.name] = f.value.trim();
      });
      return out;
    },
  };
  T.ui = ui;
  T.run = async function (action, args, okText) {
    try {
      const r = await T.call(action, args);
      if (okText) ui.toast(okText);
      return r;
    } catch (e) {
      ui.toast(String(e.message || e), true);
      return null;
    }
  };
  // follow the app's light/dark theme when the panel sits inside CantoWork
  try {
    const theme = parent && parent.document && parent.document.documentElement.getAttribute("data-theme");
    if (theme) document.documentElement.setAttribute("data-theme", theme);
  } catch (e) { /* different origin */ }
})();
