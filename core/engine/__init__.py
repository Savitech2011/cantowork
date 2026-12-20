"""
CantoWork Engine — the agent's workbench.

Shell, Python, precise file editing, planning, sub-agents, step-by-step
browser control and more, running inside CantoWork itself. The tools live in
skills/workbench/; this package holds what they share.

  catalog.py  tool budgets, remote-chat policy and the system-prompt hint
  safety.py   screening of shell commands and Python before they run
  runtime.py  sessions, shells, interpreter, output clipping, process kill
  trust.py    message-origin tagging used to gate powerful tools
"""
