"""
Business Builder — Canto, the autonomous business employee.

  store.py     per-business SQLite + files
  manager.py   businesses, event bus, live subscribers, state for the UI
  routes.py    /api/biz/* and /ws/biz/{id}

Plan and decisions: reports/Business Builder v2 plan.md
"""

from .manager import manager, EMPLOYEE_NAME  # noqa: F401
