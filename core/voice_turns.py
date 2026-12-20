"""
When has the user finished talking?

Silence alone cuts people off: "Go to YouTube and search … for the latest cricket
matches" has a pause in the middle. `unfinished()` looks at the words heard so far
and says whether the sentence clearly isn't done yet, so the listener keeps going
for the rest instead of sending half a request.
"""

import re

# words a finished request almost never ends on
_DANGLING = {
    "and", "or", "but", "so", "then", "because", "if", "when", "while", "that", "which", "who", "where",
    "to", "for", "of", "in", "on", "at", "with", "from", "into", "onto", "about", "by", "like", "as", "than",
    "the", "a", "an", "my", "your", "our", "their", "his", "her", "its", "this", "these", "those", "some",
    "is", "are", "was", "were", "be", "can", "could", "would", "should", "will", "please", "um", "uh", "er",
    "search", "find", "open", "play", "go", "type", "write", "send", "show", "look", "put", "make", "get",
    "call", "tell", "ask", "click", "select", "choose", "pick", "set", "turn", "add", "called", "named",
}
_FILLER_END = re.compile(r"(\.\.\.|…|,|-|–)\s*$")


def unfinished(text: str) -> bool:
    t = (text or "").strip()
    if not t:
        return False
    if _FILLER_END.search(t):
        return True                      # "Go to YouTube and…" / trailing comma
    if t.endswith(("?", "!")):
        return False
    words = re.findall(r"[a-zA-Z']+", t.lower())
    if not words:
        return False
    # "Search." transcribers add a full stop to anything; the last word decides
    return words[-1] in _DANGLING and not (len(words) == 1 and words[0] in ("play", "search", "stop", "go"))
