---
name: deep-web-research
description: Research a question across many sources, cross-check claims and deliver a sourced, balanced report.
---

# Deep web research

## 1. Frame it
- Rewrite the question precisely. Note time frame, region and what would count as a
  good answer.
- Split it into 3–6 sub-questions. Record them with `todo`.

## 2. Search wide, then deep
- For each sub-question run several searches (`default_web_search`) with different
  wording, including the opposing view ("criticism of …", "… problems").
- Prefer primary sources: official data, papers, filings, documentation, the
  organisation itself. Use news and blogs to find them, not as the final word.
- Open the promising pages and read the relevant parts (`default_web_search`
  action `visit`, or `browser_control` for sites that need clicking).
- For several independent sub-questions, `spawn_subagent` with one task each can
  research them in parallel — give each helper the exact sub-question and what to
  return (findings + URLs).

## 3. Keep notes as you go
For each fact: the claim, the source URL, the date, and how sure you are. Write the
notes to a file if the research is long.

## 4. Cross-check
- Important numbers need two independent sources, or say they come from one.
- When sources disagree, report both and explain why they might differ (dates,
  definitions, methodology).
- Watch for stale information; prefer the newest reliable figure and give its date.

## 5. Write the report
1. **Answer** in a short paragraph.
2. **Key findings** — bullets, each with an inline source link.
3. **Details** per sub-question.
4. **Uncertainties and gaps** — what couldn't be verified.
5. **Sources** list.
Long reports can be delivered as a document (`generate_document`) — ask the user
which format they want.
