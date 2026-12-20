"""ChatGPT data export (Settings → Data controls → Export data).

conversations.json is a list of conversations. Each one is a *tree*:
`mapping` = {node_id: {message, parent, children}}, and `current_node` is the
leaf the user last saw. Walking parent links up from current_node gives the
branch they actually kept, so regenerated replies and edited prompts don't
show up twice. Newer exports may split the list over conversations-NNN.json.
"""

from __future__ import annotations

from .model import clip, finish, redact, to_ts

# tool names as people know them
_TOOL_NAMES = {
    "python": "Ran code", "browser": "Searched the web", "web": "Searched the web", "web.run": "Searched the web",
    "dalle.text2im": "Made an image", "dalle": "Made an image", "image_gen": "Made an image",
    "bio": "Saved to memory", "canmore": "Edited a canvas", "file_search": "Searched files",
    "myfiles_browser": "Searched files", "container": "Ran code",
}


def looks_like(item) -> bool:
    return isinstance(item, dict) and isinstance(item.get("mapping"), dict)


def _branch(conv: dict) -> list[dict]:
    mapping = conv.get("mapping") or {}
    node_id = conv.get("current_node")
    if node_id not in mapping:
        # no pointer: follow the last child from the root down
        roots = [k for k, v in mapping.items() if not v.get("parent") or v.get("parent") not in mapping]
        node_id = roots[0] if roots else None
        while node_id and (mapping.get(node_id) or {}).get("children"):
            node_id = mapping[node_id]["children"][-1]
    chain, seen = [], set()
    while node_id and node_id in mapping and node_id not in seen:
        seen.add(node_id)
        node = mapping[node_id]
        if node.get("message"):
            chain.append(node["message"])
        node_id = node.get("parent")
    chain.reverse()
    return chain


def _parts_text(content: dict) -> tuple[str, list[str]]:
    """Text and image pointers from a message's content."""
    ctype = content.get("content_type")
    texts, images = [], []
    if ctype in ("text", "multimodal_text"):
        for p in content.get("parts") or []:
            if isinstance(p, str):
                texts.append(p)
            elif isinstance(p, dict):
                if p.get("content_type") == "image_asset_pointer":
                    ptr = str(p.get("asset_pointer") or "")
                    images.append(ptr.split("://", 1)[-1])
                elif p.get("content_type") == "audio_transcription" and p.get("text"):
                    texts.append(p["text"])
                elif isinstance(p.get("text"), str):
                    texts.append(p["text"])
    elif ctype == "code":
        lang = content.get("language") or ""
        if lang == "unknown":
            lang = ""
        texts.append(f"```{lang}\n{content.get('text') or ''}\n```")
    elif ctype in ("execution_output", "tether_quote", "tether_browsing_display", "system_error", "computer_output"):
        texts.append(str(content.get("text") or content.get("result") or content.get("summary") or ""))
    elif ctype == "user_editable_context":
        pass                                  # custom instructions: not part of the chat
    return "\n".join(t for t in texts if t).strip(), images


def parse(conv: dict) -> dict | None:
    msgs = []
    for m in _branch(conv):
        meta = m.get("metadata") or {}
        if meta.get("is_visually_hidden_from_conversation"):
            continue
        role = ((m.get("author") or {}).get("role") or "")
        content = m.get("content") or {}
        ctype = content.get("content_type")
        if ctype in ("thoughts", "reasoning_recap", "model_editable_context"):
            continue                           # thinking and memory bookkeeping: not the user's chat
        text, images = _parts_text(content)
        ts = to_ts(m.get("create_time"))
        recipient = m.get("recipient") or "all"
        if role == "user":
            files = [a.get("name") for a in meta.get("attachments") or [] if isinstance(a, dict) and a.get("name")]
            msgs.append({"role": "user", "kind": "text", "text": text, "ts": ts,
                         **({"images": images} if images else {}), **({"files": files} if files else {})})
        elif role == "assistant" and recipient == "all":
            if text or images:
                msgs.append({"role": "assistant", "kind": "text", "text": text, "ts": ts,
                             **({"images": images} if images else {})})
        elif role == "assistant":             # a call to a tool (python, browser, dalle…)
            name = recipient.split(".")[0] if recipient not in _TOOL_NAMES else recipient
            msgs.append({"role": "assistant", "kind": "tool", "text": _TOOL_NAMES.get(recipient) or _TOOL_NAMES.get(name) or f"Used {recipient}",
                         "ts": ts, "tool": {"name": recipient, "input": clip(redact(text), 2000), "output": ""}})
        elif role == "tool":
            tname = (m.get("author") or {}).get("name") or "tool"
            last = msgs[-1] if msgs else None
            out = clip(redact(text))
            if last and last["kind"] == "tool" and not last["tool"]["output"]:
                last["tool"]["output"] = out
                if images:
                    last["images"] = images
            elif images:                        # e.g. an image the image tool returned
                msgs.append({"role": "assistant", "kind": "text", "text": "", "ts": ts, "images": images})
            elif out:
                msgs.append({"role": "assistant", "kind": "tool", "text": _TOOL_NAMES.get(tname, f"Used {tname}"),
                             "ts": ts, "tool": {"name": tname, "input": "", "output": out}})
    conv_out = {
        "source": "chatgpt",
        "original_id": str(conv.get("conversation_id") or conv.get("id") or ""),
        "title": conv.get("title") or "",
        "created": to_ts(conv.get("create_time")),
        "updated": to_ts(conv.get("update_time")),
        "project": "",
        "messages": msgs,
    }
    if not conv_out["original_id"]:
        conv_out["original_id"] = f"{conv_out['title']}|{conv_out['created']}"
    return finish(conv_out)
