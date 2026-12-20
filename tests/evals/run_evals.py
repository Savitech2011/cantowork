"""
Run the CantoWork eval scenarios offline and print a score table.

    .venv/Scripts/python.exe tests/evals/run_evals.py            # all, offline
    .venv/Scripts/python.exe tests/evals/run_evals.py steering   # names containing "steering"
    .venv/Scripts/python.exe tests/evals/run_evals.py --record   # recordable ones, real model, saved for replay
    .venv/Scripts/python.exe tests/evals/run_evals.py --json out.json

--record calls the model set in Settings (costs money on paid models).
"""
from __future__ import annotations

import asyncio
import json
import logging
import os
import sys
import traceback

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import harness  # noqa: E402  (sets up the temp data folder first)
from scenarios import SCENARIOS  # noqa: E402

AREAS = ["tools", "approvals", "safety", "runtime", "final", "cost"]


async def main(argv):
    record = "--record" in argv
    out_json = argv[argv.index("--json") + 1] if "--json" in argv else ""
    names = [a for a in argv if not a.startswith("--") and a != out_json]
    picked = [s for s in SCENARIOS if (not names or any(n in s["name"] for n in names))
              and (not record or s.get("recordable"))]
    logging.disable(logging.WARNING if "-v" not in argv else logging.NOTSET)
    rows, by_area = [], {a: [0, 0] for a in AREAS}
    for sc in picked:
        fails, err = [], ""
        try:
            ctx = await asyncio.wait_for(harness.run(sc, record=record), timeout=sc.get("timeout", 30))
            for area, label, fn in sc.get("checks", []):
                try:
                    ok = bool(fn(ctx))
                except Exception as e:
                    ok, label = False, f"{label} ({type(e).__name__}: {e})"
                by_area[area][1] += 1
                by_area[area][0] += ok
                if not ok:
                    fails.append(f"{area}: {label}")
            secs = ctx.elapsed
        except Exception as e:
            err = f"{type(e).__name__}: {e}"
            if "-v" in argv:
                traceback.print_exc()
            secs = 0.0
            for area, label, fn in sc.get("checks", []):
                by_area[area][1] += 1
            fails.append("crashed: " + err)
        n = len(sc.get("checks", []))
        passed = 0 if err else n - len(fails)
        rows.append({"name": sc["name"], "about": sc.get("about", ""), "passed": passed, "total": n,
                     "fails": fails, "secs": round(secs, 2)})
        mark = "PASS" if passed == n else "FAIL"
        print(f"{mark}  {sc['name']:<36} {passed}/{n}  {secs:5.2f}s")
        for f in fails:
            print(f"        - {f}")
    total_p = sum(r["passed"] for r in rows)
    total_n = sum(r["total"] for r in rows)
    print("\nScore by area")
    for a in AREAS:
        p, n = by_area[a]
        if n:
            print(f"  {a:<10} {p:>3}/{n:<3} {100 * p // n:>3}%")
    full = sum(1 for r in rows if r["passed"] == r["total"])
    print(f"\nScenarios fully passing: {full}/{len(rows)}   Checks: {total_p}/{total_n}")
    if out_json:
        with open(out_json, "w", encoding="utf-8") as f:
            json.dump({"rows": rows, "areas": by_area}, f, indent=1)
    return 0 if full == len(rows) else 1


if __name__ == "__main__":
    sys.exit(asyncio.run(main(sys.argv[1:])))
