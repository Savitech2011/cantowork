---
name: meeting-notes
description: Turn a transcript, recording or rough notes into clean meeting minutes with decisions, action items and follow-ups.
---

# Meeting notes

## Input
- Transcript or notes: read the file with `read_file` / `document_skills`.
- Recording: transcribe it first (see the `audio-and-video` skill), then continue.
- Ask for the attendee list and meeting purpose if they aren't obvious.

## Output format
```
# <Meeting name> — <date>
Attendees: …   ·   Purpose: …

## Summary
3–5 sentences: what was discussed and where it landed.

## Decisions
- <decision> — <who decided / rationale in a few words>

## Action items
| # | Action | Owner | Due |
|---|--------|-------|-----|

## Open questions
- …

## Next meeting
<date / agenda items carried over>
```

## Rules
- Action items start with a verb and have exactly one owner. If the owner or date
  wasn't stated, write "unassigned" / "no date" rather than guessing.
- Decisions are things agreed, not things discussed.
- Keep names as spoken; don't attribute quotes you aren't sure about.
- Strip small talk and repetition; keep numbers, dates and commitments exactly.

## Follow-ups (offer, don't assume)
- Draft a recap email to attendees (send only after the user approves).
- Add action items as reminders (`set_reminder`) or calendar events
  (`google_workspace`).
- Save the notes as a document or into the user's notes folder.
