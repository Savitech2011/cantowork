---
name: mobile-app
description: "Build a mobile app (Android / iOS) end to end: pick the stack, check and install the toolchain, scaffold, preview it at phone size, test it on a real phone, and build an installable APK/AAB or iOS build. Use for any request to make, change or ship a mobile app."
---

# Building a mobile app

Work through these steps, keeping a to-do list with one item per screen / feature. Ask with ask_user only for real
decisions (stack when the user has a preference, store accounts, paid services); find everything else out yourself.

Build the WHOLE app in this turn: every screen and feature the user asked for, wired together and working. Don't stop
after the data layer or the design and report "next I'll…" — keep calling tools until the to-do list is done and the
phone preview is clean.

## 1. Pick the stack

| Situation | Stack |
|---|---|
| Default — new app, no preference | **Expo (React Native + TypeScript)**. One codebase for Android, iOS and web; previews in the browser; no Android Studio needed to start. |
| User asks for Flutter, or the repo already has `pubspec.yaml` | **Flutter** |
| An existing web app that should become an app | **Capacitor** wrapping the built web app |
| Native-only request (Kotlin / Swift) | Native project; Swift/iOS builds need a Mac — say so early |

If the folder already holds a mobile project, keep its stack (`app.json`/`expo` → Expo, `pubspec.yaml` → Flutter,
`capacitor.config.*` → Capacitor, `android/` + `build.gradle` → native Android).

If the user asked for a *new* app and the current folder is some other project, create a new folder next to it and
call `change_directory` with `create=true` so the chat moves to the new app.

## 2. Check the toolchain (don't guess — run these)

```
node --version; npm --version          # Expo / Capacitor need Node 18+ (20 LTS ideal)
java -version                          # local Android builds need JDK 17
flutter --version                      # Flutter only
echo $env:ANDROID_HOME; adb version    # local Android builds / devices only
```

Install what's missing yourself when it's small (npm packages). For big installs ask first with ask_user, then
on Windows use winget:

- Node LTS: `winget install OpenJS.NodeJS.LTS`
- JDK 17: `winget install Microsoft.OpenJDK.17`
- Android Studio (SDK + emulator, ~3 GB): `winget install Google.AndroidStudio`, then set `ANDROID_HOME` to
  `%LOCALAPPDATA%\Android\Sdk`
- Flutter: `winget install Google.Flutter` (or git clone the stable channel), then `flutter doctor`

Preview and the Expo cloud build need none of the Android tooling.

## 3. Scaffold

**Expo**
```
npx create-expo-app@latest <app-name> --template default --yes     # run_command background=true, then wait (2-5 min)
cd <app-name>
npx expo install react-dom react-native-web @expo/metro-runtime   # web preview
```
Use expo-router (the default template has it). Add native modules with `npx expo install <pkg>` (it picks
versions that match the SDK) — not plain `npm install`. Find modules with find_packages (npm) and check
https://docs.expo.dev with web_fetch.

**Flutter**
```
flutter create <app_name> --org com.<company> --platforms android,ios,web
flutter pub add <package>      # find packages with find_packages ecosystems=["pub"]
```

**Capacitor** (inside the web app)
```
npm install @capacitor/core @capacitor/cli @capacitor/android
npx cap init <AppName> com.<company>.<app> --web-dir dist
npm run build; npx cap add android; npx cap sync
```

## 4. Build the app

**Build on the template — don't break it.** The Expo template's files import each other (`src/constants/theme.ts`
exports `Colors`, `Fonts`, `Spacing` used by `themed-text.tsx`, `themed-view.tsx`, the tab bar…). So:
- Change existing files with edit_file. Never replace one wholesale with write_file.
- Before you rename or remove an export, search_files for its name and update every file that uses it.
- Delete template screens/components you don't need instead of leaving them half-broken.
- Any file that contains JSX (`<View>`, `<Provider value=…>`) must end in `.tsx`, never `.ts` — a `.ts` file with
  JSX gives a wall of TS1005/TS1109 "'>' expected" errors. Never keep two files with the same name and different
  extensions (`BabyContext.ts` + `BabyContext.tsx`): imports pick one at random. Delete the stale one.
- Folder names with brackets need quotes in PowerShell: `New-Item -ItemType Directory -Force "src/app/(tabs)"`.
- `phone_preview` checks the bundle Expo Go loads on the phone too. If it says the phone bundle fails, fix that
  first: the user's phone would only show Expo's error screen.
- After every few files, run `npx tsc --noEmit` and fix all errors before going on. A TypeScript error here is a
  crash on the phone ("Cannot read properties of undefined…").
- Never create empty or placeholder binary files (fonts, images, sounds). Fonts: use the system font, or install real
  ones with `npx expo install expo-font @expo-google-fonts/inter` and load them with `useFonts`. Images and sounds:
  download real files (royalty-free) or use icons (`@expo/vector-icons`).

Order: data types → storage → state (context / zustand) → one screen at a time. After each screen, call
`phone_preview` and fix what it reports before starting the next.

- Real mobile UX: safe areas (`react-native-safe-area-context` / `SafeArea`), touch targets ≥ 44px, a tab bar or
  stack navigation, loading and empty states, keyboard-aware forms, dark mode.
- Keep secrets out of the app bundle; anything secret goes behind a server.
- Store data with AsyncStorage (works on the phone AND in the simulator — the default choice), SecureStore for
  secrets, or expo-sqlite for large relational data (on web it needs extra setup: follow its docs, or the simulator
  breaks). Flutter: shared_preferences / sqflite.
- Expo Router web pages are rendered on the server first (`"web": {"output": "server"}` in app.json), so code that
  runs at import time must not touch `window`, `localStorage` or native-only modules — do that inside effects.

## 5. Show it on a phone (always do this)

Call **`phone_preview`**. It starts the dev server the right way (installing Expo web support if needed), shows the
app in CantoCode's phone simulator (the user's Phone tab: iPhone / Pixel frames at real device size) and, for Expo,
makes the QR code that opens the app in **Expo Go** on the user's real phone. Don't start Expo with start_server
yourself. The app reloads live as you edit.

phone_preview also **checks the app**: it loads it like the simulator does and runs TypeScript, then reports every
bundler / render / type error. Call it after every change to the app (the user wants to see each update on the
phone) and fix everything it reports — read the file the error points to and fix the cause — until it says the
app loaded without errors. Then the job is done, not before.

Then check it yourself: `browser_open` the URL phone_preview gives you, `browser_device phone`, click through every
screen with browser_click / browser_type, check `browser_console`, and finish with `browser_screenshot`.

Native-only features (camera, push, sensors) don't run in the simulator: guard them (`Platform.OS !== 'web'`) so
the preview still works, and tell the user to try them in Expo Go.

## 6. On the user's real phone

The Phone tab shows the Expo Go QR code: iPhone users scan it with the Camera app, Android users from inside Expo Go.
Their phone must be on the same Wi-Fi; if it isn't (or the connection fails), call `phone_preview tunnel=true` so it
works from any network. Expo Go only runs apps on its current SDK — keep the project on the SDK create-expo-app chose.
Bare React Native / Flutter apps: `adb devices`, then `npx expo run:android` or `flutter run` over USB.

## 7. Installable builds

**Android APK for testing (no store):**
- Expo, cloud (no Android SDK needed, needs a free Expo account — ask the user to log in with `npx eas-cli login`
  themselves; never type their password): `npx eas-cli build -p android --profile preview` with an
  `eas.json` preview profile that sets `"android": {"buildType": "apk"}`. The build prints a download link.
- Expo, local: `npx expo prebuild -p android`, then in `android/`: `.\gradlew assembleRelease` →
  `android/app/build/outputs/apk/release/app-release.apk` (needs JDK 17 + Android SDK).
- Flutter: `flutter build apk --release` → `build/app/outputs/flutter-apk/app-release.apk`.
- Capacitor: `npx cap sync android`, then `cd android; .\gradlew assembleDebug`.

**Play Store:** an AAB (`eas build -p android --profile production`, or `flutter build appbundle`) signed with an
upload key. Never commit keystores or passwords.

**iOS:** needs an Apple developer account. From Windows use `npx eas-cli build -p ios` (cloud); Flutter/native iOS
builds need a Mac.

Long builds: run them with `run_command background=true` and `wait` for them.

## 8. Report

Say which stack you used and why, how to run it (`npx expo start`), what you checked in the phone preview (with a
screenshot), and where the installable file is (path or download link) — or exactly which step needs the user
(store account, login).
