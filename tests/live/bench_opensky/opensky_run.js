// Runs one task through Opensky's headless CLI and prints a JSON summary line.
// Usage: node opensky_run.js <opensky dir> <provider> <task> [model]
// Steps are approved automatically (like Opensky's "never review" setting),
// so the timing has no human in it. Our engine only stops for sends/deletes.
const path = require("node:path");
const [, , dir, provider, task, model] = process.argv;
const { main } = require(path.join(dir, "app/headless/cli.js"));

// Opensky's own Windows capture (a PowerShell script per frame) is blocked by
// Windows Defender here, so frames come from one long-lived helper (grab.py).
// Geometry and pointer reads stay Opensky's own (user32 through koffi).
const { spawn } = require("node:child_process");
const { createInterface } = require("node:readline");
const capture = require(path.join(dir, "app/headless/capture.js"));
const grabber = spawn(process.env.BENCH_PY || "python", [path.join(__dirname, "grab.py")], {
  stdio: ["pipe", "pipe", "inherit"],
});
const replies = createInterface({ input: grabber.stdout });
const waiting = [];
replies.on("line", (l) => waiting.shift()?.(l));
const ask = (cmd) =>
  new Promise((resolve, reject) => {
    waiting.push((l) => (l.startsWith("ERR") ? reject(Error(l)) : resolve(l)));
    grabber.stdin.write(cmd + "\n");
  });
let frames = 0,
  frameMs = 0;
function createScreen(opts) {
  const own = capture.createScreen(opts);
  return {
    ...own,
    async frame() {
      const t = performance.now();
      const b64 = await ask("frame");
      frames++;
      frameMs += performance.now() - t;
      return "data:image/jpeg;base64," + b64;
    },
    async crop(r) {
      return "data:image/png;base64," + (await ask(`crop ${r.x} ${r.y} ${r.w} ${r.h}`));
    },
  };
}

const t0 = performance.now();
const events = [];
const stdout = {
  write(chunk, cb) {
    for (const line of String(chunk).split("\n")) {
      if (!line.trim()) continue;
      try {
        events.push({ t: (performance.now() - t0) / 1000, ...JSON.parse(line) });
      } catch {}
    }
    cb?.();
    return true;
  },
};
const stderr = { write: (s) => (process.stderr.write(s), true) };
const argv = ["--provider", provider, "--json", ...(model ? ["--model", model] : []), task];

main({
  argv,
  stdout,
  stderr,
  approve: async () => {},
  createScreen,
}).then((code) => {
  const total = (performance.now() - t0) / 1000;
  const actions = events.filter((e) => e.type === "action");
  const end = events.find((e) => e.type === "done" || e.type === "error");
  const models = [
    ...new Set(
      events
        .filter((e) => e.type === "status" && /^Model: /.test(e.text))
        .map((e) => e.text.slice(7)),
    ),
  ];
  const summary = {
    system: "opensky:" + provider,
    task,
    ok: end?.type === "done",
    answer: end?.text || end?.message || "",
    total_s: +total.toFixed(2),
    first_action_s: actions[0] ? +actions[0].t.toFixed(2) : null,
    model_calls: actions.length + (end?.type === "done" ? 1 : 0),
    actions: actions.reduce((n, a) => n + a.steps.length, 0),
    models,
    exit: code,
    frames,
    avg_frame_ms: frames ? Math.round(frameMs / frames) : null,
  };
  grabber.kill();
  process.stdout.write("BENCH " + JSON.stringify(summary) + "\n", () => process.exit(0));
});
