# CantoWork

CantoWork is an AI coworker that lives on your desktop: chat, agents, automations,
CantoCode, Canto Design, Canto Notebook, Canto Meetings and a desktop pet, all in one app.

Free and open source under the [AGPL-3.0](LICENSE). Bring your own AI keys: free ones from
OpenRouter or Google Gemini are enough to start. No account needed.

Website and download: <https://cantowork.vercel.app>

## Install

Download the Windows installer from <https://cantowork.vercel.app/download.html>, or run it from source (below).
On first launch a short set-up asks for your AI key and any optional extras. Everything is saved
encrypted on your PC, and you can change it later in Settings.

## Run from source (Windows)

```powershell
python -m venv .venv
.\.venv\Scripts\pip install -r requirements.txt
.\start_cantowork.bat       # or: .\.venv\Scripts\python cantowork.py --windowed
```

`cantowork.py` starts the backend (FastAPI on port 5000, or 5055 on macOS) and opens the
app window. The app pages live in `ui/web_hud/static/` (entry page: `app.html`).

## Layout

```text
cantowork.py          desktop app launcher (window, tray, sign-in hand-off)
config.py             models, prompts and settings
core/                 brain, orchestrator, web server and every product's backend
skills/               tools the agent can use
integrations/         WhatsApp, Telegram, Discord, Slack
utils/                memory, paths, helpers
ui/web_hud/static/    the app's pages
packaging/            Windows/macOS release builds and the installer
website/              cantowork.vercel.app
tests/                pytest suites and evals
```

## Tests

```powershell
.\.venv\Scripts\python -m pytest -q
```

## Building a release

See `packaging/README.md`.

## Hosted services

A few features talk to services run by the CantoWork project, so users don't have to set them up:

- the app-connection gateway (`/api/composio`), so users sign in to Gmail, Slack and others without a key
- optional online accounts and the skills gallery (Supabase)
- the optional cloud runner for automations, which uses **each user's own keys**

Self-hosters can point these at their own deployment in `config.py`, or put their own Composio key in
Settings → Set up.

## Contributing

See [CONTRIBUTING.md](CONTRIBUTING.md). Security reports go to the address in [SECURITY.md](SECURITY.md).

## License

[GNU AGPL-3.0](LICENSE). If you run a modified CantoWork as a service for others, you have to share your changes.
