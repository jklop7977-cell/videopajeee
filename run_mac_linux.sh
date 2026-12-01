#!/usr/bin/env bash
# Запуск на macOS / Linux. Нужен Python 3.10+ с tkinter.
set -e
cd "$(dirname "$0")"
if [ ! -x .venv/bin/python ]; then
  echo "Первый запуск: создаю окружение..."
  python3 -m venv .venv
fi
.venv/bin/python -m pip install -q --upgrade pip
.venv/bin/python -m pip install -q --upgrade -r requirements.txt
.venv/bin/python -m pip install -q --upgrade -r requirements-speech.txt || echo "Субтитры по речи недоступны, остальное работает"
exec .venv/bin/python app.py
