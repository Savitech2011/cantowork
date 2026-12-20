"""
CantoWork Agent — Canto Meetings

Lets the main chat start/stop listening to a meeting, list recorded meetings
and answer questions across one or several meetings' transcripts.
Transcripts are other people's words, so this tool's read actions count as
untrusted content (core/permissions.py).
"""

from __future__ import annotations

import time

from core.engine import trust
from skills.base_skill import BaseSkill, SkillResult


class MeetingsSkill(BaseSkill):
    @property
    def name(self) -> str:
        return "meetings"

    @property
    def description(self) -> str:
        return ("Canto Meetings: transcripts, notes and answers for the user's meetings. Actions: "
                "'listen' starts transcribing the call playing on this PC — computer sound + mic, works with Zoom, "
                "Teams, Google Meet and any app, invisible to others (remind the user to tell people they're being "
                "transcribed); 'call' says whether the user is in a call right now; 'stop' ends the recording and "
                "builds notes; 'status' says what's recording; 'brief' gives Canto notes for the current (or a given) "
                "meeting — goal, set answers, topics to avoid — used to suggest answers; 'questions' lists questions "
                "people asked the user and Canto's suggested answers; 'join' sends Canto as a visible participant "
                "into a browser-based meeting that allows guests (NOT Google Meet, Zoom or Teams — they block "
                "automated guests; use 'listen' for those); 'list' shows recorded meetings; 'ask' answers a question "
                "from one or more meetings' transcripts (pass meeting_ids, or describe the meetings in the question, "
                "e.g. 'compare what the client said on Monday's call and Thursday's'); 'get' returns one meeting's "
                "notes; 'search' finds where something was said; 'transcribe_file' transcribes a recording already "
                "on this PC (audio or video at file_path) into a new meeting with notes.")

    def get_tool_definition(self) -> dict:
        return {"type": "function", "function": {
            "name": self.name, "description": self.description,
            "parameters": {"type": "object", "properties": {
                "action": {"type": "string", "enum": ["listen", "call", "stop", "status", "brief", "questions", "join", "list", "ask", "get",
                                    "search", "transcribe_file"]},
                "notes": {"type": "string", "description": "For 'brief': what Canto should know — goal, facts it may share, set answers."},
                "avoid": {"type": "string", "description": "For 'brief': topics never to discuss, comma separated."},
                "url": {"type": "string", "description": "For 'join': the meeting link (Google Meet, Teams, Zoom…)."},
                "file_path": {"type": "string", "description": "For 'transcribe_file': full path of the recording."},
                "question": {"type": "string", "description": "For 'ask': the question, naming the meetings if no ids."},
                "meeting_ids": {"type": "array", "items": {"type": "string"},
                                "description": "For 'ask'/'get': meeting ids from 'list'."},
                "query": {"type": "string", "description": "For 'search' / 'list': keywords."},
                "title": {"type": "string", "description": "For 'listen': optional meeting title."},
                "template": {"type": "string", "enum": ["general", "sales", "standup", "interview", "client", "lecture"],
                             "description": "For 'listen': kind of meeting, shapes the notes."},
            }, "required": ["action"]},
        }}

    async def execute(self, action: str = "status", question: str = "", meeting_ids=None, query: str = "",
                      title: str = "", template: str = "", file_path: str = "", url: str = "", notes: str = "",
                      avoid: str = "", progress_callback=None,
                      **_) -> SkillResult:
        if not trust.is_owner():
            return SkillResult(success=False, data="", error="Meetings are private to the owner.")
        from core.meetings.live import live
        from core.meetings.store import meetings, fmt_time
        live._ensure()
        action = (action or "status").lower()
        try:
            if action == "listen":
                m = await live.start(title=title, template=template)
                warn = (" Warnings: " + " ".join(m.get("warnings") or [])) if m.get("warnings") else ""
                return SkillResult(success=True, data=(
                    f"Now listening to '{m['title']}' (id {m['id']}, tracks: {', '.join(m['tracks'])}). The live "
                    "transcript is in Canto Meetings (sidebar › Studios). Tell the user it's recording, that it's "
                    "invisible to others so they should make sure everyone's OK with it, and how to stop it." + warn))
            if action == "call":
                from core.meetings.detect import current_call, calendar_title
                import asyncio as _a
                c = await _a.to_thread(current_call)
                if not c:
                    return SkillResult(success=True, data="No call detected right now.")
                t = calendar_title(c["app"])
                return SkillResult(success=True, data=f"The user is in a {c['app']} call" + (f" (calendar: '{t}')" if t else "")
                                   + (". Canto is already recording it." if live.mid else ". Nothing is being recorded — offer to start listening."))
            if action == "brief":
                from core.meetings.assist import default_briefing
                mid = (list(meeting_ids or []) or [live.mid] or [None])[0]
                m = meetings.get(mid) if mid else None
                if not m:
                    return SkillResult(success=False, data="", error="No meeting is running. Start listening first, or pass meeting_ids.")
                b = default_briefing()
                b.update(m.get("briefing") or {})
                if notes:
                    b["notes"] = (b["notes"] + "\n" + notes).strip() if b["notes"] else notes
                if avoid:
                    b["avoid"] = ", ".join(x for x in [b["avoid"], avoid] if x)
                m["briefing"] = b
                meetings.save(m)
                return SkillResult(success=True, data=f"Briefing saved for '{m['title']}'. Canto uses it to suggest answers "
                                                      "when someone asks the user something.")
            if action == "questions":
                mid = (list(meeting_ids or []) or [live.mid] or [None])[0]
                m = meetings.get(mid) if mid else (meetings.all() or [None])[0]
                if not m:
                    return SkillResult(success=True, data="No meetings yet.")
                sug = (m.get("assist") or {}).get("suggestions") or []
                if not sug:
                    return SkillResult(success=True, data=f"No questions for the user were picked up in '{m['title']}'.")
                lines = [f"- [{fmt_time(x['t'])}] Q: {x['question']}\n  Suggested: {x['say']}"
                         + (f" (Canto said it{' in the chat' if x.get('how') == 'chat' else ''})" if x.get("spoken") else "")
                         + (f" — note: {' '.join(x['issues'])}" if x.get("issues") else "") for x in sug[-15:]]
                return SkillResult(success=True, data=f"Questions for the user in '{m['title']}':\n" + "\n".join(lines))
            if action == "join":
                m = await live.join(url, title=title, template=template)
                return SkillResult(success=True, data=(
                    f"Canto's notetaker is joining the {m['app']} meeting as '{m['bot']['name']}' (meeting id {m['id']}). "
                    "The host may need to let it in. It will post one chat line saying it's taking notes, leave when "
                    "everyone else leaves, and the transcript + notes appear in Canto Meetings. Use action 'stop' to "
                    "make it leave."))
            if action == "stop":
                m = await live.stop()
                return SkillResult(success=True, data=(f"Stopped '{m['title']}' after {fmt_time(m['duration'])}. The rest of "
                                                       "the audio is being transcribed and notes will be ready in "
                                                       "Canto Meetings shortly." if m else "Stopped."))
            if action == "status":
                info = live.info()
                return SkillResult(success=True, data=(f"Recording '{info['title']}' for {fmt_time(info['elapsed'])}"
                                                       f"{' (paused)' if info['paused'] else ''}." if info
                                                       else "No meeting is being recorded."))
            if action == "list":
                rows = meetings.all()
                q = (query or "").lower()
                if q:
                    rows = [m for m in rows if q in (m["title"] + " " + " ".join(m["notes"].get("people") or [])
                                                     + " " + " ".join(m["notes"].get("topics") or [])).lower()]
                if not rows:
                    return SkillResult(success=True, data="No recorded meetings" + (f" match '{query}'." if q else " yet."))
                lines = []
                for m in rows[:25]:
                    when = time.strftime("%a %d %b %Y %H:%M", time.localtime(m.get("started") or 0))
                    gist = (m["notes"].get("summary") or "").split("\n")[0][:160]
                    lines.append(f"- id={m['id']} | {when} | {m['title']} | {fmt_time(m.get('duration') or 0)} | "
                                 f"{m['status']}" + (f" | {gist}" if gist else ""))
                return SkillResult(success=True, data="Recorded meetings (newest first):\n" + "\n".join(lines))
            if action == "get":
                ids = list(meeting_ids or [])
                if not ids:
                    return SkillResult(success=False, data="", error="meeting_ids is required for 'get'.")
                out = []
                for mid in ids[:3]:
                    m = meetings.get(mid)
                    if not m:
                        out.append(f"{mid}: not found")
                        continue
                    n = m["notes"]
                    acts = "\n".join(f"  - {a['task']}" + (f" ({a['owner']})" if a.get("owner") else "")
                                     for a in n.get("actions") or [])
                    out.append(f"# {m['title']} (id {m['id']})\n{n.get('summary') or n.get('rolling') or '(no notes yet)'}"
                               + (f"\nDecisions: " + "; ".join(n["decisions"]) if n.get("decisions") else "")
                               + (f"\nAction items:\n{acts}" if acts else ""))
                return SkillResult(success=True, data="\n\n".join(out))
            if action == "search":
                from core.meetings.ask import search
                hits = search(query or question, 10)
                if not hits:
                    return SkillResult(success=True, data="Nothing in the meeting transcripts matches that.")
                return SkillResult(success=True, data="\n\n".join(
                    f"[{h['title']} · {h['when']} · {h['time']}] (id {h['mid']})\n{h['text']}" for h in hits))
            if action == "transcribe_file":
                from core.meetings.upload import import_file
                m = await import_file(file_path, title=title, template=template)
                return SkillResult(success=True, data=(
                    f"Transcribing '{m['title']}' (id {m['id']}) in the background — a 1-hour recording takes a few "
                    "minutes. The transcript and notes appear in Canto Meetings (sidebar › Studios); once it's done "
                    "you can use action 'get' or 'ask' with this id."))
            if action == "ask":
                from core.meetings.ask import ask
                r = await ask(question or query, list(meeting_ids or []), save=False)
                used = ", ".join(meetings.get(i)["title"] for i in r["ids"] if meetings.get(i))
                cites = "\n".join(f"[{c['n']}] {c['title']} at {c.get('time', '')}" for c in r["cites"])
                return SkillResult(success=True, data=f"Meetings used: {used or 'none'}\n\n{r['answer']}"
                                                      + (f"\n\nSources:\n{cites}" if cites else ""))
            return SkillResult(success=False, data="", error=f"Unknown action '{action}'.")
        except Exception as e:
            return SkillResult(success=False, data="", error=str(e))
