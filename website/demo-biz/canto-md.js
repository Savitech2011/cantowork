/* ═══════════════════════════════════════════════════════════════════════
   CantoWork — shared markdown renderer for tool pages
   window.CantoMd.render(text)  → safe HTML (wrap it in an element with
                                   class "cw-md"; styles live in canto-ui.css)
   window.CantoMd.clean(text)   → the same text with model noise removed

   Free models leak things a reader should never see: <think> blocks (closed
   or cut off mid-thought), stray <lyrics>/<prompt> tags, "\n" literals,
   runs of blank lines and trailing whitespace. clean() strips those first,
   so every page that shows an agent's words looks the same and looks tidy.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  function esc(s) {
    return String(s == null ? "" : s).replace(/&/g, "&amp;").replace(/</g, "&lt;")
      .replace(/>/g, "&gt;").replace(/"/g, "&quot;");
  }

  function clean(src) {
    var t = String(src == null ? "" : src).replace(/\r\n?/g, "\n");
    t = t.replace(/<(think|thinking|thought|reasoning)>[\s\S]*?<\/\1>/gi, "");
    t = t.replace(/<(think|thinking|thought|reasoning)>[\s\S]*$/i, "");      // cut off mid-thought
    t = t.replace(/^[\s\S]*?<\/(think|thinking|thought|reasoning)>/i, "");   // opener was trimmed
    t = t.replace(/<\/?(lyrics|prompt|answer|final|response)>/gi, "");
    if (!/\n/.test(t) && /\\n/.test(t)) t = t.replace(/\\n/g, "\n");        // escaped newlines
    t = t.replace(/[ \t]+$/gm, "").replace(/\n{3,}/g, "\n\n");
    return t.trim();
  }

  function inline(s) {
    var codes = [];
    s = s.replace(/`([^`\n]+)`/g, function (_, c) { codes.push(esc(c)); return "\u0001" + (codes.length - 1) + "\u0001"; });
    s = esc(s);
    s = s.replace(/\[([^\]]+)\]\((https?:\/\/[^\s)]+)\)/g, '<a href="$2" target="_blank" rel="noopener">$1</a>');
    s = s.replace(/(^|[\s(])(https?:\/\/[^\s<)]+[^\s<).,;:!?'"])/g, '$1<a href="$2" target="_blank" rel="noopener">$2</a>');
    s = s.replace(/\*\*([^*]+)\*\*/g, "<strong>$1</strong>").replace(/__([^_]+)__/g, "<strong>$1</strong>");
    s = s.replace(/(^|[^*\w])\*([^*\n]+)\*(?!\w)/g, "$1<em>$2</em>").replace(/(^|[^_\w])_([^_\n]+)_(?!\w)/g, "$1<em>$2</em>");
    s = s.replace(/~~([^~]+)~~/g, "<del>$1</del>");
    return s.replace(/\u0001(\d+)\u0001/g, function (_, i) { return "<code>" + codes[+i] + "</code>"; });
  }

  function render(src) {
    var blocks = [];
    var text = clean(src).replace(/```([\w+#.-]*)[^\n]*\n([\s\S]*?)(```|$)/g, function (_, lang, code, end) {
      if (window.CantoBlocks && CantoBlocks.isLang(lang)) blocks.push({ ui: CantoBlocks.slot(code.replace(/\n$/, ""), !!end) });
      else blocks.push(code.replace(/\n$/, ""));
      return "\n\u0000" + (blocks.length - 1) + "\u0000\n";
    });
    var lines = text.split("\n"), out = [], para = [], list = null, quote = [];
    function flushPara() { if (para.length) { out.push("<p>" + para.map(inline).join("<br>") + "</p>"); para = []; } }
    function flushList() {
      if (!list) return;
      out.push("<" + list.type + ">" + list.items.map(function (i) { return "<li>" + inline(i) + "</li>"; }).join("") + "</" + list.type + ">");
      list = null;
    }
    function flushQuote() { if (quote.length) { out.push("<blockquote>" + quote.map(inline).join("<br>") + "</blockquote>"); quote = []; } }
    function flushAll() { flushPara(); flushList(); flushQuote(); }

    for (var i = 0; i < lines.length; i++) {
      var line = lines[i], m;
      if ((m = line.match(/^\u0000(\d+)\u0000$/))) { flushAll(); var bk = blocks[+m[1]]; out.push(bk && bk.ui ? bk.ui : "<pre><code>" + esc(bk) + "</code></pre>"); continue; }
      if (!line.trim()) { flushAll(); continue; }
      if ((m = line.match(/^\s*(#{1,6})\s+(.*?)\s*#*\s*$/))) {
        flushAll();
        var lvl = Math.min(m[1].length, 4);
        out.push("<h" + lvl + ">" + inline(m[2]) + "</h" + lvl + ">");
        continue;
      }
      if (/^\s*([-*_])(\s*\1){2,}\s*$/.test(line)) { flushAll(); out.push("<hr>"); continue; }
      if ((m = line.match(/^\s*>\s?(.*)$/))) { flushPara(); flushList(); quote.push(m[1]); continue; }
      if (/^\s*\|.*\|\s*$/.test(line) && /^\s*\|?[\s:-]+\|[\s|:-]*$/.test(lines[i + 1] || "")) {
        flushAll();
        var cells = function (l) { return l.trim().replace(/^\||\|$/g, "").split("|").map(function (c) { return c.trim(); }); };
        var head = cells(line), rows = [];
        i++;
        while (i + 1 < lines.length && /^\s*\|.*\|\s*$/.test(lines[i + 1])) rows.push(cells(lines[++i]));
        out.push("<div class=\"cw-md-table\"><table><thead><tr>" + head.map(function (c) { return "<th>" + inline(c) + "</th>"; }).join("") +
          "</tr></thead><tbody>" + rows.map(function (r) { return "<tr>" + r.map(function (c) { return "<td>" + inline(c) + "</td>"; }).join("") + "</tr>"; }).join("") +
          "</tbody></table></div>");
        continue;
      }
      if ((m = line.match(/^\s*[-*+•]\s+(.*)$/)) || (m = line.match(/^\s*\d+[.)]\s+(.*)$/))) {
        var type = /^\s*\d/.test(line) ? "ol" : "ul";
        flushPara(); flushQuote();
        if (list && list.type !== type) flushList();
        if (!list) list = { type: type, items: [] };
        list.items.push(m[1]);
        continue;
      }
      if (list && /^\s{2,}\S/.test(line)) { list.items[list.items.length - 1] += " " + line.trim(); continue; }
      flushList(); flushQuote();
      para.push(line);
    }
    flushAll();
    return out.join("");
  }

  window.CantoMd = { render: render, clean: clean, esc: esc };
})();
