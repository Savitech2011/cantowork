/* CantoWork website — light / dark theme.
   Loaded in <head> on every page so the right theme paints first (no flash).
   Choice is remembered per browser; until the visitor picks, the site follows
   the system setting. Adds a sun / moon switch to the nav (or a floating one
   on pages without a nav). */
(function () {
  "use strict";
  var KEY = "cw-theme";
  var root = document.documentElement;
  function saved() { try { var v = localStorage.getItem(KEY); return v === "light" || v === "dark" ? v : ""; } catch (e) { return ""; } }
  var mq = window.matchMedia ? matchMedia("(prefers-color-scheme: dark)") : null;
  function current() { return saved() || (mq && mq.matches ? "dark" : "light"); }
  function apply(t) {
    root.dataset.theme = t;
    root.style.colorScheme = t;
    var meta = document.querySelector('meta[name="theme-color"]');
    if (meta) meta.setAttribute("content", t === "dark" ? "#0f1014" : "#fbfaf7");
    document.querySelectorAll(".theme-switch button").forEach(function (b) { b.setAttribute("aria-pressed", String(b.dataset.t === t)); });
    try { window.dispatchEvent(new CustomEvent("cw-theme", { detail: t })); } catch (e) { /* old browser */ }
  }
  apply(current());
  if (mq && mq.addEventListener) mq.addEventListener("change", function () { if (!saved()) apply(current()); });

  var SUN = '<svg viewBox="0 0 24 24" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.9 4.9l1.4 1.4M17.7 17.7l1.4 1.4M2 12h2M20 12h2M4.9 19.1l1.4-1.4M17.7 6.3l1.4-1.4"/></svg>';
  var MOON = '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M21 12.8A9 9 0 1 1 11.2 3a7 7 0 0 0 9.8 9.8z"/></svg>';
  function make() {
    var el = document.createElement("div");
    el.className = "theme-switch";
    el.setAttribute("role", "group");
    el.setAttribute("aria-label", "Colour theme");
    el.innerHTML = '<button type="button" data-t="light" title="Light mode" aria-label="Light mode">' + SUN + '</button>' +
                   '<button type="button" data-t="dark" title="Dark mode" aria-label="Dark mode">' + MOON + '</button>';
    el.addEventListener("click", function (e) {
      var b = e.target.closest("button"); if (!b) return;
      try { localStorage.setItem(KEY, b.dataset.t); } catch (err) { /* storage blocked: still switch for this visit */ }
      apply(b.dataset.t);
    });
    return el;
  }
  function mount() {
    if (document.querySelector(".theme-switch")) return;
    var cta = document.querySelector(".nav-cta");
    if (cta) {
      cta.insertBefore(make(), cta.firstChild);
      // phones: the bar is full, so the switch also lives in the menu
      var menu = document.querySelector(".nav-links");
      if (menu) { var m = make(); m.classList.add("in-menu"); menu.appendChild(m); }
    } else { var f = make(); f.classList.add("floating"); document.body.appendChild(f); }
    apply(current());
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", mount); else mount();
})();
