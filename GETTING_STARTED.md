# CantoWork — full user journey (local test)

Walks through what a real user experiences: website → download → install → first launch.
Everything runs on this PC; nothing is uploaded anywhere.

## 0. One-time: build the release (only after code changes)

Open **PowerShell** in the project folder and run:

```powershell
cd path\to\cantowork
powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1
```

Takes 10–15 minutes. When it prints `DONE.` you have, in `D:\cantowork-build\site\`:
the website, `CantoWork-Setup-win-x64.exe`, `manifest-win-x64.json` and `CantoWork-app-win-x64-<version>.zip`.

Already built and only the website pages changed? Re-run with `-SkipApp` to skip the long app build.

## 1. Start the website

```powershell
.\start_website.bat
```

(or double-click `start_website.bat`). Your browser opens **http://127.0.0.1:8080**.
Keep this window open — it is the "web server" for the whole test, including the installer's download.

## 2. Download the installer

1. On the home page click **Download for Windows** (top right or in the hero).
2. The browser saves `CantoWork-Setup-win-x64.exe` (~18 MB) to your Downloads folder and the page
   switches to the "Thanks for downloading" screen.
3. In the server window you'll see a line like `GET /CantoWork-Setup-win-x64.exe 200`.

## 3. Run the installer

1. Open the downloaded `CantoWork-Setup-win-x64.exe`.
2. **Windows SmartScreen** may say "Windows protected your PC" (the build isn't code-signed yet):
   click **More info → Run anyway**.
3. Wizard steps: **Welcome → License → Configure** (install folder, desktop/Start-menu shortcuts,
   launch at sign-in, data folder) **→ Intelligence** (optional API keys — you can skip and add them
   later in the app) **→ Deploy**.
4. Deploy downloads the app package (~330 MB) from the same local website, verifies it and unpacks it.
   The server window shows `GET /CantoWork-app-win-x64-....zip`.
5. When it says **CantoWork is online**, click **Launch**.

The installer downloads the app from the CantoWork website address in `packaging/release_config.json`
(`site_url`, set to the local test site `http://127.0.0.1:8080/`), so keep `start_website.bat` running while it
installs. Before a public release, change `site_url` to your real website address and rebuild.
Setup log: `%TEMP%\CantoWork-Setup.log`.

## 4. First launch of the desktop app

1. **Splash** — the CantoWork logo draws itself and the crew (Pixel, Echo, Tempo) hops in. Any key skips.
2. **Sign in** — pick your account or **Create a new account** (username + password; stays on this PC).
3. **Face ID** — the camera window enrolls your face (first time) or checks it (next times).
   Choose the password option there if you don't want face sign-in.
4. **CantoWork opens** maximized on **Home**: greeting, prompt box, suggestions and the sidebar.

## 5. Things to try

| Try | Where |
|---|---|
| Ask anything, press Enter | Home prompt box — creates a chat saved under **Chats** |
| Watch the agent work | Click the "Thinking / Using …" panel above a reply |
| Switch model | The model chip in the prompt box, or Settings → Model |
| Add API keys | Settings → Providers & keys |
| Studios | Sidebar → Canto Design, Code, Business Builder |
| Update Face ID | Settings → General → Update Face ID |
| Search chats & tools | Ctrl + K |
| Dark mode | Settings → General → Appearance |
| Old interface | Settings → General → Classic HUD |

**Hands-free launch:** say **“Canto work”** or **clap twice** — CantoWork opens (needs the wake listener:
run `install_wake_autostart.bat` once; it then starts with Windows). Log: `logs\wake_listener.log`.

Shortcuts: **Ctrl N** new chat · **Ctrl K** search · **Ctrl B** sidebar · **Ctrl ,** settings.

## 6. Where things live after install

| What | Path |
|---|---|
| App | `%LOCALAPPDATA%\Programs\CantoWork\CantoWork.exe` |
| Your data, keys, chats | `%APPDATA%\CantoWork\` |
| App logs | `%APPDATA%\CantoWork\logs\` |
| Uninstall | Settings → Apps → CantoWork → Uninstall |

## Re-testing from scratch

Uninstall from **Settings → Apps**, delete the downloaded setup exe, then repeat from step 1.
Accounts, keys and chats in `%APPDATA%\CantoWork` survive an uninstall. To start as a brand-new user,
uninstall silently with data removal instead (this permanently deletes them):

```powershell
& "$env:LOCALAPPDATA\Programs\CantoWork\Uninstall CantoWork.exe" --uninstall /S --remove-data
```

## Developer shortcut (no install)

Run the app straight from source: `start_cantowork.bat` (add `--windowed` for a smaller window).
