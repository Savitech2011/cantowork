"""
CantoCode — CantoWork's coding product.

  agent.py     the coding agent loop: streams the model's reply, runs its tool
               calls, asks the user when an action needs approval
  tools.py     what the agent can use: the CantoWork workbench (files, shell,
               Python, to-do list, helper agents), the live browser, managed
               dev servers and a few CantoWork skills
  harness.py   threads, live events for the UI, approvals, exact per-turn file
               diffs with Undo
  browser.py   the live in-app browser the agent checks its work in
  servers.py   dev servers the agent starts, shown and stoppable in the UI

The UI is ui/web_hud/static/cantocode.html (+ cantocode.js).
"""
