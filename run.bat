@echo off
rem =====================================================================
rem  FileForge - Windows launcher (no Docker)
rem  (c) Nimesh Piyathissa
rem  Creates .venv, installs requirements when they change, starts the bot.
rem  The bot is restarted automatically after the owner sends /restart.
rem =====================================================================
setlocal EnableExtensions
cd /d "%~dp0"
title FileForge

rem ---- pick a Python 3.11+ interpreter (prefer 3.12: prebuilt wheels for every package) ----
set "PY="
for %%V in (3.12 3.13 3.11) do (
    if not defined PY (
        py -%%V -c "import sys" >nul 2>&1 && set "PY=py -%%V"
    )
)
if not defined PY (
    python -c "import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)" >nul 2>&1 && set "PY=python"
)
if not defined PY (
    echo [!] Python 3.11 or newer was not found.
    echo     Install Python 3.12 from https://www.python.org/downloads/windows/
    echo     and tick "Add python.exe to PATH" in the installer.
    goto :fail
)

rem ---- virtual environment ----
if not exist ".venv\Scripts\python.exe" (
    echo [*] Creating virtual environment with %PY% ...
    %PY% -m venv .venv || goto :fail
)
set "VPY=%CD%\.venv\Scripts\python.exe"

rem ---- install requirements only when requirements.txt changed ----
set "STAMP=.venv\requirements.installed"
set "NEED_INSTALL=1"
if exist "%STAMP%" (
    fc /b "requirements.txt" "%STAMP%" >nul 2>&1 && set "NEED_INSTALL="
)
if defined NEED_INSTALL (
    echo [*] Installing requirements ...
    "%VPY%" -m pip install --upgrade pip >nul
    "%VPY%" -m pip install -r requirements.txt || goto :fail
    copy /y "requirements.txt" "%STAMP%" >nul
)

rem ---- configuration ----
if not exist ".env" (
    copy /y ".env.example" ".env" >nul
    echo [!] .env was created from .env.example.
    echo     Fill in BOT_TOKEN, API_ID, API_HASH, OWNER_IDS and MONGO_URI, then run run.bat again.
    start "" notepad ".env"
    goto :fail
)

rem ---- external tools (the bot starts without them, but features need them) ----
for %%T in (ffmpeg ffprobe) do (
    where %%T >nul 2>&1 || echo [!] %%T not found on PATH - video tools, screenshots and splitting will fail.
)
where rclone >nul 2>&1 || echo [i] rclone not found on PATH - only needed for Rclone uploads.
where aria2c >nul 2>&1 || echo [i] aria2c not found on PATH - direct links use the built-in downloader, magnets/torrents need aria2c.
where mediainfo >nul 2>&1 || echo [i] mediainfo not found on PATH - /mediainfo falls back to ffprobe output.

rem ---- Unicode text shaping for Sinhala/Tamil watermarks and subtitles ----
"%VPY%" -c "from PIL import features; import sys; sys.exit(0 if features.check('raqm') else 1)" >nul 2>&1
if errorlevel 1 (
    echo [i] Pillow has no libraqm - Sinhala/Tamil text is shaped with libass through ffmpeg instead.
    echo     Optional: put fribidi-0.dll next to .venv\Scripts\python.exe to enable libraqm - see README.
)
where ffmpeg >nul 2>&1 && (
    ffmpeg -hide_banner -filters 2>nul | findstr /R /C:" subtitles " >nul || echo [!] This ffmpeg has no libass - burned subtitles and Sinhala watermarks need the gyan.dev full or essentials build.
)

if not exist downloads mkdir downloads
if not exist sessions mkdir sessions
if not exist logs mkdir logs
if not exist config mkdir config

rem ---- run (exit code 3 = /restart) ----
:run
echo [*] Starting bot ... press Ctrl+C to stop.
"%VPY%" -m bot
set "CODE=%ERRORLEVEL%"
if "%CODE%"=="3" (
    echo [*] Restart requested.
    goto :run
)
echo [*] Bot exited with code %CODE%.
pause
exit /b %CODE%

:fail
pause
exit /b 1
