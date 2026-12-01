"""Проверка готового ролика перед публикацией: длина, звук, чёрный экран, тишина, размер."""
from __future__ import annotations

import os
import re
import subprocess

from .ffmpeg_utils import ffmpeg_path, popen_kwargs, probe

MAX_BYTES = 4 * 1024 ** 3  # TikTok: до 4 ГБ
_BLACK = re.compile(r"black_duration:\s*([\d.]+)")
_SIL = re.compile(r"silence_duration:\s*([\d.]+)")


def check_clip(path: str, expected: float | None = None) -> list[str]:
    """Список предупреждений (пустой — всё хорошо)."""
    issues = []
    if not os.path.isfile(path):
        return ["файл не найден"]
    size = os.path.getsize(path)
    if size == 0:
        return ["пустой файл"]
    if size > MAX_BYTES:
        issues.append("больше 4 ГБ — TikTok не примет")
    try:
        info = probe(path)
    except Exception as e:  # noqa: BLE001
        return [f"не читается: {e}"]
    dur = info["duration"]
    if not info["has_video"]:
        issues.append("нет видео")
    if not info["has_audio"]:
        issues.append("нет звука")
    if dur < 3:
        issues.append(f"слишком короткий ({dur:.1f} с)")
    if expected and abs(dur - expected) > 1.5:
        issues.append(f"длина {dur:.0f} с вместо {expected:.0f} с")
    cmd = [ffmpeg_path(), "-hide_banner", "-nostats", "-i", path,
           "-vf", "scale=270:-2,blackdetect=d=1:pix_th=0.08", "-af", "silencedetect=n=-45dB:d=2",
           "-f", "null", "-"]
    try:
        p = subprocess.run(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, timeout=600, **popen_kwargs())
        log = p.stderr.decode("utf-8", "ignore")
        black = sum(float(x) for x in _BLACK.findall(log))
        sil = sum(float(x) for x in _SIL.findall(log))
        if dur and black / dur > 0.25:
            issues.append(f"чёрный экран {black:.0f} с")
        if dur and info["has_audio"] and sil / dur > 0.4:
            issues.append(f"тишина {sil:.0f} с")
    except Exception:  # noqa: BLE001
        pass
    return issues


def check_for_upload(path: str, max_seconds: int | None = None) -> str | None:
    """Быстрая проверка перед загрузкой: текст ошибки или None."""
    if not os.path.isfile(path):
        return "файл ролика не найден"
    if os.path.getsize(path) > MAX_BYTES:
        return "файл больше 4 ГБ, TikTok его не примет"
    try:
        info = probe(path)
    except Exception as e:  # noqa: BLE001
        return f"файл не читается: {e}"
    if not info["has_video"]:
        return "в файле нет видео"
    if max_seconds and info["duration"] > max_seconds + 0.5:
        return f"ролик {info['duration']:.0f} с, а этому аккаунту можно максимум {max_seconds} с"
    return None
