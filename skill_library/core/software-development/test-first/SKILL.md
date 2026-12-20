---
name: test-first
description: Build or fix code by writing a failing test first, then the minimum code to pass it, then cleaning up.
---

# Test-first development

Use for new functions, bug fixes with a clear expected behaviour, and any change
where "is it right?" can be written down as an example.

## The loop
1. **Pick the next behaviour.** One small, concrete case ("empty list returns 0").
2. **Write the test.** Name it after the behaviour. Set up inputs, call the code,
   assert on the observable result — not on internals.
3. **Watch it fail.** Run only that test and confirm it fails *for the right reason*
   (an assertion, not an import error or typo).
4. **Make it pass** with the simplest code that does it. No features the tests don't
   ask for yet.
5. **Run everything.** The whole suite must be green.
6. **Clean up.** Remove duplication, improve names, re-run after each small step.
7. Next behaviour: edge cases, errors, then larger scenarios.

## Finding the test command
- Python: `pytest -q` · one test: `pytest tests/test_x.py::test_name -q`
- JS/TS: look at `package.json` scripts (usually `npm test`); vitest and jest take a
  file path and `-t "name"`.
- Go `go test ./...` · Rust `cargo test name` · .NET `dotnet test --filter Name`
- A CI file (`.github/workflows/*.yml`) shows exactly how the project runs tests.

## What good tests look like
- Fast, deterministic, independent of each other, the clock and the network
  (freeze time, stub HTTP).
- One reason to fail. The test name should explain the failure.
- Boundaries covered: empty, one, many, maximum, invalid input.

## Bug fixes
First write the test that reproduces the report. It must fail before the fix and
pass after it — that's the proof, and it stops the bug returning.
