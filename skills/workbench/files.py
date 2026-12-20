"""
CantoWork Workbench — precise file work

read_file     a page of a text file with line numbers
write_file    create a file or replace its whole content
edit_file     exact find-and-replace edits, one or many, applied all-or-nothing
search_files  search file contents (regex) or file names (glob) under a folder

Relative paths resolve against the session's working folder (shared with
run_command). Overwritten and edited files are backed up first, so a bad edit
can always be undone from the backups folder.
"""

import asyncio
import datetime
import fnmatch
import json
import os
import re
import shutil

from core.engine import runtime
from skills.workbench.base import WorkbenchTool, fail, ok
from skills.workbench.shell import session_cwd
from utils.logger import get_logger

log = get_logger(__name__)

_PAGE = 400                       # lines per read by default
_MAX_PAGE = 2000
_MAX_LINE = 2000                  # characters per line before it is cut
_SKIP_DIRS = {".git", ".hg", ".svn", "node_modules", "__pycache__", ".venv", "venv",
              ".mypy_cache", ".pytest_cache", ".next", "dist", "build", ".idea", ".tox"}


def _path(p: str) -> str:
    return runtime.resolve_path(p, session_cwd())


def _backup_dir() -> str:
    from utils.paths import get_data_dir
    d = os.path.join(get_data_dir(), "backups", "files")
    os.makedirs(d, exist_ok=True)
    return d


def _backup(path: str) -> str | None:
    if not os.path.isfile(path):
        return None
    try:
        stamp = datetime.datetime.now().strftime("%Y%m%d-%H%M%S-%f")
        dest = os.path.join(_backup_dir(), f"{stamp}__{os.path.basename(path)}")
        shutil.copy2(path, dest)
        return dest
    except OSError as e:
        log.warning("Backup of %s failed: %s", path, e)
        return None


def _looks_binary(path: str) -> bool:
    try:
        with open(path, "rb") as f:
            chunk = f.read(8192)
    except OSError:
        return False
    return b"\x00" in chunk


def _read_text(path: str) -> tuple[str, str]:
    """→ (text, newline style). Text is returned with '\\n' newlines."""
    with open(path, "rb") as f:
        raw = f.read()
    for enc in ("utf-8-sig", "utf-16") if raw[:2] in (b"\xff\xfe", b"\xfe\xff") else ("utf-8-sig",):
        try:
            text = raw.decode(enc)
            break
        except UnicodeDecodeError:
            continue
    else:
        text = raw.decode("cp1252", errors="replace")
    newline = "\r\n" if "\r\n" in text else "\n"
    return text.replace("\r\n", "\n"), newline


def _write_text(path: str, text: str, newline: str = "\n"):
    os.makedirs(os.path.dirname(path) or ".", exist_ok=True)
    tmp = path + ".cw-tmp"
    with open(tmp, "w", encoding="utf-8", newline="") as f:
        f.write(text.replace("\n", newline) if newline != "\n" else text)
    os.replace(tmp, path)


class ReadFileTool(WorkbenchTool):
    tool_name = "read_file"
    summary = ("Read a text file with line numbers, one page at a time (large files: use "
               "offset/limit to page). Use before editing so edits match the file exactly.")
    params = {
        "path": {"type": "string", "description": "File path (relative paths use the "
                                                  "session's working folder)."},
        "offset": {"type": "integer", "description": "First line to show, 1-based (default 1)."},
        "limit": {"type": "integer", "description": f"Number of lines (default {_PAGE}, "
                                                    f"max {_MAX_PAGE})."},
    }
    required = ["path"]

    async def run(self, confirmed, progress, path: str = "", offset: int = 1,
                  limit: int | None = None, **_):
        p = _path(path)
        if os.path.isdir(p):
            entries = sorted(os.listdir(p))[:300]
            return ok(f"{p} is a folder:\n" + "\n".join(
                e + ("/" if os.path.isdir(os.path.join(p, e)) else "") for e in entries))
        if not os.path.isfile(p):
            return fail(f"File not found: {p}")
        if _looks_binary(p):
            size = os.path.getsize(p)
            return fail(f"{p} is a binary file ({size:,} bytes). Use document_skills, "
                        "image_helper or run_python to work with it.")
        text, _nl = await asyncio.to_thread(_read_text, p)
        lines = text.split("\n")
        if lines and lines[-1] == "":
            lines.pop()
        total = len(lines)
        start = max(1, int(offset or 1))
        count = max(1, min(int(limit or _PAGE), _MAX_PAGE))
        page = lines[start - 1:start - 1 + count]
        if not page:
            return ok(f"{p} has {total} lines; nothing at line {start}.")
        width = len(str(start + len(page) - 1))
        body = "\n".join(
            f"{str(n).rjust(width)}| {ln if len(ln) <= _MAX_LINE else ln[:_MAX_LINE] + ' …[line cut]'}"
            for n, ln in enumerate(page, start))
        end = start + len(page) - 1
        footer = (f"\n[lines {start}-{end} of {total}; continue with offset={end + 1}]"
                  if end < total else f"\n[end of file, {total} lines]")
        return ok(f"{p}\n{body}{footer}")


class WriteFileTool(WorkbenchTool):
    tool_name = "write_file"
    summary = ("Create a file, or replace a file's entire content (the old version is "
               "backed up). For changing part of an existing file use edit_file instead.")
    params = {
        "path": {"type": "string", "description": "File path. Missing folders are created."},
        "content": {"type": "string", "description": "The complete new content."},
    }
    required = ["path", "content"]

    async def run(self, confirmed, progress, path: str = "", content: str = "", **_):
        if not path:
            return fail("path is required.")
        p = _path(path)
        if os.path.isdir(p):
            return fail(f"{p} is a folder.")
        existed = os.path.isfile(p)
        newline = "\n"
        if existed:
            _old, newline = await asyncio.to_thread(_read_text, p)
        backup = _backup(p) if existed else None
        await asyncio.to_thread(_write_text, p, (content or "").replace("\r\n", "\n"), newline)
        lines = content.count("\n") + (0 if content.endswith("\n") or not content else 1)
        msg = f"{'Replaced' if existed else 'Created'} {p} ({lines} lines)."
        if backup:
            msg += f" Previous version backed up to {backup}."
        return ok(msg)


def _locate(text: str, old: str) -> tuple[list[int], str]:
    """Find `old` in `text`. Falls back to matching that ignores trailing
    whitespace on each line, which is the most common reason an exact match
    fails. → (start offsets, the actual matched string)."""
    hits = [m.start() for m in re.finditer(re.escape(old), text)]
    if hits:
        return hits, old
    pattern = "\n".join(re.escape(l.rstrip()) + r"[ \t]*" for l in old.split("\n"))
    found = list(re.finditer(pattern, text))
    if found:
        return [m.start() for m in found], found[0].group(0)
    return [], old


def _closest_line(text: str, old: str) -> str:
    first = next((l.strip() for l in old.split("\n") if l.strip()), "")
    if not first:
        return ""
    words = set(re.findall(r"\w+", first))
    best, score = None, 0
    for n, line in enumerate(text.split("\n"), 1):
        common = len(words & set(re.findall(r"\w+", line)))
        if common > score:
            best, score = (n, line.strip()), common
    if best and score >= max(1, len(words) // 2):
        return f" The closest line is {best[0]}: {best[1][:160]!r} — read the file and copy the text exactly."
    return " Read the file first and copy the text exactly, including indentation."


class EditFileTool(WorkbenchTool):
    tool_name = "edit_file"
    summary = ("Edit part of a file by exact find-and-replace. old_text must match the "
               "file exactly (including indentation) and be unique unless replace_all is "
               "true. For several changes to one file pass them together in edits; they "
               "are applied all-or-nothing. The previous version is backed up.")
    params = {
        "path": {"type": "string", "description": "File to edit."},
        "old_text": {"type": "string", "description": "Exact text to replace. Use an empty "
                                                      "string with a missing file to create it."},
        "new_text": {"type": "string", "description": "Replacement text."},
        "replace_all": {"type": "boolean", "description": "Replace every occurrence."},
        "edits": {"type": "array", "description": "Several edits for the same file, applied in order.",
                  "items": {"type": "object", "properties": {
                      "old_text": {"type": "string"},
                      "new_text": {"type": "string"},
                      "replace_all": {"type": "boolean"},
                  }, "required": ["old_text", "new_text"]}},
    }
    required = ["path"]

    async def run(self, confirmed, progress, path: str = "", old_text: str | None = None,
                  new_text: str = "", replace_all: bool = False, edits=None, **_):
        p = _path(path)
        if isinstance(edits, str):
            try:
                edits = json.loads(edits)
            except ValueError:
                return fail("edits must be a list of {old_text, new_text}.")
        changes = list(edits or [])
        if old_text is not None:
            changes.insert(0, {"old_text": old_text, "new_text": new_text,
                               "replace_all": replace_all})
        if not changes:
            return fail("Give old_text/new_text or an edits list.")

        if not os.path.exists(p):
            if len(changes) == 1 and not changes[0].get("old_text"):
                await asyncio.to_thread(_write_text, p, changes[0].get("new_text") or "")
                return ok(f"Created {p}.")
            return fail(f"File not found: {p}")
        if _looks_binary(p):
            return fail(f"{p} is a binary file.")

        text, newline = await asyncio.to_thread(_read_text, p)
        original = text
        summary = []
        for i, ch in enumerate(changes, 1):
            old = (ch.get("old_text") or "").replace("\r\n", "\n")
            new = (ch.get("new_text") or "").replace("\r\n", "\n")
            label = f"edit {i}" if len(changes) > 1 else "old_text"
            if not old:
                return fail(f"{label} is empty. Nothing was changed.")
            if old == new:
                return fail(f"{label}: old_text and new_text are identical. Nothing was changed.")
            hits, actual = _locate(text, old)
            if not hits:
                return fail(f"{label} was not found in {p}. Nothing was changed."
                            + _closest_line(text, old))
            if len(hits) > 1 and not ch.get("replace_all"):
                lines = [text.count("\n", 0, h) + 1 for h in hits[:8]]
                return fail(f"{label} matches {len(hits)} places (lines {', '.join(map(str, lines))}). "
                            "Add surrounding lines to make it unique, or set replace_all. "
                            "Nothing was changed.")
            if actual == old:
                text = text.replace(old, new) if ch.get("replace_all") else text.replace(old, new, 1)
            else:
                pattern = "\n".join(re.escape(l.rstrip()) + r"[ \t]*" for l in old.split("\n"))
                text = re.sub(pattern, lambda _m: new, text, count=0 if ch.get("replace_all") else 1)
            first = text.count("\n", 0, hits[0]) + 1
            summary.append(f"line {first}" + (f" (+{len(hits) - 1} more)" if len(hits) > 1 and ch.get("replace_all") else ""))

        if text == original:
            return ok("No change needed — the file already has that content.")
        backup = _backup(p)
        await asyncio.to_thread(_write_text, p, text, newline)
        delta = text.count("\n") - original.count("\n")
        msg = f"Edited {p}: {len(changes)} change(s) at {', '.join(summary)}"
        msg += f" ({delta:+d} lines)." if delta else "."
        if backup:
            msg += f" Backup: {backup}"
        return ok(msg)


# ── search ───────────────────────────────────────────────────────────────
def _rg() -> str | None:
    return shutil.which("rg")


def _walk(root: str, glob: str | None, hidden: bool):
    for dirpath, dirnames, filenames in os.walk(root):
        dirnames[:] = [d for d in dirnames
                       if d not in _SKIP_DIRS and (hidden or not d.startswith("."))]
        for fn in filenames:
            if not hidden and fn.startswith("."):
                continue
            if glob and not fnmatch.fnmatch(fn, glob):
                continue
            yield os.path.join(dirpath, fn)


def _py_content_search(root, pattern, glob, ignore_case, context, max_results, hidden):
    flags = re.IGNORECASE if ignore_case else 0
    try:
        rx = re.compile(pattern, flags)
    except re.error:
        rx = re.compile(re.escape(pattern), flags)
    out, hits, files = [], 0, 0
    targets = [root] if os.path.isfile(root) else _walk(root, glob, hidden)
    for path in targets:
        if hits >= max_results:
            break
        try:
            if os.path.getsize(path) > 5_000_000 or _looks_binary(path):
                continue
            with open(path, encoding="utf-8", errors="replace") as f:
                lines = f.read().split("\n")
        except OSError:
            continue
        matched = [i for i, l in enumerate(lines) if rx.search(l)]
        if not matched:
            continue
        files += 1
        out.append(path)
        shown = set()
        for i in matched:
            if hits >= max_results:
                break
            for j in range(max(0, i - context), min(len(lines), i + context + 1)):
                if j in shown:
                    continue
                shown.add(j)
                sep = ":" if j == i else "-"
                out.append(f"  {j + 1}{sep} {lines[j][:300]}")
            hits += 1
    return out, hits, files


class SearchFilesTool(WorkbenchTool):
    tool_name = "search_files"
    summary = ("Search under a folder: mode='content' finds lines matching a regular "
               "expression (with line numbers); mode='name' finds files whose name "
               "matches a glob like '*.py' or 'report*'. Skips .git, node_modules and "
               "virtual environments.")
    params = {
        "pattern": {"type": "string", "description": "Regex (content) or glob (name)."},
        "path": {"type": "string", "description": "Folder or file to search (default: the "
                                                  "session's working folder)."},
        "mode": {"type": "string", "enum": ["content", "name"], "description": "Default content."},
        "glob": {"type": "string", "description": "content mode: only search files matching "
                                                  "this glob, e.g. '*.ts'."},
        "ignore_case": {"type": "boolean"},
        "context": {"type": "integer", "description": "Lines of context around each match (0-5)."},
        "max_results": {"type": "integer", "description": "Default 100."},
        "include_hidden": {"type": "boolean", "description": "Also search dot-files and folders."},
    }
    required = ["pattern"]

    async def run(self, confirmed, progress, pattern: str = "", path: str = "",
                  mode: str = "content", glob: str = "", ignore_case: bool = False,
                  context: int = 0, max_results: int = 100, include_hidden: bool = False, **_):
        if not pattern:
            return fail("pattern is required.")
        root = _path(path) if path else session_cwd()
        if not os.path.exists(root):
            return fail(f"Not found: {root}")
        limit = max(1, min(int(max_results or 100), 1000))
        ctx = max(0, min(int(context or 0), 5))

        if mode == "name":
            def find():
                found = []
                pat = pattern if any(c in pattern for c in "*?[") else f"*{pattern}*"
                for dirpath, dirnames, filenames in os.walk(root):
                    dirnames[:] = [d for d in dirnames if d not in _SKIP_DIRS
                                   and (include_hidden or not d.startswith("."))]
                    for name in dirnames + filenames:
                        if fnmatch.fnmatch(name.lower() if ignore_case or os.name == "nt" else name,
                                           pat.lower() if ignore_case or os.name == "nt" else pat):
                            full = os.path.join(dirpath, name)
                            found.append(full + ("/" if os.path.isdir(full) else ""))
                            if len(found) >= limit:
                                return found
                return found
            found = await asyncio.to_thread(find)
            if not found:
                return ok(f"No names matching '{pattern}' under {root}.")
            more = " (limit reached — narrow the search)" if len(found) >= limit else ""
            return ok(f"{len(found)} match(es){more}:\n" + "\n".join(found))

        rg = _rg()
        if rg:
            argv = [rg, "--line-number", "--no-heading", "--color", "never",
                    "--max-columns", "300", "--max-count", str(limit)]
            if ignore_case:
                argv.append("-i")
            if ctx:
                argv += ["-C", str(ctx)]
            if include_hidden:
                argv.append("--hidden")
            if glob:
                argv += ["--glob", glob]
            for d in _SKIP_DIRS:
                argv += ["--glob", f"!{d}/"]
            argv += ["--", pattern, root]
            proc = await asyncio.create_subprocess_exec(
                *argv, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                creationflags=runtime.creation_flags() if os.name == "nt" else 0)
            stdout, stderr = await asyncio.wait_for(proc.communicate(), timeout=60)
            if proc.returncode == 1:
                return ok(f"No matches for /{pattern}/ under {root}.")
            if proc.returncode not in (0, 1):
                err = stderr.decode("utf-8", errors="replace").strip()
                if "regex" not in err.lower():
                    return fail(f"Search failed: {err[:400]}")
                # bad regex — retry below as plain text
            else:
                lines = stdout.decode("utf-8", errors="replace").splitlines()
                shown = lines[:limit * (1 + 2 * ctx)]
                more = f"\n[{len(lines) - len(shown)} more lines — narrow the search]" if len(lines) > len(shown) else ""
                return ok(runtime.clip("\n".join(shown)) + more)

        out, hits, files = await asyncio.to_thread(
            _py_content_search, root, pattern, glob or None, ignore_case, ctx, limit, include_hidden)
        if not hits:
            return ok(f"No matches for /{pattern}/ under {root}.")
        more = " (limit reached — narrow the search)" if hits >= limit else ""
        return ok(f"{hits} match(es) in {files} file(s){more}:\n" + runtime.clip("\n".join(out)))
