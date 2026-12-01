@echo off
chcp 65001 >nul
cd /d "%~dp0"
title SlopMaker

where py >nul 2>nul && (set PY=py -3) || (set PY=python)
%PY% --version >nul 2>nul
if errorlevel 1 (
  echo Python не найден. Установите Python 3.10+ с https://www.python.org/downloads/
  echo При установке поставьте галочку "Add Python to PATH".
  pause
  exit /b 1
)

if not exist ".venv\Scripts\python.exe" (
  echo Первый запуск: создаю окружение и ставлю зависимости, это пара минут...
  %PY% -m venv .venv
)
echo Проверяю обновления yt-dlp...
".venv\Scripts\python.exe" -m pip install -q --upgrade pip
".venv\Scripts\python.exe" -m pip install -q --upgrade -r requirements.txt
if errorlevel 1 (
  echo Не удалось установить зависимости. Проверьте интернет.
  pause
  exit /b 1
)
echo Проверяю модуль распознавания речи для субтитров...
".venv\Scripts\python.exe" -m pip install -q --upgrade -r requirements-speech.txt || echo Субтитры по речи недоступны на этой версии Python, остальное работает.
start "" ".venv\Scripts\pythonw.exe" app.py
