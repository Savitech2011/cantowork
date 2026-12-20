/* ═══════════════════════════════════════════════════════════════════════
   CantoWork crew stage — Echo, Pixel and Tempo together in one 3D scene.
   Used by the sign-in pages (website signin.html and the app's login.html).
   Shares the character models with pet3d.js.

     const crew = createCrew(canvas);
     crew.dropIn();                 // they fall in one by one and land
     crew.pointer(clientX, clientY);// heads and eyes follow the cursor
     crew.watch(inputEl);           // lean in and watch a field
     crew.setMood("shy");           // idle · watch · shy · think · sad · happy
   ═══════════════════════════════════════════════════════════════════════ */
import * as THREE from "three";
import { RoomEnvironment } from "three/addons/environments/RoomEnvironment.js";
import { Spring, buildEcho, buildPixel, buildTempo } from "./pet3d.js";

const clamp = (v, a, b) => Math.max(a, Math.min(b, v));

// Placement mirrors the reference: a big round one in front, a tall one
// behind, a smaller one to the side, all huddled together.
const CAST = [
  { kind: "echo",  build: buildEcho,  pos: [0.08, -0.95], scale: 1.62, delay: 0.0 },
  { kind: "pixel", build: buildPixel, pos: [1.3, 0.1],  scale: 1.08, delay: 0.2 },
  { kind: "tempo", build: buildTempo, pos: [-1.08, 0.62],  scale: 1.3,  delay: 0.38 },
];
const FEET = 1.02;      // a rig's feet sit this far below its origin
const DOWN = new THREE.Vector3(0, -1, 0);
const _e = new THREE.Euler();
const GROUND = -1.55;   // everyone stands on the same floor

function contactShadow() {
  const c = document.createElement("canvas"); c.width = c.height = 128;
  const g = c.getContext("2d"), gr = g.createRadialGradient(64, 64, 4, 64, 64, 62);
  gr.addColorStop(0, "rgba(22,22,40,.34)"); gr.addColorStop(1, "rgba(22,22,40,0)");
  g.fillStyle = gr; g.fillRect(0, 0, 128, 128);
  const m = new THREE.Mesh(new THREE.PlaneGeometry(1.9, 1.9),
    new THREE.MeshBasicMaterial({ map: new THREE.CanvasTexture(c), transparent: true, depthWrite: false }));
  m.rotation.x = -Math.PI / 2;
  return m;
}

export function createCrew(canvas, opts = {}) {
  const renderer = new THREE.WebGLRenderer({ canvas, alpha: true, antialias: true });
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  renderer.outputColorSpace = THREE.SRGBColorSpace;
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.98;
  renderer.setClearColor(0x000000, 0);

  const scene = new THREE.Scene();
  const pmrem = new THREE.PMREMGenerator(renderer);
  scene.environment = pmrem.fromScene(new RoomEnvironment(renderer), 0.04).texture;
  const camera = new THREE.PerspectiveCamera(28, 1, 0.1, 60);
  const key = new THREE.DirectionalLight("#ffffff", 1.7); key.position.set(3, 4, 5); scene.add(key);
  scene.add(new THREE.HemisphereLight("#ffffff", "#c9c4e6", 0.6));
  const rim = new THREE.DirectionalLight("#a6ecff", 1.1); rim.position.set(-4, 2, -3); scene.add(rim);

  const actors = CAST.map((c, i) => {
    const rig = c.build();
    const holder = new THREE.Group();
    holder.position.set(c.pos[0], GROUND + FEET * c.scale, c.pos[1]);
    holder.scale.setScalar(c.scale);
    holder.add(rig.root);
    scene.add(holder);
    const shadow = contactShadow();
    shadow.position.set(c.pos[0], GROUND + 0.002, c.pos[1]);
    shadow.scale.setScalar(c.scale);
    scene.add(shadow);
    const mouthBase = rig.mouth ? { rz: rig.mouth.rotation.z, y: rig.mouth.position.y } : null;
    const eyeBase = rig.eyes.map((e) => e.rotation.z);
    // "cover your eyes": shoulders slide to the front and the hands reach the face
    const armBase = rig.arms.map((m) => m.position.clone());
    const eyeY = rig.eyes[0]?.position.y ?? 0.1, eyeZ = rig.eyes[0]?.position.z ?? 0.6;
    const armCover = rig.arms.map((m) => {
      const side = Math.sign(m.position.x) || 1;
      const shoulder = new THREE.Vector3(side * 0.42, -0.12, eyeZ * 0.62);
      const hand = new THREE.Vector3(side * 0.17, eyeY + 0.02, eyeZ + 0.12);
      const dir = hand.clone().sub(shoulder);
      return { pos: shoulder, quat: new THREE.Quaternion().setFromUnitVectors(DOWN, dir.clone().normalize()), len: dir.length() / 0.36 };
    });
    return {
      ...c, i, rig, holder, shadow, mouthBase, eyeBase, armBase, armCover,
      lookX: new Spring(0, 70, 12), lookY: new Spring(0, 70, 12), lean: new Spring(0, 45, 11),
      sqY: new Spring(1, 240, 13), sqXZ: new Spring(1, 240, 13),
      frown: new Spring(0, 90, 14), cover: new Spring(0, 80, 13), squint: new Spring(0, 90, 14),
      y: opts.dropIn === false ? 0 : 9, vy: 0, falling: false, landed: opts.dropIn === false,
      blink: 0, nextBlink: 1.5 + Math.random() * 3, hop: 0, hopT: -1, shake: 0,
      glance: null, nextGlance: 2 + Math.random() * 3,
    };
  });

  const S = {
    mood: "idle", moodT: 0, t0: performance.now(),
    pointer: null, pointerT: 0, target: null,
  };

  function resize() {
    const w = canvas.clientWidth || 600, h = canvas.clientHeight || 600;
    renderer.setSize(w, h, false);
    camera.aspect = w / h;
    // keep the trio framed on narrow and wide stages alike
    const dist = clamp(12.4 / Math.min(1, camera.aspect * 1.3), 12.4, 19);
    camera.position.set(0, 0.7, dist);
    camera.lookAt(0, opts.lookY ?? 0.45, 0);
    camera.updateProjectionMatrix();
  }
  resize();
  const ro = new ResizeObserver(resize); ro.observe(canvas);

  /* screen position of each head, for aiming eyes at the cursor / a field */
  const tmp = new THREE.Vector3();
  function headScreen(a) {
    a.rig.head.getWorldPosition(tmp);
    tmp.y += 0.15 * a.scale;
    tmp.project(camera);
    const r = canvas.getBoundingClientRect();
    return { x: r.left + (tmp.x + 1) / 2 * r.width, y: r.top + (1 - tmp.y) / 2 * r.height };
  }
  function aimAt(a, px, py) {
    const h = headScreen(a);
    return { x: clamp((px - h.x) / 520, -1, 1), y: clamp((h.y - py) / 420, -1, 1) };
  }

  function hop(a, delay = 0) { a.hopT = -delay; }

  const clock = new THREE.Clock();
  let raf = 0, alive = true, T = 0;
  function frame() {
    if (!alive) return;
    raf = requestAnimationFrame(frame);
    step(Math.min(clock.getDelta(), 0.05));
    renderer.render(scene, camera);
  }
  function step(dt) {
    T += dt;
    const t = T;
    S.moodT += dt;
    const mood = S.mood;
    const pointerFresh = S.pointer && performance.now() - S.pointerT < 6000;

    for (const a of actors) {
      const R = a.rig;

      /* ── drop-in physics ── */
      if (!a.landed) {
        if (!a.falling && t >= a.delay + 0.15) a.falling = true;
        if (a.falling) {
          a.vy -= 38 * dt; a.y += a.vy * dt;
          if (a.y <= 0) {
            a.y = 0; a.landed = true;
            a.sqY.v = 0.62; a.sqXZ.v = 1.3; a.sqY.kick(-2);
            a.vy = 0;
          }
        }
      }

      /* ── where to look ── */
      let tx = 0, ty = 0, lean = 0;
      a.nextGlance -= dt;
      if (a.nextGlance <= 0) {
        // glance at a neighbour or somewhere nearby
        const n = actors[(a.i + 1 + (Math.random() < 0.5 ? 0 : 1)) % actors.length];
        a.glance = Math.random() < 0.55 ? { at: n } : { x: (Math.random() - 0.5) * 0.9, y: (Math.random() - 0.3) * 0.5 };
        a.glanceUntil = t + 1.2 + Math.random() * 1.4;
        a.nextGlance = 3 + Math.random() * 4;
      }
      const glancing = a.glance && t < a.glanceUntil;

      if (mood === "watch" && S.target) {
        const r = S.target.getBoundingClientRect();
        const caret = S.caret ?? 0;
        const aim = aimAt(a, r.left + Math.min(r.width - 12, 18 + caret * 7.5), r.top + r.height / 2);
        tx = aim.x; ty = aim.y; lean = 0.75;
      } else if (mood === "shy") {
        if (a.kind === "pixel" && S.target) {          // Pixel can't help peeking
          const r = S.target.getBoundingClientRect();
          const aim = aimAt(a, r.left + r.width / 2, r.top + r.height / 2);
          tx = aim.x; ty = aim.y; lean = 0.45 + Math.sin(t * 2.2) * 0.1;
        } else {
          tx = -0.85; ty = a.kind === "echo" ? -0.35 : 0.55;   // look away
        }
      } else if (mood === "think") {
        tx = 0.35 + Math.sin(t * 0.9 + a.i) * 0.2; ty = 0.55;
      } else if (mood === "sad") {
        tx = Math.sin(a.i * 2.1) * 0.25; ty = a.kind === "echo" ? -0.3 : -0.6;
      } else if (pointerFresh) {
        const aim = aimAt(a, S.pointer.x, S.pointer.y);
        tx = aim.x; ty = aim.y;
      } else if (glancing) {
        if (a.glance.at) {
          const me = headScreen(a), them = headScreen(a.glance.at);
          tx = clamp((them.x - me.x) / 300, -1, 1); ty = clamp((me.y - them.y) / 300, -0.4, 0.4);
        } else { tx = a.glance.x; ty = a.glance.y; }
      } else {
        tx = 0.12; ty = 0.05;    // rest: face the viewer, a touch towards the form
      }
      a.lookX.t = tx; a.lookY.t = ty; a.lean.t = lean;
      const lx = a.lookX.step(dt), ly = a.lookY.step(dt), ln = a.lean.step(dt);

      /* ── expressions ── */
      a.frown.t = mood === "sad" ? 1 : 0;
      a.cover.t = mood === "shy" && a.kind === "echo" ? 1 : 0;
      a.squint.t = mood === "happy" ? 1 : 0;
      const frown = a.frown.step(dt), cover = a.cover.step(dt), squint = a.squint.step(dt);

      R.head.rotation.y = lx * 0.6 + ln * 0.28;
      R.head.rotation.x = -ly * 0.34 + ln * 0.16 + frown * 0.12;
      R.head.rotation.z = -lx * 0.09 - ln * 0.14;
      R.face.position.x = lx * 0.03; R.face.position.y = ly * 0.025;
      for (const p of R.pupils) { p.position.x = 0.02 + lx * 0.075; p.position.y = -0.01 + ly * 0.065; }

      /* ── body: breathing, hops, shakes ── */
      const breathe = 1 + Math.sin(t * 2 + a.i) * 0.016;
      let bob = Math.sin(t * 2 + a.i * 1.3) * 0.022, tilt = Math.sin(t * 1.1 + a.i) * 0.025;
      if (mood === "think") tilt += Math.sin(t * 1.6 + a.i) * 0.05;
      let jump = 0;
      if (a.hopT > -10) {
        a.hopT += dt;
        if (a.hopT >= 0) {
          const p = a.hopT / 0.62;
          if (p <= 1) {
            jump = Math.sin(p * Math.PI) * 0.62;
            if (p > 0.9 && !a._land) { a.sqY.v = 0.78; a.sqXZ.v = 1.14; a._land = true; }
          } else { a.hopT = -11; a._land = false; }
        }
      }
      if (a.shake > 0) { a.shake = Math.max(0, a.shake - dt); tilt += Math.sin(t * 34) * 0.1 * (a.shake / 0.6); }
      R.root.position.y = a.y + bob + jump;
      R.root.rotation.z = tilt;
      R.root.rotation.y = a.falling && !a.landed ? a.y * 0.18 : 0;
      R.squash.scale.y = a.sqY.step(dt) * breathe;
      const sxz = a.sqXZ.step(dt) / Math.sqrt(Math.max(R.squash.scale.y, 0.6));
      R.squash.scale.x = R.squash.scale.z = sxz;
      a.sqY.t = 1; a.sqXZ.t = 1;
      const air = clamp(a.y + jump, 0, 6);
      a.shadow.scale.setScalar(a.scale * (1 - Math.min(air, 3) * 0.2));
      a.shadow.material.opacity = 1 - Math.min(air, 3) * 0.3;

      /* ── arms: hang, cheer, or cover the eyes ── */
      const cheer = mood === "happy" ? 1 : 0;
      const swing = Math.sin(t * 2 + a.i) * 0.05;
      if (R.arms[0] && R.arms[1]) {
        const raise = cheer * (1.9 + Math.sin(t * 9 + a.i) * 0.25);
        R.arms.forEach((arm, k) => {
          const side = k === 0 ? -1 : 1;
          _e.set(side * swing, 0, side * (0.25 + raise));
          arm.quaternion.setFromEuler(_e);
          if (cover > 0.001) {
            const C = a.armCover[k];
            arm.quaternion.slerp(C.quat, cover);
            arm.position.lerpVectors(a.armBase[k], C.pos, cover);
            arm.scale.y = 1 + (C.len - 1) * cover;
          } else {
            arm.position.copy(a.armBase[k]);
            arm.scale.y = 1;
          }
        });
      }

      /* ── eyes and mouth ── */
      a.nextBlink -= dt;
      if (a.nextBlink <= 0) { a.blink = 1; a.nextBlink = 2 + Math.random() * 4; }
      a.blink = Math.max(0, a.blink - dt * 7);
      let eye = 1 - Math.sin(a.blink * Math.PI) * 0.92;
      eye *= 1 - squint * (a.kind === "pixel" ? -0.15 : 0.62);   // Pixel goes wide-eyed instead
      eye *= 1 - frown * 0.3;
      if (mood === "shy" && a.kind !== "pixel") eye *= 0.35;
      R.eyes.forEach((e, k) => {
        e.scale.y = Math.max(0.06, eye);
        // sad: the outer corners droop
        e.rotation.z = a.eyeBase[k] + frown * (k === 0 ? 0.45 : -0.45);
      });
      if (R.mouth && a.mouthBase) {
        // flip the smile into a frown; Pixel's "mouth" is its nose, so it just droops
        if (a.kind !== "pixel") R.mouth.rotation.z = a.mouthBase.rz + frown * Math.PI;
        R.mouth.position.y = a.mouthBase.y + frown * (a.kind === "echo" ? 0.05 : 0.035);
        R.mouth.scale.x = 1 + squint * 0.35;
        R.mouth.scale.y = (a.kind === "tempo" ? 0.9 : 1) * (1 + squint * 0.45);
      }
      if (R.bulb?.material) R.bulb.material.emissiveIntensity = mood === "think" ? 1.8 + Math.sin(t * 6 + a.i) * 1.3 : 2.2 + Math.sin(t * 2) * 0.3;
      R.antenna.rotation.z = Math.sin(t * 3 + a.i) * 0.06 - lx * 0.1;
      for (const n of R.notes) {
        const ang = t * 0.9 + n.userData.phase;
        n.position.set(Math.cos(ang) * 0.95, 0.35 + Math.sin(ang * 1.7) * 0.18, Math.sin(ang) * 0.35 - 0.2);
        n.rotation.z = Math.sin(ang * 2) * 0.3;
        n.visible = a.landed;
      }
    }
  }
  frame();

  return {
    dropIn() {
      T = 0;
      for (const a of actors) { a.y = 9; a.vy = 0; a.falling = false; a.landed = false; }
    },
    /** run the simulation forward without waiting for frames (tests) */
    advance(seconds) { for (let k = 0; k < seconds * 60; k++) step(1 / 60); },
    pointer(x, y) { S.pointer = { x, y }; S.pointerT = performance.now(); },
    /** lean in and watch an input; caret = characters typed so far */
    watch(el, caret = 0) { S.target = el; S.caret = caret; if (el) this.setMood("watch"); },
    setMood(m) {
      if (m === S.mood) return;
      const prev = S.mood;
      S.mood = m; S.moodT = 0;
      if (m === "sad") for (const a of actors) a.shake = 0.6;
      if (m === "happy") actors.forEach((a, i) => hop(a, i * 0.14));
      if (m === "idle" && prev === "watch") S.pointerT = 0;
    },
    get mood() { return S.mood; },
    /** PNG of the current frame (for tests and share images) */
    snapshot() { renderer.render(scene, camera); return renderer.domElement.toDataURL("image/png"); },
    cheer() { this.setMood("happy"); actors.forEach((a, i) => hop(a, i * 0.14)); },
    dispose() { alive = false; cancelAnimationFrame(raf); ro.disconnect(); renderer.dispose(); pmrem.dispose(); },
  };
}
