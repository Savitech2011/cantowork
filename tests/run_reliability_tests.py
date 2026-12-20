"""Minimal runner for tests/test_reliability_upgrade.py when pytest isn't installed.

    .venv/Scripts/python.exe tests/run_reliability_tests.py
"""
import inspect
import os
import sys
import tempfile
import traceback
import types

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.modules.setdefault("pytest", types.SimpleNamespace(fixture=lambda *a, **k: (lambda f: f)))
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
import test_reliability_upgrade as T  # noqa: E402


class MonkeyPatch:
    def __init__(self):
        self._undo = []

    def setattr(self, obj, name, value, raising=True):
        old = getattr(obj, name, None)
        had = hasattr(obj, name)
        setattr(obj, name, value)
        self._undo.append((obj, name, old, had))

    def undo(self):
        for obj, name, old, had in reversed(self._undo):
            if had:
                setattr(obj, name, old)
            else:
                try:
                    delattr(obj, name)
                except Exception:
                    pass


def main():
    passed = failed = 0
    for name, fn in sorted(vars(T).items(), key=lambda kv: getattr(kv[1], "__code__", None) and kv[1].__code__.co_firstlineno or 0):
        if not name.startswith("test_") or not callable(fn):
            continue
        mp = MonkeyPatch()
        kwargs = {}
        params = inspect.signature(fn).parameters
        try:
            if "monkeypatch" in params:
                kwargs["monkeypatch"] = mp
            if "brain" in params:
                kwargs["brain"] = T.brain(mp)
            if "tmp_path" in params:
                kwargs["tmp_path"] = tempfile.mkdtemp()
            fn(**kwargs)
            passed += 1
            print(f"PASS  {name}")
        except Exception:
            failed += 1
            print(f"FAIL  {name}")
            traceback.print_exc(limit=4)
        finally:
            mp.undo()
    print(f"\n{passed} passed, {failed} failed")
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
