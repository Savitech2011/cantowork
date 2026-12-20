---
name: refactor-safely
description: Restructure existing code without changing what it does — guarded by tests and done in small verified steps.
---

# Refactor safely

## Before you start
- The area needs passing tests. If there are none, first write tests that pin down
  current behaviour — even odd behaviour.
- Commit or stash unrelated work so the refactor is a clean diff of its own.

## Rules
- Behaviour must not change. Bug fixes go in a separate commit.
- One kind of change at a time: rename, then move, then extract — never all at once.
- Run the tests after every step. If they fail, undo that step instead of debugging
  a pile of changes.

## Common moves
- **Rename:** `search_files` for every use — code, tests, templates, docs, config
  strings, dynamic lookups by name — then update them all.
- **Extract a function:** move the block out, pass in what it reads, return what it
  changes, call it from the old spot, run tests.
- **Remove duplication:** first make the copies identical, then replace them with
  one shared function.
- **Split a big file:** move cohesive groups to a new module; re-export from the old
  place if other code imports them.
- **Delete dead code:** confirm with a search that nothing references it.

## Finish
Run the full suite plus the linter / type checker if the project has them.
Summarise what moved where so a reviewer can follow.
