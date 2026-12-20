"""Upcoming meetings from the user's connected calendar + opt-in auto-join.

Reads Google Calendar (or Outlook) through Plugins, picks out events that have
a meeting link, and lets the user tick "Canto joins this one" — or "always join
meetings with this title". A minute ticker sends the bot in at start time.
Nothing is ever joined without one of those opt-ins.
"""

from __future__ import annotations

import asyncio
import datetime as dt
import time

from utils.logger import get_logger

from .bot.platforms import detect, find_link
from .store import meetings

log = get_logger("meetings")

APPS = ("googlecalendar", "outlook")
# Apps that turn away automated guests: for these the calendar reminds you to listen instead
LISTEN_ONLY = {"Google Meet", "Zoom", "Microsoft Teams"}
JOIN_EARLY = 60            # join this many seconds before the start
JOIN_LATE = 10 * 60        # still join if Canto is this late (PC woke up, etc.)

_cache: dict = {"at": 0.0, "events": [], "apps": []}
_ticker: asyncio.Task | None = None
_tool_for: dict[str, str] = {}


def _pm():
    from core.plugins import plugin_manager
    return plugin_manager


async def connected_apps(force: bool = False) -> list[str]:
    try:
        conns = await _pm().connections(force=force)
        return [a for a in APPS if a in conns]
    except Exception:
        return []


async def _list_tool(app: str) -> str:
    if app in _tool_for:
        return _tool_for[app]
    tools = await _pm().app_tools(app)
    slugs = [str(t.get("slug") or t.get("name") or "") for t in tools]
    prefs = (["GOOGLECALENDAR_EVENTS_LIST", "GOOGLECALENDAR_LIST_EVENTS", "GOOGLECALENDAR_FIND_EVENT"] if app == "googlecalendar"
             else ["OUTLOOK_LIST_EVENTS", "OUTLOOK_OUTLOOK_LIST_EVENTS", "OUTLOOK_LIST_CALENDAR_EVENTS", "OUTLOOK_GET_CALENDAR_VIEW"])
    for p in prefs:
        if p in slugs:
            _tool_for[app] = p
            return p
    cand = [s for s in slugs if "EVENT" in s and ("LIST" in s or "FIND" in s or "VIEW" in s)]
    if not cand:
        raise RuntimeError(f"couldn't find a way to read events in {app}")
    _tool_for[app] = cand[0]
    return cand[0]


def _iso(t: float) -> str:
    return dt.datetime.fromtimestamp(t, dt.timezone.utc).isoformat().replace("+00:00", "Z")


def _ts(v) -> float:
    import re
    if isinstance(v, dict):
        tz = v.get("timeZone") or v.get("time_zone") or ""
        v = v.get("dateTime") or v.get("date_time") or v.get("date") or ""
    else:
        tz = ""
    if not v:
        return 0.0
    s = re.sub(r"(\.\d{6})\d+", r"\1", str(v).replace("Z", "+00:00"))
    try:
        d = dt.datetime.fromisoformat(s)
    except ValueError:
        return 0.0
    if d.tzinfo is None:
        d = d.replace(tzinfo=dt.timezone.utc) if tz.upper() in ("UTC", "ETC/UTC") else d.astimezone()
    return d.timestamp()


def _items(data) -> list[dict]:
    if isinstance(data, list):
        return [x for x in data if isinstance(x, dict)]
    if isinstance(data, dict):
        for k in ("items", "events", "value", "data", "response_data"):
            if k in data:
                got = _items(data[k])
                if got:
                    return got
    return []


def _event(app: str, e: dict) -> dict | None:
    start = _ts(e.get("start") or e.get("start_time") or e.get("startTime"))
    end = _ts(e.get("end") or e.get("end_time") or e.get("endTime"))
    if not start:
        return None
    texts = [str(e.get("hangoutLink") or ""), str((e.get("onlineMeeting") or {}).get("joinUrl") or ""),
             str(e.get("onlineMeetingUrl") or "")]
    for ep in ((e.get("conferenceData") or {}).get("entryPoints") or []):
        texts.append(str(ep.get("uri") or ""))
    loc = e.get("location")
    texts.append(str(loc.get("displayName") if isinstance(loc, dict) else loc or ""))
    body = e.get("body")
    texts += [str(e.get("description") or ""), str(e.get("bodyPreview") or ""),
              str(body.get("content") if isinstance(body, dict) else body or "")]
    link = ""
    for t in texts:
        link = find_link(t)
        if link:
            break
    if not link:
        return None
    title = str(e.get("summary") or e.get("subject") or e.get("title") or "Meeting").strip()
    return {"id": f"{app}:{e.get('id') or e.get('iCalUId') or int(start)}", "title": title, "start": start,
            "end": end or start + 3600, "link": link, "platform": detect(link).name, "app": app}


async def upcoming(hours: float = 36, force: bool = False) -> dict:
    """{apps: [...connected calendar apps], events: [...]} — cached for 5 minutes."""
    if not force and time.time() - _cache["at"] < 300:
        return {"apps": _cache["apps"], "events": _annotate(_cache["events"])}
    apps = await connected_apps(force)
    events: list[dict] = []
    now = time.time()
    for app in apps:
        try:
            tool = await _list_tool(app)
            args = ({"calendarId": "primary", "timeMin": _iso(now - 3600), "timeMax": _iso(now + hours * 3600),
                     "singleEvents": True, "orderBy": "startTime", "maxResults": 50} if app == "googlecalendar"
                    else {"start_datetime": _iso(now - 3600), "end_datetime": _iso(now + hours * 3600), "top": 50})
            r = await _pm().execute(tool, args)
            if not r.get("successful"):
                log.info("[MEETINGS] calendar %s: %s", app, str(r.get("error"))[:200])
                continue
            for e in _items(r.get("data")):
                ev = _event(app, e)
                if ev and ev["end"] > now:
                    events.append(ev)
        except Exception as ex:
            log.info("[MEETINGS] calendar %s failed: %s", app, ex)
    events.sort(key=lambda e: e["start"])
    _cache.update(at=time.time(), events=events, apps=apps)
    return {"apps": apps, "events": _annotate(events)}


def _rules() -> dict:
    r = meetings.settings().get("auto_join") or {}
    return {"events": list(r.get("events") or []), "titles": list(r.get("titles") or []),
            "done": dict(r.get("done") or {})}


def _annotate(events: list[dict]) -> list[dict]:
    r = _rules()
    out = []
    for e in events:
        by_title = e["title"].strip().lower() in r["titles"]
        out.append({**e, "auto": e["id"] in r["events"] or by_title, "auto_title": by_title,
                    "joined": e["id"] in r["done"], "listen_only": e["platform"] in LISTEN_ONLY})
    return out


def set_auto(event_id: str = "", title: str = "", on: bool = True) -> dict:
    r = _rules()
    if event_id:
        r["events"] = [x for x in r["events"] if x != event_id] + ([event_id] if on else [])
    if title:
        t = title.strip().lower()
        r["titles"] = [x for x in r["titles"] if x != t] + ([t] if on else [])
    meetings.update_settings({"auto_join": r})
    ensure_ticker()
    return r


def ensure_ticker():
    global _ticker
    r = _rules()
    if not (r["events"] or r["titles"]):
        return
    if _ticker is None or _ticker.done():
        _ticker = asyncio.get_running_loop().create_task(_tick())


async def _tick():
    from .live import live
    while True:
        try:
            r = _rules()
            if not (r["events"] or r["titles"]):
                return
            data = await upcoming()
            now = time.time()
            for e in data["events"]:
                if not e["auto"] or e["joined"] or live.mid:
                    continue
                if e["start"] - JOIN_EARLY <= now <= e["start"] + JOIN_LATE:
                    r["done"][e["id"]] = now
                    # forget old entries so settings stay small
                    r["done"] = {k: v for k, v in r["done"].items() if now - v < 7 * 86400}
                    meetings.update_settings({"auto_join": r})
                    if e["platform"] in LISTEN_ONLY:
                        s = meetings.settings()
                        if s.get("auto_listen"):
                            continue                # the call watcher starts listening when the call does
                        from core import desktop_notify
                        await asyncio.to_thread(desktop_notify.show, f"“{e['title']}” is starting",
                                                f"Join the {e['platform']} call, then press Start listening in Canto Meetings.",
                                                tag=f"meeting-auto:{e['id']}")
                        meetings.emit({"type": "call", "call": {"app": e["platform"], "title": e["title"],
                                                                "suggest_title": e["title"], "since": now, "how": "calendar"}})
                        break
                    log.info("[MEETINGS] auto-joining %s", e["title"])
                    try:
                        await live.join(e["link"], title=e["title"])
                        from core import desktop_notify
                        await asyncio.to_thread(desktop_notify.show, "Canto is joining your meeting", e["title"],
                                                tag=f"meeting-auto:{e['id']}")
                    except Exception as ex:
                        log.warning("[MEETINGS] auto-join failed: %s", ex)
                    break
        except Exception as ex:
            log.info("[MEETINGS] auto-join tick failed: %s", ex)
        await asyncio.sleep(60)
