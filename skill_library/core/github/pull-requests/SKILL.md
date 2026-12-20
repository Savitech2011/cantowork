---
name: pull-requests
description: Open, update, check and merge GitHub pull requests from the command line with the gh CLI.
---

# Pull requests with gh

## Setup check
- `gh --version` — if missing: `winget install GitHub.cli`.
- `gh auth status` — if not signed in, ask the user to run `gh auth login` themselves
  (it opens a browser; never type their password).

## Open a PR
1. Make sure the work is committed on a feature branch, not `main`.
2. `git push -u origin HEAD`
3. Write the body to a temp file, then:
   `gh pr create --title "Short imperative title" --body-file pr.md --base main`
   Add `--draft` if it isn't ready for review.
4. A good body: what changed, why, how it was tested, screenshots for UI, and any
   follow-ups.

## Look at PRs
- `gh pr list` · `gh pr view <n>` · `gh pr diff <n>` · `gh pr checks <n>`
- Someone else's PR locally: `gh pr checkout <n>`
- Comments: `gh pr view <n> --comments`

## When CI fails
1. `gh pr checks <n>` to find the failing job.
2. `gh run view <run-id> --log-failed` for the error.
3. Reproduce locally, fix, commit, push — the PR updates itself.

## Review and merge
- Review: `gh pr review <n> --approve` · `--request-changes --body "…"` · `--comment`
- Merge (only when the user says so): `gh pr merge <n> --squash --delete-branch`
- Never merge with failing checks unless the user explicitly accepts it.

## Tips
- `gh pr create --fill` uses the commit messages as title/body.
- `gh pr edit <n> --add-reviewer user --add-label bug` for metadata.
- `gh api repos/{owner}/{repo}/pulls/<n>/comments` reaches anything the CLI lacks.
