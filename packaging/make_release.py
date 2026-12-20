"""
Package a built CantoWork app folder into release assets.

    python packaging/make_release.py --app-dir D:/cantowork-build/app-dist/CantoWork \
        --out-dir D:/cantowork-build/release/1.0.0 [--installer path/to/CantoWork-Setup-win-x64.exe]

Produces (all uploaded to the GitHub release / your download host):
    CantoWork-app-<platform>-<version>.zip   the app, under a top-level CantoWork/ folder
    manifest-<platform>.json              what the installer reads (version, sha256, size)
    downloads.json                        what the website reads (installer links per OS)
"""

from __future__ import annotations

import argparse
import datetime as dt
import hashlib
import json
import os
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
from version import __version__, APP_NAME, PUBLISHER  # noqa: E402

SECRET_NAMES = {".env", "credentials.json", "google_workspace_token.json",
                "slack_token.json", "notion_token.json"}
# Machine-specific: written by the installer, or left behind by a local test run.
SKIP_NAMES = {"install.json"}
PLATFORMS = ("win-x64", "mac-arm64", "linux-x64")


def sha256(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as f:
        while chunk := f.read(8 * 1024 * 1024):
            h.update(chunk)
    return h.hexdigest()


def zip_app(app_dir: Path, zip_path: Path, version: str) -> int:
    files = [p for p in app_dir.rglob("*") if p.is_file() and p.name not in SKIP_NAMES]
    leaked = [p for p in files if p.name in SECRET_NAMES]
    if leaked:
        sys.exit(f"REFUSING TO PACKAGE — secrets found in the app folder:\n  "
                 + "\n  ".join(map(str, leaked)))
    unpacked = 0
    tmp = zip_path.with_suffix(".zip.tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED, compresslevel=6) as zf:
        for i, p in enumerate(files):
            zf.write(p, f"{APP_NAME}/{p.relative_to(app_dir).as_posix()}")
            unpacked += p.stat().st_size
            if i % 2000 == 0:
                print(f"  zipped {i:,}/{len(files):,} files")
        zf.writestr(f"{APP_NAME}/release.json", json.dumps({"version": version}))
    os.replace(tmp, zip_path)
    return unpacked


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--app-dir", required=True, type=Path)
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--platform", default="win-x64", choices=PLATFORMS)
    ap.add_argument("--installer", type=Path, help="built setup exe to record in downloads.json")
    ap.add_argument("--notes", default="")
    args = ap.parse_args()

    cfg = json.loads((ROOT / "packaging" / "release_config.json").read_text("utf-8"))
    version, plat = __version__, args.platform
    out = args.out_dir
    out.mkdir(parents=True, exist_ok=True)
    released = dt.datetime.now(dt.timezone.utc).isoformat(timespec="seconds")

    zip_name = f"{APP_NAME}-app-{plat}-{version}.zip"
    zip_path = out / zip_name
    if not args.app_dir.joinpath(f"{APP_NAME}.exe" if plat.startswith("win") else APP_NAME).exists():
        sys.exit(f"No built app found in {args.app_dir}")
    print(f"Packaging {args.app_dir} -> {zip_path}")
    unpacked = zip_app(args.app_dir, zip_path, version)

    manifest = {
        "app": APP_NAME,
        "version": version,
        "platform": plat,
        "released": released,
        "publisher": PUBLISHER,
        "website": cfg.get("website", ""),
        "notes": args.notes,
        "package": {
            # relative = resolved against the manifest's own URL; package_base points
            # it at a separate file host (e.g. Vercel Blob, when the site host caps file size)
            "url": (cfg.get("package_base") or "").replace("{version}", version) + zip_name,
            "sha256": sha256(zip_path),
            "size": zip_path.stat().st_size,
            "installed_size": unpacked,
        },
    }
    # Static hosts cap single-file size (Vercel Hobby: 100 MB), so the package can
    # also be published as numbered pieces next to the manifest. The installer
    # downloads them in order and checks the joined file against sha256.
    split_mb = int(cfg.get("split_mb") or 0)
    for old in out.glob(zip_name + ".[0-9][0-9][0-9]"):
        old.unlink()
    if split_mb > 0:
        piece_size, parts = split_mb * 1024 * 1024, []
        with open(zip_path, "rb") as src:
            n = 1
            while chunk := src.read(piece_size):
                piece = out / f"{zip_name}.{n:03d}"
                piece.write_bytes(chunk)
                parts.append({"url": piece.name, "size": len(chunk)})
                n += 1
        manifest["package"]["parts"] = parts
        print(f"OK  split into {len(parts)} pieces of up to {split_mb} MB")
    (out / f"manifest-{plat}.json").write_text(json.dumps(manifest, indent=2), "utf-8")

    downloads_path = out / "downloads.json"
    downloads = {"version": version, "released": released, "platforms": {p: None for p in PLATFORMS}}
    if downloads_path.exists():
        downloads["platforms"].update(json.loads(downloads_path.read_text("utf-8")).get("platforms", {}))
    if args.installer and args.installer.exists():
        ext = args.installer.suffix
        downloads["platforms"][plat] = {
            "file": args.installer.name,
            # relative = served right next to the website (see download_base in release_config.json)
            "url": (cfg.get("download_base") or "") + args.installer.name,
            "size": args.installer.stat().st_size,
            "sha256": sha256(args.installer),
        }
    downloads_path.write_text(json.dumps(downloads, indent=2), "utf-8")

    mb = lambda n: f"{n / 1048576:,.0f} MB"  # noqa: E731
    print(f"OK  {zip_name}: {mb(zip_path.stat().st_size)} (unpacks to {mb(unpacked)})")
    print(f"OK  manifest-{plat}.json, downloads.json -> {out}")


if __name__ == "__main__":
    main()
