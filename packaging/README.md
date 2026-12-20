# CantoWork packaging: desktop app, installer, release

```
packaging/
  cantowork_desktop.spec     PyInstaller build of the desktop app (web HUD, no .env, no torch)
  installer/
    engine.py             install / upgrade / uninstall logic (no UI, used by both modes)
    cantowork_setup.py       the setup program: wizard UI bridge + silent mode + uninstaller
    ui/setup.html         wizard UI (pywebview / WebView2). Preview: serve the folder, open setup.html?mock
    ui/eula.txt           license text shown in the wizard (PLACEHOLDER, needs legal review)
    installer.spec        builds CantoWork-Setup-win-x64.exe (onefile, ~17 MB, no admin)
  make_release.py         zips the app, writes manifest-<platform>.json + downloads.json
  build_release.ps1       does everything above in one go
  release_config.json     where the installer looks for releases (EDIT THIS)
website/                  static download page with OS detection (reads downloads.json)
version.py                the version number, bumped once per release
```

## Cut a release

1. Bump `__version__` in `version.py`.
2. Check `packaging/release_config.json` points at your real GitHub repo (or download host).
3. Build (the app build takes ~10 minutes and goes to `D:\cantowork-build`, because C: is nearly full):
   ```powershell
   powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1
   ```
4. Create a GitHub release tagged `v<version>`, upload **every file** in `D:\cantowork-build\release\<version>\`
   and mark it *latest*. Installers always read `.../releases/latest/download/manifest-win-x64.json`,
   so users who already have the old setup exe still get the new app.
5. Deploy `D:\cantowork-build\site\` (GitHub Pages, Netlify or Cloudflare Pages).

## What the user experiences

Website → **Download for Windows** → `CantoWork-Setup-win-x64.exe` → Welcome → License → Configure
(folder, shortcuts, launch at sign-in, data folder) → Intelligence (optional API keys) → Deploy
(downloads ~330 MB, verifies SHA-256, unpacks) → **CantoWork is online** → Launch.

| Where | What |
|---|---|
| `%LOCALAPPDATA%\Programs\CantoWork\` | `CantoWork.exe`, `_internal\`, `install.json`, `Uninstall CantoWork.exe`. Replaced on update |
| `%APPDATA%\CantoWork\` | `.env` (keys), `data\` (accounts, memory), `logs\cantowork.log`. Never touched by updates |
| Desktop / Start menu / Startup | `CantoWork.lnk` (as chosen) |
| *Settings → Apps* | "CantoWork" entry with version, size and a working Uninstall button |

Running setup again over an existing install **updates or repairs** it and keeps data and keys.
A failed or cancelled install leaves the previous version untouched.

## Command line

```
CantoWork-Setup-win-x64.exe /S [/D=D:\Apps\CantoWork] [--launch] [--no-desktop-shortcut] [--no-start-menu] [--launch-at-login]
CantoWork-Setup-win-x64.exe --uninstall [/S] [--remove-data]
CantoWork-Setup-win-x64.exe --feed http://127.0.0.1:8000/manifest-win-x64.json      # test a local release
CantoWork-Setup-win-x64.exe --payload CantoWork-app-win-x64-1.0.0.zip                   # fully offline install
```
Setup log: `%TEMP%\CantoWork-Setup.log`.

## Testing a release locally before publishing

```powershell
cd D:\cantowork-build\release\1.0.0; python -m http.server 8000
D:\cantowork-build\installer-dist\CantoWork-Setup-win-x64.exe --feed http://127.0.0.1:8000/manifest-win-x64.json
```
Website: serve `D:\cantowork-build\site\` and open `http://127.0.0.1:<port>/?local` (links to the local exe).

## Known gaps (see PRODUCTION_ROADMAP.md)

- **Unsigned**: SmartScreen will warn until the exe is code-signed (`$env:CANTOWORK_SIGN_THUMBPRINT` hook is ready in `build_release.ps1`).
- No in-app "update available" prompt yet. Re-running setup updates, and `install.json` stores the feed URL for it.
- Optional heavy components (Playwright Chromium, Node/Remotion/HyperFrames for making new videos) are not part of the download yet. FFmpeg for editing video files is bundled via imageio-ffmpeg.
- Linux: the website and manifest format are ready, but there is no Linux build yet.

## macOS build

PyInstaller only builds for the OS it runs on, so the Mac app is built on a Mac, or on GitHub's
Apple Silicon runners with `.github/workflows/build-mac.yml` (Actions > Build macOS app > Run workflow).

```
bash packaging/build_release_mac.sh      # on a Mac: -> build-mac/release/<version>/CantoWork-mac-arm64-<version>.dmg
```

- The app keeps data in `~/Library/Application Support/CantoWork` and runs its local API on port **5055**
  (macOS AirPlay Receiver owns 5000). `CANTOWORK_PORT` overrides it.
- Platform differences live in `utils/osutil.py` (open/reveal, folder picker, shell, keep-awake, secrets in the
  Keychain) and `core/desktop_mac.py` (agent desktop control via the Accessibility API).
- Automations run while the app is closed through a launchd agent (`~/Library/LaunchAgents/app.cantowork.automations.plist`).
- Unsigned (ad-hoc) builds: the tester runs `xattr -cr /Applications/CantoWork.app` once. Set
  `CANTOWORK_SIGN_IDENTITY` + `CANTOWORK_NOTARY_PROFILE` to sign and notarize with an Apple Developer ID.
- Not on macOS yet: the desktop pet (native Windows layered window) and offline Windows speech recognition.
- Needs Microsoft Edge WebView2 (built into Windows 11 and most Windows 10). Setup links to it if missing.
