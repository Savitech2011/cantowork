/* ═══════════════════════════════════════════════════════════════════════
   CantoWork — Interactive answers (canto-ui blocks)

   The agent can put small interactive parts into a reply: a fenced block
   tagged canto-ui holding JSON (one object, or an array of them):

       ```canto-ui
       {"type":"chart","kind":"bar","title":"…","x":["Q1","Q2"],"series":[{"name":"Sales","data":[4,6]}]}
       ```

   Markdown renderers turn each block into <div class="cui-slot" data-spec>
   and this file draws it with its own components (SVG charts, no libraries).
   The model never sends HTML that reaches the page: specs are JSON, every
   string is escaped, formulas run through a tiny math parser (no eval), and
   the one free-form part ("widget") runs in a sandboxed iframe with no
   network and no access to the app.

   A slot inside a streaming draft (an element with class "caret") shows a
   placeholder; the finished reply hydrates for real. Slots are found by a
   MutationObserver, so any page that loads this file just works.

   window.CantoBlocks = {
     hydrate(root), onSend(text) hook, toText(markdown), slot(code, closed),
     TYPES
   }
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  if (window.CantoBlocks) return;

  var LANGS = { "canto-ui": 1, "cantoui": 1, "canto_ui": 1 };
  var PALETTE = ["#6b5cff", "#22b8d6", "#f5a524", "#2fbf8a", "#ff6b5e", "#4f8bff", "#c056e0", "#8a8f99"];

  /* ── small helpers ─────────────────────────────────────────────────── */
  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;").replace(/'/g, "&#39;");
  }
  function str(v, max) { var s = v == null ? "" : String(v); return max && s.length > max ? s.slice(0, max - 1).trimEnd() + "…" : s; }
  function arr(v) { return Array.isArray(v) ? v : v == null ? [] : [v]; }
  function num(v, d) { var n = typeof v === "number" ? v : parseFloat(String(v).replace(/[, ]/g, "")); return isFinite(n) ? n : (d === undefined ? 0 : d); }
  /* inline markdown for short strings: **bold**, *em*, `code`, [links](https://) */
  function md(s) {
    var codes = [];
    s = str(s).replace(/`([^`\n]+)`/g, function (_, c) { codes.push(esc(c)); return "\u0001" + (codes.length - 1) + "\u0001"; });
    s = esc(s)
      .replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>')
      .replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>")
      .replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>")
      .replace(/\n/g, "<br>");
    return s.replace(/\u0001(\d+)\u0001/g, function (_, i) { return "<code>" + codes[+i] + "</code>"; });
  }
  function h(tag, cls, html) { var e = document.createElement(tag); if (cls) e.className = cls; if (html != null) e.innerHTML = html; return e; }
  function hash(s) { var x = 2166136261; for (var i = 0; i < s.length; i++) { x ^= s.charCodeAt(i); x = Math.imul(x, 16777619); } return (x >>> 0).toString(36); }
  var store = {
    get: function (k, d) { try { var v = localStorage.getItem("cw:cui:" + k); return v === null ? d : JSON.parse(v); } catch (e) { return d; } },
    set: function (k, v) { try { localStorage.setItem("cw:cui:" + k, JSON.stringify(v)); } catch (e) { /* storage blocked */ } },
  };
  function send(text, el) {
    var fn = api.onSend;
    if (typeof fn !== "function") { flash(el, "Can't send from this page"); return false; }
    try { return fn(text, el) !== false; } catch (e) { return false; }
  }
  function flash(el, msg) {
    if (!el) return;
    var n = h("div", "cui-flash", esc(msg));
    el.appendChild(n);
    setTimeout(function () { n.remove(); }, 2600);
  }

  /* ── number formatting ─────────────────────────────────────────────── */
  function fmt(v, f, spec) {
    f = f || {};
    if (typeof v !== "number" || !isFinite(v)) return v == null ? "—" : str(v);
    var kind = f.format || "number", dec = f.decimals;
    var cur = f.currency || (spec && spec.currency) || "USD";
    try {
      if (kind === "currency") {
        return new Intl.NumberFormat(undefined, { style: "currency", currency: cur, maximumFractionDigits: dec == null ? (Math.abs(v) >= 1000 ? 0 : 2) : dec, minimumFractionDigits: dec == null ? 0 : dec }).format(v);
      }
      if (kind === "percent") return new Intl.NumberFormat(undefined, { maximumFractionDigits: dec == null ? 1 : dec }).format(v) + "%";
      if (kind === "integer") return new Intl.NumberFormat().format(Math.round(v));
      return new Intl.NumberFormat(undefined, { maximumFractionDigits: dec == null ? 2 : dec }).format(v) + (f.unit ? " " + f.unit : "");
    } catch (e) { return String(Math.round(v * 100) / 100); }
  }
  function compact(v) {
    var a = Math.abs(v);
    if (a >= 1e9) return +(v / 1e9).toFixed(1) + "B";
    if (a >= 1e6) return +(v / 1e6).toFixed(1) + "M";
    if (a >= 1e4) return +(v / 1e3).toFixed(0) + "k";
    if (a >= 1e3) return +(v / 1e3).toFixed(1) + "k";
    return String(+v.toFixed(a < 1 && a > 0 ? 2 : 1));
  }

  /* ── safe formula engine (calculator) ──────────────────────────────── *
     numbers, variables, + - * / % ^, comparisons, && || !, a ? b : c,
     and min max round floor ceil abs sqrt pow log ln exp if sum avg.     */
  var FUNCS = {
    min: Math.min, max: Math.max, abs: Math.abs, sqrt: Math.sqrt, pow: Math.pow, exp: Math.exp,
    floor: Math.floor, ceil: Math.ceil, ln: Math.log, log: function (x, b) { return b ? Math.log(x) / Math.log(b) : Math.log10(x); },
    round: function (x, d) { var p = Math.pow(10, d || 0); return Math.round(x * p) / p; },
    if: function (c, a, b) { return c ? a : b; },
    sum: function () { var s = 0; for (var i = 0; i < arguments.length; i++) s += arguments[i]; return s; },
    avg: function () { var s = 0; for (var i = 0; i < arguments.length; i++) s += arguments[i]; return arguments.length ? s / arguments.length : 0; },
  };
  function compile(src) {
    var toks = [], re = /\s*(?:(\d+\.?\d*(?:e[+-]?\d+)?|\.\d+)|([A-Za-z_][\w.]*)|(\*\*|&&|\|\||[<>!=]=|[-+*/%^(),?:<>!]))/gy, m, s = str(src, 2000);
    re.lastIndex = 0;
    while (re.lastIndex < s.length) {
      var at = re.lastIndex;
      m = re.exec(s);
      if (!m) { if (/^\s*$/.test(s.slice(at))) break; throw new Error("Bad formula near “" + s.slice(at, at + 8) + "”"); }
      if (m[1] != null) toks.push({ t: "n", v: parseFloat(m[1]) });
      else if (m[2] != null) toks.push({ t: "id", v: m[2] });
      else if (m[3] != null) toks.push({ t: "op", v: m[3] === "**" ? "^" : m[3] });
    }
    var i = 0;
    function peek(v) { var t = toks[i]; return t && t.t === "op" && t.v === v; }
    function eat(v) { if (peek(v)) { i++; return true; } return false; }
    function need(v) { if (!eat(v)) throw new Error("Expected " + v); }
    function ternary() {
      var c = or();
      if (eat("?")) { var a = ternary(); need(":"); var b = ternary(); return function (e) { return c(e) ? a(e) : b(e); }; }
      return c;
    }
    function bin(next, ops) {
      return function () {
        var l = next();
        for (;;) {
          var t = toks[i];
          if (!t || t.t !== "op" || ops.indexOf(t.v) < 0) return l;
          i++;
          var r = next();
          l = (function (L, R, op) {
            return function (e) {
              var a = L(e), b = R(e);
              switch (op) {
                case "+": return a + b; case "-": return a - b; case "*": return a * b; case "/": return a / b; case "%": return a % b;
                case "<": return +(a < b); case ">": return +(a > b); case "<=": return +(a <= b); case ">=": return +(a >= b);
                case "==": return +(a === b); case "!=": return +(a !== b); case "&&": return a && b; case "||": return a || b;
              }
            };
          })(l, r, t.v);
        }
      };
    }
    function unary() {
      if (eat("-")) { var a = unary(); return function (e) { return -a(e); }; }
      if (eat("+")) return unary();
      if (eat("!")) { var b = unary(); return function (e) { return +!b(e); }; }
      return power();
    }
    function power() {
      var base = atom();
      if (eat("^")) { var ex = unary(); return function (e) { return Math.pow(base(e), ex(e)); }; }
      return base;
    }
    function atom() {
      var t = toks[i++];
      if (!t) throw new Error("Formula ends early");
      if (t.t === "n") return function () { return t.v; };
      if (t.t === "id") {
        var name = t.v;
        if (peek("(")) {
          i++;
          var fn = FUNCS[name.toLowerCase()], args = [];
          if (!fn) throw new Error("Unknown function " + name);
          if (!peek(")")) { do { args.push(ternary()); } while (eat(",")); }
          need(")");
          return function (e) { return fn.apply(null, args.map(function (a) { return a(e); })); };
        }
        var low = name.toLowerCase();
        if (low === "pi") return function () { return Math.PI; };
        if (low === "true") return function () { return 1; };
        if (low === "false") return function () { return 0; };
        return function (e) {
          if (Object.prototype.hasOwnProperty.call(e, name)) return e[name];
          throw new Error("Unknown value " + name);
        };
      }
      if (t.v === "(") { var x = ternary(); need(")"); return x; }
      throw new Error("Unexpected " + t.v);
    }
    // precedence, lowest first: || → && → == != → < > → + - → * / % → unary → ^
    var mul = bin(unary, ["*", "/", "%"]), add = bin(mul, ["+", "-"]), cmp = bin(add, ["<", ">", "<=", ">="]),
      eq = bin(cmp, ["==", "!="]), and = bin(eq, ["&&"]), or = bin(and, ["||"]);
    var f = ternary();
    if (i < toks.length) throw new Error("Unexpected " + toks[i].v);
    return function (env) { var v = f(env); return typeof v === "number" ? v : +v; };
  }

  /* ── spec parsing (forgiving: trailing commas, comments, smart quotes) ─ */
  function parse(code) {
    var t = str(code).trim();
    if (!t) throw new Error("empty");
    try { return JSON.parse(t); } catch (e) { /* try a cleaned copy */ }
    var c = t.replace(/^\s*\/\/.*$/gm, "").replace(/\/\*[\s\S]*?\*\//g, "")
      .replace(/[“”]/g, '"').replace(/,\s*([}\]])/g, "$1");
    try { return JSON.parse(c); } catch (e) { /* several objects one after another */ }
    return JSON.parse("[" + c.replace(/}\s*\n\s*{/g, "},{") + "]");
  }

  /* ═══ components ═══════════════════════════════════════════════════ */
  var TYPES = {};

  function card(spec, cls) {
    var el = h("div", "cui cui-" + cls);
    if (spec.title) el.appendChild(h("div", "cui-title", md(str(spec.title, 200))));
    if (spec.subtitle || spec.description) el.appendChild(h("div", "cui-sub", md(str(spec.subtitle || spec.description, 500))));
    return el;
  }

  /* chart ---------------------------------------------------------------- */
  function chartData(spec) {
    var x = arr(spec.x || spec.labels || spec.categories).map(function (v) { return str(v, 40); });
    var series = arr(spec.series).map(function (s, i) {
      if (Array.isArray(s)) s = { data: s };
      return { name: str(s.name || s.label || (spec.series.length > 1 ? "Series " + (i + 1) : spec.title || "Value"), 60), data: arr(s.data || s.values).map(function (v) { return num(v, NaN); }), color: /^#[0-9a-f]{3,8}$/i.test(s.color || "") ? s.color : PALETTE[i % PALETTE.length] };
    });
    if (!series.length && Array.isArray(spec.data)) {   // [{label, value}] form
      x = spec.data.map(function (d) { return str(d.label || d.name || d.x, 40); });
      series = [{ name: str(spec.title || "Value", 60), data: spec.data.map(function (d) { return num(d.value != null ? d.value : d.y, NaN); }), color: PALETTE[0] }];
    }
    var n = Math.max(x.length, series.reduce(function (m, s) { return Math.max(m, s.data.length); }, 0));
    while (x.length < n) x.push(String(x.length + 1));
    return { x: x.slice(0, 60), series: series.slice(0, 8) };
  }
  function niceTicks(lo, hi, count) {
    if (lo === hi) { hi = lo + 1; lo = Math.min(0, lo); }
    var span = hi - lo, step = Math.pow(10, Math.floor(Math.log10(span / count))), err = span / count / step;
    if (err >= 7.5) step *= 10; else if (err >= 3.5) step *= 5; else if (err >= 1.5) step *= 2;
    var a = Math.floor(lo / step) * step, b = Math.ceil(hi / step) * step, out = [];
    for (var v = a; v <= b + step / 2; v += step) out.push(+v.toFixed(10));
    return out;
  }
  function drawChart(host, spec, d) {
    var kind = str(spec.kind || spec.chart || "bar").toLowerCase();
    var W = 640, H = 260, tip = host.querySelector(".cui-tip");
    var svg;
    if (kind === "pie" || kind === "donut" || kind === "doughnut") {
      var s0 = d.series[0] || { data: [] }, vals = s0.data.map(function (v) { return Math.max(0, v || 0); }), tot = vals.reduce(function (a, b) { return a + b; }, 0) || 1;
      var cx = 130, cy = 130, R = 112, r = kind === "pie" ? 0 : 68, ang = -Math.PI / 2, parts = "", legend = "";
      vals.forEach(function (v, i) {
        var a2 = ang + (v / tot) * Math.PI * 2, large = a2 - ang > Math.PI ? 1 : 0, col = PALETTE[i % PALETTE.length];
        var p = v >= tot ? "M" + cx + "," + (cy - R) + "A" + R + "," + R + " 0 1 1 " + (cx - 0.01) + "," + (cy - R) + (r ? "L" + (cx - 0.01) + "," + (cy - r) + "A" + r + "," + r + " 0 1 0 " + cx + "," + (cy - r) : "L" + cx + "," + cy) + "Z"
          : "M" + (cx + R * Math.cos(ang)) + "," + (cy + R * Math.sin(ang)) + "A" + R + "," + R + " 0 " + large + " 1 " + (cx + R * Math.cos(a2)) + "," + (cy + R * Math.sin(a2)) +
            (r ? "L" + (cx + r * Math.cos(a2)) + "," + (cy + r * Math.sin(a2)) + "A" + r + "," + r + " 0 " + large + " 0 " + (cx + r * Math.cos(ang)) + "," + (cy + r * Math.sin(ang)) : "L" + cx + "," + cy) + "Z";
        parts += '<path class="cui-slice" d="' + p + '" fill="' + col + '" data-i="' + i + '"/>';
        legend += '<div class="cui-leg-row" data-i="' + i + '"><i style="background:' + col + '"></i><span>' + esc(d.x[i]) + '</span><b>' + esc(fmt(v, spec)) + '</b><small>' + Math.round(v / tot * 100) + "%</small></div>";
        ang = a2;
      });
      var center = r ? '<text x="' + cx + '" y="' + (cy - 4) + '" class="cui-pie-total">' + esc(spec.format ? fmt(tot, spec) : compact(tot)) + '</text><text x="' + cx + '" y="' + (cy + 16) + '" class="cui-pie-label">' + esc(str(spec.total_label || "Total", 24)) + "</text>" : "";
      host.querySelector(".cui-plot").innerHTML = '<div class="cui-pie"><svg viewBox="0 0 260 260" role="img" aria-label="' + esc(spec.title || "Chart") + '">' + parts + center + '</svg><div class="cui-pie-leg">' + legend + "</div></div>";
      var leg = host.querySelectorAll(".cui-leg-row"), slices = host.querySelectorAll(".cui-slice");
      function hi(i) { slices.forEach(function (s) { s.classList.toggle("dim", i != null && +s.dataset.i !== i); }); leg.forEach(function (l) { l.classList.toggle("on", +l.dataset.i === i); }); }
      [].forEach.call(slices, function (s) { s.onmouseenter = function () { hi(+s.dataset.i); }; s.onmouseleave = function () { hi(null); }; });
      [].forEach.call(leg, function (l) { l.onmouseenter = function () { hi(+l.dataset.i); }; l.onmouseleave = function () { hi(null); }; });
      return;
    }
    var all = [];
    d.series.forEach(function (s) { s.data.forEach(function (v) { if (isFinite(v)) all.push(v); }); });
    var stacked = !!spec.stacked && kind === "bar";
    if (stacked) d.x.forEach(function (_, i) { var t = 0; d.series.forEach(function (s) { t += isFinite(s.data[i]) ? s.data[i] : 0; }); all.push(t); });
    var lo = Math.min.apply(null, all.concat(kind === "bar" || kind === "area" || spec.zero !== false ? [0] : [])), hiV = Math.max.apply(null, all.concat([lo + 1]));
    if (!all.length) { lo = 0; hiV = 1; }
    var ticks = niceTicks(lo, hiV, 4), y0 = ticks[0], y1 = ticks[ticks.length - 1];
    var L = 46, R2 = 12, T = 12, B = 30, pw = W - L - R2, ph = H - T - B, n = d.x.length || 1;
    function Y(v) { return T + ph - (v - y0) / (y1 - y0 || 1) * ph; }
    var band = pw / n, g = "";
    ticks.forEach(function (t) { g += '<line class="cui-grid" x1="' + L + '" x2="' + (W - R2) + '" y1="' + Y(t) + '" y2="' + Y(t) + '"/><text class="cui-ytick" x="' + (L - 8) + '" y="' + (Y(t) + 4) + '">' + esc(compact(t)) + "</text>"; });
    var every = Math.ceil(n / 10);
    d.x.forEach(function (lab, i) { if (i % every === 0) g += '<text class="cui-xtick" x="' + (L + band * i + band / 2) + '" y="' + (H - 9) + '">' + esc(lab.length > 12 ? lab.slice(0, 11) + "…" : lab) + "</text>"; });
    var marks = "";
    if (kind === "bar" || kind === "column") {
      var ns = d.series.length, gap = Math.min(10, band * 0.22), bw = stacked ? band - gap * 2 : (band - gap * 2) / ns;
      bw = Math.min(bw, 56);
      var off = (band - (stacked ? bw : bw * ns)) / 2;
      d.x.forEach(function (_, i) {
        var acc = 0;
        d.series.forEach(function (s, k) {
          var v = s.data[i]; if (!isFinite(v)) return;
          var x = L + band * i + off + (stacked ? 0 : bw * k), ya = stacked ? Y(acc + v) : Y(Math.max(v, 0)), yb = stacked ? Y(acc) : Y(Math.min(v, 0));
          marks += '<rect class="cui-bar" x="' + x.toFixed(1) + '" y="' + ya.toFixed(1) + '" width="' + Math.max(1, bw - (stacked ? 0 : 2)).toFixed(1) + '" height="' + Math.max(0.5, yb - ya).toFixed(1) + '" rx="' + Math.min(4, bw / 4) + '" fill="' + s.color + '" style="animation-delay:' + (i * 25) + 'ms"/>';
          if (stacked) acc += v;
        });
      });
    } else {
      d.series.forEach(function (s, k) {
        var pts = [];
        s.data.forEach(function (v, i) { if (isFinite(v)) pts.push([L + band * i + band / 2, Y(v)]); });
        if (!pts.length) return;
        var line = pts.map(function (p, j) { return (j ? "L" : "M") + p[0].toFixed(1) + "," + p[1].toFixed(1); }).join("");
        if (kind === "area") marks += '<path class="cui-area" d="' + line + "L" + pts[pts.length - 1][0].toFixed(1) + "," + Y(Math.max(y0, 0)) + "L" + pts[0][0].toFixed(1) + "," + Y(Math.max(y0, 0)) + 'Z" fill="' + s.color + '"/>';
        marks += '<path class="cui-line" d="' + line + '" stroke="' + s.color + '"/>';
        if (pts.length <= 24) pts.forEach(function (p) { marks += '<circle class="cui-dot" cx="' + p[0].toFixed(1) + '" cy="' + p[1].toFixed(1) + '" r="3.2" fill="' + s.color + '"/>'; });
      });
    }
    var hits = "";
    d.x.forEach(function (_, i) { hits += '<rect class="cui-hit" data-i="' + i + '" x="' + (L + band * i) + '" y="' + T + '" width="' + band + '" height="' + ph + '"/>'; });
    svg = '<svg viewBox="0 0 ' + W + " " + H + '" role="img" aria-label="' + esc(spec.title || "Chart") + '">' + g + '<g class="cui-marks">' + marks + "</g>" + hits + "</svg>";
    var leg2 = d.series.length > 1 ? '<div class="cui-legend">' + d.series.map(function (s) { return '<span><i style="background:' + s.color + '"></i>' + esc(s.name) + "</span>"; }).join("") + "</div>" : "";
    host.querySelector(".cui-plot").innerHTML = leg2 + svg;
    [].forEach.call(host.querySelectorAll(".cui-hit"), function (r) {
      r.onmouseenter = function () {
        var i = +r.dataset.i;
        tip.innerHTML = "<b>" + esc(d.x[i]) + "</b>" + d.series.map(function (s) { return '<div><i style="background:' + s.color + '"></i>' + esc(s.name) + "<span>" + esc(fmt(s.data[i], spec)) + "</span></div>"; }).join("");
        tip.style.display = "block";
        var box = host.querySelector(".cui-plot svg").getBoundingClientRect(), hb = host.getBoundingClientRect();
        var px = (L + band * i + band / 2) / W * box.width + box.left - hb.left;
        tip.style.left = Math.max(8, Math.min(hb.width - tip.offsetWidth - 8, px - tip.offsetWidth / 2)) + "px";
        tip.style.top = (box.top - hb.top + 4) + "px";
        r.classList.add("on");
      };
      r.onmouseleave = function () { tip.style.display = "none"; r.classList.remove("on"); };
    });
  }
  TYPES.chart = function (spec, ctx) {
    var el = card(spec, "chart"), d = chartData(spec);
    var saved = ctx.state.get(null);
    if (saved && saved.series && saved.series.length === d.series.length) d.series.forEach(function (s, i) { if (saved.series[i].length === s.data.length) s.data = saved.series[i]; });
    el.appendChild(h("div", "cui-plot"));
    el.appendChild(h("div", "cui-tip"));
    var bar = h("div", "cui-actions"), tableBtn = h("button", "cui-btn ghost sm", spec.editable ? "Edit data" : "Show data");
    bar.appendChild(tableBtn);
    el.appendChild(bar);
    if (spec.note || spec.source) el.appendChild(h("div", "cui-note", md(str(spec.note || "Source: " + spec.source, 400))));
    var tbl = null;
    tableBtn.onclick = function () {
      if (tbl) { tbl.remove(); tbl = null; tableBtn.textContent = spec.editable ? "Edit data" : "Show data"; return; }
      tbl = h("div", "cui-table-wrap");
      var head = "<tr><th></th>" + d.series.map(function (s) { return "<th>" + esc(s.name) + "</th>"; }).join("") + "</tr>";
      var rows = d.x.map(function (lab, i) {
        return "<tr><th>" + esc(lab) + "</th>" + d.series.map(function (s, k) {
          return spec.editable ? '<td><input type="number" step="any" data-s="' + k + '" data-i="' + i + '" value="' + (isFinite(s.data[i]) ? s.data[i] : "") + '"></td>' : "<td>" + esc(fmt(s.data[i], spec)) + "</td>";
        }).join("") + "</tr>";
      }).join("");
      tbl.innerHTML = '<table class="cui-table">' + head + rows + "</table>";
      tbl.oninput = function (e) {
        var t = e.target; if (!t.dataset || t.dataset.s == null) return;
        d.series[+t.dataset.s].data[+t.dataset.i] = t.value === "" ? NaN : num(t.value, NaN);
        drawChart(el, spec, d);
        ctx.state.set({ series: d.series.map(function (s) { return s.data; }) });
      };
      el.insertBefore(tbl, bar.nextSibling);
      tableBtn.textContent = "Hide data";
    };
    ctx.after(function () { drawChart(el, spec, d); });
    return el;
  };

  /* compare -------------------------------------------------------------- */
  TYPES.compare = function (spec) {
    var el = card(spec, "compare"), items = arr(spec.items || spec.options).slice(0, 6);
    var best = typeof spec.recommended === "number" ? spec.recommended : typeof spec.best === "number" ? spec.best : -1;
    if (typeof spec.recommended === "string") items.forEach(function (it, i) { if (str(it.name).toLowerCase() === spec.recommended.toLowerCase()) best = i; });
    var keys = [];
    items.forEach(function (it) { Object.keys(it.fields || it.specs || {}).forEach(function (k) { if (keys.indexOf(k) < 0) keys.push(k); }); });
    var grid = h("div", "cui-cmp-grid");
    grid.style.setProperty("--cols", Math.min(items.length, 3));
    items.forEach(function (it, i) {
      var top = i === best || it.recommended || it.highlight, c = h("div", "cui-cmp" + (top ? " best" : ""));
      var html = (top ? '<span class="cui-tag">' + esc(str(spec.badge || it.badge || "Best pick", 30)) + "</span>" : it.badge ? '<span class="cui-tag soft">' + esc(str(it.badge, 30)) + "</span>" : "") +
        "<h5>" + md(str(it.name || it.title || "Option " + (i + 1), 80)) + "</h5>" +
        (it.price || it.value ? '<div class="cui-cmp-price">' + md(str(it.price || it.value, 60)) + "</div>" : "") +
        (it.summary || it.description ? "<p>" + md(str(it.summary || it.description, 400)) + "</p>" : "");
      var f = it.fields || it.specs || {};
      if (keys.length) html += "<dl>" + keys.map(function (k) { return "<dt>" + esc(k) + "</dt><dd>" + (f[k] == null ? "—" : md(f[k] === true ? "✓" : f[k] === false ? "✗" : str(f[k], 120))) + "</dd>"; }).join("") + "</dl>";
      if (arr(it.pros).length) html += '<ul class="cui-pros">' + arr(it.pros).slice(0, 8).map(function (p) { return "<li>" + md(str(p, 200)) + "</li>"; }).join("") + "</ul>";
      if (arr(it.cons).length) html += '<ul class="cui-cons">' + arr(it.cons).slice(0, 8).map(function (p) { return "<li>" + md(str(p, 200)) + "</li>"; }).join("") + "</ul>";
      c.innerHTML = html;
      grid.appendChild(c);
    });
    el.appendChild(grid);
    if (spec.verdict || spec.note) el.appendChild(h("div", "cui-note", md(str(spec.verdict || spec.note, 500))));
    return el;
  };

  /* steps ---------------------------------------------------------------- */
  TYPES.steps = function (spec, ctx) {
    var el = card(spec, "steps"), steps = arr(spec.steps || spec.items).slice(0, 30).map(function (s) { return typeof s === "string" ? { title: s } : s; });
    if (!steps.length) return el;
    var cur = Math.min(ctx.state.get(0), steps.length - 1), all = false;
    var dots = h("div", "cui-dots"), body = h("div", "cui-step-body"), nav = h("div", "cui-actions");
    var prev = h("button", "cui-btn ghost sm", "Back"), next = h("button", "cui-btn sm", "Next"), toggle = h("button", "cui-btn ghost sm cui-push", "Show all");
    nav.append(prev, toggle, next);
    function paint() {
      dots.innerHTML = steps.map(function (_, i) { return '<button class="' + (i < cur ? "done" : i === cur ? "on" : "") + '" data-i="' + i + '" aria-label="Step ' + (i + 1) + '">' + (i + 1) + "</button>"; }).join("");
      if (all) {
        body.innerHTML = '<ol class="cui-step-list">' + steps.map(function (s) { return "<li><b>" + md(str(s.title, 160)) + "</b>" + (s.body || s.detail ? "<div>" + md(str(s.body || s.detail, 1500)) + "</div>" : "") + "</li>"; }).join("") + "</ol>";
      } else {
        var s = steps[cur];
        body.innerHTML = '<div class="cui-step-n">Step ' + (cur + 1) + " of " + steps.length + (s.time ? " · " + esc(str(s.time, 30)) : "") + "</div><h5>" + md(str(s.title, 160)) + "</h5>" + (s.body || s.detail ? "<p>" + md(str(s.body || s.detail, 1500)) + "</p>" : "") + (s.tip ? '<div class="cui-tipline">' + md(str(s.tip, 400)) + "</div>" : "");
        body.classList.remove("in"); void body.offsetWidth; body.classList.add("in");
      }
      dots.style.display = all ? "none" : "";
      prev.style.visibility = all || cur === 0 ? "hidden" : "";
      next.style.display = all ? "none" : "";
      next.textContent = cur === steps.length - 1 ? "Done" : "Next";
      toggle.textContent = all ? "One at a time" : "Show all";
      ctx.state.set(cur);
    }
    dots.onclick = function (e) { var b = e.target.closest("button"); if (b) { cur = +b.dataset.i; paint(); } };
    prev.onclick = function () { if (cur > 0) { cur--; paint(); } };
    next.onclick = function () { if (cur < steps.length - 1) { cur++; paint(); } else { all = true; paint(); } };
    toggle.onclick = function () { all = !all; paint(); };
    el.append(dots, body, nav);
    paint();
    return el;
  };

  /* quiz ----------------------------------------------------------------- */
  TYPES.quiz = function (spec, ctx) {
    var el = card(spec, "quiz"), qs = arr(spec.questions || (spec.question ? [spec] : [])).slice(0, 20);
    var picked = ctx.state.get({}), list = h("div", "cui-quiz-list"), score = h("div", "cui-score");
    function correctIdx(q) {
      var a = q.answer != null ? q.answer : q.correct;
      if (typeof a === "number") return a;
      var opts = arr(q.options || q.choices);
      for (var i = 0; i < opts.length; i++) if (str(opts[i]).trim().toLowerCase() === str(a).trim().toLowerCase()) return i;
      return -1;
    }
    function paint() {
      list.innerHTML = "";
      var done = 0, right = 0;
      qs.forEach(function (q, qi) {
        var box = h("div", "cui-q"), ans = correctIdx(q), p = picked[qi];
        box.innerHTML = '<div class="cui-q-text">' + (qs.length > 1 ? "<span>" + (qi + 1) + ".</span> " : "") + md(str(q.q || q.question || q.text, 500)) + "</div>";
        var opts = h("div", "cui-q-opts");
        arr(q.options || q.choices).slice(0, 8).forEach(function (o, oi) {
          var b = h("button", "cui-opt", md(str(o, 300)));
          if (p != null) {
            b.disabled = true;
            if (oi === ans) b.classList.add("right");
            else if (oi === p) b.classList.add("wrong");
          }
          b.onclick = function () { picked[qi] = oi; ctx.state.set(picked); paint(); };
          opts.appendChild(b);
        });
        box.appendChild(opts);
        if (p != null) {
          done++; if (p === ans) right++;
          box.appendChild(h("div", "cui-explain " + (p === ans ? "ok" : "no"), "<b>" + (p === ans ? "Correct." : ans >= 0 ? "Not quite." : "Answered.") + "</b> " + md(str(q.explain || q.explanation || "", 800))));
        }
        list.appendChild(box);
      });
      score.innerHTML = done === qs.length && qs.length ? "<b>" + right + " / " + qs.length + "</b> correct" + (right === qs.length ? " — perfect." : "") + ' <button class="cui-btn ghost sm">Try again</button>' : "";
      var again = score.querySelector("button");
      if (again) again.onclick = function () { picked = {}; ctx.state.set(picked); paint(); };
    }
    el.append(list, score);
    paint();
    return el;
  };

  /* calculator ----------------------------------------------------------- */
  TYPES.calculator = function (spec, ctx) {
    var el = card(spec, "calc"), inputs = arr(spec.inputs || spec.fields).slice(0, 16), outputs = arr(spec.outputs || spec.results).slice(0, 10);
    var saved = ctx.state.get({}), vals = {}, errs = [];
    var form = h("div", "cui-calc-in"), out = h("div", "cui-calc-out"), plot = null;
    inputs.forEach(function (f, i) {
      var id = str(f.id || f.name || "x" + i).replace(/[^\w]/g, "_"), kind = f.kind || f.input || (f.options ? "select" : f.min != null && f.max != null ? "slider" : "number");
      var v = saved[id] != null ? saved[id] : f.value != null ? f.value : f.default != null ? f.default : f.options ? (arr(f.options)[0] || {}).value : 0;
      vals[id] = kind === "select" ? num(v, 0) : num(v, 0);
      var row = h("label", "cui-field"), lab = '<span class="cui-lab">' + md(str(f.label || id, 80)) + (f.unit ? " <small>" + esc(str(f.unit, 16)) + "</small>" : "") + "</span>";
      if (kind === "select") {
        row.innerHTML = lab + "<select>" + arr(f.options).slice(0, 30).map(function (o) { var ov = typeof o === "object" ? o.value : o, ol = typeof o === "object" ? o.label : o; return '<option value="' + esc(ov) + '"' + (num(ov) === vals[id] ? " selected" : "") + ">" + esc(str(ol, 80)) + "</option>"; }).join("") + "</select>";
      } else if (kind === "slider" || kind === "range") {
        row.innerHTML = lab + '<div class="cui-slide"><input type="range" min="' + num(f.min) + '" max="' + num(f.max, 100) + '" step="' + num(f.step, 1) + '" value="' + vals[id] + '"><input type="number" step="any" value="' + vals[id] + '"></div>';
      } else {
        row.innerHTML = lab + '<input type="number" step="any" value="' + vals[id] + '"' + (f.min != null ? ' min="' + num(f.min) + '"' : "") + (f.max != null ? ' max="' + num(f.max) + '"' : "") + ">";
      }
      var ins = row.querySelectorAll("input,select");
      [].forEach.call(ins, function (inp) {
        inp.oninput = inp.onchange = function () {
          vals[id] = num(inp.value, 0);
          [].forEach.call(ins, function (o) { if (o !== inp && o.tagName === "INPUT") o.value = inp.value; });
          saved[id] = vals[id]; ctx.state.set(saved); run();
        };
      });
      form.appendChild(row);
    });
    var outs = outputs.map(function (o) {
      try { return { o: o, f: compile(o.formula || o.value || o.expr) }; } catch (e) { errs.push(str(o.label) + ": " + e.message); return null; }
    }).filter(Boolean);
    var ch = spec.chart && typeof spec.chart === "object" ? spec.chart : null, chSeries = [];
    if (ch) {
      arr(ch.series).forEach(function (s) { try { chSeries.push({ name: str(s.name || s.label, 60), f: compile(s.formula) }); } catch (e) { errs.push("Chart: " + e.message); } });
      if (chSeries.length) { plot = h("div", "cui-calc-chart"); plot.appendChild(h("div", "cui-plot")); plot.appendChild(h("div", "cui-tip")); }
    }
    function run() {
      var env = {}; for (var k in vals) env[k] = vals[k];
      out.innerHTML = "";
      outs.forEach(function (x, i) {
        var v; try { v = x.f(env); } catch (e) { v = NaN; }
        if (x.o.id) env[str(x.o.id).replace(/[^\w]/g, "_")] = v;
        var t = h("div", "cui-stat" + (i === 0 || x.o.primary ? " primary" : ""), '<small>' + md(str(x.o.label, 80)) + "</small><b>" + esc(isFinite(v) ? fmt(v, x.o, spec) : "—") + "</b>" + (x.o.note ? "<span>" + md(str(x.o.note, 200)) + "</span>" : ""));
        out.appendChild(t);
      });
      if (plot) {
        var n0 = 0, n1;
        try { n0 = Math.round(compile(str(ch.from == null ? 0 : ch.from))(env)); n1 = Math.round(compile(str(ch.to == null ? 10 : ch.to))(env)); } catch (e) { n1 = 10; }
        n1 = Math.max(n0 + 1, Math.min(n0 + 600, n1));
        var x = [], series = chSeries.map(function (s, k) { return { name: s.name, data: [], color: PALETTE[k % PALETTE.length] }; });
        for (var i = n0; i <= n1; i++) {
          var e2 = Object.assign({}, env, { i: i, n: i, t: i });
          x.push((ch.x_prefix ? str(ch.x_prefix, 12) + " " : "") + i);
          chSeries.forEach(function (s, k) { var v; try { v = s.f(e2); } catch (er) { v = NaN; } series[k].data.push(v); });
        }
        drawChart(plot, { kind: ch.kind || "line", format: ch.format || (outputs[0] || {}).format, currency: spec.currency, title: spec.title }, { x: x, series: series });
      }
    }
    el.append(form, out);
    if (plot) el.appendChild(plot);
    if (errs.length) el.appendChild(h("div", "cui-note warn", esc("Some results can't be worked out: " + errs.join("; "))));
    if (spec.note) el.appendChild(h("div", "cui-note", md(str(spec.note, 400))));
    ctx.after(run);
    return el;
  };

  /* buttons (quick replies) --------------------------------------------- */
  TYPES.buttons = function (spec, ctx) {
    var el = card(spec, "buttons"), chosen = ctx.state.get(null);
    if (spec.prompt || spec.question) el.insertBefore(h("div", "cui-sub", md(str(spec.prompt || spec.question, 300))), el.firstChild ? el.firstChild.nextSibling : null);
    var row = h("div", "cui-chips");
    arr(spec.options || spec.buttons || spec.choices).slice(0, 8).forEach(function (o, i) {
      var label = typeof o === "object" ? str(o.label || o.text, 80) : str(o, 80), msg = typeof o === "object" ? str(o.send || o.message || o.label, 2000) : label;
      var b = h("button", "cui-chip" + (chosen === i ? " on" : ""), esc(label));
      if (chosen != null) b.disabled = true;
      b.onclick = function () {
        if (chosen != null) return;
        if (send(msg, el)) { chosen = i; ctx.state.set(i); [].forEach.call(row.children, function (c, k) { c.disabled = true; c.classList.toggle("on", k === i); }); }
      };
      row.appendChild(b);
    });
    el.appendChild(row);
    return el;
  };

  /* form ----------------------------------------------------------------- */
  TYPES.form = function (spec, ctx) {
    var el = card(spec, "form"), saved = ctx.state.get({ v: {}, sent: false }), fields = arr(spec.fields).slice(0, 20);
    var f = h("form", "cui-form");
    fields.forEach(function (fd, i) {
      var id = str(fd.id || fd.name || "f" + i), kind = fd.kind || fd.type || (fd.options ? "select" : "text"), v = saved.v[id] != null ? saved.v[id] : fd.value != null ? fd.value : "";
      var lab = '<span class="cui-lab">' + md(str(fd.label || id, 100)) + (fd.required ? ' <i class="req">*</i>' : "") + "</span>", inner;
      var common = ' name="' + esc(id) + '"' + (fd.required ? " required" : "") + (fd.placeholder ? ' placeholder="' + esc(str(fd.placeholder, 120)) + '"' : "");
      if (kind === "textarea" || kind === "long") inner = "<textarea rows=\"3\"" + common + ">" + esc(v) + "</textarea>";
      else if (kind === "select") inner = "<select" + common + ">" + (fd.placeholder ? '<option value="">' + esc(fd.placeholder) + "</option>" : "") + arr(fd.options).slice(0, 40).map(function (o) { var ov = typeof o === "object" ? o.value || o.label : o; return '<option value="' + esc(ov) + '"' + (str(ov) === str(v) ? " selected" : "") + ">" + esc(typeof o === "object" ? o.label || o.value : o) + "</option>"; }).join("") + "</select>";
      else if (kind === "radio" || kind === "choice") inner = '<div class="cui-radios">' + arr(fd.options).slice(0, 12).map(function (o) { var ov = typeof o === "object" ? o.value || o.label : o; return '<label><input type="radio" name="' + esc(id) + '" value="' + esc(ov) + '"' + (str(ov) === str(v) ? " checked" : "") + "><span>" + esc(typeof o === "object" ? o.label || o.value : o) + "</span></label>"; }).join("") + "</div>";
      else if (kind === "checkbox" || kind === "multi") inner = '<div class="cui-radios">' + arr(fd.options || [fd.label]).slice(0, 12).map(function (o) { var ov = typeof o === "object" ? o.value || o.label : o; return '<label><input type="checkbox" name="' + esc(id) + '" value="' + esc(ov) + '"' + (arr(v).indexOf(ov) >= 0 ? " checked" : "") + "><span>" + esc(typeof o === "object" ? o.label || o.value : o) + "</span></label>"; }).join("") + "</div>";
      else inner = '<input type="' + ({ number: "number", date: "date", time: "time", email: "email", url: "url" }[kind] || "text") + '" value="' + esc(v) + '"' + common + (kind === "number" ? ' step="any"' : "") + ">";
      var row = h("label", "cui-field" + (kind === "textarea" || kind === "long" ? " wide" : ""), lab + inner);
      row.dataset.id = id; row.dataset.label = str(fd.label || id, 100);
      f.appendChild(row);
    });
    var act = h("div", "cui-actions"), btn = h("button", "cui-btn", esc(str(spec.submit || "Send", 40)));
    btn.type = "submit";
    act.appendChild(btn);
    f.appendChild(act);
    function values() {
      var out = {};
      [].forEach.call(f.querySelectorAll(".cui-field"), function (row) {
        var id = row.dataset.id, ins = row.querySelectorAll("input,select,textarea"), v;
        if (ins.length && (ins[0].type === "checkbox")) v = [].filter.call(ins, function (x) { return x.checked; }).map(function (x) { return x.value; });
        else if (ins.length && ins[0].type === "radio") { var c = [].filter.call(ins, function (x) { return x.checked; })[0]; v = c ? c.value : ""; }
        else v = ins[0] ? ins[0].value : "";
        out[id] = v;
      });
      return out;
    }
    function lock() { [].forEach.call(f.elements, function (x) { x.disabled = true; }); btn.textContent = "Sent"; }
    f.oninput = function () { if (!saved.sent) { saved.v = values(); ctx.state.set(saved); } };
    f.onsubmit = function (e) {
      e.preventDefault();
      if (saved.sent) return;
      var v = values(), lines = [];
      [].forEach.call(f.querySelectorAll(".cui-field"), function (row) {
        var x = v[row.dataset.id];
        lines.push("- " + row.dataset.label + ": " + (Array.isArray(x) ? (x.join(", ") || "none") : (str(x).trim() || "—")));
      });
      var text = (spec.title ? str(spec.title, 120) + "\n" : "Here are my answers:\n") + lines.join("\n");
      if (send(text, el)) { saved = { v: v, sent: true }; ctx.state.set(saved); lock(); }
    };
    el.appendChild(f);
    if (saved.sent) lock();
    return el;
  };

  /* checklist ------------------------------------------------------------ */
  TYPES.checklist = function (spec, ctx) {
    var el = card(spec, "checklist"), items = arr(spec.items).slice(0, 60).map(function (x) { return typeof x === "object" ? x : { text: x }; });
    var st = ctx.state.get(items.map(function (x) { return !!x.done; })), bar = h("div", "cui-progress", "<i></i><span></span>"), list = h("div", "cui-check-list");
    items.forEach(function (it, i) {
      var row = h("label", "cui-check" + (st[i] ? " done" : ""), '<input type="checkbox"' + (st[i] ? " checked" : "") + "><span>" + md(str(it.text || it.title, 400)) + (it.note ? "<small>" + md(str(it.note, 300)) + "</small>" : "") + "</span>");
      row.firstChild.onchange = function () { st[i] = row.firstChild.checked; row.classList.toggle("done", st[i]); ctx.state.set(st); prog(); };
      list.appendChild(row);
    });
    function prog() { var d = st.filter(Boolean).length; bar.firstChild.style.width = (items.length ? d / items.length * 100 : 0) + "%"; bar.lastChild.textContent = d + " of " + items.length + " done"; }
    el.append(bar, list);
    prog();
    return el;
  };

  /* schedule: a timetable / study plan / habit tracker the user ticks off ---
     {"type":"schedule","title":"Exam week","days":[{"day":"Monday","date":"2 Dec",
       "items":[{"time":"09:00","text":"Algebra revision","duration":"1h","note":"Chapter 4"}]}]}
     Progress is saved per chat, so it is still there next time the chat opens. */
  TYPES.schedule = function (spec, ctx) {
    var el = card(spec, "sched");
    var days = arr(spec.days || spec.sections || spec.weeks).slice(0, 31).map(function (d, i) {
      if (typeof d === "string") d = { day: d, items: [] };
      return { day: str(d.day || d.title || d.label || d.name || "Day " + (i + 1), 60), date: str(d.date, 40),
        items: arr(d.items || d.slots || d.tasks || d.sessions).slice(0, 40).map(function (x) { return typeof x === "object" ? x : { text: x }; }) };
    });
    if (!days.length && arr(spec.items).length) days = [{ day: "", date: "", items: arr(spec.items).map(function (x) { return typeof x === "object" ? x : { text: x }; }) }];
    var flat = [];
    days.forEach(function (d) { d.items.forEach(function (it) { flat.push(it); }); });
    var st = ctx.state.get(flat.map(function (x) { return !!x.done; }));
    if (!Array.isArray(st) || st.length !== flat.length) st = flat.map(function (x) { return !!x.done; });
    var bar = h("div", "cui-progress", "<i></i><span></span>"), wrap = h("div", "cui-sched-days"), counters = [];
    var n = 0;
    days.forEach(function (d) {
      var sec = h("section", "cui-sched-day"), head = h("div", "cui-sched-head",
        "<b>" + md(d.day) + "</b>" + (d.date ? "<small>" + esc(d.date) + "</small>" : "") + '<span class="cui-sched-count"></span>');
      var start = n, list = h("div", "cui-check-list");
      d.items.forEach(function (it) {
        var i = n++;
        var meta = [it.time || it.start, it.duration || it.length].filter(Boolean).map(function (x) { return esc(str(x, 30)); }).join(" · ");
        var row = h("label", "cui-check cui-sched-row" + (st[i] ? " done" : ""), '<input type="checkbox"' + (st[i] ? " checked" : "") + ">" +
          (meta ? '<span class="cui-sched-time">' + meta + "</span>" : "") +
          "<span>" + md(str(it.text || it.title || it.task || it.subject, 300)) + (it.note || it.detail ? "<small>" + md(str(it.note || it.detail, 300)) + "</small>" : "") + "</span>");
        row.firstChild.onchange = function () { st[i] = row.firstChild.checked; row.classList.toggle("done", st[i]); ctx.state.set(st); prog(); };
        list.appendChild(row);
      });
      counters.push({ el: head.querySelector(".cui-sched-count"), from: start, to: n, sec: sec });
      if (d.day || d.date) sec.appendChild(head);
      sec.appendChild(list);
      wrap.appendChild(sec);
    });
    function prog() {
      var d = st.filter(Boolean).length;
      bar.firstChild.style.width = (flat.length ? d / flat.length * 100 : 0) + "%";
      bar.lastChild.textContent = d + " of " + flat.length + " done" + (flat.length && d === flat.length ? " · all finished" : "");
      counters.forEach(function (c) {
        var k = 0; for (var j = c.from; j < c.to; j++) if (st[j]) k++;
        c.el.textContent = k + "/" + (c.to - c.from);
        c.sec.classList.toggle("complete", c.to > c.from && k === c.to - c.from);
      });
    }
    el.append(bar, wrap);
    prog();
    return el;
  };
  TYPES.timetable = TYPES.schedule; TYPES.tracker = TYPES.schedule; TYPES.planner = TYPES.schedule;

  /* stats ---------------------------------------------------------------- */
  TYPES.stats = function (spec) {
    var el = card(spec, "stats"), g = h("div", "cui-stat-grid");
    arr(spec.items || spec.stats).slice(0, 8).forEach(function (s) {
      var tr = s.trend || (typeof s.delta === "string" ? (/^\s*[-−]/.test(s.delta) ? "down" : /^\s*\+/.test(s.delta) ? "up" : "") : typeof s.delta === "number" ? (s.delta < 0 ? "down" : "up") : "");
      var good = s.good === false ? tr === "up" ? "bad" : "good" : tr === "down" ? "bad" : "good";
      g.appendChild(h("div", "cui-stat", "<small>" + md(str(s.label, 80)) + "</small><b>" + esc(typeof s.value === "number" ? fmt(s.value, s, spec) : str(s.value, 40)) + "</b>" +
        (s.delta != null ? '<em class="' + (tr ? good : "") + '">' + (tr === "up" ? "▲ " : tr === "down" ? "▼ " : "") + esc(str(s.delta, 30)) + "</em>" : "") + (s.note ? "<span>" + md(str(s.note, 160)) + "</span>" : "")));
    });
    el.appendChild(g);
    return el;
  };

  /* timeline ------------------------------------------------------------- */
  TYPES.timeline = function (spec) {
    var el = card(spec, "timeline"), list = h("ol", "cui-tl");
    arr(spec.items || spec.events).slice(0, 40).forEach(function (it) {
      if (typeof it === "string") it = { title: it };
      list.appendChild(h("li", "", '<div class="cui-tl-time">' + esc(str(it.time || it.date || it.when, 40)) + "</div><div><b>" + md(str(it.title || it.label, 160)) + "</b>" + (it.body || it.detail ? "<p>" + md(str(it.body || it.detail, 800)) + "</p>" : "") + "</div>"));
    });
    el.appendChild(list);
    return el;
  };

  /* callout -------------------------------------------------------------- */
  TYPES.callout = function (spec) {
    var tone = { tip: "tip", success: "ok", ok: "ok", warning: "warn", warn: "warn", danger: "warn", error: "warn" }[spec.tone || spec.kind] || "info";
    var el = h("div", "cui cui-callout " + tone);
    el.innerHTML = '<div class="cui-ico"></div><div>' + (spec.title ? "<b>" + md(str(spec.title, 160)) + "</b>" : "") + "<p>" + md(str(spec.body || spec.text, 1500)) + "</p></div>";
    return el;
  };

  /* gallery -------------------------------------------------------------- */
  function safeSrc(u) {
    u = str(u, 4000).trim();
    if (/^https:\/\//i.test(u) || /^\/(api|hud)\//.test(u) || /^data:image\/(png|jpe?g|gif|webp);base64,/i.test(u)) return u;
    return "";
  }
  TYPES.gallery = function (spec) {
    var el = card(spec, "gallery"), g = h("div", "cui-gal");
    arr(spec.items || spec.images).slice(0, 12).forEach(function (it) {
      if (typeof it === "string") it = { src: it };
      var src = safeSrc(it.src || it.url);
      if (!src) return;
      if (src.charAt(0) === "/" && window.CANTO_API) src = window.CANTO_API + src;
      var fig = h("figure", "", '<img loading="lazy" alt="' + esc(str(it.alt || it.caption, 200)) + '" src="' + esc(src) + '">' + (it.caption ? "<figcaption>" + md(str(it.caption, 200)) + "</figcaption>" : ""));
      fig.firstChild.onerror = function () { fig.remove(); if (!g.children.length) el.remove(); };
      fig.firstChild.onclick = function () { window.open(src, "_blank", "noopener"); };
      g.appendChild(fig);
    });
    el.appendChild(g);
    return el;
  };

  /* widget: a custom mini-app in a locked-down iframe ------------------- */
  var frames = new Map();
  window.addEventListener("message", function (e) {
    var w = frames.get(e.source);
    if (!w || !e.data || typeof e.data !== "object") return;
    if (e.data.cui === "h") w.frame.style.height = Math.max(60, Math.min(900, num(e.data.h, 200))) + "px";
    else if (e.data.cui === "send" && typeof e.data.text === "string") {
      var now = Date.now();
      if (!w.touched || now - w.last < 2500) return;     // only after the user used the widget; no floods
      w.last = now;
      send(e.data.text.slice(0, 4000), w.el);
    }
  });
  function themeVars() {
    var cs = getComputedStyle(document.documentElement), out = "";
    ["--paper", "--paper-2", "--paper-3", "--card", "--ink", "--ink-2", "--muted", "--faint", "--line", "--line-2", "--iris", "--iris-soft", "--mint", "--amber", "--coral", "--danger", "--sans", "--mono"].forEach(function (k) {
      var v = cs.getPropertyValue(k).trim(); if (v) out += k + ":" + v + ";";
    });
    return out;
  }
  TYPES.widget = function (spec, ctx) {
    var el = card(spec, "widget"), html = str(spec.html || spec.code, 200000);
    if (!html.trim()) return el;
    if (ctx.live) { el.appendChild(h("div", "cui-skel-box")); return el; }
    var dark = document.documentElement.getAttribute("data-theme") === "dark";
    var doc = '<!doctype html><html data-theme="' + (dark ? "dark" : "light") + '"><head><meta charset="utf-8">' +
      "<meta http-equiv=\"Content-Security-Policy\" content=\"default-src 'none'; script-src 'unsafe-inline'; style-src 'unsafe-inline'; img-src data: blob:; font-src data:; media-src data: blob:\">" +
      '<meta name="viewport" content="width=device-width,initial-scale=1"><style>:root{' + themeVars() + "color-scheme:" + (dark ? "dark" : "light") + "}" +
      "html,body{margin:0;background:transparent;}body{display:flow-root;color:var(--ink);font:14px/1.5 var(--sans,system-ui)}*{box-sizing:border-box}" +
      "button{font:inherit;cursor:pointer;border:1px solid var(--line-2);background:var(--card);color:var(--ink);border-radius:9px;padding:6px 12px}button:hover{background:var(--paper-2)}" +
      "input,select,textarea{font:inherit;color:var(--ink);background:var(--card);border:1px solid var(--line-2);border-radius:9px;padding:6px 9px}input[type=range]{accent-color:var(--iris);padding:0}" +
      "</style></head><body>" + html +
      "<script>(function(){var P=parent;function s(){P.postMessage({cui:'h',h:Math.ceil(document.body.getBoundingClientRect().height)+2},'*')}" +
      "window.canto={send:function(t){P.postMessage({cui:'send',text:String(t)},'*')}};" +
      "try{new ResizeObserver(s).observe(document.body)}catch(e){};addEventListener('load',s);setTimeout(s,50);setTimeout(s,600)})()<\/script></body></html>";
    var fr = document.createElement("iframe");
    fr.className = "cui-frame";
    fr.setAttribute("sandbox", "allow-scripts");
    fr.setAttribute("referrerpolicy", "no-referrer");
    fr.setAttribute("title", str(spec.title || "Interactive widget", 120));
    fr.style.height = Math.max(80, Math.min(900, num(spec.height, 260))) + "px";
    fr.srcdoc = doc;
    el.appendChild(fr);
    var rec = { frame: fr, el: el, touched: false, last: 0 };
    ctx.after(function () { if (fr.contentWindow) frames.set(fr.contentWindow, rec); });
    // the user clicked into the widget: focus moves to the iframe
    window.addEventListener("blur", function () { setTimeout(function () { if (document.activeElement === fr) rec.touched = true; }, 0); });
    el.appendChild(h("div", "cui-note", "Custom tool made for this answer · runs offline in a sandbox"));
    return el;
  };

  /* aliases a model may reach for */
  TYPES.comparison = TYPES.compare; TYPES.cards = TYPES.compare;
  TYPES.stepper = TYPES.steps; TYPES.walkthrough = TYPES.steps;
  TYPES.calc = TYPES.calculator; TYPES.choices = TYPES.buttons; TYPES["quick_replies"] = TYPES.buttons;
  TYPES.todo = TYPES.checklist; TYPES.metrics = TYPES.stats; TYPES.kpis = TYPES.stats;
  TYPES.note = TYPES.callout; TYPES.images = TYPES.gallery; TYPES.html = TYPES.widget; TYPES.app = TYPES.widget; TYPES.tool = TYPES.widget;

  /* ═══ hydration ════════════════════════════════════════════════════ */
  var LABEL = { chart: "chart", compare: "comparison", steps: "walkthrough", quiz: "quiz", calculator: "calculator", buttons: "options", form: "form", checklist: "checklist", schedule: "timetable", timetable: "timetable", tracker: "tracker", planner: "planner", stats: "numbers", timeline: "timeline", gallery: "images", widget: "interactive tool" };

  function skeleton(code) {
    var m = /"type"\s*:\s*"([\w-]+)"/.exec(code || ""), t = m ? m[1].toLowerCase() : "";
    var name = LABEL[t] || (TYPES[t] ? t : "interactive part");
    return h("div", "cui cui-skel", '<div class="cui-skel-line shimmer-text">Building the ' + esc(name) + "…</div><div class=\"cui-skel-box\"></div>");
  }
  function failed(code, why) {
    var el = h("div", "cui cui-failed");
    el.innerHTML = "<span>This interactive part couldn't be shown.</span><details><summary>Details</summary><small>" + esc(why) + "</small><pre>" + esc(str(code, 4000)) + "</pre></details>";
    return el;
  }
  function chatKey(slot) {
    var k = slot.closest("[data-cui-key]");
    var base = k ? k.getAttribute("data-cui-key") : (typeof api.keyBase === "function" ? api.keyBase() : location.pathname);
    return base + ":" + hash(slot.getAttribute("data-spec") || "");
  }
  function build(slot) {
    if (slot.__cui) return;
    slot.__cui = true;
    var code = slot.getAttribute("data-spec") || "";
    var live = !!slot.closest(".caret,[data-cui-live]") || slot.getAttribute("data-open") === "1";
    if (live) { slot.appendChild(skeleton(code)); return; }
    var specs;
    try { specs = parse(code); } catch (e) { slot.appendChild(failed(code, "The block isn't valid JSON.")); return; }
    specs = arr(specs);
    var key = chatKey(slot), afters = [];
    specs.slice(0, 12).forEach(function (spec, i) {
      if (!spec || typeof spec !== "object") return;
      var t = str(spec.type || spec.component || "").toLowerCase().replace(/-/g, "_"), fn = TYPES[t];
      if (!fn) { slot.appendChild(failed(JSON.stringify(spec, null, 1), "Unknown part type “" + t + "”.")); return; }
      var k = key + ":" + i;
      var ctx = { live: false, after: function (f) { afters.push(f); }, state: { get: function (d) { return store.get(k, d); }, set: function (v) { store.set(k, v); } } };
      try { slot.appendChild(fn(spec, ctx)); } catch (e) { slot.appendChild(failed(JSON.stringify(spec, null, 1), e.message || String(e))); }
    });
    // run now (not on an animation frame: a hidden window never gets one, and
    // a reply can land while CantoWork is in the background)
    afters.forEach(function (f) { try { f(); } catch (e) { console.warn("[canto-ui]", e); } });
  }
  function hydrate(root) {
    if (!root) return;
    if (root.classList && root.classList.contains("cui-slot")) build(root);
    if (root.querySelectorAll) [].forEach.call(root.querySelectorAll(".cui-slot"), build);
  }

  /* markdown hooks: a renderer calls slot(code, closed) for a canto-ui fence */
  function slot(code, closed) {
    return '<div class="cui-slot" data-spec="' + esc(code) + '"' + (closed === false ? ' data-open="1"' : "") + "></div>";
  }
  function isLang(lang) { return !!LANGS[str(lang).toLowerCase()]; }

  /* plain-text version of a reply (copy button, notifications, voice) */
  function toText(src) {
    return str(src).replace(/```(canto-ui|cantoui|canto_ui)[^\n]*\n([\s\S]*?)(```|$)/gi, function (_, l, code) {
      var specs; try { specs = arr(parse(code)); } catch (e) { return ""; }
      return "\n" + specs.map(textOf).filter(Boolean).join("\n\n") + "\n";
    }).replace(/\n{3,}/g, "\n\n").trim();
  }
  function textOf(s) {
    if (!s || typeof s !== "object") return "";
    var t = str(s.type).toLowerCase(), out = s.title ? str(s.title) + "\n" : "";
    if (t === "chart") { var d = chartData(s); out += d.x.map(function (x, i) { return "- " + x + ": " + d.series.map(function (z) { return (d.series.length > 1 ? z.name + " " : "") + fmt(z.data[i], s); }).join(", "); }).join("\n"); }
    else if (t === "compare" || t === "comparison") out += arr(s.items).map(function (it) { return "- " + str(it.name) + (it.price ? " (" + it.price + ")" : "") + (it.summary ? ": " + it.summary : ""); }).join("\n");
    else if (t === "steps") out += arr(s.steps || s.items).map(function (x, i) { return (i + 1) + ". " + (typeof x === "string" ? x : str(x.title) + (x.body ? " — " + x.body : "")); }).join("\n");
    else if (t === "quiz") out += arr(s.questions).map(function (q, i) { return (i + 1) + ". " + str(q.q || q.question) + "\n" + arr(q.options).map(function (o) { return "   - " + o; }).join("\n"); }).join("\n");
    else if (t === "buttons") out += arr(s.options).map(function (o) { return "- " + (typeof o === "object" ? o.label : o); }).join("\n");
    else if (t === "schedule" || t === "timetable" || t === "tracker" || t === "planner") out += arr(s.days || s.sections).map(function (d) { d = typeof d === "object" ? d : { day: d }; return [d.day || d.title, d.date].filter(Boolean).join(" ") + "\n" + arr(d.items || d.slots).map(function (x) { return "- " + (typeof x === "string" ? x : [x.time, x.text || x.title || x.task].filter(Boolean).join(" ")); }).join("\n"); }).join("\n");
    else if (t === "checklist" || t === "timeline" || t === "stats") out += arr(s.items).map(function (x) { return "- " + (typeof x === "string" ? x : [x.time || x.date, x.label, x.title || x.text, x.value].filter(Boolean).join(": ")); }).join("\n");
    else if (t === "callout") out += str(s.body || s.text);
    else if (t === "form") out += arr(s.fields).map(function (f) { return "- " + str(f.label || f.id) + ":"; }).join("\n");
    return out.trim();
  }

  var api = { hydrate: hydrate, slot: slot, isLang: isLang, toText: toText, parse: parse, compile: compile, TYPES: TYPES, onSend: null, keyBase: null };
  window.CantoBlocks = api;

  function watch() {
    hydrate(document.body);
    new MutationObserver(function (muts) {
      for (var i = 0; i < muts.length; i++) {
        var add = muts[i].addedNodes;
        for (var j = 0; j < add.length; j++) if (add[j].nodeType === 1) hydrate(add[j]);
      }
    }).observe(document.body, { childList: true, subtree: true });
  }
  if (document.body) watch(); else document.addEventListener("DOMContentLoaded", watch);
})();
