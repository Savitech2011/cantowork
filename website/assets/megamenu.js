/* ═══════════════════════════════════════════════════════════════════════
   CantoWork website — hover mega-menu for the top nav.

   Desktop: hovering Product / Solutions / Resources opens one shared panel
   under the nav. Moving between them morphs the panel's size and position
   and slides the content across; leaving the nav closes it with the same
   slow ease. Click and keyboard work too (Enter/Space, Esc).
   Phones (≤900px): the same menus become accordions in the burger menu.

   Builds its own markup into `.nav .nav-links`, so every page with the
   standard nav gets it by loading this file + megamenu.css.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  var path = location.pathname;
  var isHome = /(^|\/)(index\.html)?$/.test(path);
  var H = function (h) { return h.charAt(0) === "#" && !isHome ? "index.html" + h : h; };

  var I = {
    spark: '<path d="m12 3-1.9 5.8a2 2 0 0 1-1.3 1.3L3 12l5.8 1.9a2 2 0 0 1 1.3 1.3L12 21l1.9-5.8a2 2 0 0 1 1.3-1.3L21 12l-5.8-1.9a2 2 0 0 1-1.3-1.3z"/>',
    book: '<path d="M4 19.5v-15A2.5 2.5 0 0 1 6.5 2H20v20H6.5a2.5 2.5 0 0 1 0-5H20"/><path d="M8 7h8M8 11h6"/>',
    palette: '<circle cx="13.5" cy="6.5" r="1"/><circle cx="17.5" cy="10.5" r="1"/><circle cx="8.5" cy="7.5" r="1"/><path d="M12 2C6.5 2 2 6.5 2 12s4.5 10 10 10c.9 0 1.6-.8 1.6-1.7 0-.4-.2-.8-.4-1.1-.3-.3-.4-.7-.4-1.1 0-.9.7-1.7 1.7-1.7h2c3 0 5.5-2.5 5.5-5.5C22 6 17.5 2 12 2z"/>',
    code: '<path d="m16 18 6-6-6-6M8 6l-6 6 6 6"/>',
    users: '<path d="M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2"/><circle cx="9" cy="7" r="4"/><path d="M22 21v-2a4 4 0 0 0-3-3.87M16 3.13a4 4 0 0 1 0 7.75"/>',
    puzzle: '<path d="M19.4 7.9c-.5.5-1.3.3-1.9 0a2.5 2.5 0 1 0 0 4.4c.6-.4 1.4-.6 1.9-.1L21 13.7a1 1 0 0 1 0 1.4l-2 2c-.5.5-.3 1.3 0 1.9a2.5 2.5 0 1 1-4.4 0c.4-.6.6-1.4.1-1.9l-2-2a1 1 0 0 0-1.4 0l-2 2c-.5.5-1.3.3-1.9 0a2.5 2.5 0 1 0 0 4.4"/><path d="M4.6 16.2c.5-.5 1.3-.3 1.9 0a2.5 2.5 0 1 0 0-4.4c-.6.4-1.4.6-1.9.1L3 10.3a1 1 0 0 1 0-1.4l2-2c.5-.5.3-1.3 0-1.9a2.5 2.5 0 1 1 4.4 0c-.4.6-.6 1.4-.1 1.9l2 2a1 1 0 0 0 1.4 0l2-2c.5-.5 1.3-.3 1.9 0a2.5 2.5 0 1 0 0-4.4"/>',
    zap: '<path d="M13 2 3 14h9l-1 8 10-12h-9l1-8z"/>',
    wand: '<path d="m15 4 5 5L9 20H4v-5z"/><path d="m13 6 5 5"/>',
    store: '<path d="M3 9 4.5 4h15L21 9M3 9v11h18V9M3 9h18M9 20v-6h6v6"/>',
    brush: '<path d="M9.06 11.9 17.1 3.9a2.1 2.1 0 0 1 3 3l-8 8"/><path d="M7 14c-1.7 0-3 1.3-3 3 0 1.3-1 2-2 2 1 1.5 2.7 2 4 2 2.2 0 4-1.8 4-4 0-1.7-1.3-3-3-3z"/>',
    briefcase: '<rect x="2" y="7" width="20" height="14" rx="2"/><path d="M16 21V5a2 2 0 0 0-2-2h-4a2 2 0 0 0-2 2v16"/>',
    terminal: '<path d="m4 17 6-6-6-6M12 19h8"/>',
    film: '<rect x="2" y="2" width="20" height="20" rx="2.5"/><path d="M7 2v20M17 2v20M2 12h20"/>',
    cap: '<path d="M22 10 12 5 2 10l10 5 10-5z"/><path d="M6 12v5c3 2 9 2 12 0v-5"/>',
    download: '<path d="M12 3v12M7 10l5 5 5-5M5 21h14"/>',
    star: '<path d="m12 2 3.1 6.3 6.9 1-5 4.9 1.2 6.8L12 17.8 5.8 21l1.2-6.8-5-4.9 6.9-1z"/>',
    shield: '<path d="M12 3l8 3v6c0 4.5-3.4 8.3-8 9-4.6-.7-8-4.5-8-9V6z"/><path d="M9 12l2 2 4-4"/>',
    help: '<circle cx="12" cy="12" r="10"/><path d="M9.1 9a3 3 0 0 1 5.8 1c0 2-3 3-3 3M12 17h.01"/>',
    monitor: '<rect x="2" y="3" width="20" height="14" rx="2"/><path d="M8 21h8M12 17v4"/>',
    bug: '<path d="M8 2l1.9 1.9M16 2l-1.9 1.9M9 7.1V6a3 3 0 1 1 6 0v1.1"/><path d="M12 20c-3.3 0-6-2.7-6-6v-3a4 4 0 0 1 4-4h4a4 4 0 0 1 4 4v3c0 3.3-2.7 6-6 6zM12 20v-9M6.5 13H3M21 13h-3.5M6 17l-3 2M18 17l3 2M6 9 3 7M18 9l3-2"/>',
  };
  var ico = function (k) { return '<svg viewBox="0 0 24 24" aria-hidden="true">' + (I[k] || "") + "</svg>"; };
  var arrow = '<svg class="mm-go" viewBox="0 0 16 16" aria-hidden="true"><path d="M3 8h10M9 4l4 4-4 4"/></svg>';

  var MENUS = [
    {
      id: "product", label: "Product",
      cols: [
        { title: "Your employee", items: [
          { k: "users", c: "#7a5cff", t: "Meet Canto", d: "An AI employee that works shifts on your business", h: "#canto" },
          { k: "store", c: "#34d399", t: "Departments", d: "Sales, marketing, website, back office and review", h: "#departments" },
          { k: "spark", c: "#6b5cff", t: "CantoWork chat", d: "Ask for anything else. It already knows your business", h: "#how" },
          { k: "puzzle", c: "#4f8bff", t: "Plugins", d: "Work inside Gmail, Sheets, Slack and 1,600+ apps", h: "#plugins" },
        ] },
        { title: "Studios", items: [
          { k: "book", c: "#14b8a6", t: "Canto Notebook", d: "Study from your own sources, with practice exams", h: "study.html" },
          { k: "palette", c: "#c25cff", t: "Canto Design", d: "Promo videos, posts, ads and sites from a brief", h: "features.html#new" },
          { k: "code", c: "#0ea5e9", t: "CantoCode", d: "An autonomous coding agent with a real terminal", h: "features.html#films" },
          { k: "wand", c: "#ff7a45", t: "Creator mode", d: "It builds new tools into itself, with your OK", h: "features.html#new" },
        ] },
      ],
      feature: { fig: "layers", eyebrow: "Live demo", t: "Watch the real app work", d: "A task runs start to finish — steps, an approval and the file it made.", h: "#how", cta: "See it run" },
    },
    {
      id: "solutions", label: "Solutions",
      cols: [
        { title: "Made for", items: [
          { k: "store", c: "#34d399", t: "Small business", d: "Find clients, send proposals, book follow-ups", h: "#demo", aud: 0 },
          { k: "briefcase", c: "#14b8a6", t: "Cleaning services", d: "Win contracts with offices and clinics near you", h: "cleaning.html" },
          { k: "brush", c: "#c25cff", t: "Agencies", d: "Turn one brief into a whole campaign", h: "features.html#films" },
          { k: "briefcase", c: "#f5a524", t: "Freelancers", d: "A back office that answers clients for you", h: "features.html#films" },
        ] },
        { title: " ", items: [
          { k: "terminal", c: "#0ea5e9", t: "Developers", d: "From one sentence to an app on your phone", h: "features.html#films" },
          { k: "film", c: "#ff6b5e", t: "Creators", d: "Find the best 30 seconds and cut the Short", h: "features.html#films" },
          { k: "cap", c: "#14b8a6", t: "Students", d: "Revise from your notes, then sit a practice exam", h: "study.html" },
        ] },
      ],
      feature: { fig: "cubes", eyebrow: "Departments", t: "One employee, five jobs", d: "Sales, marketing, your website, the back office and a business review, each on the real screen.", h: "#departments", cta: "See the departments" },
    },
    {
      id: "resources", label: "Resources",
      cols: [
        { title: "Get going", items: [
          { k: "download", c: "#6b5cff", t: "Download", d: "Windows 10 & 11, and Apple silicon Macs", h: "download.html" },
          { k: "star", c: "#f5a524", t: "Changelog", d: "Every release, and what's coming next", h: "changelog.html" },
          { k: "shield", c: "#6b5cff", t: "Compare", d: "Chat assistant, browser agent or CantoWork?", h: "features.html#why" },
          { k: "monitor", c: "#64748b", t: "System requirements", d: "What your computer needs", h: "download.html#requirements" },
          { k: "puzzle", c: "#4f8bff", t: "All apps", d: "Search every app you can connect", h: "apps.html" },
          { k: "spark", c: "#7a5cff", t: "Skills and tools", d: "Everything it knows how to do", h: "skills.html" },
        ] },
        { title: "Help", items: [
          { k: "help", c: "#22b8d6", t: "FAQ", d: "Costs, your data, platforms and more", h: "#faq" },
          { k: "shield", c: "#34d399", t: "Privacy", d: "Your memory, chats and files stay on your PC", h: "privacy.html" },
          { k: "bug", c: "#ff6b5e", t: "Report an issue", d: "Tell us what broke or ask a question", h: "contact.html" },
        ] },
      ],
      feature: { fig: "plates", eyebrow: "Open source", t: "Free, and the code is yours to read", d: "Runs on your own AI key. Follow the work, report bugs or contribute on GitHub.", h: "https://github.com/Savitech2011/cantowork", cta: "View on GitHub" },
    },
  ];

  /* small isometric line figures for the feature cards (iso.js draws them) */
  function itemHtml(it, i) {
    var ext = /^https?:/.test(it.h);
    return '<a class="mm-item" style="--c:' + it.c + ";--i:" + i + '" href="' + H(it.h) + '"' +
      (ext ? ' target="_blank" rel="noopener"' : "") + (it.aud != null ? ' data-aud-pick="' + it.aud + '"' : "") + ">" +
      '<span class="mm-ico">' + ico(it.k) + "</span><span class=\"mm-txt\"><b>" + it.t + arrow + "</b><small>" + it.d + "</small></span></a>";
  }
  function sectionHtml(m) {
    var n = 0;
    var cols = m.cols.map(function (c) {
      return '<div class="mm-col"><p class="mm-h">' + c.title + "</p>" + c.items.map(function (it) { return itemHtml(it, n++); }).join("") + "</div>";
    }).join("");
    var f = m.feature;
    var feat = '<a class="mm-feature" href="' + H(f.h) + '" style="--i:' + n + '"><div class="mm-fig iso" data-iso="' + f.fig + '" data-iso-size="sm" aria-hidden="true"></div>' +
      '<span class="mm-eyebrow">' + f.eyebrow + "</span><b>" + f.t + "</b><small>" + f.d + '</small><span class="mm-cta">' + f.cta + arrow + "</span></a>";
    return '<div class="mm-sec" data-sec="' + m.id + '" role="menu" aria-label="' + m.label + '"><div class="mm-cols">' + cols + "</div>" + feat + "</div>";
  }
  var chev = '<svg class="mm-chev" viewBox="0 0 12 12" aria-hidden="true"><path d="M3 4.5 6 7.5l3-3"/></svg>';

  function build() {
    var nav = document.querySelector(".nav");
    var links = nav && nav.querySelector(".nav-links");
    if (!links || links.dataset.mega) return;
    links.dataset.mega = "1";
    var signin = links.querySelector(".nav-mobile-only");
    var html = '<span class="mm-hl" aria-hidden="true"></span>';
    MENUS.forEach(function (m) {
      html += '<button class="mm-trigger" type="button" data-mm="' + m.id + '" aria-expanded="false" aria-haspopup="true">' + m.label + chev + "</button>";
      // phone accordion copy
      html += '<div class="mm-acc" data-acc="' + m.id + '"><div class="mm-acc-in">' + m.cols.map(function (c) {
        return c.items.map(function (it) {
          var ext = /^https?:/.test(it.h);
          return '<a href="' + H(it.h) + '"' + (ext ? ' target="_blank" rel="noopener"' : "") + (it.aud != null ? ' data-aud-pick="' + it.aud + '"' : "") + ' style="--c:' + it.c + '"><span class="mm-ico">' + ico(it.k) + "</span>" + it.t + "</a>";
        }).join("");
      }).join("") + "</div></div>";
    });
    html += '<a class="mm-link" href="' + H("privacy.html") + '">Privacy</a><a class="mm-link" href="' + H("#faq") + '">FAQ</a>';
    links.innerHTML = html;
    if (signin) links.appendChild(signin);

    var panel = document.createElement("div");
    panel.className = "mm";
    panel.innerHTML = '<div class="mm-card"><div class="mm-stage">' + MENUS.map(sectionHtml).join("") + "</div></div>";
    nav.appendChild(panel);
    var scrim = document.createElement("div");
    scrim.className = "mm-scrim";
    document.body.appendChild(scrim);
    if (window.CantoIso) window.CantoIso.draw(panel);
    wire(nav, links, panel, scrim);
  }

  function wire(nav, links, panel, scrim) {
    var card = panel.querySelector(".mm-card");
    var stage = panel.querySelector(".mm-stage");
    var secs = {};
    panel.querySelectorAll(".mm-sec").forEach(function (s) { secs[s.dataset.sec] = s; });
    var triggers = Array.prototype.slice.call(links.querySelectorAll(".mm-trigger"));
    var hl = links.querySelector(".mm-hl");
    var order = MENUS.map(function (m) { return m.id; });
    var current = null, openT = 0, closeT = 0;
    var desktop = function () { return window.innerWidth > 900; };

    function moveHl(el) {
      if (!el) { hl.classList.remove("on"); return; }
      var r = el.getBoundingClientRect(), lr = links.getBoundingClientRect();
      hl.style.width = r.width + "px";
      hl.style.transform = "translateX(" + (r.left - lr.left) + "px)";
      hl.classList.add("on");
    }
    function place(id, instant) {
      var sec = secs[id], trig = links.querySelector('[data-mm="' + id + '"]');
      var w = sec.offsetWidth, h = sec.offsetHeight;
      var tr = trig.getBoundingClientRect(), nr = nav.getBoundingClientRect();
      // centred under its trigger, kept inside the page's content column
      var inner = (nav.querySelector(".nav-inner") || nav).getBoundingClientRect();
      var lo = Math.max(16, inner.left + 8), hi = Math.min(window.innerWidth - 16, inner.right - 8) - w;
      var x = tr.left + tr.width / 2 - w / 2;
      x = Math.max(lo, Math.min(x, Math.max(lo, hi)));
      if (instant) card.classList.add("mm-instant");
      card.style.width = w + "px";
      card.style.height = h + "px";
      card.style.transform = "translateX(" + (x - nr.left) + "px)";
      if (instant) { void card.offsetWidth; card.classList.remove("mm-instant"); }
    }
    function open(id) {
      clearTimeout(closeT);
      if (current === id) return;
      var prev = current;
      current = id;
      triggers.forEach(function (t) { t.setAttribute("aria-expanded", String(t.dataset.mm === id)); });
      var dir = prev ? (order.indexOf(id) > order.indexOf(prev) ? 1 : -1) : 0;
      Object.keys(secs).forEach(function (k) {
        var s = secs[k];
        s.classList.remove("on", "from-l", "from-r", "to-l", "to-r");
        if (k === id) { s.classList.add("on"); if (dir) s.classList.add(dir > 0 ? "from-r" : "from-l"); }
        else if (k === prev) s.classList.add(dir > 0 ? "to-l" : "to-r");
      });
      // restart the stagger only on a fresh open
      if (!prev) { panel.classList.remove("restagger"); void panel.offsetWidth; panel.classList.add("restagger"); }
      place(id, !prev);
      if (!prev) window._mmY = scrollY;
      panel.classList.add("open");
      nav.classList.add("mm-open");
      scrim.classList.add("on");
      moveHl(links.querySelector('[data-mm="' + id + '"]'));
    }
    function close() {
      clearTimeout(openT);
      if (!current) return;
      current = null;
      triggers.forEach(function (t) { t.setAttribute("aria-expanded", "false"); });
      panel.classList.remove("open");
      nav.classList.remove("mm-open");
      scrim.classList.remove("on");
      moveHl(null);
    }
    var soonClose = function () { clearTimeout(openT); clearTimeout(closeT); closeT = setTimeout(close, 260); };

    triggers.forEach(function (t) {
      t.addEventListener("pointerenter", function (e) {
        if (!desktop() || e.pointerType === "touch") return;
        clearTimeout(closeT); clearTimeout(openT);
        if (current) open(t.dataset.mm);
        else openT = setTimeout(function () { open(t.dataset.mm); }, 90);
      });
      t.addEventListener("click", function (e) {
        if (!desktop()) {      // phone: accordion
          e.preventDefault();
          var acc = links.querySelector('[data-acc="' + t.dataset.mm + '"]');
          var on = !acc.classList.contains("on");
          links.querySelectorAll(".mm-acc.on").forEach(function (a) { a.classList.remove("on"); });
          triggers.forEach(function (x) { x.setAttribute("aria-expanded", "false"); });
          if (on) { acc.classList.add("on"); t.setAttribute("aria-expanded", "true"); }
          return;
        }
        if (current === t.dataset.mm) close(); else open(t.dataset.mm);
      });
      t.addEventListener("keydown", function (e) {
        if (e.key === "ArrowDown" && desktop()) {
          e.preventDefault(); open(t.dataset.mm);
          var first = secs[t.dataset.mm].querySelector("a"); if (first) first.focus();
        }
      });
    });
    links.querySelectorAll(".mm-link").forEach(function (a) {
      a.addEventListener("pointerenter", function () { if (!desktop()) return; if (current) soonClose(); moveHl(a); });
    });
    links.addEventListener("pointerleave", function () { if (!desktop()) return; if (current) soonClose(); else moveHl(null); });
    links.addEventListener("pointerenter", function () { clearTimeout(closeT); });
    panel.addEventListener("pointerenter", function () { clearTimeout(closeT); });
    panel.addEventListener("pointerleave", soonClose);
    scrim.addEventListener("pointerenter", soonClose);
    scrim.addEventListener("click", close);
    document.addEventListener("keydown", function (e) {
      if (e.key === "Escape" && current) { var t = links.querySelector('[data-mm="' + current + '"]'); close(); if (t) t.focus(); }
    });
    panel.addEventListener("focusout", function (e) { if (!panel.contains(e.relatedTarget) && !links.contains(e.relatedTarget)) soonClose(); });
    addEventListener("resize", function () { if (current) place(current, true); if (!desktop()) close(); });
    addEventListener("scroll", function () { if (current && scrollY > 0 && Math.abs(scrollY - (window._mmY || 0)) > 120) close(); }, { passive: true });

    // following a link: close, and pick the right film for "Solutions" items
    nav.addEventListener("click", function (e) {
      var a = e.target.closest("a");
      if (!a) return;
      close();
      nav.classList.remove("open");
      var t = document.querySelector(".nav-toggle"); if (t) t.setAttribute("aria-expanded", "false");
      if (a.dataset.audPick != null && isHome) {
        var word = document.querySelectorAll(".aud-word")[+a.dataset.audPick];
        if (word) setTimeout(function () { word.click(); }, 350);
      }
    });
    window._mmY = scrollY;
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", build);
  else build();
})();
