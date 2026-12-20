---
name: markdown-notes
description: Organise, search, link and maintain a folder of Markdown notes (including Obsidian-style vaults) — daily notes, tags, backlinks, cleanup.
---

# Markdown notes

Ask once where the user's notes live and remember it (e.g. save it to memory).

## Find things
- Full text: `search_files` with `pattern` and `glob="*.md"` in the notes folder.
- By tag: search for `#tagname` (inline) and `tags:` in front matter.
- Backlinks to a note: search for `\[\[Note title(\||\]\])`.
- Recently changed: `Get-ChildItem -Recurse -Filter *.md | Sort-Object LastWriteTime -Descending | Select-Object -First 20 FullName, LastWriteTime`

## Write notes
- File name = title, safe characters only: `Project Apollo kickoff.md`.
- Optional front matter:
  ```
  ---
  created: 2026-10-15
  tags: [project, apollo]
  ---
  ```
- Link related notes with `[[Note title]]` (vault style) or relative links
  `[text](../folder/note.md)` — match what the vault already uses.
- Daily note: `Daily/2026-10-15.md` with sections Tasks, Notes, Log.

## Edit safely
Use `read_file` then `edit_file` for changes so the rest of the note stays intact.
When renaming a note, update every `[[old title]]` link (search first, then edit
each file).

## Maintenance tasks
- **Find broken links:** collect all `[[...]]` targets and compare with existing file
  names (`run_python`).
- **Orphans:** notes nothing links to — list them for the user to review.
- **Inbox processing:** go through `Inbox/`, propose a folder and tags for each,
  move after the user agrees.
- **Summaries:** build an index note per topic linking its notes with one-line
  descriptions.

Never delete notes in bulk; move them to an `Archive/` folder instead unless the
user explicitly asks for deletion.
