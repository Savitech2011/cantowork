"""
Is this message something to DO on the user's screen?

"Go to YouTube and search for the latest cricket matches", "open Spotify and play
dai dai", "click the first video", "scroll down": these are jobs for computer
control (core/live/), which works in the apps and the browser the user already
has open. Left to the model, weak models picked the wrong tool for them: asking
to connect a YouTube plugin, a web search, or the old separate automated browser.

This module decides it with plain rules, so the orchestrator can
  - tell the model to use control_computer,
  - hide the tools that compete with it on this turn (plugins, web search, the old
    browser tools), and
  - redirect a wrong call to control_computer if a model still makes one.

Questions ("can you open Spotify?"), research ("what's the latest cricket news"),
writing, and work inside connected accounts ("summarise my inbox", "email Sam")
are not screen tasks.
"""

from __future__ import annotations

import re

# Tools the new computer control replaces for interactive turns (Settings: LIVE_CONTROL)
REPLACED = ("browser_use", "browser_control")
# Tools that compete with control_computer on a screen task: hidden for that turn, and a
# call to one of them is run as control_computer instead.
# run_command / system_control: a stalled screen job once went to "start chrome <guessed video URL>"
CONFLICTS = REPLACED + ("use_plugin", "default_web_search", "screen_process", "run_command", "system_control")

_LEAD = (r"^\s*(?:(?:hey|hi|hello|ok(?:ay)?|so|now|then|and|also|alright|right|um+|uh+|canto(?:work)?)[,!.]?\s+)*"
         r"(?:(?:can|could|would|will)\s+you\s+(?:please\s+)?|please\s+|pls\s+|plz\s+|i\s+(?:want|need)\s+you\s+to\s+|"
         r"(?:go\s+ahead\s+and|let'?s)\s+)?")

# Verbs that only make sense as on-screen actions
_UI_VERB = (r"(?:open|launch|start\s+up|bring\s+up|pull\s+up|switch\s+to|go\s+to|goto|visit|navigate\s+to|browse|"
            r"click|double[-\s]?click|right[-\s]?click|tap|press|scroll|type|close|minimi[sz]e|maximi[sz]e|"
            r"play|pause|resume|skip|watch|mute|unmute|fullscreen|full\s+screen|drag|select|highlight|"
            r"fill\s+(?:in|out)|log\s*in(?:to)?|sign\s*in(?:to)?|sign\s+up|turn\s+(?:on|off)|enable|disable|"
            r"zoom\s+(?:in|out)|refresh|reload|go\s+back|bookmark|download|install|uninstall)")

# Places on the computer: apps, sites, the browser, the screen
_PLACE = re.compile(
    r"\b(youtube|spotify|netflix|prime video|disney\+?|twitch|soundcloud|chrome|browser|edge|firefox|brave|opera|"
    r"google(?!\s+(?:drive|docs|sheets|calendar|meet))|bing|wikipedia|amazon|ebay|reddit|facebook|instagram|tiktok|"
    r"twitter|x\.com|linkedin|whatsapp(?:\s+desktop|\s+web)?|telegram|discord|slack|teams|zoom|skype|"
    r"maps|excel|word|powerpoint|onenote|notepad|calculator|paint|settings|control panel|file explorer|explorer|"
    r"task manager|photoshop|illustrator|premiere|after effects|lightroom|figma|canva|blender|obs|vlc|"
    r"vs ?code|visual studio|steam|epic games|the (?:website|site|page|app|window|tab)|this (?:website|site|page|app|"
    r"window|tab)|a new tab|new tab|my (?:screen|computer|pc|desktop|laptop)|on screen|desktop app|installed app|"
    r"[a-z0-9-]+\.(?:com|org|net|io|co|lk|ai|dev|app|edu|gov)\b)", re.I)

# Things you play / click on a page
_OBJECT = re.compile(r"\b(video|song|track|album|playlist|episode|movie|film|clip|stream|ad|advert|button|link|"
                     r"tab|window|result|search bar|search box)s?\b", re.I)

_ASK_ABILITY = re.compile(r"^\s*(can|could|would|will|do|does|are|is)\s+(you|it|canto\w*)\b[^.!]*\?\s*$|"
                          r"\b(are you able to|is it possible|do you know how|how (do|can|would) (i|you))\b", re.I)

# Work inside accounts (plugins) or writing: never a screen task by these rules
_ACCOUNT = re.compile(r"\b(summari[sz]e|draft|reply to|respond to|forward|email|e-mail|send (an? )?(email|message|"
                      r"dm|text)|schedule|calendar|invite|create (an? )?(issue|ticket|doc|sheet|event)|"
                      r"my (inbox|emails?|unread))\b", re.I)

_FOLLOWUP = re.compile(_LEAD + r"(?:" + _UI_VERB + r"|search|find|type|enter|choose|pick|the\s+(?:first|second|third|"
                       r"last|next|other|top)\b|that\s+one|this\s+one|it\b|go\s+(?:back|forward|down|up)|"
                       r"(?:a\s+bit\s+)?(?:up|down)\b|stop|wait|faster|slower|again|next)", re.I)


def _strip_note(text: str) -> str:
    """Drop the bracketed/parenthesised notes CantoWork adds (pet screen note, routing)."""
    # everything from the first note the pet/app appends ("(Asked from the desktop pet. On the
    # user's screen right now: …", "(Sent from the desktop pet …") is context, not the request
    t = re.split(r"\s*\((?:Asked|Sent) from the desktop pet", text or "", maxsplit=1)[0]
    return re.sub(r"\[[^\]]*\]", " ", t).strip()


def is_screen_task(text: str, recent_screen: bool = False) -> bool:
    """True when the message asks to do something on the computer's screen."""
    t = _strip_note(text)
    if not t or len(t) > 600:
        return False
    if _ASK_ABILITY.search(t) and not re.search(r"\b(for me|please|pls)\b", t, re.I):
        return False                                   # "can you open Spotify?" — answer the question
    if _ACCOUNT.search(t) and not _PLACE.search(t):
        return False
    # an on-screen verb at the start of a sentence / clause
    verb_at_start = re.search(_LEAD + _UI_VERB + r"\b", t, re.I) or \
        re.search(r"(?:^|[.,;!?]\s*|\b(?:and|then)\s+)" + _UI_VERB + r"\b", t, re.I)
    place = _PLACE.search(t)
    if verb_at_start:
        v = verb_at_start.group(0).lower()
        if re.search(r"\b(open|launch|start|bring|pull|switch|go|visit|navigate|browse|close|minimi|maximi|"
                     r"install|uninstall|download|log|sign|turn|enable|disable)", v) and not place \
                and re.search(r"\b(file|folder|document|pdf|report|note|it)\b", t, re.I) is None and not recent_screen:
            # "open a discussion", "turn this into a list": needs a place to be a screen job
            return bool(re.search(r"\b(app|program|application|website|site|page|tab|window)\b", t, re.I))
        if re.search(r"\b(play|watch|pause|resume|skip|mute|unmute)\b", v) and not (place or _OBJECT.search(t)):
            return recent_screen
        return True
    # "search for X on YouTube" / "look up X in Chrome"
    if re.search(r"\b(search|look\s+up|find|look\s+for)\b", t, re.I) and place:
        return True
    # a short follow-up right after computer work: "now search for cricket", "the first one"
    if recent_screen and len(t.split()) <= 16 and _FOLLOWUP.search(t):
        return True
    return False


def open_only(text: str) -> bool:
    """'Open Chrome' / 'launch Spotify' and nothing more (open_app does that well)."""
    t = _strip_note(text).rstrip(" .!")
    if re.search(r"\b(and|then|search|play|go|type|click|find|watch|to|with)\b", re.sub(_LEAD, "", t, count=1, flags=re.I)
                 .split(" ", 1)[-1], re.I):
        return False
    return bool(re.fullmatch(_LEAD + r"(?:open|launch|start)\s+(?:up\s+)?(?:the\s+|my\s+)?[\w .+-]{1,40}?"
                             r"(?:\s+(?:app|application|program))?(?:\s+for\s+me)?(?:\s+please)?", t, re.I))


ROUTE_NOTE = ("On-screen task: call control_computer ONCE with the user's whole goal as `task` (for example "
              "\"In the browser that's already open, go to youtube.com, search for the latest cricket matches and "
              "play the first video\"). It works in the user's own open browser and apps, finishes every step "
              "(including skipping ads) and reports back. Do NOT connect a plugin, do NOT use default_web_search, "
              "and don't call open_app first: control_computer opens what it needs.")


def goal_for(text: str, previous: str = "") -> str:
    """The task to hand control_computer for this message."""
    t = _strip_note(text)
    m = re.search(r"\n\n\(Sent from the desktop pet\. (Open on the user's screen behind the pet: [^\n]*?)\. \"This",
                  text or "")
    extra = f" ({m.group(1)}.)" if m else ""
    if previous and previous.strip() and previous.strip() != t:
        return f"{t}{extra}\n(Earlier in this conversation the user asked: \"{_strip_note(previous)[:300]}\")"
    return t + extra
