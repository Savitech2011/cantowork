/* ═══════════════════════════════════════════════════════════════════════
   The CantoWork crew — three original companion characters.

     Echo   (iris)  voice & conversation     antenna, visor face
     Pixel  (mint)  vision & screen control  camera lens, curious eyes
     Tempo  (coral) creative studio          headphones, vibing to a beat

   Usage:  <div class="mascot" data-mascot="echo" data-pose="type"></div>
   Poses:  idle (default) · type · wave · think · peek
   Everything is inline SVG + CSS, so they stay crisp, light and themeable.
   To swap in rendered video later, replace the element with a <video>.
   ═══════════════════════════════════════════════════════════════════════ */
(function () {
  const CSS = `
  .mascot { position: relative; aspect-ratio: 200 / 240; }
  .mascot svg { width: 100%; height: 100%; overflow: visible; }
  .mascot .m-body, .mascot .m-eye, .mascot .m-arm, .mascot .m-pupil, .mascot .m-note,
  .mascot .m-ant, .mascot .m-bubble .dot, .mascot .m-head { transform-box: fill-box; transform-origin: center; }
  .mascot .m-all { animation: m-bob 3.4s ease-in-out infinite; transform-origin: 100px 230px; }
  .mascot .m-shadow { animation: m-shadow 3.4s ease-in-out infinite; transform-box: fill-box; transform-origin: center; }
  .mascot .m-eye { animation: m-blink 5.2s infinite; }
  .mascot[data-mascot="pixel"] .m-eye { animation-delay: 1.3s; }
  .mascot[data-mascot="tempo"] .m-all { animation: m-groove 0.86s ease-in-out infinite; }
  .mascot .m-ant { animation: m-glow 2s ease-in-out infinite; }
  .mascot .m-pupil { animation: m-look 6s ease-in-out infinite; }
  .mascot .m-note { opacity: 0; animation: m-note 2.6s ease-out infinite; }
  .mascot .m-note.n2 { animation-delay: 0.9s; } .mascot .m-note.n3 { animation-delay: 1.7s; }
  .mascot[data-pose="type"] .m-arm.m-l { animation: m-tap 0.32s ease-in-out infinite alternate; transform-origin: top center; }
  .mascot[data-pose="type"] .m-arm.m-r { animation: m-tap 0.32s 0.16s ease-in-out infinite alternate; transform-origin: top center; }
  .mascot[data-pose="type"] .m-screen { animation: m-screen 1.6s ease-in-out infinite; }
  .mascot[data-pose="wave"] .m-arm.m-r { animation: m-wave 1.4s ease-in-out infinite; transform-origin: 50% 96%; }
  .mascot .m-bubble .dot { animation: m-dots 1.2s ease-in-out infinite; }
  .mascot .m-bubble .dot:nth-of-type(3) { animation-delay: 0.15s; } .mascot .m-bubble .dot:nth-of-type(4) { animation-delay: 0.3s; }
  .mascot[data-pose="peek"] .m-all { animation: m-peek 5s ease-in-out infinite; }
  .mascot:hover .m-all { animation-duration: 1.1s; }
  @keyframes m-bob { 50% { transform: translateY(-7px); } }
  @keyframes m-shadow { 50% { transform: scaleX(0.86); opacity: 0.55; } }
  @keyframes m-groove { 0%, 100% { transform: translateY(0) rotate(-2deg); } 50% { transform: translateY(-6px) rotate(2deg); } }
  @keyframes m-blink { 0%, 92%, 100% { transform: scaleY(1); } 95% { transform: scaleY(0.08); } }
  @keyframes m-glow { 50% { opacity: 0.45; transform: scale(0.8); } }
  @keyframes m-look { 0%, 30% { transform: translate(0, 0); } 38%, 60% { transform: translate(4px, 1px); } 68%, 90% { transform: translate(-4px, 0); } 100% { transform: translate(0, 0); } }
  @keyframes m-note { 0% { opacity: 0; transform: translate(0, 0) rotate(-8deg); } 20% { opacity: 1; } 100% { opacity: 0; transform: translate(14px, -46px) rotate(12deg); } }
  @keyframes m-tap { to { transform: translateY(5px) rotate(4deg); } }
  @keyframes m-screen { 50% { opacity: 0.55; } }
  @keyframes m-wave { 0%, 100% { transform: rotate(0deg); } 25% { transform: rotate(-28deg); } 50% { transform: rotate(6deg); } 75% { transform: rotate(-22deg); } }
  @keyframes m-dots { 50% { transform: translateY(-4px); opacity: 0.45; } }
  @keyframes m-peek { 0%, 100% { transform: translateY(40px); } 18%, 82% { transform: translateY(0); } }
  @media (prefers-reduced-motion: reduce) { .mascot * { animation: none !important; } }
  `;

  const legs = (c) => `
    <rect x="72" y="196" width="18" height="26" rx="9" fill="${c}"/>
    <rect x="110" y="196" width="18" height="26" rx="9" fill="${c}"/>`;

  const laptop = `
    <g class="m-laptop">
      <path d="M48 196h104l10 14H38z" fill="#2b2d36"/>
      <rect x="38" y="208" width="124" height="6" rx="3" fill="#1c1d24"/>
      <path class="m-screen" d="M54 199h92" stroke="#7ff0ff" stroke-width="2" stroke-linecap="round" opacity=".9"/>
    </g>`;

  const bubble = `
    <g class="m-bubble" transform="translate(140 2)">
      <circle cx="-2" cy="44" r="4.5" fill="#fff" stroke="rgba(22,22,27,.12)"/>
      <rect x="0" y="0" width="58" height="36" rx="18" fill="#fff" stroke="rgba(22,22,27,.1)"/>
      <circle class="dot" cx="17" cy="18" r="3.6" fill="#16161b"/><circle class="dot" cx="29" cy="18" r="3.6" fill="#16161b"/><circle class="dot" cx="41" cy="18" r="3.6" fill="#16161b"/>
    </g>`;

  // Arms: static ones use an SVG rotate attribute; animated ones are drawn in
  // their rest position with no attribute, because a CSS animation's transform
  // replaces the attribute entirely.
  function arms(color, pose, layer) {
    const hangL = `<g transform="rotate(20 35 122)"><rect class="m-arm m-l" x="26" y="122" width="18" height="40" rx="9" fill="${color}"/></g>`;
    const hangR = `<g transform="rotate(-20 165 122)"><rect class="m-arm m-r" x="156" y="122" width="18" height="40" rx="9" fill="${color}"/></g>`;
    if (pose === "type") {   // in front of the body, reaching for the laptop
      return layer === "front"
        ? `<rect class="m-arm m-l" x="62" y="164" width="18" height="34" rx="9" fill="${color}"/>
           <rect class="m-arm m-r" x="120" y="164" width="18" height="34" rx="9" fill="${color}"/>`
        : "";
    }
    if (layer === "front") return "";
    if (pose === "wave") {
      return hangL + `<rect class="m-arm m-r" x="152" y="72" width="18" height="50" rx="9" fill="${color}"/>`;
    }
    return hangL + hangR;
  }

  const SHAPES = {
    echo(pose, id) {
      return `
      <defs>
        <linearGradient id="${id}b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#9d93ff"/><stop offset="1" stop-color="#6b5cff"/></linearGradient>
        <radialGradient id="${id}g"><stop offset="0" stop-color="#7ff6ff"/><stop offset="1" stop-color="#22d3ee" stop-opacity="0"/></radialGradient>
      </defs>
      <g class="m-all">
        ${legs("#5a4be6")}
        <line x1="100" y1="62" x2="100" y2="34" stroke="#5a4be6" stroke-width="5" stroke-linecap="round"/>
        <circle class="m-ant" cx="100" cy="30" r="14" fill="url(#${id}g)"/>
        <circle cx="100" cy="30" r="6.5" fill="#22d3ee"/>
        ${arms("#7c6efc", pose, "back")}
        <rect class="m-body" x="40" y="58" width="120" height="146" rx="58" fill="url(#${id}b)"/>
        <ellipse cx="78" cy="80" rx="22" ry="9" fill="#fff" opacity=".22" transform="rotate(-18 78 80)"/>
        <rect x="56" y="92" width="88" height="56" rx="26" fill="#15142a"/>
        <rect class="m-eye" x="78" y="106" width="12" height="22" rx="6" fill="#7ff0ff"/>
        <rect class="m-eye" x="110" y="106" width="12" height="22" rx="6" fill="#7ff0ff"/>
        <path d="M92 136q8 6 16 0" stroke="#7ff0ff" stroke-width="3" fill="none" stroke-linecap="round" opacity=".85"/>
        <ellipse cx="58" cy="160" rx="9" ry="5" fill="#ff9ec7" opacity=".55"/>
        <ellipse cx="142" cy="160" rx="9" ry="5" fill="#ff9ec7" opacity=".55"/>
        ${pose === "type" ? laptop : ""}
        ${arms("#5a4be6", pose, "front")}
      </g>
      ${pose === "think" ? bubble : ""}`;
    },
    pixel(pose, id) {
      return `
      <defs>
        <linearGradient id="${id}b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#7cf3d6"/><stop offset="1" stop-color="#2fc38f"/></linearGradient>
      </defs>
      <g class="m-all">
        ${legs("#23a77a")}
        <rect x="84" y="44" width="32" height="24" rx="8" fill="#16161b"/>
        <circle class="m-ant" cx="100" cy="56" r="6" fill="#22d3ee"/>
        ${arms("#3ccf9c", pose, "back")}
        <rect class="m-body" x="42" y="64" width="116" height="138" rx="34" fill="url(#${id}b)"/>
        <ellipse cx="76" cy="84" rx="20" ry="8" fill="#fff" opacity=".28" transform="rotate(-14 76 84)"/>
        <g class="m-eye"><circle cx="78" cy="122" r="19" fill="#fff"/><circle class="m-pupil" cx="80" cy="124" r="8.5" fill="#16161b"/><circle cx="83" cy="120" r="2.6" fill="#fff"/></g>
        <g class="m-eye"><circle cx="122" cy="122" r="19" fill="#fff"/><circle class="m-pupil" cx="124" cy="124" r="8.5" fill="#16161b"/><circle cx="127" cy="120" r="2.6" fill="#fff"/></g>
        <ellipse cx="100" cy="160" rx="7" ry="5.5" fill="#16161b" opacity=".85"/>
        ${pose === "type" ? laptop : ""}
        ${arms("#23a77a", pose, "front")}
      </g>
      ${pose === "think" ? bubble : ""}`;
    },
    tempo(pose, id) {
      return `
      <defs>
        <linearGradient id="${id}b" x1="0" y1="0" x2="0" y2="1"><stop offset="0" stop-color="#ffc37d"/><stop offset="1" stop-color="#ff6b5e"/></linearGradient>
      </defs>
      <path class="m-note" d="M150 70v-22l14-4v20" stroke="#16161b" stroke-width="3.4" fill="none" stroke-linecap="round" stroke-linejoin="round"/>
      <circle class="m-note" cx="146" cy="72" r="5" fill="#16161b"/>
      <path class="m-note n2" d="M40 84v-18" stroke="#6b5cff" stroke-width="3.4" stroke-linecap="round"/>
      <circle class="m-note n2" cx="36" cy="86" r="5" fill="#6b5cff"/>
      <path class="m-note n3" d="M160 104v-16l10-3" stroke="#22d3ee" stroke-width="3.4" fill="none" stroke-linecap="round"/>
      <g class="m-all">
        ${legs("#e9564b")}
        ${arms("#ff8c62", pose, "back")}
        <path class="m-body" d="M100 62c40 0 60 30 60 70v20c0 30-22 52-60 52s-60-22-60-52v-20c0-40 20-70 60-70z" fill="url(#${id}b)"/>
        <ellipse cx="76" cy="88" rx="18" ry="7" fill="#fff" opacity=".3" transform="rotate(-20 76 88)"/>
        <path d="M50 118c0-40 22-62 50-62s50 22 50 62" stroke="#16161b" stroke-width="8" fill="none" stroke-linecap="round"/>
        <rect x="34" y="106" width="22" height="38" rx="11" fill="#16161b"/>
        <rect x="144" y="106" width="22" height="38" rx="11" fill="#16161b"/>
        <rect x="38" y="114" width="6" height="22" rx="3" fill="#22d3ee" opacity=".9"/>
        <path class="m-eye" d="M78 128q8 -9 16 0" stroke="#16161b" stroke-width="4.5" fill="none" stroke-linecap="round"/>
        <path class="m-eye" d="M106 128q8 -9 16 0" stroke="#16161b" stroke-width="4.5" fill="none" stroke-linecap="round"/>
        <path d="M90 150q10 9 20 0" stroke="#16161b" stroke-width="4" fill="#7a1d18" stroke-linecap="round"/>
        <ellipse cx="72" cy="146" rx="8" ry="4.5" fill="#fff" opacity=".35"/>
        <ellipse cx="128" cy="146" rx="8" ry="4.5" fill="#fff" opacity=".35"/>
        ${pose === "type" ? laptop : ""}
        ${arms("#e9564b", pose, "front")}
      </g>
      ${pose === "think" ? bubble : ""}`;
    },
  };

  let n = 0;
  function render(el) {
    const kind = el.dataset.mascot;
    const pose = el.dataset.pose || "idle";
    if (!SHAPES[kind]) return;
    const id = "m" + (n++);
    el.setAttribute("role", "img");
    el.setAttribute("aria-label", el.getAttribute("aria-label") || `${kind[0].toUpperCase() + kind.slice(1)}, a CantoWork companion`);
    el.innerHTML = `<svg viewBox="0 0 200 240" xmlns="http://www.w3.org/2000/svg">
      <ellipse class="m-shadow" cx="100" cy="226" rx="54" ry="7" fill="rgba(22,22,27,.12)"/>
      ${SHAPES[kind](pose, id)}</svg>`;
  }

  const style = document.createElement("style");
  style.textContent = CSS;
  document.head.appendChild(style);

  window.CantoCrew = { render, renderAll: (root = document) => root.querySelectorAll("[data-mascot]").forEach(render) };
  document.addEventListener("DOMContentLoaded", () => window.CantoCrew.renderAll());
})();
