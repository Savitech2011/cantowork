"""
Chat import — bring conversations over from other AI apps.

Phase 1: ChatGPT and Claude.ai data exports (zip or conversations.json),
plus a generic reader for Markdown / text / role-content JSON. Every reader
turns its source into the same plain shape (see model.py); service.py stages
an upload, lets the user pick chats, and writes them into chat_store;
handoff.py writes the brief that lets the agent carry on where the other app
left off. Plan: reports/Chat Import plan.md.
"""
