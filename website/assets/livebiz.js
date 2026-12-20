/* ═══════════════════════════════════════════════════════════════════════
   CantoWork website — Meet Canto: the Business Builder demo footage.
   A recording of the real Business Builder (its built-in demo mode, a
   made-up business) running Canto's first shift. The "A day with Canto"
   timeline follows the footage:
     Morning → During the shift → Before anything goes out → End of the day
   Light and dark recordings follow the site theme; plays only while on
   screen and loops. Reduced motion: the screenshot and plain list stay.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  "use strict";
  function init() {
    var box = document.querySelector("[data-live-biz]");
    var day = document.querySelector("[data-shift-day]");
    if (!box) return;
    var video = box.querySelector("video");
    var steps = day ? Array.prototype.slice.call(day.querySelectorAll("li")) : [];
    var reduce = window.matchMedia && matchMedia("(prefers-reduced-motion: reduce)").matches;
    if (!video || reduce) return;

    // the second each step starts in the footage
    var marksFor = function (t) { return (video.getAttribute("data-marks-" + t) || video.getAttribute("data-marks") || "0").split(",").map(Number); };
    var marks = marksFor("light");
    var dark = function () { return document.documentElement.getAttribute("data-theme") === "dark"; };
    var visible = false, phase = -2, theme = null;

    function show(p) {
      if (p === phase || !day) return;
      phase = p;
      day.classList.add("live");
      steps.forEach(function (li, i) {
        li.classList.toggle("on", i === p);
        li.classList.toggle("done", i < p);
      });
      var li = steps[Math.max(0, p)];
      if (li) day.style.setProperty("--fill", p < 0 ? "0px" : (li.offsetTop + 11) + "px");
    }

    function source() {
      var t = dark() ? "dark" : "light";
      if (t === theme) return;
      var at = theme ? video.currentTime : 0;
      theme = t;
      marks = marksFor(t);
      video.poster = video.getAttribute("data-poster-" + t);
      video.src = video.getAttribute("data-src-" + t);
      video.addEventListener("loadedmetadata", function once() {
        video.removeEventListener("loadedmetadata", once);
        try { video.currentTime = at; } catch (e) { /* not seekable yet */ }
        if (visible) play();
      });
      video.load();
    }

    function play() { var p = video.play(); if (p && p.catch) p.catch(function () {}); }

    video.addEventListener("playing", function () { box.classList.add("playing"); });
    video.addEventListener("timeupdate", function () {
      var t = video.currentTime, p = 0;
      for (var i = 0; i < marks.length; i++) if (t >= marks[i]) p = i;
      show(p);
    });
    addEventListener("cw-theme", function () { if (theme) source(); });

    function watch(on) {
      visible = on;
      if (on) { if (!theme) source(); else play(); }
      else if (!video.paused) video.pause();
    }
    if (!("IntersectionObserver" in window)) { watch(true); return; }
    new IntersectionObserver(function (es) { watch(es[0].isIntersecting); }, { threshold: 0.25 }).observe(box);
  }
  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", init); else init();
})();
