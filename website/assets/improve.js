/* CantoWork: "Mind helping us improve?" on signin.html after a download or a GitHub visit.
   Same code as site.js wireImprove(); signin.html does not load site.js. */
(() => {
  "use strict";
  const $ = (s, r = document) => r.querySelector(s);
  function signedIn() {
    try { return !!localStorage.getItem("cw-auth"); } catch { return false; }
  }
  function wireImprove() {
    const from = new URLSearchParams(location.search).get("from");
    if (!document.body.classList.contains("auth")) return;          // signin.html only
    if ((from !== "download" && from !== "github") || signedIn()) return;
    const later = from === "download" ? "download.html?started=1" : "index.html";
    const box = document.createElement("div");
    box.className = "improve-scrim";
    box.innerHTML = `<div class="improve-modal" role="dialog" aria-modal="true" aria-labelledby="improve-title">
      <span class="improve-badge"><i></i>${from === "download" ? "Your download has started" : "Thanks for checking out the code"}</span>
      <h2 id="improve-title">Mind helping us improve?</h2>
      <p>CantoWork is free and open source, and you don't need an account to use it. A free account tells us who's using it, so we know what to build next. It also lets you share skills and run automations in the cloud.</p>
      <div class="improve-actions">
        <button class="btn btn-secondary" type="button" data-later>Maybe later</button>
        <button class="btn btn-primary" type="button" data-yes>Sign up</button>
      </div>
      <p class="improve-fine">It takes a few seconds, and we never sell your data. <a href="privacy.html">Privacy</a></p>
    </div>`;
    document.body.appendChild(box);
    document.documentElement.style.overflow = "hidden";
    const hide = () => { box.hidden = true; document.documentElement.style.overflow = ""; };
    $("[data-yes]", box).onclick = hide;
    $("[data-later]", box).onclick = () => location.assign(later);
    box.addEventListener("click", (e) => { if (e.target === box) hide(); });
    document.addEventListener("keydown", (e) => { if (e.key === "Escape") hide(); });
    setTimeout(() => $("[data-yes]", box)?.focus({ preventScroll: true }), 60);
  }

  document.addEventListener("DOMContentLoaded", wireImprove);
})();
