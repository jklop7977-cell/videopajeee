"""Распознавание речи (faster-whisper) с таймкодами каждого слова.

Модель скачивается один раз в папку настроек (models). Результат кэшируется (transcripts),
поэтому повторная нарезка того же видео не распознаёт его заново.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import threading

from .config import app_dir
from .ffmpeg_utils import Cancelled, ffmpeg_path, popen_kwargs

MODELS = [
    ("tiny", "Очень быстро, слабо (~75 МБ)"),
    ("base", "Быстро (~145 МБ)"),
    ("small", "Хорошо для русского (~480 МБ)"),
    ("medium", "Точно, медленно (~1,5 ГБ)"),
    ("large-v3", "Максимум точности, очень медленно (~3 ГБ)"),
]
SR = 16000

_models: dict = {}
_lock = threading.Lock()


def available() -> bool:
    try:
        import faster_whisper  # noqa: F401

        return True
    except Exception:  # noqa: BLE001
        return False


def _model(name: str, on_status=None):
    with _lock:
        if name in _models:
            return _models[name]
        os.environ.setdefault("HF_HUB_DISABLE_SYMLINKS_WARNING", "1")
        os.environ.setdefault("HF_HUB_DISABLE_TELEMETRY", "1")
        from faster_whisper import WhisperModel

        if on_status:
            on_status(f"Модель распознавания «{name}»: загрузка (только в первый раз)…")
        threads = max(2, (os.cpu_count() or 4) // 2)
        m = WhisperModel(name, device="cpu", compute_type="int8", cpu_threads=threads,
                         download_root=os.path.join(app_dir(), "models"))
        _models[name] = m
        return m


def _decode(path: str, start: float, end: float):
    """Звук куска видео как numpy float32, 16 кГц, моно (через наш ffmpeg)."""
    import numpy as np

    cmd = [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-ss", f"{start:.3f}", "-t", f"{end - start:.3f}",
           "-i", path, "-vn", "-ac", "1", "-ar", str(SR), "-f", "f32le", "pipe:1"]
    p = subprocess.run(cmd, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, **popen_kwargs())
    return np.frombuffer(p.stdout, dtype=np.float32)


def _cache_path(path, model, lang, translate, ranges):
    st = os.stat(path)
    key = json.dumps([os.path.abspath(path), st.st_size, int(st.st_mtime), model, lang, translate,
                      [[round(a, 2), round(b, 2)] for a, b in ranges]])
    d = os.path.join(app_dir(), "transcripts")
    os.makedirs(d, exist_ok=True)
    return os.path.join(d, hashlib.sha1(key.encode("utf-8")).hexdigest() + ".json")


def transcribe(path: str, ranges, model="small", lang="auto", translate=False,
               on_progress=None, on_status=None, cancel_event=None):
    """Слова с таймкодами исходного видео: [[слово, начало, конец], ...] для заданных кусков (start, end)."""
    ranges = sorted((float(a), float(b)) for a, b in ranges if b - a > 0.2)
    cache = _cache_path(path, model, lang, translate, ranges)
    if os.path.exists(cache):
        try:
            with open(cache, "r", encoding="utf-8") as f:
                return json.load(f)
        except (OSError, ValueError):
            pass
    m = _model(model, on_status)
    total = sum(b - a for a, b in ranges) or 1.0
    done = 0.0
    words = []
    try:
        import onnxruntime  # noqa: F401  (нужен для фильтра тишины)

        vad = True
    except Exception:  # noqa: BLE001
        vad = False
    for a, b in ranges:
        if cancel_event is not None and cancel_event.is_set():
            raise Cancelled()
        audio = _decode(path, a, b)
        if not len(audio):
            done += b - a
            continue
        segs, _info = m.transcribe(
            audio, language=None if lang in ("", "auto") else lang,
            task="translate" if translate else "transcribe", word_timestamps=True,
            vad_filter=vad, beam_size=2, condition_on_previous_text=False)
        for seg in segs:
            if cancel_event is not None and cancel_event.is_set():
                raise Cancelled()
            for w in seg.words or []:
                t = w.word.strip()
                if t:
                    words.append([t, round(a + w.start, 3), round(a + w.end, 3)])
            if on_progress:
                on_progress(min(1.0, (done + seg.end) / total))
        done += b - a
    words.sort(key=lambda x: x[1])
    try:
        with open(cache, "w", encoding="utf-8") as f:
            json.dump(words, f, ensure_ascii=False)
    except OSError:
        pass
    return words


def words_in(words, start: float, length: float):
    """Слова, попавшие в отрывок, с таймкодами относительно его начала."""
    end = start + length
    out = []
    for w, s, e in words:
        if e <= start or s >= end:
            continue
        out.append([w, max(0.0, s - start), min(length, e - start)])
    return out
