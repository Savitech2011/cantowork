"""
CantoWork — automations that run in the cloud.

With "Run in the cloud" on, an automation is copied to the CantoWork cloud
(Supabase table `cloud_automations`, see supabase/migrations/) and the
cloud-automations Edge Function runs it at its time and emails the result,
even with this PC switched off. The app then stops running it locally and,
whenever it's open, pulls the cloud's runs back so the Automations page shows
them like any other run.

Only research-and-write tasks can go to the cloud: no working folder (the
cloud can't write to this PC) and delivered by Gmail or kept for the app.
"""

import asyncio
from datetime import datetime

import httpx

from core import cloud_account
from utils.logger import get_logger

log = get_logger(__name__)

REST = f"{cloud_account.SUPABASE_URL}/rest/v1"
CLOUD_CONNECTORS = ("Gmail", "HUD")


class CloudError(Exception):
    pass


def eligible(job: dict) -> str:
    """"" when the task can run in the cloud, else the reason it can't."""
    if job.get("frequency") == "manual":
        return "Manual automations only run when you start them, so there's nothing for the cloud to do."
    if job.get("frequency") == "event":
        t = job.get("trigger") or {}
        if t.get("type") == "folder":
            return "This automation watches a folder on your PC, so it has to run here."
        if not t.get("hook_id"):
            return "Its trigger isn't set up yet. Wait for it to be ready, then try again."
    if job.get("folder"):
        return "This automation saves files to a folder on your PC, so it has to run here."
    if job.get("connector") not in CLOUD_CONNECTORS:
        return f"The cloud can deliver by Gmail or keep the result for the app, not by {job.get('connector')}."
    return ""


async def _headers() -> dict:
    if not cloud_account.load():
        raise CloudError("Sign in with a CantoWork online account to run automations in the cloud.")
    token = await asyncio.to_thread(cloud_account.access_token)
    if not token:
        raise CloudError("Couldn't reach your CantoWork account. Check your internet connection.")
    return {"apikey": cloud_account.SUPABASE_ANON_KEY, "Authorization": f"Bearer {token}",
            "Content-Type": "application/json"}


async def _call(method: str, path: str, *, json=None, params=None, prefer: str = ""):
    headers = await _headers()
    if prefer:
        headers["Prefer"] = prefer
    try:
        async with httpx.AsyncClient(timeout=20) as c:
            r = await c.request(method, f"{REST}/{path}", headers=headers, json=json, params=params)
    except httpx.HTTPError as e:
        raise CloudError(f"Couldn't reach the CantoWork cloud ({e.__class__.__name__}).")
    if r.status_code >= 400:
        try:
            msg = r.json().get("message") or r.text
        except ValueError:
            msg = r.text
        raise CloudError(f"The CantoWork cloud refused that: {msg[:200]}")
    return r.json() if r.content else None


def _row(job: dict, tz: str) -> dict:
    next_run = job.get("next_run")
    if next_run:
        next_run = datetime.fromisoformat(next_run).astimezone().isoformat()
    return {
        "id": job["id"], "name": job["name"][:60], "description": job.get("description", "")[:240],
        "prompt": job["prompt"][:8000], "frequency": job["frequency"], "at_time": job.get("at", "09:00"),
        "weekday": int(job.get("weekday") or 0), "day_of_month": int(job.get("day_of_month") or 1),
        "interval_minutes": max(5, int(job.get("interval_minutes") or 60)), "tz": tz or "UTC",
        "connector": job["connector"], "notify_target": job.get("notify_target", ""),
        "paused": bool(job.get("paused")), "next_run": next_run,
        **_trigger_cols(job),
    }


def _trigger_cols(job: dict) -> dict:
    """An event automation's trigger: the cloud runner reads the gateway's events for this hook."""
    t = job.get("trigger") or {}
    if job.get("frequency") != "event" or not t.get("hook_id"):
        return {"trigger_hook": None, "trigger_kind": "", "trigger_filter": {}}
    filt = {k: t[k] for k in ("inbox", "from", "subject", "events", "match", "shop") if t.get(k)}
    filt.update({k: t[k] for k in ("min_total", "stock_below") if t.get(k) is not None})
    filt["describe"] = __import__("core.triggers", fromlist=["describe"]).describe(t)
    return {"trigger_hook": t["hook_id"], "trigger_kind": t["type"], "trigger_filter": filt}


async def push(job: dict):
    """Create or update the cloud copy, and give the cloud this app's plugin
    access so it can send the email as you."""
    why = eligible(job)
    if why:
        raise CloudError(why)
    await _call("POST", "cloud_automations", json=_row(job, job.get("tz", "")),
                params={"on_conflict": "id"}, prefer="resolution=merge-duplicates,return=minimal")
    # Gmail delivery sends as you; an event trigger proves its hook is yours. Both need this app's token.
    if job["connector"] == "Gmail" or job.get("frequency") == "event":
        from core.plugins import plugin_manager
        if job["connector"] == "Gmail" and "gmail" not in await plugin_manager.connections(force=True):
            raise CloudError("Connect Gmail in Plugins first — the cloud sends the email through it.")
        token = await plugin_manager._gateway_token()
        await _call("POST", "rpc/set_cloud_plugin_access",
                    json={"p_token": token, "p_profile": plugin_manager._profile})


async def remove(job_id: str):
    await _call("DELETE", "cloud_automations", params={"id": f"eq.{job_id}"})


async def pull(job_ids: list[str]) -> dict:
    """{job_id: {row, runs}} for these cloud automations."""
    if not job_ids:
        return {}
    ids = "(" + ",".join(job_ids) + ")"
    rows = await _call("GET", "cloud_automations", params={"id": f"in.{ids}", "select": "*"}) or []
    runs = await _call("GET", "cloud_automation_runs", params={
        "automation_id": f"in.{ids}", "status": "neq.running", "select": "*",
        "order": "started_at.desc", "limit": "50"}) or []
    out = {r["id"]: {"row": r, "runs": []} for r in rows}
    for run in runs:
        if run["automation_id"] in out:
            out[run["automation_id"]]["runs"].append(run)
    return out


def _local(ts: str | None) -> str | None:
    """Cloud timestamp → the app's local naive ISO form."""
    if not ts:
        return None
    return datetime.fromisoformat(ts.replace("Z", "+00:00")).astimezone().replace(tzinfo=None).isoformat()


def merge(job: dict, data: dict) -> bool:
    """Copy the cloud's results onto the local task. True when anything changed."""
    row = data["row"]
    before = (job.get("last_run"), job.get("next_run"), job.get("last_status"))
    job["next_run"] = _local(row.get("next_run"))
    if row.get("last_run"):
        job["last_run"] = _local(row["last_run"])
        job["last_status"] = row.get("last_status") or job.get("last_status")
        job["last_delivery"] = row.get("last_delivery", "")
        job["last_result"] = row.get("last_result", "")
        job["run_count"] = max(int(job.get("run_count") or 0), int(row.get("run_count") or 0))
    seen = {h.get("at") for h in job.get("history", [])}
    for run in reversed(data["runs"]):
        at = _local(run["started_at"])
        if at not in seen:
            job.setdefault("history", []).append({
                "at": at, "status": run["status"], "trigger": "cloud",
                "delivery": run.get("delivery", ""), "output": (run.get("output") or "")[:1500]})
    job["history"] = sorted(job.get("history", []), key=lambda h: h.get("at") or "")[-10:]
    return before != (job.get("last_run"), job.get("next_run"), job.get("last_status"))


# ── the person's own keys for the cloud runner (open-source launch) ──────────
# The runner never uses the project's keys: each person turns it on with their own
# AI key (and a Tavily key for research tasks). Keys go to the cloud-runner-keys
# Edge Function, which checks them, encrypts them and keeps them. They're never sent back.
RUNNER_FN = f"{cloud_account.SUPABASE_URL}/functions/v1/cloud-runner-keys"
CLOUD_PROVIDERS = {"openrouter": "OpenRouter", "google_gemini": "Google Gemini", "groq": "Groq", "zai": "Z.ai"}


async def _runner(method: str, json=None) -> dict:
    headers = await _headers()
    try:
        async with httpx.AsyncClient(timeout=40) as c:
            r = await c.request(method, RUNNER_FN, headers=headers, json=json)
    except httpx.HTTPError as e:
        raise CloudError(f"Couldn't reach the CantoWork cloud ({e.__class__.__name__}).")
    try:
        data = r.json()
    except ValueError:
        data = {}
    if r.status_code >= 400:
        raise CloudError(data.get("error") or f"The CantoWork cloud refused that ({r.status_code}).")
    return data


def _local_ai_keys() -> list[dict]:
    """The cloud-capable AI providers that already have a key in this app (key not included)."""
    from utils.providers import get_provider, provider_api_key
    out = []
    for pid, name in CLOUD_PROVIDERS.items():
        p = get_provider(pid)
        if p and provider_api_key(p):
            out.append({"id": pid, "name": name})
    return out


async def runner_status() -> dict:
    """{signed_in, configured, ai_provider, has_search, local_ai, local_search}."""
    import os
    st = {"signed_in": bool(cloud_account.load()), "configured": False,
          "local_ai": _local_ai_keys(), "local_search": bool(os.environ.get("TAVILY_API_KEY")),
          "providers": [{"id": k, "name": v} for k, v in CLOUD_PROVIDERS.items()]}
    if st["signed_in"]:
        try:
            st.update(await _runner("GET"))
        except CloudError as e:
            st["error"] = str(e)
    return st


async def runner_save(ai_provider: str, ai_key: str = "", use_saved_ai: bool = False,
                      search_key: str = "", use_saved_search: bool = False, ai_model: str = "") -> dict:
    """Send the person's keys to the cloud runner. "use_saved" takes the key this app already has,
    so the page never handles it."""
    import os
    from utils.providers import get_provider, provider_api_key
    if ai_provider not in CLOUD_PROVIDERS:
        raise CloudError("Pick OpenRouter, Google Gemini, Groq or Z.ai for the cloud.")
    if use_saved_ai:
        p = get_provider(ai_provider)
        ai_key = provider_api_key(p) if p else ""
        if not ai_key:
            raise CloudError(f"There's no {CLOUD_PROVIDERS[ai_provider]} key in this app yet. Paste one instead.")
    if use_saved_search:
        search_key = os.environ.get("TAVILY_API_KEY", "")
    if not (ai_key or "").strip():
        raise CloudError("Add your AI key.")
    return await _runner("POST", {"ai_provider": ai_provider, "ai_key": ai_key.strip(),
                                  "search_key": (search_key or "").strip(), "ai_model": ai_model})


async def runner_remove() -> dict:
    """Forget the keys in the cloud. The cloud then pauses this person's cloud tasks."""
    return await _runner("DELETE")
