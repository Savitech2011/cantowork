"""Speed test: CantoWork live control (core/live) vs Opensky with the same model lineup.

Runs each task on each system, closes the app the task opened between runs, and
writes results to reports/live-control/bench-opensky-<date>.json plus a table on stdout.

Usage: .venv/Scripts/python tests/live/bench_opensky/bench.py [--runs N] [--systems canto,opensky:lineup]
Needs: D:/agent-research-src/opensky (with app/lineup.js), keys in .env.
It moves the real mouse and keyboard: leave the PC alone while it runs.
"""
import argparse
import json
import os
import re
import statistics
import subprocess
import sys
import time
from datetime import date

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
HERE = os.path.dirname(os.path.abspath(__file__))
OPENSKY = os.environ.get("OPENSKY_DIR", "D:/agent-research-src/opensky")
PY = os.path.join(ROOT, ".venv", "Scripts", "python.exe")

TASKS = [
    {"id": "calc-mul", "text": "Open Calculator and work out 127 times 49.",
     "expect": r"6,?223", "close": ["CalculatorApp.exe"]},
    {"id": "calc-div", "text": "Open Calculator and work out 3456 divided by 12.",
     "expect": r"\b288\b", "close": ["CalculatorApp.exe"]},
    {"id": "settings-display", "text": "Open the Windows Settings app and go to the Display page.",
     "expect": r"display", "close": ["SystemSettings.exe"]},
]


def load_env() -> dict:
    env = dict(os.environ)
    path = os.path.join(ROOT, ".env")
    if os.path.exists(path):
        for line in open(path, encoding="utf-8"):
            m = re.match(r"\s*([A-Z0-9_]+)\s*=\s*(.*)\s*$", line)
            if m and m.group(1) not in env:
                env[m.group(1)] = m.group(2).strip().strip('"').strip("'")
    if env.get("GOOGLE_GEMINI_API_KEY") and not env.get("GEMINI_API_KEY"):
        env["GEMINI_API_KEY"] = env["GOOGLE_GEMINI_API_KEY"]
    env["PYTHONIOENCODING"] = "utf-8"
    env["BENCH_PY"] = PY
    return env


def running(image: str) -> bool:
    out = subprocess.run(["tasklist", "/FI", f"IMAGENAME eq {image}"], capture_output=True, text=True).stdout
    return image.lower() in out.lower()


def close_apps(images, were_running):
    for image in images:
        if image in were_running:
            continue                      # the user had it open before the test: leave it
        if running(image):
            subprocess.run(["taskkill", "/IM", image, "/F"], capture_output=True)
    time.sleep(1.5)


def run_one(system: str, task: dict, env: dict) -> dict:
    if system == "canto":
        cmd = [PY, os.path.join(HERE, "canto_run.py"), task["text"]]
    else:
        provider = system.split(":", 1)[1]
        cmd = ["node", os.path.join(HERE, "opensky_run.js"), OPENSKY, provider, task["text"]]
    t0 = time.perf_counter()
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, encoding="utf-8", errors="replace",
                           env=env, cwd=ROOT, timeout=300)
        out, err = p.stdout, p.stderr
    except subprocess.TimeoutExpired as e:
        out, err = (e.stdout or ""), "timeout after 300 s"
        if isinstance(out, bytes):
            out = out.decode("utf-8", "replace")
    wall = time.perf_counter() - t0
    line = next((ln for ln in out.splitlines()[::-1] if ln.startswith("BENCH ")), None)
    if not line:
        return {"system": system, "task": task["text"], "ok": False, "total_s": round(wall, 2),
                "answer": "", "error": (err or out)[-600:]}
    r = json.loads(line[6:])
    r["process_s"] = round(wall, 2)
    r["correct"] = bool(r.get("ok")) and bool(re.search(task["expect"], r.get("answer", ""), re.I))
    return r


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--runs", type=int, default=1)
    ap.add_argument("--systems", default="canto,opensky:lineup")
    ap.add_argument("--tasks", default=",".join(t["id"] for t in TASKS))
    a = ap.parse_args()
    env = load_env()
    systems = a.systems.split(",")
    tasks = [t for t in TASKS if t["id"] in a.tasks.split(",")]
    were_running = {img for t in tasks for img in t["close"] if running(img)}
    results = []
    for n in range(a.runs):
        for task in tasks:
            # alternate who goes first so warm caches / rate limits don't favour one side
            order = systems if (n + tasks.index(task)) % 2 == 0 else systems[::-1]
            for system in order:
                close_apps(task["close"], were_running)
                r = run_one(system, task, env)
                r["task_id"], r["run"] = task["id"], n + 1
                results.append(r)
                print(f"{system:18} {task['id']:17} run {n + 1}: "
                      f"{r.get('total_s')} s  first action {r.get('first_action_s')} s  "
                      f"calls {r.get('model_calls')}  correct={r.get('correct')}  {r.get('models', '')}"
                      + (f"  ERR {r.get('error', '')[:200]}" if r.get("error") else ""), flush=True)
                time.sleep(3)
        close_apps([i for t in tasks for i in t["close"]], were_running)

    print("\nMedian per task (correct runs only, all runs in brackets):")
    for task in tasks:
        for system in systems:
            rs = [r for r in results if r["task_id"] == task["id"] and r["system"].startswith(system.split(":")[0])
                  and (system == "canto" or r["system"] == "opensky:" + system.split(":")[1])]
            good = [r["total_s"] for r in rs if r.get("correct")]
            allt = [r["total_s"] for r in rs]
            med = f"{statistics.median(good):.1f} s" if good else "—"
            print(f"  {task['id']:17} {system:18} {med:>8}  ({len(good)}/{len(rs)} correct, all: {allt})")

    out = os.path.join(ROOT, "reports", "live-control", f"bench-opensky-{date.today()}.json")
    with open(out, "w", encoding="utf-8") as f:
        json.dump(results, f, indent=1)
    print("\nSaved", out)


if __name__ == "__main__":
    main()
