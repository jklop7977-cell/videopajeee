"""Поиск ffmpeg, получение информации о файле и запуск с прогрессом."""
import os
import re
import shutil
import subprocess
import sys
import threading
from collections import deque

from .config import app_dir

IS_WIN = sys.platform == "win32"
_lock = threading.Lock()
_ffmpeg = None


class Cancelled(Exception):
    pass


def popen_kwargs():
    kw = {}
    if IS_WIN:
        kw["creationflags"] = 0x08000000  # CREATE_NO_WINDOW — без чёрных окон консоли
    return kw


def ffmpeg_path() -> str:
    """ffmpeg из пакета imageio-ffmpeg (идёт вместе с приложением), иначе системный."""
    global _ffmpeg
    with _lock:
        if _ffmpeg:
            return _ffmpeg
        path = None
        try:
            import imageio_ffmpeg

            src = imageio_ffmpeg.get_ffmpeg_exe()
            # yt-dlp ищет файл именно с именем ffmpeg(.exe), поэтому копируем
            bin_dir = os.path.join(app_dir(), "bin")
            os.makedirs(bin_dir, exist_ok=True)
            dst = os.path.join(bin_dir, "ffmpeg.exe" if IS_WIN else "ffmpeg")
            if not os.path.exists(dst) or os.path.getsize(dst) != os.path.getsize(src):
                shutil.copy2(src, dst)
                if not IS_WIN:
                    os.chmod(dst, 0o755)
            path = dst
        except Exception:
            path = shutil.which("ffmpeg")
        if not path:
            raise RuntimeError(
                "Не найден ffmpeg. Установите пакет imageio-ffmpeg (pip install imageio-ffmpeg) "
                "или ffmpeg в систему."
            )
        _ffmpeg = path
        return path


_DUR_RE = re.compile(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)")
_RES_RE = re.compile(r"Stream #\d+:\d+.*?Video:.*?[ ,](\d{2,5})x(\d{2,5})[ ,\[]")
_AUDIO_RE = re.compile(r"Stream #\d+:\d+.*?Audio:")

_probe_cache = {}


def probe(path: str) -> dict:
    """Длительность, размер и наличие звука (парсим вывод `ffmpeg -i`)."""
    try:
        key = (path, os.path.getmtime(path), os.path.getsize(path))
    except OSError:
        raise RuntimeError(f"Файл не найден: {path}")
    if key in _probe_cache:
        return _probe_cache[key]
    p = subprocess.run(
        [ffmpeg_path(), "-hide_banner", "-i", path],
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        **popen_kwargs(),
    )
    err = p.stderr.decode("utf-8", "replace")
    info = {"duration": 0.0, "width": 0, "height": 0, "has_audio": False, "has_video": False}
    m = _DUR_RE.search(err)
    if m:
        info["duration"] = int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))
    m = _RES_RE.search(err)
    if m:
        info["width"], info["height"] = int(m.group(1)), int(m.group(2))
        info["has_video"] = True
    info["has_audio"] = bool(_AUDIO_RE.search(err))
    _probe_cache[key] = info
    return info


def make_thumb(path: str, at: float = 0.0) -> str:
    """Кадр из видео как data:image/jpeg;base64 (для превью в очереди). Пустая строка при ошибке."""
    import base64
    import tempfile

    fd, out = tempfile.mkstemp(suffix=".jpg")
    os.close(fd)
    try:
        subprocess.run(
            [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-ss", f"{max(0.0, at):.2f}",
             "-i", path, "-frames:v", "1", "-vf", "scale=320:-2", "-q:v", "5", out],
            stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, timeout=30, **popen_kwargs(),
        )
        with open(out, "rb") as f:
            data = f.read()
        return "data:image/jpeg;base64," + base64.b64encode(data).decode("ascii") if data else ""
    except Exception:  # noqa: BLE001
        return ""
    finally:
        try:
            os.remove(out)
        except OSError:
            pass


def run_ffmpeg(args, total_seconds, on_progress=None, cancel_event=None, cwd=None):
    """Запускает ffmpeg; on_progress(доля 0..1). Бросает RuntimeError с хвостом лога при ошибке."""
    cmd = [ffmpeg_path()] + list(args[1:] if args and args[0] == "ffmpeg" else args)
    cmd[1:1] = ["-nostdin", "-progress", "pipe:1", "-nostats"]
    proc = subprocess.Popen(
        cmd,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        stdin=subprocess.DEVNULL,
        cwd=cwd,
        **popen_kwargs(),
    )
    tail = deque(maxlen=25)

    def read_err():
        for line in iter(proc.stderr.readline, b""):
            tail.append(line.decode("utf-8", "replace").rstrip())

    t = threading.Thread(target=read_err, daemon=True)
    t.start()

    try:
        for raw in iter(proc.stdout.readline, b""):
            if cancel_event is not None and cancel_event.is_set():
                proc.kill()
                proc.wait()
                raise Cancelled()
            line = raw.decode("ascii", "ignore").strip()
            if line.startswith("out_time_us=") or line.startswith("out_time_ms="):
                try:
                    us = int(line.split("=", 1)[1])
                except ValueError:
                    continue
                if on_progress and total_seconds > 0:
                    on_progress(min(1.0, max(0.0, us / 1e6 / total_seconds)))
        proc.wait()
    finally:
        if proc.poll() is None:
            proc.kill()
            proc.wait()
    t.join(timeout=2)
    if cancel_event is not None and cancel_event.is_set():
        raise Cancelled()
    if proc.returncode != 0:
        msg = "\n".join(list(tail)[-8:])
        raise RuntimeError(f"ffmpeg завершился с ошибкой ({proc.returncode}):\n{msg}")
    if on_progress:
        on_progress(1.0)
