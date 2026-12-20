---
name: python-projects
description: Set up and run Python projects cleanly on Windows — virtual environments, dependencies, running scripts, fixing import and version errors.
---

# Python projects

## Find the right Python
`py -0p` lists installed versions (Windows launcher). `python --version`, `where python`.
If none: `winget install Python.Python.3.12`, or use `uv` (`winget install astral-sh.uv`).

## New or cloned project
```powershell
cd <project>
py -3.12 -m venv .venv            # or: uv venv
.\.venv\Scripts\python -m pip install -U pip
.\.venv\Scripts\python -m pip install -r requirements.txt   # or: pip install -e . / uv sync
```
Always call the venv's interpreter explicitly (`.\.venv\Scripts\python …`) — the
workbench shell doesn't keep an activated venv between commands.

## Run
`.\.venv\Scripts\python main.py` · tests `.\.venv\Scripts\python -m pytest -q` ·
long-running servers with `run_command` `background=true`.

## Common errors
| Error | Usual fix |
|---|---|
| `ModuleNotFoundError: x` | Installed into a different Python. Install with the same interpreter that runs the script (`<python> -m pip install x`). Check the package name differs from the import (e.g. `opencv-python` → `cv2`, `pillow` → `PIL`). |
| `pip` builds fail (needs C++) | Use a version with wheels for your Python, or install "Build Tools for Visual Studio". |
| `SyntaxError` on valid code | Python too old for the syntax; check `requires-python`. |
| `UnicodeEncodeError` in console | `set PYTHONUTF8=1` or write output to a file with `encoding="utf-8"`. |
| Permission denied writing to site-packages | You're using the system Python — use a venv. |
| `ImportError` from your own package | Run from the project root, or `pip install -e .`. |

## Dependencies
- Pin what works: `pip freeze > requirements.txt` (apps) or version ranges in
  `pyproject.toml` (libraries).
- Find what's outdated: `pip list --outdated`. Upgrade one at a time and re-run tests.
