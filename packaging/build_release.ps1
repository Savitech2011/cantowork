<#
.SYNOPSIS
  Build a complete CantoWork release: desktop app -> zip + manifest -> web installer -> website.

.EXAMPLE
  powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1
  powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1 -SkipApp     # reuse last app build
  powershell -ExecutionPolicy Bypass -File packaging\build_release.ps1 -BuildRoot E:\cantowork-build

.NOTES
  Output: <BuildRoot>\release\<version>\  - upload every file in it to the GitHub release
  tagged v<version>. <BuildRoot>\site\ is the website, ready for GitHub Pages / Netlify.

  Code signing (strongly recommended before public release): set
  $env:CANTOWORK_SIGN_THUMBPRINT to your certificate's thumbprint and signtool.exe
  (Windows SDK) will sign CantoWork.exe and the installer.
#>
param(
    [string]$BuildRoot = "",
    [switch]$SkipApp,
    [string]$Notes = ""
)
$ErrorActionPreference = "Stop"
$Root = Split-Path -Parent $PSScriptRoot
Set-Location $Root

if (-not $BuildRoot) {
    # The app build is several GB of intermediate files - prefer a roomy non-system drive.
    $BuildRoot = if (Test-Path "D:\") { "D:\cantowork-build" } else { Join-Path $Root "build-release" }
}
$Py = Join-Path $Root ".venv\Scripts\python.exe"
if (-not (Test-Path $Py)) { throw "Missing .venv - run build_app.bat once to create it." }

$Version = (& $Py -c "from version import __version__; print(__version__)").Trim()
$Platform = "win-x64"
$AppDist = Join-Path $BuildRoot "app-dist"
$AppDir = Join-Path $AppDist "CantoWork"
$ReleaseDir = Join-Path $BuildRoot "release\$Version"
$SiteDir = Join-Path $BuildRoot "site"
$Tmp = Join-Path $BuildRoot "tmp"
New-Item -ItemType Directory -Force -Path $ReleaseDir, $Tmp | Out-Null
$env:TEMP = $Tmp; $env:TMP = $Tmp; $env:PYTHONUTF8 = "1"

function Step($msg) { Write-Host "`n=== $msg ===" -ForegroundColor Cyan }

function Sign-File($path) {
    if (-not $env:CANTOWORK_SIGN_THUMBPRINT) { return }
    $signtool = Get-ChildItem "${env:ProgramFiles(x86)}\Windows Kits\10\bin\*\x64\signtool.exe" -ErrorAction SilentlyContinue |
        Sort-Object FullName -Descending | Select-Object -First 1
    if (-not $signtool) { throw "CANTOWORK_SIGN_THUMBPRINT is set but signtool.exe was not found (install the Windows SDK)." }
    & $signtool.FullName sign /sha1 $env:CANTOWORK_SIGN_THUMBPRINT /fd SHA256 /tr http://timestamp.digicert.com /td SHA256 $path
    if ($LASTEXITCODE) { throw "Signing failed: $path" }
}

Write-Host "CantoWork $Version release build  ->  $ReleaseDir" -ForegroundColor Green
if (-not $env:CANTOWORK_SIGN_THUMBPRINT) {
    Write-Host "[warn] Unsigned build: Windows SmartScreen will warn users. See PRODUCTION_ROADMAP.md Phase 2." -ForegroundColor Yellow
}

if (-not $SkipApp) {
    Step "1/4  Building desktop app (PyInstaller, this takes a while)"
    & $Py -m PyInstaller --noconfirm --clean --distpath $AppDist --workpath (Join-Path $BuildRoot "app-work") packaging\cantowork_desktop.spec
    if ($LASTEXITCODE) { throw "App build failed." }
} else {
    Step "1/4  Reusing existing app build"
}
if (-not (Test-Path (Join-Path $AppDir "CantoWork.exe"))) { throw "No app build at $AppDir" }
Sign-File (Join-Path $AppDir "CantoWork.exe")

Step "2/4  Building installer"
& $Py -m PyInstaller --noconfirm --clean --distpath (Join-Path $BuildRoot "installer-dist") --workpath (Join-Path $BuildRoot "installer-work") packaging\installer\installer.spec
if ($LASTEXITCODE) { throw "Installer build failed." }
$Setup = Join-Path $BuildRoot "installer-dist\CantoWork-Setup-$Platform.exe"
Sign-File $Setup
Copy-Item -Force $Setup $ReleaseDir

Step "3/4  Packaging app + manifest"
$PkgArgs = @("packaging\make_release.py", "--app-dir", $AppDir, "--out-dir", $ReleaseDir, "--platform", $Platform,
    "--installer", (Join-Path $ReleaseDir "CantoWork-Setup-$Platform.exe"))
# Windows PowerShell drops empty-string arguments, so only pass --notes when set.
if ($Notes) { $PkgArgs += @("--notes", $Notes) }
& $Py @PkgArgs
if ($LASTEXITCODE) { throw "Packaging failed." }

Step "4/4  Website"
New-Item -ItemType Directory -Force -Path $SiteDir | Out-Null
Copy-Item -Recurse -Force (Join-Path $Root "website\*") $SiteDir
Copy-Item -Force (Join-Path $ReleaseDir "downloads.json") $SiteDir
# With no download_base the website hosts the release files itself, so the
# Download button and the installer's package download both work from one host.
$DownloadBase = (& $Py -c "import json; print(json.load(open('packaging/release_config.json')).get('download_base') or '')").Trim()
if (-not $DownloadBase) {
    $PackageBase = (& $Py -c "import json; print(json.load(open('packaging/release_config.json')).get('package_base') or '')").Trim()
    $SplitMb = [int](& $Py -c "import json; print(json.load(open('packaging/release_config.json')).get('split_mb') or 0)").Trim()
    # Old releases' package pieces would only bloat the deployment.
    Get-ChildItem $SiteDir -File | Where-Object { $_.Name -match '\.zip(\.\d{3})?$' } | Remove-Item -Force
    # The whole zip never goes on the site when it's split into pieces or hosted elsewhere (package_base).
    Get-ChildItem $ReleaseDir -File | Where-Object { $_.Name -ne "downloads.json" -and -not (($PackageBase -or $SplitMb -gt 0) -and $_.Extension -eq ".zip") } | ForEach-Object { Copy-Item -Force $_.FullName $SiteDir }
    Write-Host "Website hosts the installer + app package itself (download_base is empty)."
}

Write-Host "`nDONE." -ForegroundColor Green
Get-ChildItem $ReleaseDir | Format-Table Name, @{n="Size (MB)"; e={[math]::Round($_.Length / 1MB, 1)}} -AutoSize
Write-Host "Publish: upload everything in $ReleaseDir to GitHub release v$Version (mark it 'latest')."
Write-Host "Website: deploy $SiteDir (GitHub Pages / Netlify / Cloudflare Pages)."
Write-Host "Try it locally: start_website.bat  (serves $SiteDir at http://127.0.0.1:8080)"
