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


# ------------------------------------------------------------------ законченная мысль
_END = (".", "!", "?", "…")


def snap_to_speech(words, start: float, length: float, lo: float, hi: float,
                   back: float = 4.0, fwd_start: float = 2.5, back_end: float = 3.0, fwd_end: float = 6.0):
    """Сдвинуть границы отрывка на паузы в речи, чтобы фраза не обрывалась на полуслове.
    words — [[слово, начало, конец], ...] по времени. lo/hi — допустимые границы источника.
    Возвращает (начало, длина)."""
    ws = [w for w in words if w[2] > start - back - 1 and w[1] < start + length + fwd_end + 1]
    if len(ws) < 2:
        return start, length
    end = start + length
    # возможные начала: первое слово после паузы ≥ 0,35 с или после конца предложения
    starts, ends = [], []
    for i, (txt, a, b) in enumerate(ws):
        prev = ws[i - 1] if i else None
        if prev is None or a - prev[2] >= 0.35 or str(prev[0]).rstrip().endswith(_END):
            starts.append(a - 0.15)
        nxt = ws[i + 1] if i + 1 < len(ws) else None
        if nxt is None or nxt[1] - b >= 0.35 or str(txt).rstrip().endswith(_END):
            ends.append(b + 0.25 + (0.2 if str(txt).rstrip().endswith(_END) else 0.0))
    # если начало попало внутрь слова — хотя бы с начала этого слова
    inside = next((w for w in ws if w[1] < start < w[2]), None)
    cand = [t for t in starts if start - back <= t <= start + fwd_start]
    new_start = min(cand, key=lambda t: abs(t - start)) if cand else (inside[1] - 0.1 if inside else start)
    cand = [t for t in ends if end - back_end <= t <= end + fwd_end and t > new_start + 3]
    # конец предложения ценнее просто паузы: при равном расстоянии берём его
    new_end = min(cand, key=lambda t: abs(t - end)) if cand else end
    new_start, new_end = max(lo, new_start), min(hi, new_end)
    if new_end - new_start < max(3.0, length * 0.5):
        return start, length
    return round(new_start, 2), round(new_end - new_start, 2)
