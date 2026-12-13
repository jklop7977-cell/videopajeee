"""Поиск «лучших моментов»: самые громкие и живые куски видео (крики, смех, музыка, эмоции)."""
from __future__ import annotations

import re
import statistics
import subprocess

from .ffmpeg_utils import Cancelled, ffmpeg_path, popen_kwargs

_M = re.compile(r"t:\s*([\d.]+).*?M:\s*(-?[\d.]+)")


def loudness_per_second(path: str, on_progress=None, total=0.0, cancel_event=None):
    """Громкость (LUFS) по секундам."""
    cmd = [ffmpeg_path(), "-hide_banner", "-nostats", "-i", path, "-vn",
           "-af", "aresample=16000,ebur128=framelog=info", "-f", "null", "-"]
    proc = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **popen_kwargs())
    buckets: dict[int, list[float]] = {}
    try:
        for raw in iter(proc.stderr.readline, b""):
            if cancel_event is not None and cancel_event.is_set():
                proc.kill()
                raise Cancelled()
            m = _M.search(raw.decode("ascii", "ignore"))
            if not m:
                continue
            t, val = float(m.group(1)), max(-70.0, float(m.group(2)))
            buckets.setdefault(int(t), []).append(val)
            if on_progress and total and int(t * 10) % 50 == 0:
                on_progress(min(1.0, t / total))
    finally:
        if proc.poll() is None:
            proc.kill()
        proc.wait()
    n = (max(buckets) + 1) if buckets else 0
    return [statistics.fmean(buckets[i]) if i in buckets else -70.0 for i in range(n)]


def pick_best(loud, count: int, length: float, start=0.0, end=None, min_gap=3.0, min_z=None):
    """N непересекающихся окон по length секунд с самой «живой» громкостью. Возвращает [(начало, длина)] по времени."""
    if not loud:
        return []
    end = min(len(loud), end if end else len(loud))
    L = max(1, int(round(length)))
    lo = int(start)
    if end - lo < L:
        return [(float(lo), float(end - lo))] if end > lo else []
    vals = loud[lo:end]
    med = statistics.median(vals)
    spread = statistics.pstdev(vals) or 1.0
    # громко относительно остального видео + перепады громкости (эмоции, смех, реакции)
    score = []
    for i, v in enumerate(vals):
        z = max(-2.0, min(3.0, (v - med) / spread))
        jump = abs(v - vals[i - 1]) / spread if i else 0.0
        quiet = -2.0 if v <= -60 else 0.0
        score.append(z + 0.35 * min(2.0, jump) + quiet)
    pref = [0.0]
    for x in score:
        pref.append(pref[-1] + x)
    windows = sorted(((pref[i + L] - pref[i], i) for i in range(0, len(vals) - L + 1)), reverse=True)
    chosen = []
    for sc, i in windows:
        if len(chosen) >= count or (min_z is not None and sc / L < min_z):
            break
        if all(i + L + min_gap <= c or c + L + min_gap <= i for _s, c in chosen):
            chosen.append((sc, i))
    return sorted((float(lo + i), float(L)) for _s, i in chosen)
