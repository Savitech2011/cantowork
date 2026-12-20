/* â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•
   CantoWork pets â€” Echo, Pixel and Tempo in real 3D (three.js)
   Procedural models + a small physics-driven animation rig:
     breathing Â· blinking Â· eye/head tracking Â· spring squash & stretch Â·
     per-character hover move Â· poke Â· think Â· listen Â· talk Â· sleep Â·
     leaning towards long prompts.
   Usage:  const pet = createPet(canvas, "echo");  pet.react("hover");
   â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â•â• */
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";

export const CHARACTERS = {
  echo:  { name: "Echo",  blurb: "Friendly and chatty. Loves a good conversation.", voice: "en-US-AvaMultilingualNeural" },
  pixel: { name: "Pixel", blurb: "Curious and sharp-eyed. Notices everything.",     voice: "en-US-AndrewMultilingualNeural" },
  tempo: { name: "Tempo", blurb: "Upbeat and creative. Always in rhythm.",          voice: "en-US-EmmaMultilingualNeural" },
};

/* â”€â”€ helpers â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
const lerp = (a, b, t) => a + (b - a) * t;
const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
const ease = (t) => (t < 0.5 ? 4 * t * t * t : 1 - Math.pow(-2 * t + 2, 3) / 2);

function gradientize(geo, top, bottom, y0, y1) {
  const pos = geo.attributes.position, c = new Float32Array(pos.count * 3);
  const a = new THREE.Color(top), b = new THREE.Color(bottom), tmp = new THREE.Color();
  for (let i = 0; i < pos.count; i++) {
    const t = clamp((pos.getY(i) - y0) / (y1 - y0), 0, 1);
    tmp.copy(b).lerp(a, t);
    c[i * 3] = tmp.r; c[i * 3 + 1] = tmp.g; c[i * 3 + 2] = tmp.b;
  }
  geo.setAttribute("color", new THREE.BufferAttribute(c, 3));
  return geo;
}
function roundedBox(w, h, d, r, seg = 6) {
  // outline inset by r; the bevel grows it back out, so the result is exactly w Ã— h Ã— d
  const iw = w - 2 * r, ih = h - 2 * r, rc = Math.min(r * 0.9, iw / 2, ih / 2);
  const s = new THREE.Shape(), x = -iw / 2, y = -ih / 2;
  s.moveTo(x + rc, y); s.lineTo(x + iw - rc, y); s.quadraticCurveTo(x + iw, y, x + iw, y + rc);
  s.lineTo(x + iw, y + ih - rc); s.quadraticCurveTo(x + iw, y + ih, x + iw - rc, y + ih);
  s.lineTo(x + rc, y + ih); s.quadraticCurveTo(x, y + ih, x, y + ih - rc);
  s.lineTo(x, y + rc); s.quadraticCurveTo(x, y, x + rc, y);
  const g = new THREE.ExtrudeGeometry(s, { depth: Math.max(0.001, d - 2 * r), bevelEnabled: true, bevelThickness: r, bevelSize: r, bevelSegments: seg, curveSegments: seg * 2 });
  g.translate(0, 0, -Math.max(0.001, d - 2 * r) / 2);
  g.computeVertexNormals();
  return g;
}
const mat = (o) => new THREE.MeshPhysicalMaterial({ roughness: 0.42, metalness: 0, clearcoat: 0.35, clearcoatRoughness: 0.3, envMapIntensity: 0.55, ...o });
const glow = (color, intensity = 2.2) => new THREE.MeshStandardMaterial({ color, emissive: color, emissiveIntensity: intensity, roughness: 0.3 });
function arc(radius, tube, angle, material) {
  const g = new THREE.TorusGeometry(radius, tube, 12, 36, angle);
  const m = new THREE.Mesh(g, material);
  m.rotation.z = Math.PI / 2 - angle / 2;
  return m;
}

/* critically-damped spring â€” makes every move settle like a real object */
export class Spring {
  constructor(v = 0, k = 140, d = 14) { this.v = v; this.t = v; this.vel = 0; this.k = k; this.d = d; }
  step(dt) { const f = this.k * (this.t - this.v) - this.d * this.vel; this.vel += f * dt; this.v += this.vel * dt; return this.v; }
  kick(impulse) { this.vel += impulse; }
}

/* â”€â”€ character builders â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
function limb(color, r, len) {
  const m = new THREE.Mesh(new THREE.CapsuleGeometry(r, len, 6, 14), mat({ color }));
  m.geometry.translate(0, -len / 2 - r * 0.4, 0);    // pivot at the shoulder/hip
  return m;
}

export function buildEcho() {
  const rig = baseRig();
  const body = new THREE.Mesh(gradientize(new THREE.CapsuleGeometry(0.62, 0.52, 12, 40), "#8f84ff", "#4a3ae0", -0.9, 0.9),
    mat({ vertexColors: true, clearcoat: 0.5 }));
  rig.head.add(body);
  const screen = new THREE.Mesh(roundedBox(0.8, 0.5, 0.1, 0.045), mat({ color: "#12112a", roughness: 0.2, clearcoat: 0.9, envMapIntensity: 0.35 }));
  screen.scale.z = 0.6; screen.position.set(0, 0.06, 0.6); rig.head.add(screen);
  const eyeM = glow("#7ff0ff", 2.4);
  for (const x of [-0.17, 0.17]) {
    const e = new THREE.Mesh(new THREE.CapsuleGeometry(0.055, 0.12, 6, 12), eyeM);
    e.position.set(x, 0.09, 0.64); rig.face.add(e); rig.eyes.push(e);
  }
  const smile = arc(0.085, 0.017, Math.PI * 0.75, glow("#7ff0ff", 1.8));
  smile.position.set(0, -0.06, 0.64); smile.rotation.z = -Math.PI / 2 - (Math.PI * 0.75) / 2;
  rig.face.add(smile); rig.mouth = smile;
  for (const x of [-0.46, 0.46]) {
    const ch = new THREE.Mesh(new THREE.SphereGeometry(0.075, 16, 10), new THREE.MeshStandardMaterial({ color: "#ff9ec7", transparent: true, opacity: 0.55, roughness: 0.6 }));
    ch.scale.set(1, 0.55, 0.3); ch.position.set(x, -0.22, 0.48); rig.head.add(ch);
  }
  const stalk = new THREE.Mesh(new THREE.CylinderGeometry(0.025, 0.03, 0.3, 10), mat({ color: "#5a4be6" }));
  stalk.position.y = 0.15; rig.antenna.add(stalk);
  const bulb = new THREE.Mesh(new THREE.SphereGeometry(0.085, 24, 16), glow("#22d3ee", 2.6));
  bulb.position.y = 0.33; rig.antenna.add(bulb); rig.bulb = bulb;
  rig.antenna.position.set(0, 0.86, 0); rig.head.add(rig.antenna);
  addLimbs(rig, "#7c6efc", "#5a4be6", 0.64, -0.05, -0.92);
  rig.light = "#8b7fff";
  return rig;
}

export function buildPixel() {
  const rig = baseRig();
  const body = new THREE.Mesh(gradientize(roundedBox(1.12, 1.24, 0.9, 0.28, 12), "#5eeac3", "#14a874", -0.62, 0.62), mat({ vertexColors: true }));
  rig.head.add(body);
  const white = mat({ color: "#ffffff", roughness: 0.2, clearcoat: 1 });
  const dark = mat({ color: "#16161b", roughness: 0.25, clearcoat: 1 });
  for (const x of [-0.24, 0.24]) {
    const g = new THREE.Group();
    const ball = new THREE.Mesh(new THREE.SphereGeometry(0.2, 32, 20), white); ball.scale.z = 0.55; g.add(ball);
    const pupil = new THREE.Mesh(new THREE.SphereGeometry(0.09, 24, 16), dark); pupil.scale.z = 0.5; pupil.position.set(0.02, -0.01, 0.1); g.add(pupil);
    const hi = new THREE.Mesh(new THREE.SphereGeometry(0.028, 12, 8), new THREE.MeshBasicMaterial({ color: "#ffffff" })); hi.position.set(0.05, 0.04, 0.15); g.add(hi);
    g.position.set(x, 0.06, 0.45); rig.face.add(g); rig.eyes.push(g); rig.pupils.push(pupil);
  }
  const nose = new THREE.Mesh(new THREE.SphereGeometry(0.06, 16, 12), dark); nose.scale.set(1.1, 0.85, 0.5); nose.position.set(0, -0.24, 0.45);
  rig.face.add(nose); rig.mouth = nose;
  const cap = new THREE.Mesh(roundedBox(0.34, 0.24, 0.26, 0.07), dark); cap.position.y = 0.12; rig.antenna.add(cap);
  const dot = new THREE.Mesh(new THREE.SphereGeometry(0.06, 16, 12), glow("#22d3ee", 2.4)); dot.position.set(0, 0.12, 0.13); rig.antenna.add(dot); rig.bulb = dot;
  rig.antenna.position.set(0, 0.6, 0); rig.head.add(rig.antenna);
  addLimbs(rig, "#2fc38f", "#178f66", 0.6, -0.1, -0.8);
  rig.light = "#34d399";
  return rig;
}

export function buildTempo() {
  const rig = baseRig();
  const geo = gradientize(new THREE.SphereGeometry(0.66, 48, 32), "#ffb36b", "#f2483f", -0.75, 0.75);
  const body = new THREE.Mesh(geo, mat({ vertexColors: true }));
  body.scale.set(1, 1.12, 0.94); rig.head.add(body);
  const dark = mat({ color: "#17171c", roughness: 0.3, clearcoat: 0.8 });
  const band = new THREE.Mesh(new THREE.TorusGeometry(0.66, 0.05, 14, 48, Math.PI), dark);
  band.position.y = 0.02; band.rotation.z = 0; rig.head.add(band);
  for (const s of [-1, 1]) {
    const cup = new THREE.Mesh(new THREE.CylinderGeometry(0.17, 0.17, 0.16, 28), dark);
    cup.rotation.z = Math.PI / 2; cup.position.set(s * 0.69, -0.02, 0); rig.head.add(cup);
    const ring = new THREE.Mesh(new THREE.TorusGeometry(0.11, 0.022, 10, 28), glow("#22d3ee", 2));
    ring.rotation.y = Math.PI / 2; ring.position.set(s * 0.78, -0.02, 0); rig.head.add(ring);
    if (s === -1) rig.bulb = ring;
  }
  const eyeM = dark;
  for (const x of [-0.2, 0.2]) {
    const e = arc(0.08, 0.022, Math.PI * 0.8, eyeM);
    e.position.set(x, 0.05, 0.6); e.rotation.z = Math.PI / 2 - (Math.PI * 0.8) / 2;
    rig.face.add(e); rig.eyes.push(e);
  }
  const mouth = new THREE.Mesh(new THREE.SphereGeometry(0.075, 20, 12, 0, Math.PI * 2, Math.PI / 2, Math.PI / 2), mat({ color: "#7a1d18", roughness: 0.5 }));
  mouth.scale.set(1.2, 0.9, 0.45); mouth.position.set(0, -0.15, 0.6); rig.face.add(mouth); rig.mouth = mouth;
  for (const x of [-0.36, 0.36]) {
    const ch = new THREE.Mesh(new THREE.SphereGeometry(0.07, 16, 10), new THREE.MeshStandardMaterial({ color: "#ffffff", transparent: true, opacity: 0.4 }));
    ch.scale.set(1.1, 0.55, 0.3); ch.position.set(x, -0.13, 0.55); rig.head.add(ch);
  }
  // floating notes
  const noteM = [mat({ color: "#16161b" }), mat({ color: "#6b5cff" }), mat({ color: "#22d3ee" })];
  for (let i = 0; i < 3; i++) {
    const n = new THREE.Group();
    const h = new THREE.Mesh(new THREE.SphereGeometry(0.055, 14, 10), noteM[i]); h.scale.set(1.25, 0.9, 0.7); n.add(h);
    const st = new THREE.Mesh(new THREE.CylinderGeometry(0.012, 0.012, 0.2, 6), noteM[i]); st.position.set(0.055, 0.1, 0); n.add(st);
    n.userData.phase = i * 2.1; rig.notes.push(n); rig.root.add(n);
  }
  addLimbs(rig, "#ff8c62", "#e9564b", 0.64, -0.12, -0.86);
  rig.light = "#ff8c62";
  return rig;
}

function baseRig() {
  const root = new THREE.Group();      // position / jumps / spins
  const squash = new THREE.Group();    // squash & stretch (pivot at the feet)
  const head = new THREE.Group();      // looks around
  const face = new THREE.Group();      // eyes/mouth on top of the head
  const antenna = new THREE.Group();
  root.add(squash); squash.add(head); head.add(face);
  return { root, squash, head, face, antenna, eyes: [], pupils: [], arms: [], legs: [], notes: [], mouth: null, bulb: null };
}
function addLimbs(rig, armColor, legColor, armX, armY, legY) {
  for (const s of [-1, 1]) {
    const a = limb(armColor, 0.085, 0.26);
    a.position.set(s * armX, armY, 0.02); a.rotation.z = s * 0.25;
    rig.head.add(a); rig.arms.push(a);
    const l = limb(legColor, 0.1, 0.12);
    l.position.set(s * 0.22, legY + 0.22, 0); rig.squash.add(l); rig.legs.push(l);
    const foot = new THREE.Mesh(new THREE.SphereGeometry(0.13, 20, 12), mat({ color: legColor }));
    foot.scale.set(1, 0.55, 1.25); foot.position.set(s * 0.22, legY - 0.06, 0.04); rig.squash.add(foot); rig.legs.push(foot);
  }
}

/* â”€â”€ the pet â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€â”€ */
export function createPet(canvas, kind = "echo", opts = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true, premultipliedAlpha: false });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.95;
  renderer.setClearColor(0x000000, 0);

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(renderer), 0.04).texture;
  const camera = new THREE.PerspectiveCamera(30, 1, 0.1, 50);
  camera.position.set(0, 0.25, opts.distance || 5.6);
  camera.lookAt(0, -0.05, 0);
  const key = new THREE.DirectionalLight("#ffffff", 1.6); key.position.set(2.5, 3.5, 4); scene.add(key);
  scene.add(new THREE.HemisphereLight("#ffffff", "#b8b4d8", 0.55));
  const rim = new THREE.DirectionalLight("#9fe8ff", 1.2); rim.position.set(-3, 1.5, -2.5); scene.add(rim);

  // soft contact shadow
  const sc = document.createElement("canvas"); sc.width = sc.height = 128;
  const g = sc.getContext("2d"); const gr = g.createRadialGradient(64, 64, 4, 64, 64, 62);
  gr.addColorStop(0, "rgba(0,0,0,.42)"); gr.addColorStop(1, "rgba(0,0,0,0)"); g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  const shadow = new THREE.Mesh(new THREE.PlaneGeometry(1.7, 1.7), new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(sc), transparent: true, depthWrite: false }));
  shadow.rotation.x = -Math.PI / 2; shadow.position.y = -1.02;
  if (opts.shadow !== false) scene.add(shadow);   // desktop pet: no soft shadow (colour-keyed window)

  let rig, current;
  const bulbLight = new THREE.PointLight("#22d3ee", 0.6, 2.5);
  function build(k) {
    if (rig) { scene.remove(rig.root); rig.root.traverse((o) => { o.geometry?.dispose(); }); }
    current = CHARACTERS[k] ? k : "echo";
    rig = { echo: buildEcho, pixel: buildPixel, tempo: buildTempo }[current]();
    rig.root.position.y = 0;
    scene.add(rig.root);
    if (rig.bulb) { bulbLight.color.set(current === "tempo" ? "#22d3ee" : "#22d3ee"); rig.bulb.add(bulbLight); }
  }
  build(kind);

  // state
  const S = {
    mood: "idle", moodT: 0,
    lookX: new Spring(0, 60, 11), lookY: new Spring(0, 60, 11),
    sqY: new Spring(1, 220, 13), sqXZ: new Spring(1, 220, 13),
    hop: 0, spin: 0, action: null, actionT: 0,
    blink: 0, nextBlink: 2 + Math.random() * 3,
    lean: new Spring(0, 40, 10), leanDir: -1, talk: 0, level: 0, idleLook: 0, nextGlance: 3,
    targetLook: { x: 0, y: 0 }, hasTarget: false, lastInput: performance.now(),
    pointDir: 0, walking: false,
  };

  function resize() {
    const w = canvas.clientWidth || canvas.width, h = canvas.clientHeight || canvas.height;
    renderer.setSize(w, h, false);
    camera.aspect = w / h; camera.updateProjectionMatrix();
  }
  resize();
  const ro = new ResizeObserver(resize); ro.observe(canvas);

  /* actions = scripted, physically-eased moves layered on the idle loop */
  const ACTIONS = {
    hover: () => ({ echo: "wave", pixel: "jump", tempo: "dance" })[current],
    wave: { dur: 1.6 }, jump: { dur: 1.05 }, dance: { dur: 2.0 }, poke: { dur: 0.7 }, spin: { dur: 1.2 }, nod: { dur: 0.9 }, happy: { dur: 1.3 },
  };
  function play(name) {
    if (name === "hover") name = ACTIONS.hover();
    if (!ACTIONS[name]) return;
    if (S.action && S.actionT < (ACTIONS[S.action].dur * 0.6)) return;   // don't cut a move short
    S.action = name; S.actionT = 0;
    if (name === "jump" || name === "happy") S.sqY.kick(-3.5);
    if (name === "poke") { S.sqY.v = 0.82; S.sqXZ.v = 1.12; }
    S.lastInput = performance.now();
    if (S.mood === "sleep") S.mood = "idle";
  }

  const clock = new THREE.Clock();
  let raf = 0, alive = true;
  function frame() {
    if (!alive) return;
    raf = requestAnimationFrame(frame);
    const dt = Math.min(clock.getDelta(), 0.05), t = clock.elapsedTime;
    S.moodT += dt;
    const R = rig;

    // auto-sleep after a long quiet spell
    if (S.mood === "idle" && performance.now() - S.lastInput > (opts.sleepAfter || 240000)) S.mood = "sleep";

    // look target: explicit (cursor / caret) or idle glances
    let tx = 0, ty = 0;
    if (S.hasTarget) { tx = S.targetLook.x; ty = S.targetLook.y; }
    else {
      S.nextGlance -= dt;
      if (S.nextGlance <= 0) { S.idleLook = { x: (Math.random() - 0.5) * 0.9, y: (Math.random() - 0.4) * 0.5 }; S.nextGlance = 2.5 + Math.random() * 3.5; }
      if (S.idleLook) { tx = S.idleLook.x; ty = S.idleLook.y; }
    }
    if (S.mood === "think") { tx = 0.45 + Math.sin(t * 0.8) * 0.15; ty = 0.45; }
    if ((S.mood === "point" || S.mood === "talk") && S.pointDir) { tx = S.pointDir * 0.95; ty = 0.05; }
    if (S.mood === "sleep") { tx = 0; ty = -0.35; }
    S.lookX.t = clamp(tx, -1, 1); S.lookY.t = clamp(ty, -1, 1);
    const lx = S.lookX.step(dt), ly = S.lookY.step(dt);
    const lean = S.lean.step(dt);

    // head: look + lean towards a long prompt
    R.head.rotation.y = lx * 0.55 + S.leanDir * lean * 0.35;
    R.head.rotation.x = -ly * 0.32 + lean * 0.22;
    R.head.rotation.z = -lx * 0.08 - S.leanDir * lean * 0.18;
    R.face.position.x = lx * 0.025; R.face.position.y = ly * 0.02;
    for (const p of R.pupils) { p.position.x = 0.02 + lx * 0.07; p.position.y = -0.01 + ly * 0.06; }

    // breathing / idle bob / mood motion
    let bob = Math.sin(t * 2.1) * 0.025, sway = Math.sin(t * 1.15) * 0.04;
    if (S.mood === "sleep") { bob = Math.sin(t * 1.1) * 0.018; sway = 0; }
    if (S.mood === "listen") { bob = Math.sin(t * 3.2) * 0.02 + S.level * 0.06; }
    if (S.mood === "think") { sway = Math.sin(t * 1.6) * 0.07; }
    if (S.mood === "talk") { bob = Math.abs(Math.sin(t * 9)) * 0.03 * (0.4 + S.level); }
    if (S.walking) { bob = Math.abs(Math.sin(t * 14)) * 0.07; sway = Math.sin(t * 14) * 0.08; }
    const breathe = 1 + Math.sin(t * 2.1) * (S.mood === "sleep" ? 0.03 : 0.015);

    // action layer
    let jumpY = 0, spinY = 0, armL = 0, armR = 0, tiltZ = 0, extraX = 0;
    if (S.action) {
      const A = S.action, d = ACTIONS[A].dur;
      S.actionT += dt;
      const p = clamp(S.actionT / d, 0, 1);
      if (A === "wave") {
        armR = -2.3 * Math.sin(Math.min(p * 3, 1) * Math.PI / 2) + Math.sin(S.actionT * 14) * 0.35 * (1 - p);
        tiltZ = Math.sin(p * Math.PI) * 0.12; jumpY = Math.sin(p * Math.PI) * 0.06;
      } else if (A === "jump" || A === "happy") {
        const h = A === "happy" ? 0.55 : 0.75;
        jumpY = Math.max(0, Math.sin(clamp((p - 0.12) / 0.7, 0, 1) * Math.PI)) * h;
        armL = armR = -Math.sin(p * Math.PI) * 1.4;
        if (A === "jump") spinY = ease(clamp((p - 0.12) / 0.7, 0, 1)) * Math.PI * 2;
        if (p > 0.82 && !S._landed) { S.sqY.v = 0.8; S.sqXZ.v = 1.12; S._landed = true; }
      } else if (A === "dance") {
        tiltZ = Math.sin(S.actionT * 9) * 0.2; jumpY = Math.abs(Math.sin(S.actionT * 9)) * 0.12;
        armL = -0.9 - Math.sin(S.actionT * 9) * 0.6; armR = -0.9 + Math.sin(S.actionT * 9) * 0.6;
        extraX = Math.sin(S.actionT * 4.5) * 0.12;
      } else if (A === "poke") {
        tiltZ = Math.sin(S.actionT * 26) * 0.12 * (1 - p);
      } else if (A === "spin") {
        spinY = ease(p) * Math.PI * 2; jumpY = Math.sin(p * Math.PI) * 0.3;
      } else if (A === "nod") {
        R.head.rotation.x += Math.sin(p * Math.PI * 3) * 0.25 * (1 - p);
      }
      if (p >= 1) { S.action = null; S._landed = false; }
    }

    R.root.position.y = bob + jumpY;
    R.root.position.x = extraX;
    R.root.rotation.y = spinY + sway * 0.4;
    R.root.rotation.z = tiltZ + sway * 0.15;
    R.squash.scale.y = S.sqY.step(dt) * breathe;
    const sxz = S.sqXZ.step(dt) / Math.sqrt(Math.max(R.squash.scale.y, 0.6));
    R.squash.scale.x = R.squash.scale.z = sxz;
    S.sqY.t = 1; S.sqXZ.t = 1;
    shadow.scale.setScalar(1 - jumpY * 0.55);
    shadow.material.opacity = 1 - jumpY * 0.8;

    // limbs
    // arms hang from the shoulder: z rotation splays them out (left âˆ’, right +); actions raise them
    const walk = S.mood === "talk" ? Math.sin(t * 6) * 0.15 : Math.sin(t * 2.1) * 0.06;
    if ((S.mood === "point" || S.mood === "talk") && S.pointDir && !S.action) {     // arm straight out towards what it points at
      const reach = -1.55 - Math.sin(t * 2.4) * 0.06;
      if (S.pointDir < 0) armL = Math.min(armL, reach); else armR = Math.min(armR, reach);
    }
    const raiseL = Math.max(0, -armL), raiseR = Math.max(0, -armR);
    if (R.arms[0]) { R.arms[0].rotation.z = -0.25 - raiseL; R.arms[0].rotation.x = walk; }
    if (R.arms[1]) { R.arms[1].rotation.z = 0.25 + raiseR; R.arms[1].rotation.x = -walk; }
    if (S.mood === "think" && !S.action && R.arms[1]) { R.arms[1].rotation.z = 0.25 + 2.2; R.arms[1].rotation.x = -0.9; }  // hand to chin

    // blinking (and sleepy eyes)
    S.nextBlink -= dt;
    if (S.nextBlink <= 0) { S.blink = 1; S.nextBlink = 2.2 + Math.random() * 3.8; }
    S.blink = Math.max(0, S.blink - dt * 7);
    let eyeY = 1 - Math.sin(S.blink * Math.PI) * 0.9;
    if (S.mood === "sleep") eyeY = 0.12;
    if (S.action === "jump" || S.action === "happy") eyeY = current === "pixel" ? 1.15 : eyeY;
    for (const e of R.eyes) e.scale.y = (current === "pixel" ? 1 : 1) * eyeY;

    // mouth (talking follows the audio level)
    if (R.mouth) {
      const open = S.mood === "talk" ? 0.6 + S.level * 1.6 + Math.abs(Math.sin(t * 13)) * 0.5 : S.mood === "listen" ? 1.15 : 1;
      R.mouth.scale.y = (current === "tempo" ? 0.9 : current === "pixel" ? 0.85 : 1) * open;
    }
    // antenna / headphone light
    if (R.bulb?.material) {
      const pulse = S.mood === "think" ? 1.8 + Math.sin(t * 6) * 1.4 : S.mood === "listen" ? 2.2 + S.level * 4 : S.mood === "sleep" ? 0.6 : 2.2 + Math.sin(t * 2) * 0.3;
      R.bulb.material.emissiveIntensity = pulse;
      bulbLight.intensity = pulse * 0.25;
    }
    R.antenna.rotation.z = Math.sin(t * 3.1) * 0.06 + (S.action ? Math.sin(t * 18) * 0.12 : 0) - lx * 0.1;
    R.antenna.rotation.x = Math.sin(t * 2.4) * 0.04;
    // tempo's notes orbit
    for (const n of R.notes) {
      const a = t * 0.9 + n.userData.phase;
      const r = S.action === "dance" ? 1.05 : 0.95;
      n.position.set(Math.cos(a) * r, 0.35 + Math.sin(a * 1.7) * 0.18, Math.sin(a) * 0.35 - 0.2);
      n.rotation.z = Math.sin(a * 2) * 0.3;
      n.visible = S.mood !== "sleep";
    }
    renderer.render(scene, camera);
    if (opts.onRender) opts.onRender(renderer);   // e.g. read the silhouette while the frame is still in the buffer
  }
  frame();

  return {
    get character() { return current; },
    setCharacter(k) { build(k); },
    /** idle Â· think Â· listen Â· talk Â· sleep */
    setMood(m) { if (S.mood !== m) { S.mood = m; S.moodT = 0; S.lastInput = performance.now(); } },
    react(name = "hover") { play(name); },
    /** look direction in -1..1 (x right, y up); null = wander */
    lookAt(x, y) {
      if (x === null || x === undefined) { S.hasTarget = false; return; }
      S.hasTarget = true; S.targetLook.x = x; S.targetLook.y = y; S.lastInput = performance.now();
      if (S.mood === "sleep") S.mood = "idle";
    },
    /** 0..1 â€” how far to lean towards a long prompt */
    lean(v, dir) { S.lean.t = clamp(v, 0, 1); if (dir) S.leanDir = dir < 0 ? -1 : 1; },
    /** 0..1 audio level while talking / listening */
    level(v) { S.level = clamp(v, 0, 1); },
    poke() { S.lastInput = performance.now(); },
    /** -1 = point to the left of the screen, 1 = right, 0 = stop pointing */
    point(dir) { S.pointDir = dir < 0 ? -1 : dir > 0 ? 1 : 0; S.lastInput = performance.now(); if (S.mood === "sleep") S.mood = "idle"; },
    walk(on) { S.walking = !!on; S.lastInput = performance.now(); },
    dispose() { alive = false; cancelAnimationFrame(raf); ro.disconnect(); renderer.dispose(); pmrem.dispose(); },
  };
}
