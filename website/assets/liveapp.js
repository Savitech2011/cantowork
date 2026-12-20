/* ═══════════════════════════════════════════════════════════════════════
   CantoWork website — the live app window.
   Loads demo/index.html (the real app front-end + demo-driver.js) into a
   scaled iframe: desktop layout at 1440px wide on big screens, the app's own
   narrow layout on phones. Plays only while on screen and follows the site's
   light/dark theme.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  function init() {
    var box = document.querySelector("[data-live-app]");
    if (!box) return;
    var screen = box.querySelector(".la-screen");
    var frame = screen.querySelector("iframe");
    var dark = function () { return document.documentElement.getAttribute("data-theme") === "dark"; };
    var visible = false, loaded = false;

    function size() {
      var W = screen.clientWidth, H = screen.clientHeight;
      if (!W || !H) return;
      // desktop layout on wide screens; the app's own narrow layout on phones
      var vw = W >= 700 ? 1440 : W >= 480 ? 760 : 600;
      var s = W / vw;
      frame.style.width = vw + "px";
      frame.style.height = Math.round(H / s) + "px";
      frame.style.transform = "scale(" + s + ")";
    }
    function post(msg) {
      try { frame.contentWindow.postMessage(Object.assign({ type: "cw-demo" }, msg), "*"); } catch (e) { /* not ready */ }
    }
    size();
    addEventListener("resize", size);
    if ("ResizeObserver" in window) new ResizeObserver(size).observe(screen);

    frame.addEventListener("load", function () {
      loaded = true;
      frame.classList.add("ready");
      post({ dark: dark(), play: visible });
    });
    addEventListener("cw-theme", function () { post({ dark: dark() }); });

    var start = function () { if (!frame.getAttribute("src")) frame.setAttribute("src", frame.dataset.src + "?theme=" + (dark() ? "dark" : "light")); };
    if (!("IntersectionObserver" in window)) { start(); visible = true; return; }
    new IntersectionObserver(function (es) { if (es[0].isIntersecting) start(); }, { rootMargin: "600px 0px" }).observe(box);
    new IntersectionObserver(function (es) {
      visible = es[0].isIntersecting;
      if (loaded) post({ play: visible });
    }, { threshold: 0.25 }).observe(screen);
  }
  /* the tilt: a window leans back (up to 12°) and flattens as it scrolls
     into view, and leans a few degrees toward the pointer on hover */
  function tilt() {
    if (window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches) return;
    var els = Array.prototype.slice.call(document.querySelectorAll("[data-tilt]"));
    if (!els.length) return;
    var state = els.map(function () { return { hx: 0, hy: 0, s: 0 }; });
    function apply(el, st) {
      el.style.setProperty("--tx", (st.s * 12 + st.hy).toFixed(2) + "deg");
      el.style.setProperty("--ty", st.hx.toFixed(2) + "deg");
      el.style.setProperty("--ts", (1 - st.s * 0.04).toFixed(3));
    }
    var queued = false;
    function onScroll() {
      if (queued) return;
      queued = true;
      requestAnimationFrame(function () {
        queued = false;
        var vh = window.innerHeight;
        els.forEach(function (el, i) {
          var r = el.getBoundingClientRect();
          if (r.bottom < -200 || r.top > vh + 200) return;
          // 0 once the window's top is in the upper 45% of the screen, 1 when it is just entering
          var p = Math.min(1, Math.max(0, (r.top - vh * 0.45) / (vh * 0.55)));
          state[i].s = p;
          apply(el, state[i]);
        });
      });
    }
    els.forEach(function (el, i) {
      el.addEventListener("pointermove", function (e) {
        if (e.pointerType === "touch") return;
        var r = el.getBoundingClientRect();
        var x = (e.clientX - r.left) / r.width - 0.5, y = (e.clientY - r.top) / r.height - 0.5;
        state[i].hx = x * 5;      // degrees
        state[i].hy = -y * 4;
        apply(el, state[i]);
      });
      el.addEventListener("pointerleave", function () { state[i].hx = 0; state[i].hy = 0; apply(el, state[i]); });
    });
    addEventListener("scroll", onScroll, { passive: true });
    addEventListener("resize", onScroll);
    onScroll();
  }

  function boot() { init(); tilt(); }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", boot); else boot();
})();
