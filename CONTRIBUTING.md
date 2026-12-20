# Contributing to CantoWork

Thanks for helping! A few ground rules keep things smooth.

## Getting set up

1. Follow "Run from source" in the [README](README.md).
2. On first launch, add a free AI key in the set-up (OpenRouter or Gemini).
3. Run the tests before and after your change: `.\.venv\Scripts\python -m pytest -q`

## Pull requests

- Keep one change per pull request, and explain what it changes and why.
- Add or update a test when you change behaviour.
- Match the existing style: Inter for UI text, monospace only for code, light "glass" look (`canto-ui.css`, `canto-glass.css`).
- Never commit keys, tokens or personal data. Secrets belong in the app's Wallet or in `.env`, which is git-ignored.
- Anything that sends messages, spends money or deletes things must go through the approval cards (`core/approvals.py`).

## Reporting bugs

Open a GitHub issue with steps to reproduce, what you expected, and the support bundle from
Help → Troubleshoot → "Save support bundle" (check it for anything private first).

By contributing you agree your work is released under the [AGPL-3.0](LICENSE).
