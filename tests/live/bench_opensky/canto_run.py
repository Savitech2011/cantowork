"""Runs one task through CantoWork's live engine (core/live) and prints a JSON summary line.

Usage: .venv/Scripts/python tests/live/bench_opensky/canto_run.py "<task>"
"""
import asyncio
import json
import os
import sys
import time

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
sys.path.insert(0, ROOT)
os.chdir(ROOT)

t_import = time.perf_counter()
from core.live import engine  # noqa: E402
# One-time costs a running app has already paid before any task: building the brain the
# model picker reads (~1.8 s, it lives in the app's web server) and loading the glow window.
engine.planner_models()
try:
    import utils.glow_frame  # noqa: F401
except Exception:
    pass
import_s = time.perf_counter() - t_import


async def main(task: str):
    agent = engine.LiveComputerAgent()
    picked: list[str] = []
    orig_open_first = agent._open_first

    async def open_first(models, messages, errors):
        m, res = await orig_open_first(models, messages, errors)
        picked.append(m)
        return m, res

    agent._open_first = open_first
    events = []
    t0 = time.perf_counter()

    def on_event(kind, text):
        events.append({"t": time.perf_counter() - t0, "kind": kind, "text": str(text)})

    answer = await agent.run(task, on_event=on_event)
    total = time.perf_counter() - t0
    steps = [e for e in events if e["kind"] == "step"]
    errors = [e for e in events if e["kind"] in ("error", "stopped", "denied")]
    print("BENCH " + json.dumps({
        "system": "canto:live",
        "task": task,
        "ok": not errors,
        "answer": str(answer)[:400],
        "total_s": round(total, 2),
        "first_action_s": round(steps[0]["t"], 2) if steps else None,
        "model_calls": len(picked),
        "actions": len(steps),
        "models": sorted(set(picked)),
        "import_s": round(import_s, 2),
    }), flush=True)


if __name__ == "__main__":
    asyncio.run(main(sys.argv[1]))
    os._exit(0)
