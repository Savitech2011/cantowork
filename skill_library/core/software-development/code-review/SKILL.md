---
name: code-review
description: Review a diff, branch or pull request for real bugs, security problems and maintainability issues, and write useful feedback.
---

# Code review

## Get the change
- Local: `git diff`, `git diff --staged`, or `git diff main...HEAD` for a branch.
- GitHub: `gh pr view <n>` (description), `gh pr diff <n>` (change), `gh pr checks <n>` (CI).
- Read the description first. Review against what the change is *supposed* to do.

## Reading order
1. Tests and public interfaces — they show intent.
2. The core logic change.
3. Wiring, config, docs.
Open whole files with `read_file` whenever the diff context isn't enough to judge.

## What to look for, most valuable first
- **Correctness:** wrong conditions, off-by-one, missing `await`, None/null paths,
  swallowed errors, races, wrong units or time zones.
- **Security:** user input reaching SQL, shell, file paths or HTML unescaped; secrets
  in code or logs; missing permission checks; unsafe deserialisation.
- **Data safety:** migrations that lose data, deletes without confirmation,
  irreversible steps without a backup.
- **Unrequested behaviour changes**, and new behaviour without tests.
- **Maintainability:** duplicated logic, misleading names, functions doing three jobs.
- Style nits last — only if the project has no formatter.

## Prove findings
For every suspected bug, name the concrete input that breaks it. Where possible
demonstrate it with `run_python` or the test suite. Drop anything you can't support.

## Writing the review
- Start with a verdict: approve · approve with small fixes · needs changes.
- Group by severity. For each finding: file:line, what goes wrong, a suggested fix.
- Mention what's good, briefly. Label nits as optional.
