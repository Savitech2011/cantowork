---
name: issues-and-releases
description: Triage, file and close GitHub issues, and publish tagged releases with notes and files, using the gh CLI.
---

# Issues and releases with gh

## Issues
- List: `gh issue list --state open --limit 50` (filter with `--label bug`,
  `--assignee @me`, `--search "crash in:title"`).
- Read: `gh issue view <n> --comments`
- File: write the body to a file, then
  `gh issue create --title "…" --body-file issue.md --label bug`
- Comment / close: `gh issue comment <n> --body "…"` · `gh issue close <n> --reason completed`

### A useful bug report
Summary in one line · steps to reproduce · expected vs actual · environment
(OS, version) · logs or screenshots · suspected cause if known.

### Triage pass
For each open issue: is it reproducible, a duplicate (search first), a question,
or a real bug/feature? Label it, ask for missing details, and close stale ones only
with the user's agreement.

## Releases
1. Confirm the version number with the user and that `main` is green.
2. Tag: `git tag v1.4.0 && git push origin v1.4.0`
3. Draft notes from merged PRs:
   `gh pr list --state merged --search "merged:>=2026-01-01" --limit 100`
   Group into Added / Changed / Fixed, written for users, not developers.
4. Publish:
   `gh release create v1.4.0 --title "v1.4.0" --notes-file notes.md dist/*.zip`
   Add `--draft` to let the user check it first, `--prerelease` for betas.
5. Verify: `gh release view v1.4.0` and download one asset to check it.

Publishing a release is public — always confirm with the user before the final step.
