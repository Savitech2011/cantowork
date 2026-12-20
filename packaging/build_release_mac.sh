#!/usr/bin/env bash
# Build CantoWork for macOS (Apple Silicon): CantoWork.app -> CantoWork-mac-arm64-<version>.dmg
#
#   bash packaging/build_release_mac.sh            # full build
#   bash packaging/build_release_mac.sh --skip-app # repackage the last build
#
# Needs: a Mac with Apple Silicon, Homebrew, and Python 3.12 (python.org or `brew install python@3.12`).
# Runs the same PyInstaller spec as Windows (packaging/cantowork_desktop.spec), which switches
# to an .app bundle on macOS. Output goes to build-mac/release/<version>/.
#
# Signing: without an Apple Developer ID the app is ad-hoc signed. macOS then blocks the
# first open of a downloaded copy; the tester runs once:
#     xattr -cr /Applications/CantoWork.app
# (or System Settings > Privacy & Security > "Open Anyway"). Set CANTOWORK_SIGN_IDENTITY
# ("Developer ID Application: ...") plus CANTOWORK_NOTARY_PROFILE (xcrun notarytool
# store-credentials) to sign and notarize properly instead.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")/.." && pwd)"
cd "$ROOT"
BUILD="${CANTOWORK_BUILD_ROOT:-$ROOT/build-mac}"
SKIP_APP=0
[[ "${1:-}" == "--skip-app" ]] && SKIP_APP=1

[[ "$(uname -s)" == "Darwin" ]] || { echo "This script must run on macOS." >&2; exit 1; }
ARCH="$(uname -m)"
[[ "$ARCH" == "arm64" ]] || echo "[warn] Building on $ARCH: the result only runs on $ARCH Macs."
PLATFORM="mac-$ARCH"

PY="${PYTHON:-$(command -v python3.12 || command -v python3)}"
"$PY" -c 'import sys; assert sys.version_info[:2] == (3, 12), sys.version' \
  || { echo "Python 3.12 is required (set PYTHON=/path/to/python3.12)." >&2; exit 1; }

step() { printf '\n=== %s ===\n' "$*"; }

step "System libraries (Homebrew)"
if command -v brew >/dev/null; then
  brew list libmagic >/dev/null 2>&1 || brew install libmagic       # WhatsApp attachments (python-magic)
  brew list portaudio >/dev/null 2>&1 || brew install portaudio     # microphone (pyaudio)
  export CANTOWORK_LIBMAGIC_PREFIX="$(brew --prefix libmagic)"
  export CFLAGS="-I$(brew --prefix portaudio)/include" LDFLAGS="-L$(brew --prefix portaudio)/lib"
else
  echo "[warn] Homebrew not found: WhatsApp and the microphone may not work in this build."
fi

VENV="$BUILD/venv"
if [[ $SKIP_APP -eq 0 ]]; then
  step "Python environment"
  [[ -x "$VENV/bin/python" ]] || "$PY" -m venv "$VENV"
  "$VENV/bin/python" -m pip install --upgrade pip wheel uv >/dev/null
  # uv honours overrides (packaging/overrides-mac.txt) where pip would refuse the
  # same version mix the Windows build runs with.
  "$VENV/bin/python" -m uv pip install --python "$VENV/bin/python"     -r packaging/requirements-mac.txt --override packaging/overrides-mac.txt
fi
VPY="$VENV/bin/python"
VERSION="$("$VPY" -c 'from version import __version__; print(__version__)')"
DIST="$BUILD/dist"
APP="$DIST/CantoWork.app"
OUT="$BUILD/release/$VERSION"
mkdir -p "$OUT"

if [[ $SKIP_APP -eq 0 ]]; then
  step "Building CantoWork.app $VERSION (PyInstaller, takes a while)"
  "$VPY" -m PyInstaller --noconfirm --clean --distpath "$DIST" --workpath "$BUILD/work" packaging/cantowork_desktop.spec
fi
[[ -x "$APP/Contents/MacOS/CantoWork" ]] || { echo "No app at $APP" >&2; exit 1; }

step "Checking the bundle"
for secret in .env credentials.json google_workspace_token.json slack_token.json notion_token.json; do
  if find "$APP" -name "$secret" -print -quit | grep -q .; then
    echo "REFUSING TO PACKAGE: $secret is inside the app." >&2; exit 1
  fi
done
/usr/libexec/PlistBuddy -c "Print :CFBundleURLTypes:0:CFBundleURLSchemes:0" "$APP/Contents/Info.plist"

step "Smoke test (runs the built app on this Mac)"
SMOKE_HOME="$BUILD/smoke-home"; rm -rf "$SMOKE_HOME"; mkdir -p "$SMOKE_HOME"
# Hard 15-minute cap; each check also has its own limit inside the script.
( cd "$SMOKE_HOME" && PYTHONUNBUFFERED=1 CANTOWORK_SMOKE=1 /usr/bin/perl -e "alarm shift; exec @ARGV" 900     "$APP/Contents/MacOS/CantoWork" --run-python "$ROOT/packaging/mac_smoke_test.py" )
echo "smoke test passed"

step "Signing"
if [[ -n "${CANTOWORK_SIGN_IDENTITY:-}" ]]; then
  codesign --force --deep --options runtime --timestamp \
    --entitlements packaging/assets/cantowork.entitlements -s "$CANTOWORK_SIGN_IDENTITY" "$APP"
else
  codesign --force --deep -s - "$APP"      # ad-hoc: required on Apple Silicon
fi
codesign --verify --deep --strict "$APP" && echo "signature ok"

step "Packaging"
ZIP="$OUT/CantoWork-app-$PLATFORM-$VERSION.zip"
rm -f "$ZIP"
ditto -c -k --sequesterRsrc --keepParent "$APP" "$ZIP"      # keeps symlinks + exec bits

DMG="$OUT/CantoWork-$PLATFORM-$VERSION.dmg"
STAGE="$BUILD/dmg-stage"
rm -rf "$STAGE" "$DMG"
mkdir -p "$STAGE"
ditto "$APP" "$STAGE/CantoWork.app"
ln -s /Applications "$STAGE/Applications"
cat > "$STAGE/READ ME FIRST.txt" <<EOF
CantoWork $VERSION for Mac (Apple Silicon)

1. Drag CantoWork into the Applications folder.
2. This test build isn't notarized by Apple yet, so macOS blocks the first open.
   Open Terminal and run:   xattr -cr /Applications/CantoWork.app
   (or open it once, then System Settings > Privacy & Security > Open Anyway).
3. Open CantoWork. macOS asks for the microphone the first time you use voice,
   and for Accessibility + Screen Recording the first time an agent controls the
   computer (System Settings > Privacy & Security).

Your data lives in ~/Library/Application Support/CantoWork.
EOF
# hdiutil create fails now and then with "Resource busy" on CI Macs: retry a few times.
make_dmg() {
  for i in 1 2 3 4 5; do
    hdiutil create "$@" && return 0
    echo "hdiutil create failed (try $i), retrying..."; sleep $((i * 10))
  done
  return 1
}
make_dmg -volname "CantoWork $VERSION" -srcfolder "$STAGE" -ov -format UDZO "$DMG"
rm -rf "$STAGE"

step "Setup app (the same web-installer flow as Windows)"
# "CantoWork Setup.app" downloads the app zip listed in manifest-<platform>.json from the
# website, installs CantoWork.app into Applications and keeps user data on updates.
"$VPY" -m PyInstaller --noconfirm --clean --distpath "$BUILD/setup-dist" --workpath "$BUILD/setup-work"   packaging/installer/installer.spec
SETUP_APP="$BUILD/setup-dist/CantoWork Setup.app"
[[ -d "$SETUP_APP" ]] || { echo "No setup app at $SETUP_APP" >&2; exit 1; }
codesign --force --deep -s "${CANTOWORK_SIGN_IDENTITY:--}" "$SETUP_APP"
SETUP_DMG="$OUT/CantoWork-Setup-$PLATFORM.dmg"
SSTAGE="$BUILD/setup-stage"; rm -rf "$SSTAGE" "$SETUP_DMG"; mkdir -p "$SSTAGE"
ditto "$SETUP_APP" "$SSTAGE/CantoWork Setup.app"
cat > "$SSTAGE/READ ME FIRST.txt" <<EOF
CantoWork Setup for Mac (Apple Silicon)

1. Double-click "CantoWork Setup". This test build isn't notarized by Apple yet, so the
   first time macOS says it can't check it: click Done, then open
   System Settings > Privacy & Security, scroll down and click "Open Anyway".
   (Or in Terminal:  xattr -cr "/Volumes/CantoWork Setup/CantoWork Setup.app"  )
2. Setup downloads CantoWork, puts it in Applications and opens it.
EOF
make_dmg -volname "CantoWork Setup" -srcfolder "$SSTAGE" -ov -format UDZO "$SETUP_DMG"
rm -rf "$SSTAGE"

step "Installer manifest"
# The package URL may point at another host (CANTOWORK_PACKAGE_BASE, e.g. a GitHub release);
# otherwise it is relative to the manifest, i.e. served next to it on the website.
write_manifest() {   # write_manifest <out.json> <package base URL or "">
CANTOWORK_PACKAGE_BASE="$2" "$VPY" - "$ZIP" "$1" "$PLATFORM" "$VERSION" "$APP" <<'PY'
import datetime, hashlib, json, os, subprocess, sys
zip_path, out, plat, version, app = sys.argv[1:6]
h = hashlib.sha256()
with open(zip_path, "rb") as f:
    for chunk in iter(lambda: f.read(8 << 20), b""):
        h.update(chunk)
installed = int(subprocess.run(["du", "-sk", app], capture_output=True, text=True).stdout.split()[0]) * 1024
base = os.environ.get("CANTOWORK_PACKAGE_BASE", "")
name = os.path.basename(zip_path)
manifest = {
    "app": "CantoWork", "version": version, "platform": plat,
    "released": datetime.datetime.now(datetime.timezone.utc).isoformat(timespec="seconds"),
    "publisher": "CantoWork", "website": "https://cantowork.vercel.app/",
    "notes": os.environ.get("CANTOWORK_NOTES", "First Mac build (Apple silicon)."),
    "package": {"url": (base.rstrip("/") + "/" + name) if base else name, "sha256": h.hexdigest(),
                "size": os.path.getsize(zip_path), "installed_size": installed},
}
with open(out, "w") as f:
    json.dump(manifest, f, indent=2)
print(json.dumps(manifest, indent=2))
PY
}

step "Bundle dependency check (nothing may link to build-machine paths)"
BAD=0
while IFS= read -r -d '' f; do
  if file -b "$f" | grep -q "Mach-O"; then
    refs=$(otool -L "$f" 2>/dev/null | tail -n +2 | awk '{print $1}' \
      | grep -E '^(/opt/homebrew|/usr/local|/Library/Frameworks/Python|/Users/)' || true)
    if [[ -n "$refs" ]]; then echo "EXTERNAL LINK in ${f#$BUILD/}: $refs"; BAD=1; fi
  fi
done < <(find "$APP" "$SETUP_APP" -type f \( -perm -u+x -o -name "*.dylib" -o -name "*.so" \) -print0)
[[ $BAD -eq 0 ]] || { echo "The bundle depends on files that won't exist on a normal Mac." >&2; exit 1; }
echo "no external links"

step "Install test (Setup app, silent, from a local copy of the release)"
TEST_SITE="$BUILD/test-site"; TEST_APPS="$BUILD/test-applications"
rm -rf "$TEST_SITE" "$TEST_APPS"; mkdir -p "$TEST_SITE" "$TEST_APPS"
cp "$ZIP" "$TEST_SITE/"
write_manifest "$TEST_SITE/manifest-$PLATFORM.json" "" >/dev/null
CLEAN_ENV=(env -u SSL_CERT_FILE -u SSL_CERT_DIR -u REQUESTS_CA_BUNDLE -u PYTHONPATH -u PYTHONHOME)
if [[ "${CANTOWORK_CLEAN_MAC_TEST:-}" == "1" ]]; then
  # CI only: hide Python + Homebrew so the test sees what a normal Mac has.
  trap 'bash "$ROOT/packaging/ci_clean_mac.sh" restore' EXIT
  bash "$ROOT/packaging/ci_clean_mac.sh" hide
fi
set +e
# A local file feed (the macOS firewall on CI blocks a loopback test server; real
# HTTPS downloads are tested against the published release by the workflow).
"${CLEAN_ENV[@]}" /usr/bin/perl -e "alarm shift; exec @ARGV" 900 "$SETUP_APP/Contents/MacOS/CantoWork Setup" /S \
  --feed "$TEST_SITE/manifest-$PLATFORM.json" "/D=$TEST_APPS"
RC=$?
set -e
tail -25 "${TMPDIR:-/tmp}/CantoWork-Setup.log" 2>/dev/null || true
[[ $RC -eq 0 && -x "$TEST_APPS/CantoWork.app/Contents/MacOS/CantoWork" ]] \
  || { echo "Install test FAILED (exit $RC)" >&2; exit 1; }
codesign --verify --deep --strict "$TEST_APPS/CantoWork.app" && echo "installed app signature ok"
echo "--- smoke test of the INSTALLED app ---"
( cd "$BUILD" && "${CLEAN_ENV[@]}" PYTHONUNBUFFERED=1 /usr/bin/perl -e "alarm shift; exec @ARGV" 900 \
    "$TEST_APPS/CantoWork.app/Contents/MacOS/CantoWork" --run-python "$ROOT/packaging/mac_smoke_test.py" )
LIVE_FEED="${CANTOWORK_PACKAGE_BASE:-}manifest-$PLATFORM.json"
if [[ -n "${CANTOWORK_PACKAGE_BASE:-}" ]] && /usr/bin/curl -sfL -o /dev/null "$LIVE_FEED"; then
  # Before publishing anything: the NEW Setup must download over real HTTPS (GitHub,
  # with its redirect) on this clean Mac. Uses the release that is live right now.
  echo "--- HTTPS install test of the new Setup against $LIVE_FEED ---"
  HTTPS_APPS="$BUILD/https-applications"; rm -rf "$HTTPS_APPS"; mkdir -p "$HTTPS_APPS"
  set +e
  "${CLEAN_ENV[@]}" /usr/bin/perl -e "alarm shift; exec @ARGV" 1200 "$SETUP_APP/Contents/MacOS/CantoWork Setup" /S \
    --feed "$LIVE_FEED" "/D=$HTTPS_APPS"
  RC=$?
  set -e
  tail -8 "${TMPDIR:-/tmp}/CantoWork-Setup.log" 2>/dev/null || true
  [[ $RC -eq 0 && -x "$HTTPS_APPS/CantoWork.app/Contents/MacOS/CantoWork" ]] \
    || { echo "HTTPS install test FAILED (exit $RC)" >&2; exit 1; }
  rm -rf "$HTTPS_APPS"
  echo "HTTPS install ok"
fi
if [[ "${CANTOWORK_CLEAN_MAC_TEST:-}" == "1" ]]; then
  bash "$ROOT/packaging/ci_clean_mac.sh" restore
  trap - EXIT
fi
rm -rf "$TEST_SITE" "$TEST_APPS"
echo "install test passed"

write_manifest "$OUT/manifest-$PLATFORM.json" "${CANTOWORK_PACKAGE_BASE:-}"

if [[ -n "${CANTOWORK_SIGN_IDENTITY:-}" && -n "${CANTOWORK_NOTARY_PROFILE:-}" ]]; then
  step "Notarizing"
  codesign -s "$CANTOWORK_SIGN_IDENTITY" --timestamp "$DMG"
  xcrun notarytool submit "$DMG" --keychain-profile "$CANTOWORK_NOTARY_PROFILE" --wait
  xcrun stapler staple "$DMG"
fi

shasum -a 256 "$ZIP" "$DMG" "$SETUP_DMG" | tee "$OUT/SHA256SUMS.txt"
step "Done"
ls -lh "$OUT"
