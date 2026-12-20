---
name: git-essentials
description: Everyday git — clean commits, branches, undoing mistakes and resolving conflicts — without losing work.
---

# Git essentials

## Look before acting
`git status` · `git branch --show-current` · `git log --oneline -10` · `git diff --stat`

## Commits
- Stage deliberately: named files or `git add -p`, not `git add .` by habit.
- Message: short imperative subject (≤ 72 characters), blank line, then the why.
- One logical change per commit.

## Branches
- New work: `git switch -c feature/short-name`
- Catch up with main: `git fetch`, then `git rebase origin/main` (your own branch)
  or `git merge origin/main` (a shared branch).

## Undo safely
| Situation | Command |
|---|---|
| Unstage a file | `git restore --staged <file>` |
| Throw away edits to one file | `git restore <file>` — ask the user first |
| Fix the last commit (not pushed yet) | `git commit --amend` |
| Undo a pushed commit | `git revert <sha>` |
| Find "lost" commits | `git reflog`, then `git switch -c rescue <sha>` |

`reset --hard`, `clean -fdx` and `push --force` destroy work — the workbench asks
the user before running them, and so should you.

## Conflicts
1. `git status` lists the conflicted files.
2. In each, keep the right content between `<<<<<<<`, `=======` and `>>>>>>>` and
   remove the markers.
3. Run the tests, `git add` the files, then `git rebase --continue` or `git commit`.
4. `git rebase --abort` / `git merge --abort` takes you back to where you started.

## Secrets and big files
Keep `.env`, build output and data dumps in `.gitignore`. If a secret was ever
committed, tell the user to revoke and replace it — deleting it from history isn't
enough.
