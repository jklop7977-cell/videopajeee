@echo off
chcp 65001 >nul
cd /d "%~dp0"
where py >nul 2>nul && (set PY=py -3) || (set PY=python)
if not exist ".venv\Scripts\python.exe" %PY% -m venv .venv
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q --upgrade -r requirements.txt pyinstaller
".venv\Scripts\pyinstaller.exe" --noconfirm --clean --onefile --windowed --name VideoPajeee --icon assets\icon.ico --add-data "assets;assets" --collect-all sv_ttk --collect-all imageio_ffmpeg --collect-all yt_dlp --collect-all yt_dlp_ejs app.py
echo.
echo Готово: dist\VideoPajeee.exe
pause
