"""Планирование отрывков и сборка команды ffmpeg для одного отрывка."""
import os
import random
import re

from .config import Settings, fmt_time, parse_time
from .ffmpeg_utils import probe

VIDEO_EXT = {".mp4", ".mov", ".mkv", ".webm", ".avi", ".m4v", ".wmv", ".flv", ".mpg", ".mpeg"}
IMAGE_EXT = {".png", ".jpg", ".jpeg", ".webp", ".bmp"}
BANNER_EXT = IMAGE_EXT | VIDEO_EXT | {".gif"}


def even(x) -> int:
    return max(2, int(round(float(x) / 2.0)) * 2)


# ---------------------------------------------------------------- отрывки
_RANGE_SEP = re.compile(r"\s*(?:—|–|-)\s*|\s+(?:до|по)\s+|\s+", re.IGNORECASE)


def parse_ranges(text: str):
    """'1:20 - 2:05' (по одному на строку) -> [(80.0, 125.0), ...]"""
    out = []
    for n, line in enumerate((text or "").splitlines(), 1):
        line = line.strip().strip(",;")
        if not line or line.startswith("#"):
            continue
        line = re.sub(r"^(?:с|от)\s+", "", line, flags=re.IGNORECASE)
        parts = [p for p in _RANGE_SEP.split(line, maxsplit=1) if p]
        if len(parts) != 2:
            raise ValueError(f"Строка {n}: «{line}» — нужно два таймкода, например 1:20 - 2:05")
        try:
            a, b = parse_time(parts[0]), parse_time(parts[1])
        except ValueError:
            raise ValueError(f"Строка {n}: не понял таймкоды «{line}»") from None
        if b <= a:
            raise ValueError(f"Строка {n}: конец ({fmt_time(b)}) должен быть позже начала ({fmt_time(a)})")
        out.append((a, b))
    return out


def _chunk(start: float, end: float, L: float, min_tail: float):
    segs = []
    t = start
    while end - t > 0.05:
        ln = min(L, end - t)
        segs.append([t, ln])
        t += ln
    if len(segs) > 1 and segs[-1][1] < float(min_tail):
        tail = segs.pop()
        segs[-1][1] += tail[1]
    return segs


def plan_segments(duration: float, s: Settings):
    """Список (начало, длина) в секундах исходного видео."""
    if s.split_mode == "ranges":
        segs = []
        for a, b in parse_ranges(s.ranges):
            a, b = max(0.0, a), min(float(duration), b)
            if b - a < 0.5:
                continue
            if s.ranges_split:
                segs += _chunk(a, b, max(1.0, float(s.seg_seconds)), s.min_tail)
            else:
                segs.append([a, b - a])
        if not segs:
            raise ValueError(
                f"Ни один таймкод не попадает в видео (его длина {fmt_time(duration)}) "
                "или таймкоды не заданы"
            )
        return [(round(a, 3), round(b, 3)) for a, b in segs]

    start = max(0.0, float(s.skip_start))
    end = float(duration) - max(0.0, float(s.skip_end))
    if end - start < 1.0:
        raise ValueError("После обрезки начала/конца от видео ничего не осталось")
    total = end - start
    segs = []
    if s.split_mode == "parts":
        n = max(1, int(s.parts))
        ln = total / n
        segs = [[start + i * ln, ln] for i in range(n)]
    elif s.split_mode == "length":
        segs = _chunk(start, end, max(1.0, float(s.seg_seconds)), s.min_tail)
    else:  # both: N отрывков по L секунд
        n = max(1, int(s.parts))
        L = max(1.0, float(s.seg_seconds))
        if s.both_spread and n > 1 and n * L < total:
            gap = (total - n * L) / (n - 1)
            segs = [[start + i * (L + gap), L] for i in range(n)]
        else:
            for i in range(n):
                t = start + i * L
                if end - t < 1.0:
                    break
                segs.append([t, min(L, end - t)])
    return [(round(a, 3), round(b, 3)) for a, b in segs]


def banners_for_clip(clip_start: float, clip_len: float, s: Settings):
    """Баннеры, попадающие в отрывок: список (Banner, локальное_начало, длительность)."""
    out = []
    for b in s.banner_objs():
        if not b.path or not os.path.exists(b.path):
            continue
        if s.banner_mode == "source":
            a = max(b.start, clip_start)
            z = min(b.start + b.duration, clip_start + clip_len)
            if z - a > 0.05:
                out.append((b, a - clip_start, z - a))
        else:
            if b.start < clip_len - 0.05:
                out.append((b, b.start, min(b.duration, clip_len - b.start)))
    return out


# ---------------------------------------------------------------- сдвг-видео
class FillerPicker:
    """Выдаёт фоновые ролики по кругу в случайном порядке, чтобы подряд не повторялись."""

    def __init__(self, folder: str):
        self.files = []
        if folder and os.path.isdir(folder):
            for root, _dirs, names in os.walk(folder):
                for n in names:
                    if os.path.splitext(n)[1].lower() in VIDEO_EXT:
                        self.files.append(os.path.join(root, n))
        self._bag = []
        self._last = None

    def __len__(self):
        return len(self.files)

    def pick(self, clip_len: float):
        """(путь, смещение_старта) или None."""
        for _ in range(len(self.files) * 2 + 2):
            if not self._bag:
                self._bag = self.files[:]
                random.shuffle(self._bag)
                if len(self._bag) > 1 and self._bag[-1] == self._last:
                    self._bag[0], self._bag[-1] = self._bag[-1], self._bag[0]
            path = self._bag.pop()
            try:
                info = probe(path)
            except Exception:
                continue
            if not info["has_video"] or info["duration"] <= 0.5:
                continue
            self._last = path
            d = info["duration"]
            if d > clip_len + 1:
                off = random.uniform(0, d - clip_len - 0.5)
            else:
                off = random.uniform(0, max(0.0, d - 0.5)) if d > 2 else 0.0
            return path, off
        return None


# ---------------------------------------------------------------- фильтры
def _fit_chain(src: str, w: int, h: int, mode: str, fps: int, out: str) -> str:
    if mode == "blur":
        return (
            f"{src}split=2[{out}_a][{out}_b];"
            f"[{out}_a]scale={w}:{h}:force_original_aspect_ratio=increase,crop={w}:{h},"
            f"boxblur=20:2,setsar=1[{out}_bg];"
            f"[{out}_b]scale={w}:{h}:force_original_aspect_ratio=decrease,setsar=1[{out}_fg];"
            f"[{out}_bg][{out}_fg]overlay=(W-w)/2:(H-h)/2,fps={fps}[{out}]"
        )
    if mode == "fit":
        return (
            f"{src}scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2:black,setsar=1,fps={fps}[{out}]"
        )
    return (
        f"{src}scale={w}:{h}:force_original_aspect_ratio=increase,"
        f"crop={w}:{h},setsar=1,fps={fps}[{out}]"
    )


def build_clip_args(main_path, clip_start, clip_len, filler, banners, s: Settings,
                    has_audio: bool, out_path: str):
    """Аргументы ffmpeg (без имени программы) для одного отрывка."""
    W, H = even(s.out_width), even(s.out_height)
    fps = max(10, int(s.fps))
    L = f"{clip_len:.3f}"

    args = ["-hide_banner", "-y", "-ss", f"{clip_start:.3f}", "-t", L, "-i", main_path]
    fl = []
    idx = 1

    if filler:
        fpath, foff = filler
        args += ["-stream_loop", "-1", "-ss", f"{foff:.3f}", "-t", L, "-i", fpath]
        fidx = idx
        idx += 1
        main_h = even(H * max(10, min(90, int(s.main_ratio))) / 100.0)
        fill_h = H - main_h
        fl.append(_fit_chain("[0:v]", W, main_h, s.main_fit, fps, "mainv"))
        fl.append(
            f"[{fidx}:v]scale={W}:{fill_h}:force_original_aspect_ratio=increase,"
            f"crop={W}:{fill_h},setsar=1,fps={fps}[fillv]"
        )
        if s.main_position == "bottom":
            fl.append("[fillv][mainv]vstack=inputs=2:shortest=1[base]")
            main_top, seam = fill_h, fill_h
        else:
            fl.append("[mainv][fillv]vstack=inputs=2:shortest=1[base]")
            main_top, seam = 0, main_h
    else:
        fl.append(_fit_chain("[0:v]", W, H, s.main_fit, fps, "base"))
        main_h, main_top, seam = H, 0, H // 2

    cur = "base"
    margin = int(H * 0.04)
    for k, (b, ls, ld) in enumerate(banners):
        ext = os.path.splitext(b.path)[1].lower()
        if ext in IMAGE_EXT:
            args += ["-loop", "1", "-framerate", str(fps), "-t", L, "-i", b.path]
        elif ext == ".gif":
            args += ["-ignore_loop", "0", "-t", L, "-i", b.path]
        else:
            args += ["-stream_loop", "-1", "-t", L, "-i", b.path]
        bw = even(W * max(5, min(100, int(b.width_pct))) / 100.0)
        fl.append(
            f"[{idx}:v]scale={bw}:-2,setsar=1,format=rgba,"
            f"setpts=PTS-STARTPTS+{ls:.3f}/TB[bn{k}]"
        )
        if b.position == "top":
            y = f"{main_top + margin}"
        elif b.position == "bottom":
            y = f"{main_top + main_h - margin}-overlay_h"
        elif b.position == "center":
            y = f"{main_top}+({main_h}-overlay_h)/2"
        else:  # seam — на стыке основного и сдвг-видео (или по центру кадра)
            y = f"{seam}-overlay_h/2"
        fl.append(
            f"[{cur}][bn{k}]overlay=x=(main_w-overlay_w)/2:y={y}:eof_action=pass:"
            f"enable='between(t,{ls:.3f},{ls + ld:.3f})'[v{k}]"
        )
        cur = f"v{k}"
        idx += 1

    fl.append(f"[{cur}]format=yuv420p[vout]")
    args += ["-filter_complex", ";".join(fl), "-map", "[vout]"]
    if has_audio:
        args += ["-map", "0:a:0", "-c:a", "aac", "-b:a", "192k", "-ar", "44100"]
    args += [
        "-c:v", "libx264", "-preset", s.preset or "veryfast", "-crf", str(int(s.crf)),
        "-r", str(fps), "-t", L, "-movflags", "+faststart", out_path,
    ]
    return args


def clip_count_preview(duration: float, s: Settings) -> str:
    try:
        segs = plan_segments(duration, s)
    except ValueError as e:
        return str(e)
    lens = [b for _a, b in segs]
    lo, hi = round(min(lens)), round(max(lens))
    if lo == hi:
        return f"{len(segs)} шт. по {lo} сек"
    return f"{len(segs)} шт. по {lo}–{hi} сек"
