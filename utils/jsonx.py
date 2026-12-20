"""JSON helpers for model replies: pull the first JSON object/array out of
a reply (code fences, thoughts, truncation) and parse it leniently."""

import json
import re


def extract_json(text: str):
    """Pull the first JSON object/array out of a model reply (handles fences)."""
    if not text:
        raise ValueError("empty reply")
    text = re.sub(r"<thought>[\s\S]*?</thought>", "", text)
    fence = re.search(r"```(?:json)?\s*([\s\S]*?)```", text)
    if fence:
        text = fence.group(1)
    for opener, closer in (("{", "}"), ("[", "]")):
        s = text.find(opener)
        if s == -1:
            continue
        depth = 0
        in_str = False
        esc = False
        for i in range(s, len(text)):
            c = text[i]
            if esc:
                esc = False
                continue
            if c == "\\":
                esc = True
                continue
            if c == '"':
                in_str = not in_str
                continue
            if in_str:
                continue
            if c == opener:
                depth += 1
            elif c == closer:
                depth -= 1
                if depth == 0:
                    return _loads_lenient(text[s:i + 1])
        # unbalanced (truncated reply) — try repairing by closing open braces
        candidate = text[s:]
        return _loads_lenient(candidate + closer * max(depth, 1))
    raise ValueError("no JSON found in reply")


def _loads_lenient(raw: str):
    """json.loads with common LLM-mistake repairs (trailing commas, smart
    quotes, raw newlines inside strings)."""
    try:
        return json.loads(raw)
    except json.JSONDecodeError:
        pass
    fixed = raw.replace("“", '"').replace("”", '"').replace("’", "'")
    fixed = re.sub(r",\s*([}\]])", r"\1", fixed)          # trailing commas
    try:
        return json.loads(fixed)
    except json.JSONDecodeError:
        pass
    # raw newlines/tabs inside string literals
    out, in_str, esc = [], False, False
    for c in fixed:
        if esc:
            out.append(c); esc = False; continue
        if c == "\\":
            out.append(c); esc = True; continue
        if c == '"':
            in_str = not in_str
        if in_str and c == "\n":
            out.append("\\n"); continue
        if in_str and c == "\t":
            out.append("\\t"); continue
        out.append(c)
    return json.loads("".join(out))
