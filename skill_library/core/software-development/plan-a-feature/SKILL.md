---
name: plan-a-feature
description: Turn a feature request into a concrete implementation plan — scope, design, steps, risks — before writing any code.
---

# Plan a feature

Use before any change that touches more than a couple of files, or when the user
wants to review the approach first.

## 1. Pin down the goal
- Restate the request in one or two sentences, including who it's for.
- List what is **in scope** and what is explicitly **out**.
- Write 3–6 acceptance criteria as observable behaviour ("exporting a 10k-row table
  finishes in under 5 s").
- If a decision only the user can make is unclear, ask once and offer options.

## 2. Learn the area
- `search_files` for the nouns in the request (models, routes, UI labels).
- Read one similar existing feature end to end and follow its patterns.
- Note how tests run and how the app starts.

## 3. Design
- **Data:** what's stored, where, which migrations.
- **Interfaces:** functions / endpoints / components added or changed, with signatures.
- **Flow:** a short paragraph or a mermaid diagram of how a request moves through.
- Pick the simplest design that meets the criteria; name one alternative you
  rejected and why.

## 4. Steps
Small steps that each leave the app working, for example:
1. Data model + migration + test
2. Core logic + tests
3. API / UI wiring
4. Docs and config
Record them with `todo` so progress stays visible.

## 5. Risks
Backwards compatibility, performance on large data, security, anything
irreversible — and how the finished feature will be verified.

Present the plan concisely; wait for approval if the user asked to see it first.
