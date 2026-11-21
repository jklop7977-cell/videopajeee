@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q --upgrade -r requirements.txt pyinstaller
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onefile --windowed --name SlopMaker --icon assets\icon.ico --add-data "assets;assets" --add-data "ui;ui" --collect-all webview --collect-all imageio_ffmpeg --collect-all yt_dlp --collect-all yt_dlp_ejs app.py
echo.
echo Готово: dist\SlopMaker.exe
pause
