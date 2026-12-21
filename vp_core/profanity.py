"""Мат в речи ролика: такие ролики не уходят на YouTube (там за мат режут показы и монетизацию).

Пометки хранятся в папке настроек (profane.json), чтобы работали и при ручной выкладке готовых роликов."""
import json
import os
import re
import threading

from .config import app_dir

_WORD = re.compile(r"[a-zа-яё]+", re.I)
# корни мата; «ху*» — только в начале слова (с приставкой), чтобы не ловить «страхуется», «худой»
_BAD = re.compile(
    r"^(?:а|о|на|по|за|ни|от|до|вы|рас|при|под|сам)?ху[йеёяию]"
    r"|пизд|^бля|бляд|^(?:за|у|въ|вз|от|отъ|на|вы|по|раз|разъ|съ|при|до|под|подъ)?[её]б(?:а|ну|л|ло|ыр|ись|ут|ет)"
    r"|^[её]бан|^[её]бать|^[её]бал|^[её]бу|еблан|^сук[аиу]?$|^мудак|^мудил|гандон|^пидор|^пидр|залуп|шлюх"
    r"|^fuck|^shit|^bitch|^cunt|^motherf", re.I)
_lock = threading.Lock()


def has_mat(text_or_words) -> list:
    """Слова-мат в тексте или в списке слов [[слово, начало, конец], ...]. Пустой список — мата нет."""
    if isinstance(text_or_words, str):
        words = _WORD.findall(text_or_words.lower())
    else:
        words = [w for x in text_or_words for w in _WORD.findall(str(x[0] if isinstance(x, (list, tuple)) else x).lower())]
    return [w for w in words if _BAD.search(w.replace("ё", "е")) or _BAD.search(w)]


def _path():
    return os.path.join(app_dir(), "profane.json")


def _load():
    try:
        with open(_path(), "r", encoding="utf-8") as f:
            return set(json.load(f))
    except (OSError, ValueError):
        return set()


def mark(path: str):
    with _lock:
        s = _load()
        s.add(os.path.abspath(path))
        try:
            with open(_path(), "w", encoding="utf-8") as f:
                json.dump(sorted(s)[-5000:], f, ensure_ascii=False)
        except OSError:
            pass


def is_marked(path: str) -> bool:
    return os.path.abspath(path) in _load()
