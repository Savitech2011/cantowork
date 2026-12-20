"""
CantoWork Workbench — helper agents

spawn_subagent   hands self-contained sub-tasks to helper agents. Each helper
                 gets a fresh context, a focused set of tools and a step budget,
                 works on its own and returns a report. Several run in parallel.
consult_models   asks several different models the same hard question, then
                 has the main model weigh their answers into one.

Helpers use the same model and providers as the main brain. They can never
approve risky commands themselves: anything that needs the user's OK comes
back in their report for the main agent to raise.
"""

import asyncio
import os
import json

import config
from core.engine import runtime
from skills.workbench.base import WorkbenchTool, fail, ok
from skills.workbench.shell import session_cwd
from utils.logger import get_logger

log = get_logger(__name__)

_TOOL_GROUPS = {
    "files": ["read_file", "search_files", "edit_file", "write_file", "manage_files"],
    "shell": ["run_command", "manage_process", "run_python"],
    "web": ["default_web_search", "control_computer"],   # replaced browser_control
}
_DEFAULT_GROUPS = ["files", "shell", "web"]
_MAX_PARALLEL = 3
_DEFAULT_STEPS = 25
_MAX_STEPS = 60
_RESULT_CLIP = 12_000

_HELPER_PROMPT = """You are a helper agent working for CantoWork, the user's desktop assistant.
You were given one self-contained task. Work through it on your own with the tools
you have, then finish with a final message (no tool call) that is your report.

Rules:
- Stay strictly on the task. Don't start unrelated work.
- Be efficient: plan briefly, use tools, verify results before reporting success.
- If a tool says an action needs the user's confirmation, do NOT retry it. Skip it
  and list it in your report under "Needs approval" with the exact command.
- Your report goes to the main agent, not the user: lead with the outcome, then the
  key facts, files touched and anything left undone. Be concise and concrete.
"""


def _brain(tool):
    orch = getattr(tool, "orchestrator", None)
    return getattr(orch, "brain", None)


async def _complete(brain, messages, tools=None, max_tokens=4096, model=None):
    """One completion, walking the brain's fallback chain on failure."""
    candidates = [model] if model else brain._candidate_models()
    last = None
    for name in candidates:
        try:
            client, api_model = brain._get_client_and_model(name)
            kwargs = {"model": api_model, "messages": messages,
                      "max_tokens": max_tokens, "temperature": 0.3}
            if tools:
                kwargs["tools"] = tools
            resp = await client.chat.completions.create(**kwargs)
            try:     # helpers, sub-agents and panels show up in the usage ledger too
                from core import usage
                usage.record(name, getattr(resp, "usage", None), purpose="helper")
            except Exception:
                pass
            return resp.choices[0].message
        except Exception as e:
            last = e
            log.warning("Helper model %s failed: %s", name, str(e)[:200])
    raise RuntimeError(f"no model answered: {last}")


async def _run_helper(tool, goal: str, context: str, groups: list[str],
                      max_steps: int, label: str, progress) -> str:
    brain = _brain(tool)
    skills = getattr(tool.orchestrator, "skills", {})
    allowed = []
    for g in groups:
        for name in _TOOL_GROUPS.get(g, []):
            if name in skills and name not in allowed:
                allowed.append(name)
    defs = []
    for name in allowed:
        d = skills[name].get_tool_definition()
        d["function"]["name"] = name
        props = d["function"].get("parameters", {}).get("properties", {})
        props.pop("user_confirmed", None)
        defs.append(d)

    task = f"TASK:\n{goal.strip()}"
    if context.strip():
        task += f"\n\nCONTEXT FROM THE MAIN AGENT:\n{context.strip()}"
    task += f"\n\nWorking folder: {session_cwd()}"
    messages = [{"role": "system", "content": _HELPER_PROMPT},
                {"role": "user", "content": task}]

    for step in range(1, max_steps + 1):
        msg = await _complete(brain, messages, tools=defs or None)
        calls = msg.tool_calls or []
        if not calls:
            return (msg.content or "").strip() or "(the helper finished without a report)"
        messages.append({
            "role": "assistant", "content": msg.content or "",
            "tool_calls": [{"id": c.id, "type": "function",
                            "function": {"name": c.function.name,
                                         "arguments": c.function.arguments or "{}"}}
                           for c in calls],
        })
        for c in calls:
            name = c.function.name
            try:
                args = json.loads(c.function.arguments or "{}")
            except ValueError:
                args = {}
            args.pop("user_confirmed", None)
            if name not in allowed:
                result = f"ERROR: tool '{name}' is not available to helpers."
            else:
                await tool.report(progress, f"{label}: {name}")
                skill = skills[name]
                try:
                    res = await asyncio.wait_for(skill.execute(**args),
                                                 timeout=getattr(skill, "timeout", 300))
                    result = res.to_string()
                except asyncio.TimeoutError:
                    result = f"ERROR: {name} timed out."
                except Exception as e:
                    result = f"ERROR: {name} failed: {e}"
            messages.append({"role": "tool", "tool_call_id": c.id,
                             "content": runtime.clip(result, _RESULT_CLIP)})

    messages.append({"role": "user", "content": "Step budget used up. Stop now and write "
                                                "your report: what is done, what is not."})
    msg = await _complete(brain, messages)
    return "(step budget reached) " + (msg.content or "").strip()


class SpawnSubagentTool(WorkbenchTool):
    tool_name = "spawn_subagent"
    summary = ("Hand one or more self-contained sub-tasks to helper agents that work on "
               "their own and report back. Use for parallel research, investigating "
               "several things at once, or long side-tasks that would clutter the main "
               "conversation. Give each a complete goal and all the context it needs; "
               "helpers can't see this chat.")
    params = {
        "goal": {"type": "string", "description": "A single task (or use tasks for several)."},
        "context": {"type": "string", "description": "Facts, paths and constraints the helper needs."},
        "tasks": {"type": "array", "description": f"Several independent tasks, run in parallel "
                                                  f"(up to {_MAX_PARALLEL} at a time).",
                  "items": {"type": "object", "properties": {
                      "goal": {"type": "string"},
                      "context": {"type": "string"},
                  }, "required": ["goal"]}},
        "tools": {"type": "array", "items": {"type": "string", "enum": list(_TOOL_GROUPS)},
                  "description": "Tool groups the helpers may use (default: all)."},
        "max_steps": {"type": "integer", "description": f"Tool-call budget per helper "
                                                       f"(default {_DEFAULT_STEPS}, max {_MAX_STEPS})."},
    }

    async def run(self, confirmed, progress, goal: str = "", context: str = "",
                  tasks=None, tools=None, max_steps: int | None = None, **_):
        if not _brain(self):
            return fail("Helper agents aren't ready yet — the brain isn't connected.")
        if isinstance(tasks, str):
            try:
                tasks = json.loads(tasks)
            except ValueError:
                tasks = None
        jobs = [t for t in (tasks or []) if isinstance(t, dict) and str(t.get("goal", "")).strip()]
        if goal.strip():
            jobs.insert(0, {"goal": goal, "context": context})
        if not jobs:
            return fail("Give a goal or a tasks list.")
        groups = [g for g in (tools or _DEFAULT_GROUPS) if g in _TOOL_GROUPS] or _DEFAULT_GROUPS
        steps = max(1, min(int(max_steps or _DEFAULT_STEPS), _MAX_STEPS))
        gate = asyncio.Semaphore(_MAX_PARALLEL)

        async def one(i, job):
            label = f"Helper {i}" if len(jobs) > 1 else "Helper"
            async with gate:
                try:
                    report = await _run_helper(self, str(job["goal"]),
                                               str(job.get("context") or context or ""),
                                               groups, steps, label, progress)
                    return f"### {label}: {str(job['goal'])[:120]}\n{report}"
                except Exception as e:
                    log.exception("Helper failed")
                    return f"### {label}: {str(job['goal'])[:120]}\nFAILED: {e}"

        await self.report(progress, f"Starting {len(jobs)} helper agent(s)…")
        reports = await asyncio.gather(*(one(i, j) for i, j in enumerate(jobs, 1)))
        return ok(runtime.clip("\n\n".join(reports), 40_000))


class ConsultModelsTool(WorkbenchTool):
    tool_name = "consult_models"
    summary = ("For hard questions where being right matters (tricky reasoning, "
               "architecture choices, math, contested facts): ask several different AI "
               "models independently, then combine their answers into one, noting where "
               "they disagree. Slower and costlier than answering directly.")
    params = {
        "question": {"type": "string", "description": "The full question with all context."},
        "models": {"type": "array", "items": {"type": "string"},
                   "description": "Model ids to ask (default: up to 3 from the configured "
                                  "model chain)."},
    }
    required = ["question"]

    async def run(self, confirmed, progress, question: str = "", models=None, **_):
        brain = _brain(self)
        if not brain:
            return fail("The brain isn't connected yet.")
        if not question.strip():
            return fail("question is required.")
        pool = [m for m in (models or []) if isinstance(m, str) and m.strip()]
        if not pool:
            for m in [brain.model] + list(getattr(config, "MODEL_FALLBACK_CHAIN", [])):
                if m and m not in pool and m not in getattr(config, "RETIRED_MODELS", set()):
                    pool.append(m)
        pool = pool[:4]
        if len(pool) < 2:
            return fail("Only one model is configured; add more to the model chain to "
                        "use consult_models.")

        await self.report(progress, f"Asking {len(pool)} models…")
        ask = [{"role": "system", "content": "Answer carefully and show your key reasoning. "
                                             "Say plainly where you are unsure."},
               {"role": "user", "content": question}]

        async def one(m):
            try:
                msg = await asyncio.wait_for(_complete(brain, ask, max_tokens=3000, model=m), 150)
                return m, (msg.content or "").strip()
            except Exception as e:
                return m, f"(no answer: {e})"

        answers = await asyncio.gather(*(one(m) for m in pool))
        usable = [(m, a) for m, a in answers if a and not a.startswith("(no answer")]
        if not usable:
            return fail("None of the models answered.",
                        data="\n".join(f"{m}: {a}" for m, a in answers))

        await self.report(progress, "Combining the answers…")
        panel = "\n\n".join(f"=== Answer {i} ===\n{a}" for i, (_, a) in enumerate(usable, 1))
        merge = [{"role": "system", "content": "You combine several independent expert answers "
                                               "into one best answer. Check their reasoning, "
                                               "keep what is correct, fix what is wrong, and "
                                               "briefly note any real disagreement."},
                 {"role": "user", "content": f"QUESTION:\n{question}\n\n{panel}"}]
        final = await _complete(brain, merge, max_tokens=4000)
        who = ", ".join(m for m, _ in usable)
        return ok(f"{(final.content or '').strip()}\n\n[Consulted: {who}]")


# Strongest first. Used by ask_expert when EXPERT_MODEL isn't set: the first
# configured model whose id matches one of these hints is the expert.
_EXPERT_HINTS = ("claude-opus", "claude-fable", "gpt-5.5", "gpt-5", "gemini-3", "gemini-2.5-pro", "claude-sonnet",
                 "o3", "grok-4", "kimi-k2", "glm-5", "qwen3.6-max", "deepseek", "nemotron-3-ultra",
                 "gpt-oss-120b")


def expert_model(current: str = "") -> str:
    """The model ask_expert consults: Settings/config EXPERT_MODEL, else the
    strongest one the user has configured (their own providers first)."""
    chosen = (os.getenv("EXPERT_MODEL") or getattr(config, "EXPERT_MODEL", "") or "").strip()
    if chosen:
        return chosen
    pool: list[str] = []
    try:
        from utils.providers import get_all_providers
        for p in get_all_providers():
            for m in p.get("enabled_models") or []:
                if m not in pool:
                    pool.append(m)
    except Exception:
        pass
    for m in list(getattr(config, "AVAILABLE_MODELS", []) or []) + list(getattr(config, "MODEL_FALLBACK_CHAIN", []) or []):
        if m and m not in pool:
            pool.append(m)
    retired = getattr(config, "RETIRED_MODELS", set())
    pool = [m for m in pool if m not in retired]
    for hint in _EXPERT_HINTS:
        for m in pool:
            if hint in m.lower() and ":free" not in m.lower():
                return m
    for hint in _EXPERT_HINTS:
        for m in pool:
            if hint in m.lower():
                return m
    return ""


class AskExpertTool(WorkbenchTool):
    tool_name = "ask_expert"
    summary = ("Get a second opinion from the strongest AI model configured (one call, no tools). Use it when "
               "you are stuck, before a hard or costly decision (architecture, a tricky bug, a plan with many "
               "steps, a contested fact), or to check important work. Put ALL needed context in the request: "
               "the expert sees nothing else of this conversation. Faster and cheaper than consult_models.")
    params = {
        "question": {"type": "string", "description": "What you want the expert's view on."},
        "context": {"type": "string", "description": "Everything the expert needs: the goal, what you tried, "
                                                     "relevant code / data / errors (it cannot see the chat)."},
    }
    required = ["question"]

    async def run(self, confirmed, progress, question: str = "", context: str = "", **_):
        brain = _brain(self)
        if not brain:
            return fail("The brain isn't connected yet.")
        if not question.strip():
            return fail("question is required.")
        current = getattr(brain, "_turn_model", None) or getattr(brain, "model", "")
        model = expert_model(current)
        if not model:
            return fail("No stronger model is set up. Add one in Settings › Providers (or set EXPERT_MODEL), "
                        "or use consult_models.")
        if model == current:
            return fail(f"You are already running on the expert model ({model}); decide yourself, or use "
                        "consult_models for several independent views.")
        await self.report(progress, f"Asking {model} for a second opinion…")
        msgs = [{"role": "system", "content": (
                    "You are a senior expert giving a second opinion to another AI agent that is doing a task "
                    "for a user. Be direct and specific: give your recommendation first, then the key reasons, "
                    "the risks or mistakes you see, and concrete next steps. Say plainly where you are unsure.")},
                {"role": "user", "content": f"QUESTION:\n{question.strip()}\n\nCONTEXT:\n{(context or '').strip()[:60000]}"}]
        try:
            msg = await asyncio.wait_for(_complete(brain, msgs, max_tokens=4000, model=model), 240)
        except Exception as e:
            return fail(f"The expert model ({model}) didn't answer: {str(e)[:200]}. Carry on with your own "
                        "judgement or try consult_models.")
        text = (getattr(msg, "content", "") or "").strip()
        if not text:
            return fail(f"The expert model ({model}) sent an empty answer.")
        return ok(f"{text}\n\n[Second opinion from {model}]")
