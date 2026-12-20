"""Interactive answers (canto-ui blocks).

The agent can put small interactive parts into a reply in the desktop app:
a fenced ```canto-ui block holding JSON. ui/web_hud/static/canto-blocks.js
draws them (charts, comparisons, steps, quizzes, calculators, forms, ...).

GUIDE is added to the system prompt only for app chats with the setting on.
to_text() turns blocks into plain text for places that can't show them:
connector chats (WhatsApp, Telegram...), voice, desktop notifications.
"""
from __future__ import annotations

import json
import re

GUIDE = r"""
--- INTERACTIVE ANSWERS (desktop app) ---
This chat is the CantoWork desktop app, which draws interactive parts inside your reply. You make them
yourself by writing a fenced code block tagged canto-ui that holds JSON, right in your answer text:

```canto-ui
{"type":"stats","items":[{"label":"Market size","value":"$4.2B","delta":"+12%"}]}
```

This is NOT a tool, plugin, connector or skill. Never search for it, never call use_plugin, list_skills or
any other tool to "find" it, and never ask the user to connect anything for it: just write the block.
Words like "interactive UI", "interactive answer", "widget", "tracker", "dashboard", "chart", "make it
clickable" or "reply with UI" mean exactly this.

When to use it (aim to use it in most answers where it adds real value):
- Research, market or competitor findings -> stats for key numbers, chart for trends/shares, compare for
  options, callout for the key takeaway. Mix prose and parts: findings in text, numbers in visuals.
- Plans, timetables, study schedules, routines, habit or progress tracking -> schedule (the user ticks items
  off and progress is saved in the chat). To-do lists -> checklist. Events over time -> timeline.
- Choosing between options -> compare. How-tos -> steps. Learning -> quiz. Money/maths the user may tweak
  -> calculator. Several details needed from the user -> form. Offering next moves -> buttons.
- Anything else interactive (a game, simulator, timer, converter) -> widget.
- If the user asks for an interactive answer, ALWAYS include at least one block.
When NOT to use it: greetings and small talk, one-line factual answers, pure writing/editing (emails,
essays), code, or when the user asks for plain text. Never invent numbers to fill a chart.
Write a short lead-in sentence before the block and any key takeaway after it. Keep JSON valid (double
quotes, no comments, no trailing commas). Text fields accept **bold**, *italic*, `code` and [links](https://...).

Types (all accept "title" and optional "subtitle"):
- chart: {"type":"chart","kind":"bar|line|area|pie|donut","x":["Jan","Feb"],"series":[{"name":"Revenue","data":[12,18]}],
  "format":"number|currency|percent","currency":"USD","stacked":false,"editable":true,"note":"Source: ..."}
- stats: {"type":"stats","items":[{"label":"Users","value":"12.4k","delta":"+8%","note":"vs last month"}]}
- compare: {"type":"compare","items":[{"name":"Plan A","price":"$10/mo","summary":"...","fields":{"Storage":"1 TB","Support":true},
  "pros":["..."],"cons":["..."]}],"recommended":0,"verdict":"Pick A if ..."}
- steps: {"type":"steps","steps":[{"title":"Preheat the oven","body":"200 °C ...","time":"5 min","tip":"..."}]}
- checklist: {"type":"checklist","items":["Book flights",{"text":"Renew passport","note":"takes 3 weeks"}]}
- schedule: {"type":"schedule","title":"Exam prep week","days":[{"day":"Monday","date":"2 Dec","items":[
  {"time":"09:00","duration":"1h","text":"Algebra revision","note":"Chapter 4"},{"time":"14:00","text":"Past paper"}]}]}
  A timetable / tracker: each item has a checkbox, with progress per day and overall, saved in the chat.
- timeline: {"type":"timeline","items":[{"time":"Day 1","title":"Arrive in Kandy","body":"..."}]}
- quiz: {"type":"quiz","questions":[{"q":"...","options":["A","B","C"],"answer":1,"explain":"..."}]}
- calculator: {"type":"calculator","currency":"USD","inputs":[{"id":"p","label":"Deposit","value":1000,"min":0,"max":50000,"step":100},
  {"id":"r","label":"Yearly rate","unit":"%","value":5},{"id":"y","label":"Years","value":10,"min":1,"max":40}],
  "outputs":[{"label":"Final balance","formula":"p*(1+r/100)^y","format":"currency"},{"label":"Interest earned","formula":"p*(1+r/100)^y-p","format":"currency"}],
  "chart":{"kind":"line","from":0,"to":"y","series":[{"name":"Balance","formula":"p*(1+r/100)^i"}]}}
  Formulas: numbers, input ids, + - * / % ^, comparisons, a ? b : c, min max round floor ceil abs sqrt pow log ln exp if.
  In "chart", i counts from "from" to "to". An output with an "id" can be used by later outputs.
- form: {"type":"form","fields":[{"id":"name","label":"Business name","required":true},{"id":"size","label":"Team size",
  "kind":"select","options":["1-5","6-20","20+"]},{"id":"notes","label":"Anything else?","kind":"textarea"}],"submit":"Send"}
  kinds: text, textarea, number, date, time, email, url, select, radio, checkbox. The answers come back to you as the user's next message.
- buttons: {"type":"buttons","prompt":"What next?","options":["Make it shorter",{"label":"Turn it into a PDF","send":"Turn this into a PDF"}]}
  A click sends that text as the user's next message. Use instead of asking the user to type a choice (for a real
  decision that blocks your work, keep using ask_user).
- callout: {"type":"callout","tone":"info|tip|success|warning","title":"...","body":"..."}
- gallery: {"type":"gallery","items":[{"src":"https://...jpg","caption":"..."}]}  (only real image URLs you found)
- widget: {"type":"widget","height":320,"html":"<div>...</div><script>...</script>"}
  A custom mini-app (a game, simulator, converter, drawing, timer) when no type above fits. Plain HTML/CSS/JS
  in a sandbox with NO network: no external scripts, fonts, images or fetch. CSS variables --ink --muted --card
  --paper-2 --line-2 --iris --sans are available. canto.send("text") sends a message back after the user acts.
Several parts can go in one block as a JSON array.
"""

_FENCE = re.compile(r"```(?:canto-ui|cantoui|canto_ui)[^\n]*\n([\s\S]*?)(?:```|$)", re.I)


def has_blocks(text: str) -> bool:
    return bool(_FENCE.search(text or ""))


def _parse(code: str):
    code = (code or "").strip()
    try:
        return json.loads(code)
    except Exception:
        pass
    c = re.sub(r",\s*([}\]])", r"\1", code.replace("“", '"').replace("”", '"'))
    try:
        return json.loads(c)
    except Exception:
        return json.loads("[" + re.sub(r"}\s*\n\s*{", "},{", c) + "]")


def _s(v) -> str:
    return "" if v is None else str(v)


def _part_text(p: dict) -> str:
    if not isinstance(p, dict):
        return ""
    t = _s(p.get("type")).lower()
    lines = [_s(p["title"])] if p.get("title") else []
    items = p.get("items") or []
    if t == "chart":
        x = p.get("x") or p.get("labels") or []
        series = [s if isinstance(s, dict) else {"data": s} for s in (p.get("series") or [])]
        for i, lab in enumerate(x):
            vals = []
            for s in series:
                d = s.get("data") or []
                if i < len(d):
                    vals.append((f"{s.get('name')} " if len(series) > 1 and s.get("name") else "") + _s(d[i]))
            lines.append(f"- {lab}: {', '.join(vals)}")
    elif t in ("compare", "comparison", "cards"):
        for it in items or p.get("options") or []:
            if isinstance(it, dict):
                extra = f" ({it['price']})" if it.get("price") else ""
                lines.append(f"- {_s(it.get('name'))}{extra}" + (f": {it['summary']}" if it.get("summary") else ""))
        if p.get("verdict"):
            lines.append(_s(p["verdict"]))
    elif t in ("steps", "stepper", "walkthrough"):
        for i, s in enumerate(p.get("steps") or items, 1):
            if isinstance(s, dict):
                lines.append(f"{i}. {_s(s.get('title'))}" + (f" — {s['body']}" if s.get("body") else ""))
            else:
                lines.append(f"{i}. {s}")
    elif t == "quiz":
        for i, q in enumerate(p.get("questions") or [], 1):
            if isinstance(q, dict):
                lines.append(f"{i}. {_s(q.get('q') or q.get('question'))}")
                lines += [f"   - {o}" for o in (q.get("options") or [])]
    elif t in ("buttons", "choices", "quick_replies"):
        if p.get("prompt"):
            lines.append(_s(p["prompt"]))
        for o in p.get("options") or []:
            lines.append("- " + (_s(o.get("label")) if isinstance(o, dict) else _s(o)))
    elif t in ("schedule", "timetable", "tracker", "planner"):
        for d in p.get("days") or p.get("sections") or []:
            d = d if isinstance(d, dict) else {"day": d}
            head = " ".join(_s(d.get(k)) for k in ("day", "date") if d.get(k))
            if head:
                lines.append(head)
            for x in d.get("items") or d.get("slots") or []:
                if isinstance(x, dict):
                    lines.append("- " + " ".join(_s(x.get(k)) for k in ("time", "text", "title") if x.get(k)))
                else:
                    lines.append(f"- {x}")
    elif t in ("checklist", "todo", "timeline", "stats", "metrics", "kpis"):
        for x in items:
            if isinstance(x, dict):
                bits = [_s(x.get(k)) for k in ("time", "date", "label", "title", "text", "value") if x.get(k) not in (None, "")]
                lines.append("- " + ": ".join(bits))
            else:
                lines.append(f"- {x}")
    elif t in ("callout", "note"):
        lines.append(_s(p.get("body") or p.get("text")))
    elif t == "form":
        lines.append("Please tell me:")
        lines += [f"- {_s(f.get('label') or f.get('id'))}" for f in (p.get("fields") or []) if isinstance(f, dict)]
    elif t == "calculator":
        for o in p.get("outputs") or []:
            if isinstance(o, dict):
                lines.append(f"- {_s(o.get('label'))}: {_s(o.get('formula'))}")
    elif t == "gallery":
        lines += [f"- {_s(i.get('src') if isinstance(i, dict) else i)}" for i in items or p.get("images") or []]
    # widget: nothing useful as text
    return "\n".join(l for l in lines if l).strip()


def to_text(text: str) -> str:
    """The reply with every canto-ui block replaced by a plain-text version."""
    if not text or not has_blocks(text):
        return text

    def repl(m):
        try:
            parts = _parse(m.group(1))
        except Exception:
            return ""
        parts = parts if isinstance(parts, list) else [parts]
        body = "\n\n".join(t for t in (_part_text(p) for p in parts) if t)
        return f"\n{body}\n" if body else ""

    out = _FENCE.sub(repl, text)
    return re.sub(r"\n{3,}", "\n\n", out).strip()


KNOWN_TYPES = {"chart", "stats", "metrics", "kpis", "compare", "comparison", "cards", "steps", "stepper",
               "walkthrough", "checklist", "todo", "schedule", "timetable", "tracker", "planner", "timeline",
               "quiz", "calculator", "form", "buttons", "choices", "quick_replies", "callout", "note",
               "gallery", "widget"}


def problems(text: str) -> list[str]:
    """What is wrong with the reply's canto-ui blocks (empty list = all fine).
    Used to send a broken block back to the model once instead of showing
    "This interactive part couldn't be shown" to the user."""
    out = []
    for i, m in enumerate(_FENCE.finditer(text or ""), 1):
        raw = m.group(0)
        if not raw.rstrip().endswith("```"):
            out.append(f"block {i} is not closed with ```")
            continue
        try:
            parts = _parse(m.group(1))
        except Exception as e:
            out.append(f"block {i} is not valid JSON ({str(e)[:80]})")
            continue
        for p in parts if isinstance(parts, list) else [parts]:
            t = str((p or {}).get("type") or (p or {}).get("component") or "").lower().replace("-", "_")                 if isinstance(p, dict) else ""
            if t not in KNOWN_TYPES:
                out.append(f"block {i} has an unknown type {t!r}")
    return out

