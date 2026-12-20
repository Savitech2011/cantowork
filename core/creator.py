"""
CantoWork Creator — custom tools the agent builds for the user.

In Creator mode the user describes a tool in plain words and the agent writes
it, tests it, and (after the user approves) plugs it into CantoWork, where it
works like any built-in tool. A tool can also have its own small app panel.

A custom tool is a folder in the user's data dir:

    tools/<id>/
      tool.json     name, description, icon, version, enabled, approved code hash
      tool.py       the actions (plain Python, see TOOL_GUIDE)
      panel.html    optional UI, shown in Custom tools and able to call the actions
      data/         the tool's own working folder (its cwd when it runs)
      .versions/N/  every earlier version, for rollback

Safety model:
  - Tool code always runs in a separate Python process with a timeout, so a
    broken tool can't crash or hang CantoWork.
  - A tool only joins the agent's toolbox once the user approved it, and the
    approval is tied to a hash of its code: any later edit switches it off
    until the user approves again.
"""

from __future__ import annotations

import asyncio
import hashlib
import json
import os
import re
import shutil
import time

import config
from utils.logger import get_logger

log = get_logger(__name__)

ROOT = os.path.join(config.get_data_dir(), "tools")
_ID_RE = re.compile(r"^[a-z][a-z0-9_]{1,31}$")
CODE_FILES = ("tool.py", "panel.html")
CALL_TIMEOUT = 60
MAX_OUT = 20_000

TOOL_GUIDE = r"""
--- CREATOR MODE: building custom tools ---
You are in Creator mode. The user wants you to BUILD things into CantoWork: new tools (and optional
mini-app panels) that stay in the app and work like built-in tools. Use the 'creator' tool:

  1. creator action=inspect            → see the built-in tools and existing custom tools first; don't
                                          rebuild something that already exists.
  2. creator action=write              → id (snake_case), name, description, icon (one of: box, chart,
                                          users, invoice, calendar, list, mail, calculator, globe, file, bolt,
                                          wallet, cart, clock, tag, star),
                                          tool_py (full file), panel_html (optional full file).
  3. creator action=test               → runs every action in a separate process (with each action's
                                          `example` args) and shows the outputs. Fix and re-test until clean.
  4. creator action=enable             → the user sees an approval card; once allowed the actions become
                                          your tools immediately, named <id>__<action>.
  Also: read, list, disable, rollback (to an earlier version), delete.

tool.py contract (plain Python 3.12, standard library + whatever CantoWork already has installed,
e.g. requests, httpx, PIL, numpy, pandas, bs4, yaml):

    from canto_tool import action, data_dir

    @action("Convert an amount between currencies",
            amount="number: how much to convert",
            to="string: target currency code, e.g. EUR",
            example={"amount": 10, "to": "EUR"})
    def convert(amount, to="EUR"):
        ...
        return {"amount": 9.2, "currency": "EUR"}   # str, number, dict or list

  - One @action per thing the tool can do. Keyword args describe parameters as "type: description"
    (types: string, number, integer, boolean, array, object). Parameters with a default are optional.
  - `example` = arguments `test` runs the action with. EVERY action needs one (a test with nothing to
    run fails), except actions with side effects (sending, deleting, spending money) — leave example
    out of those only, and say why in the description.
  - async def is fine. Raise an Exception with a clear message on bad input.
  - data_dir() is the tool's own folder for files it saves (JSON stores, downloads, caches).
  - Never hard-code secrets. If an API key is needed, read os.environ and tell the user what to set.
  - Each call runs in a fresh process (60 s limit), so keep state in files under data_dir().

panel.html (optional, but give data tools one): the tool's own page in the Custom tools workspace. It must
  look like a polished, professional product screen, never a bare form. CantoWork's design system and panel kit
  are injected for you (Inter font, light/dark tokens). Don't add your own fonts, colours or <style> for things
  the kit already does; no inline style="" on inputs or buttons; no alert().
  Structure:
    <div class="cp-page">
      <div class="cp-header"><div><h1>Clients</h1><p>Everyone you're working with</p></div>
        <div class="cp-actions"><button class="secondary">Export</button><button class="primary">Add client</button></div></div>
      <div class="cp-grid cols-4"> 4× <div class="cp-stat"><span class="cp-stat-label">Open deals</span>
        <span class="cp-stat-value">12</span><span class="cp-stat-foot"><span class="cp-delta up">+8%</span> vs last month</span></div></div>
      <div class="cp-card flush"><div class="cp-card-head"><h3>All clients</h3><div class="cp-actions">…</div></div><div id="list"></div></div>
    </div>
  Components: cp-card (+ .flush with .cp-card-head), cp-grid cols-2|3|4|split, cp-row, cp-stack, cp-stat, cp-delta up|down,
    cp-form cols-2|3 with cp-field (label + input/select/textarea + cp-hint) and cp-form-actions, buttons
    (default dark, .primary iris, .secondary, .ghost, .danger, .sm), cp-badge green|amber|red|blue|gray, cp-tabs/cp-tab.on,
    cp-chips/cp-chip.on, cp-toolbar with cp-search, cp-empty, cp-board/cp-col/cp-tile (pipelines), cp-progress,
    cp-dialog (<dialog>), td.num / .cp-num for numbers, .cp-noprint for screen-only parts.
  Helpers (CantoTool.ui): toast(text, isError), money(n, "USD"), num(n), date(iso), ago(iso), esc(s),
    badge(text, color), table(el, rows, [{key, label, num, strong, render(row)}], {empty, emptyHint, onRow}),
    bars(el, [{label, value}], fmt), hbars(el, …), confirm(text, okLabel) → Promise<bool>, values(form) → {name: value}.
  Call actions with   const r = await CantoTool.run("convert", {amount: 5, to: "EUR"}, "Converted");
    (shows a toast on errors and returns null) or CantoTool.call(...) (throws). Every list needs an empty state;
  every number gets its unit; dates are human ("3 Dec 2026"). No external CDNs.

Write complete files every time (no placeholders). Keep the user posted in plain words: what you're
building, the test results, and that they need to approve it. Explain anything that needs their setup.
"""

# ── the helper module + runner every tool process gets ────────────────────

RUNNER = r'''
import asyncio, inspect, json, os, sys, traceback, types

_ACTIONS = {}

def action(description, example=None, **params):
    def wrap(fn):
        _ACTIONS[fn.__name__] = {"fn": fn, "description": description, "params": params, "example": example}
        return fn
    return wrap

def data_dir():
    return os.environ.get("CANTO_TOOL_DATA", os.getcwd())

mod = types.ModuleType("canto_tool")
mod.action, mod.data_dir = action, data_dir
sys.modules["canto_tool"] = mod

def _schema():
    out = []
    for name, a in _ACTIONS.items():
        sig = inspect.signature(a["fn"])
        props, required = {}, []
        for pname, p in sig.parameters.items():
            if p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD):
                continue
            if pname in a["params"]:
                spec = str(a["params"][pname])
            else:   # no description given: infer the type from the annotation / default
                hint = p.annotation if p.annotation is not inspect.Parameter.empty else (
                    type(p.default) if p.default not in (inspect.Parameter.empty, None) else str)
                spec = {int: "integer", float: "number", bool: "boolean", list: "array",
                        dict: "object"}.get(hint, "string") + ":"
            typ, _, desc = spec.partition(":")
            typ = typ.strip().lower() or "string"
            if typ not in ("string", "number", "integer", "boolean", "array", "object"):
                desc, typ = spec, "string"
            prop = {"type": typ, "description": desc.strip()}
            if typ == "array":
                prop["items"] = {}
            props[pname] = prop
            if p.default is inspect.Parameter.empty:
                required.append(pname)
        out.append({"name": name, "description": a["description"], "parameters":
                    {"type": "object", "properties": props, "required": required},
                    "example": a["example"]})
    return out

def _emit(obj):
    sys.stdout.write("\n<<CANTO_RESULT>>" + json.dumps(obj, default=str) + "<<END>>\n")
    sys.stdout.flush()

def main():
    tool_dir, mode = sys.argv[1], sys.argv[2]
    sys.path.insert(0, tool_dir)
    try:
        src = open(os.path.join(tool_dir, "tool.py"), encoding="utf-8").read()
        code = compile(src, "tool.py", "exec")
        g = {"__name__": "canto_custom_tool", "__file__": os.path.join(tool_dir, "tool.py")}
        exec(code, g)
    except Exception:
        _emit({"ok": False, "error": "tool.py failed to load:\n" + traceback.format_exc(limit=4)})
        return
    if mode == "describe":
        _emit({"ok": True, "actions": _schema()})
        return
    name = sys.argv[3]
    args = json.loads(sys.stdin.read() or "{}")
    a = _ACTIONS.get(name)
    if not a:
        _emit({"ok": False, "error": f"no action '{name}'. Actions: {', '.join(_ACTIONS)}"})
        return
    try:
        res = a["fn"](**args)
        if inspect.iscoroutine(res):
            res = asyncio.run(res)
        _emit({"ok": True, "result": res})
    except Exception as e:
        _emit({"ok": False, "error": f"{type(e).__name__}: {e}", "trace": traceback.format_exc(limit=3)})

main()
'''


def _runner_path() -> str:
    os.makedirs(ROOT, exist_ok=True)
    p = os.path.join(ROOT, "_canto_runner.py")
    try:
        if not os.path.exists(p) or open(p, encoding="utf-8").read() != RUNNER:
            with open(p, "w", encoding="utf-8") as f:
                f.write(RUNNER)
    except OSError:
        pass
    return p


# ── store ─────────────────────────────────────────────────────────────────

def _dir(tid: str) -> str:
    if not _ID_RE.match(tid or ""):
        raise ValueError("id must be snake_case: a letter, then letters/digits/underscores (2-32 chars)")
    return os.path.join(ROOT, tid)


def _read(path: str, default=""):
    try:
        with open(path, encoding="utf-8") as f:
            return f.read()
    except OSError:
        return default


def manifest(tid: str) -> dict | None:
    raw = _read(os.path.join(_dir(tid), "tool.json"), "")
    if not raw:
        return None
    try:
        return json.loads(raw)
    except ValueError:
        return None


def _save_manifest(tid: str, m: dict):
    with open(os.path.join(_dir(tid), "tool.json"), "w", encoding="utf-8") as f:
        json.dump(m, f, indent=2)


def code_hash(tid: str) -> str:
    h = hashlib.sha256()
    for name in CODE_FILES:
        h.update(name.encode())
        h.update(_read(os.path.join(_dir(tid), name)).encode("utf-8"))
    return h.hexdigest()[:20]


def list_tools() -> list[dict]:
    out = []
    if not os.path.isdir(ROOT):
        return out
    for tid in sorted(os.listdir(ROOT)):
        if not _ID_RE.match(tid):
            continue
        m = manifest(tid)
        if m:
            m = dict(m)
            m["changed_since_approval"] = bool(m.get("approved_hash")) and m["approved_hash"] != code_hash(tid)
            m["has_panel"] = os.path.exists(os.path.join(_dir(tid), "panel.html"))
            m["versions"] = versions(tid)
            out.append(m)
    return out


def write_tool(tid: str, name: str, description: str, tool_py: str, panel_html: str | None = None,
               icon: str = "") -> dict:
    """Create or update a tool. Keeps the previous version for rollback and
    switches the tool off if its code no longer matches what was approved."""
    d = _dir(tid)
    if not tool_py or "@action" not in tool_py:
        raise ValueError("tool_py must define at least one @action (see the Creator guide)")
    compile(tool_py, "tool.py", "exec")   # syntax errors surface right away
    old = manifest(tid)
    os.makedirs(os.path.join(d, "data"), exist_ok=True)
    if old:
        vdir = os.path.join(d, ".versions", str(old.get("version", 1)))
        os.makedirs(vdir, exist_ok=True)
        for fn in CODE_FILES + ("tool.json",):
            src = os.path.join(d, fn)
            if os.path.exists(src):
                shutil.copy2(src, os.path.join(vdir, fn))
    with open(os.path.join(d, "tool.py"), "w", encoding="utf-8") as f:
        f.write(tool_py)
    panel_path = os.path.join(d, "panel.html")
    if panel_html is not None:
        if panel_html.strip():
            with open(panel_path, "w", encoding="utf-8") as f:
                f.write(panel_html)
        elif os.path.exists(panel_path):
            os.remove(panel_path)
    now = time.time()
    m = {
        "id": tid,
        "name": (name or (old or {}).get("name") or tid.replace("_", " ").title())[:60],
        "description": (description or (old or {}).get("description") or "")[:400],
        # an icon name from the Custom tools set (box, chart, users, …); old tools may still carry an emoji
        "icon": re.sub(r"[^a-z]", "", (icon or (old or {}).get("icon") or "box").lower())[:16] or "box",
        "version": int((old or {}).get("version", 0)) + 1,
        "created": (old or {}).get("created", now),
        "updated": now,
        "enabled": bool((old or {}).get("enabled")),
        "approved_hash": (old or {}).get("approved_hash", ""),
        "actions": (old or {}).get("actions", []),
        "tested": False,
    }
    for keep in ("template", "template_name"):       # added from a template: keep that through edits
        if (old or {}).get(keep):
            m[keep] = old[keep]
    if m["enabled"] and m["approved_hash"] != code_hash(tid):
        m["enabled"] = False      # edited after approval → needs the user's OK again
    _save_manifest(tid, m)
    return m


def versions(tid: str) -> list[int]:
    vd = os.path.join(_dir(tid), ".versions")
    if not os.path.isdir(vd):
        return []
    return sorted(int(v) for v in os.listdir(vd) if v.isdigit())


def rollback(tid: str, version: int | None = None) -> dict:
    vs = versions(tid)
    if not vs:
        raise ValueError("there is no earlier version to go back to")
    v = int(version) if version else vs[-1]
    if v not in vs:
        raise ValueError(f"version {v} doesn't exist; available: {vs}")
    vdir = os.path.join(_dir(tid), ".versions", str(v))
    tool_py = _read(os.path.join(vdir, "tool.py"))
    panel = _read(os.path.join(vdir, "panel.html")) if os.path.exists(os.path.join(vdir, "panel.html")) else ""
    old = json.loads(_read(os.path.join(vdir, "tool.json"), "{}") or "{}")
    return write_tool(tid, old.get("name", ""), old.get("description", ""), tool_py, panel, old.get("icon", ""))


def delete_tool(tid: str):
    d = _dir(tid)
    if os.path.isdir(d):
        trash = os.path.join(ROOT, ".trash", f"{tid}-{int(time.time())}")
        os.makedirs(os.path.dirname(trash), exist_ok=True)
        shutil.move(d, trash)   # recoverable, not wiped


def set_enabled(tid: str, on: bool) -> dict:
    m = manifest(tid)
    if not m:
        raise ValueError(f"no custom tool '{tid}'")
    m["enabled"] = bool(on)
    if on:
        m["approved_hash"] = code_hash(tid)
    _save_manifest(tid, m)
    return m


# ── running tool code (always out of process) ─────────────────────────────

async def _run(tid: str, mode: str, name: str = "", args: dict | None = None,
               timeout: float = CALL_TIMEOUT, data: str | None = None) -> dict:
    """data: run against another data folder (tests use a throwaway copy)."""
    from core.engine import runtime
    d = _dir(tid)
    argv = runtime.python_argv(_runner_path()) + [d, mode] + ([name] if name else [])
    env = dict(os.environ, CANTO_TOOL_DATA=data or os.path.join(d, "data"), PYTHONIOENCODING="utf-8",
               PYTHONDONTWRITEBYTECODE="1", CANTO_DATA_ROOT=config.get_data_dir())
    os.makedirs(env["CANTO_TOOL_DATA"], exist_ok=True)
    proc = await asyncio.create_subprocess_exec(
        *argv, cwd=env["CANTO_TOOL_DATA"], env=env,
        stdin=asyncio.subprocess.PIPE, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
        creationflags=runtime.creation_flags())
    try:
        out, err = await asyncio.wait_for(proc.communicate(json.dumps(args or {}).encode()), timeout)
    except asyncio.TimeoutError:
        runtime.kill_tree(proc.pid)
        return {"ok": False, "error": f"timed out after {int(timeout)} s"}
    text = out.decode("utf-8", "replace")
    m = re.search(r"<<CANTO_RESULT>>(.*)<<END>>", text, re.S)
    printed = (text[:m.start()] if m else text).strip()
    if not m:
        return {"ok": False, "error": "the tool process ended without a result",
                "stderr": err.decode("utf-8", "replace")[-3000:], "printed": printed[-2000:]}
    res = json.loads(m.group(1))
    if printed:
        res["printed"] = printed[-2000:]
    return res


async def describe(tid: str) -> dict:
    res = await _run(tid, "describe", timeout=30)
    if res.get("ok"):
        m = manifest(tid)
        if m is not None:
            m["actions"] = res["actions"]
            _save_manifest(tid, m)
    return res


async def call(tid: str, action_name: str, args: dict | None = None) -> dict:
    return await _run(tid, "call", action_name, args or {})


async def test(tid: str) -> dict:
    """Load the tool, then run every action that has an example."""
    desc = await describe(tid)
    if not desc.get("ok"):
        return {"ok": False, "load_error": desc.get("error") or desc.get("stderr"), "results": []}
    results, ok = [], True
    # Tests run against a throwaway copy of the tool's data, so trying out
    # "add a client" or "create an invoice" never leaves example records behind.
    sandbox = os.path.join(ROOT, ".sandbox", f"{tid}-{int(time.time() * 1000)}")
    real = os.path.join(_dir(tid), "data")
    try:
        if os.path.isdir(real):
            shutil.copytree(real, sandbox)
        else:
            os.makedirs(sandbox, exist_ok=True)
        for a in desc["actions"]:
            if a.get("example") is None:
                results.append({"action": a["name"], "skipped": "no example (side effects?)"})
                continue
            t0 = time.time()
            r = await _run(tid, "call", a["name"], a["example"], data=sandbox)
            r = {"action": a["name"], "args": a["example"], "secs": round(time.time() - t0, 1), **r}
            if isinstance(r.get("result"), (str, list, dict)):
                r["result"] = _clip_json(r["result"], 3000)
            ok = ok and r.get("ok", False)
            results.append(r)
    finally:
        shutil.rmtree(sandbox, ignore_errors=True)
    ran = [r for r in results if "skipped" not in r]
    if not desc["actions"] or not ran:
        ok = False   # nothing actually ran: that's not a passing test
    m = manifest(tid)
    if m is not None:
        m["tested"], m["test_ok"], m["tested_at"] = True, ok, time.time()
        _save_manifest(tid, m)
    res = {"ok": ok, "actions": [a["name"] for a in desc["actions"]], "results": results}
    if desc["actions"] and not ran:
        res["note"] = ("No action ran because none has an `example`. Add example={...} to every action that "
                       "has no side effects, then test again.")
    return res


def _clip_json(v, n: int):
    s = v if isinstance(v, str) else json.dumps(v, default=str)
    return v if len(s) <= n else s[:n] + f"… ({len(s) - n} more chars)"


# ── joining the agent's toolbox ──────────────────────────────────────────

def _skill_name(tid: str, action_name: str) -> str:
    return f"{tid}__{action_name}"[:64]


def make_skills() -> list:
    """BaseSkill wrappers for every action of every enabled, approved tool."""
    from skills.base_skill import BaseSkill, SkillResult

    class CustomToolAction(BaseSkill):
        def __init__(self, m: dict, a: dict):
            self.m, self.a = m, a

        @property
        def name(self) -> str:
            return _skill_name(self.m["id"], self.a["name"])

        @property
        def description(self) -> str:
            return f"[Custom tool · {self.m['name']}] {self.a.get('description', '')}"[:1000]

        def get_tool_definition(self) -> dict:
            return {"type": "function", "function": {
                "name": self.name, "description": self.description,
                "parameters": self.a.get("parameters") or {"type": "object", "properties": {}}}}

        async def execute(self, progress_callback=None, **kwargs) -> SkillResult:
            m = manifest(self.m["id"])
            if not m or not m.get("enabled") or m.get("approved_hash") != code_hash(self.m["id"]):
                return SkillResult(success=False, data="", error=(
                    f"The custom tool '{self.m['name']}' changed or was switched off; it needs the user's "
                    "approval again (creator action=enable)."))
            res = await call(self.m["id"], self.a["name"], kwargs)
            if not res.get("ok"):
                return SkillResult(success=False, data=res.get("printed", ""), error=res.get("error", "failed"))
            out = res.get("result")
            text = out if isinstance(out, str) else json.dumps(out, ensure_ascii=False, default=str, indent=1)
            return SkillResult(success=True, data=text[:MAX_OUT])

    out = []
    for m in list_tools():
        if not m.get("enabled") or m.get("changed_since_approval"):
            continue
        for a in m.get("actions") or []:
            out.append(CustomToolAction(m, a))
    return out


def sync_orchestrator(orch=None):
    """(Re)register custom tools on the running orchestrator and tell the brain."""
    if orch is None:
        try:
            from core import web_server
            orch = web_server._orchestrator
        except Exception:
            orch = None
    if orch is None:
        return 0
    for k in [k for k, s in orch.skills.items() if getattr(s, "_cw_custom", False)]:
        del orch.skills[k]
    n = 0
    for s in make_skills():
        if s.name in orch.skills:      # never shadow a built-in tool
            continue
        s._cw_custom = True
        s.orchestrator = orch
        orch.skills[s.name] = s
        n += 1
    try:
        orch._sync_brain_tools()
        brain = getattr(orch, "brain", None)
        if brain is not None and hasattr(brain, "custom_tools_note"):
            on = [s for s in orch.skills.values() if getattr(s, "_cw_custom", False)]
            note = ""
            if on:
                note = ("--- CUSTOM TOOLS (built in Creator mode, approved by the user, ON right now) ---\n"
                        + "".join(f"- {s.name}: {s.description}\n" for s in on)
                        + "These are real tools you can call now, whatever earlier messages said about them.\n")
            if note != brain.custom_tools_note:
                brain.custom_tools_note = note
                brain._update_system_prompt(force=True)
    except Exception as e:
        log.warning("custom tools: brain sync failed: %s", e)
    return n


def builtin_tools(orch=None) -> list[dict]:
    """What CantoWork can already do — for Creator's 'inspect'."""
    if orch is None:
        try:
            from core import web_server
            orch = web_server._orchestrator
        except Exception:
            orch = None
    if orch is None:
        return []
    seen, out = set(), []
    for name, s in orch.skills.items():
        if getattr(s, "_cw_custom", False) or id(s) in seen:
            continue
        seen.add(id(s))
        try:
            desc = s.get_tool_definition()["function"].get("description", "")
        except Exception:
            desc = ""
        out.append({"name": name, "description": desc.split(". ")[0][:160]})
    return out


# ── panels ────────────────────────────────────────────────────────────────

PANEL_HEAD = """<meta name="viewport" content="width=device-width, initial-scale=1">
<link rel="stylesheet" href="/hud/canto-ui.css?v=3">
<link rel="stylesheet" href="/hud/canto-panel.css?v=4">
<script>
window.CantoTool = {
  id: %s,
  async call(action, args) {
    const r = await fetch("/api/custom-tools/" + this.id + "/call", {
      method: "POST", headers: {"Content-Type": "application/json"},
      body: JSON.stringify({action, args: args || {}})});
    const j = await r.json();
    if (!j.ok) throw new Error(j.error || "failed");
    return j.result;
  }
};
</script>
<script src="/hud/canto-kit.js?v=3"></script>
<script src="/hud/canto-panel.js?v=2"></script>
"""


def panel_page(tid: str) -> str | None:
    html = _read(os.path.join(_dir(tid), "panel.html"))
    if not html:
        return None
    head = PANEL_HEAD % json.dumps(tid)
    if re.search(r"<head[^>]*>", html, re.I):
        return re.sub(r"(<head[^>]*>)", lambda m: m.group(1) + head, html, count=1, flags=re.I)
    return "<!doctype html><html><head><meta charset='utf-8'>" + head + "</head><body>" + html + "</body></html>"
