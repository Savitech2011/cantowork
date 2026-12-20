---
name: debug-methodically
description: Track down the real cause of a bug or failing command instead of guessing — reproduce, isolate, prove, fix, confirm.
---

# Debug methodically

Use when something is broken and the cause isn't obvious after one look: a crash,
wrong output, a failing test, a script that "worked yesterday".

## 1. Reproduce it on demand
- Get the exact command, input and error. Run it yourself with `run_command` or
  `run_python` and keep the full output.
- If it only fails sometimes, run it several times and note what differs (time,
  data, order, network).
- Write the shortest reproduction you can. A bug you can trigger with one command is
  half fixed.

## 2. Read the evidence before theorising
- Read the whole error, bottom-up. The last frame in *the project's* code is usually
  more useful than the last frame overall.
- Open the failing line with `read_file` and read 30 lines around it.
- Check what changed recently: `git log -5 --stat`, `git diff`.

## 3. Narrow it down
- One hypothesis at a time. Design a check that would prove it **wrong**.
- Bisect: halve the input, disable half the steps, or `git bisect` between a good and
  a bad commit.
- Print the actual values where expected and actual first differ. Look, don't assume.

## 4. Fix the cause, not the symptom
- Explain the bug in one sentence before changing code. If you can't, you haven't
  found it yet.
- Make the smallest change that removes the cause. Don't wrap it in a try/except
  that hides it.
- Use `edit_file` with enough surrounding lines that the match is unique.

## 5. Prove it
- Re-run the reproduction: it must pass now.
- Run the related tests (or the full suite) to catch side effects.
- If there was no test, add one that fails without the fix.

## Report
The cause, the fix (file and line), how you verified it, and anything you noticed
but deliberately left alone.
