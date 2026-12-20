/* ═══════════════════════════════════════════════════════════════════════
   CantoWork — tool page bootstrap (load at the END of <head>, before body)
   • applies the app's light/dark setting (canto-ui.css reads data-theme)
   • when the page is embedded in the desktop app (iframe), routes window
     controls to the app instead of the native window and never lets an
     embedded page run the sign-in gate callbacks
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  var root = document.documentElement;
  var page = (location.pathname.split("/").pop() || "").replace(/\.html$/, "");
  var embedded = false;
  try { embedded = window.top !== window; } catch (e) { embedded = true; }

  function wantsDark() {
    var pref = "light";
    try { pref = localStorage.getItem("cw:theme") || "light"; } catch (e) { /* storage blocked */ }
    return pref === "dark" || (pref === "system" && window.matchMedia("(prefers-color-scheme: dark)").matches);
  }
  root.setAttribute("data-theme", wantsDark() ? "dark" : "light");
  root.setAttribute("data-cw-page", page);

  /* shared line icons + glass dropdown menus for native <select>s */
  if (!window.CantoIcon) document.write('<script src="canto-kit.js?v=4"><\/script>');
  if (embedded) root.setAttribute("data-cw-embed", "");

  window.addEventListener("message", function (e) {
    if (e.data && e.data.type === "cw:theme") root.setAttribute("data-theme", e.data.dark ? "dark" : "light");
  });

  /* empty states get a companion: Pixel thinking above the note */
  function crewEmptyStates() {
    var add = function () {
      if (!window.CantoCrew) return;
      document.querySelectorAll(".empty-note").forEach(function (n) {
        if (n.querySelector(".cw-empty-crew")) return;
        var m = document.createElement("div");
        m.className = "mascot cw-empty-crew";
        m.dataset.mascot = "pixel";
        m.dataset.pose = n.dataset.crewPose || "think";
        n.insertBefore(m, n.firstChild);
        window.CantoCrew.render(m);
      });
    };
    var start = function () {
      add();
      new MutationObserver(add).observe(document.body, { childList: true, subtree: true });
    };
    if (window.CantoCrew) return start();
    var s = document.createElement("script");
    s.src = "crew.js?v=2";
    s.onload = start;
    document.head.appendChild(s);
  }
  document.addEventListener("DOMContentLoaded", crewEmptyStates);

  /* header status pills: colour the dot from what the page says */
  function statusDots() {
    var tone = function (el) {
      var t = (el.textContent || "").toLowerCase();
      var bad = /offline|unreachable|fail|error|lost|unavailable|denied|not attached|not running|disconnected/.test(t);
      var pend = !bad && /loading|connecting|starting|scanning|retrying|…|\.\.\./.test(t);
      el.classList.toggle("off", bad);
      el.classList.toggle("pend", pend);
    };
    document.querySelectorAll(".sh-status").forEach(function (el) {
      tone(el);
      new MutationObserver(function () { tone(el); }).observe(el, { childList: true, characterData: true, subtree: true });
    });
  }
  document.addEventListener("DOMContentLoaded", statusDots);

  if (!embedded) return;
  // Window-level calls belong to the app shell, not to the native window
  // that happens to host it.
  var local = {
    close_self: function () { parent.postMessage({ type: "cw:close", page: page }, "*"); return Promise.resolve(true); },
    minimize: function () { return Promise.resolve(true); },
    quit: function () { return Promise.resolve(false); },
  };
  var api = new Proxy({}, {
    get: function (_, key) {
      if (local[key]) return local[key];
      return function () {
        var real = parent.pywebview && parent.pywebview.api;
        if (!real || typeof real[key] !== "function") return Promise.reject(new Error("bridge unavailable"));
        return real[key].apply(real, arguments);
      };
    },
  });
  try { Object.defineProperty(window, "pywebview", { value: { api: api }, writable: true, configurable: true }); } catch (e) { /* ignore */ }
})();
