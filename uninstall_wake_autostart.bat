@echo off
setlocal EnableExtensions
cd /d "%~dp0"

set "STARTUP=%APPDATA%\Microsoft\Windows\Start Menu\Programs\Startup"

rem Current name plus the pre-rebrand name, so old installs are cleaned up too.
for %%N in ("CantoWork Wake Listener") do (
    schtasks /Delete /TN %%N /F >nul 2>&1
    if exist "%STARTUP%\%%~N.lnk" del /f "%STARTUP%\%%~N.lnk"
)
if exist "logs\.wake_autostart_installed" del /f "logs\.wake_autostart_installed"

echo [OK] CantoWork wake autostart removed.
pause
