"""Генератор залипалок: окно рисует кадры (тот же код, что и живой предпросмотр),
а здесь они собираются в mp4 через ffmpeg, со звуком ударов."""
from __future__ import annotations

import base64
import itertools
import os
import re
import subprocess
import tempfile
import threading

from .ffmpeg_utils import ffmpeg_path, popen_kwargs

VIDEO_EXT = (".mp4", ".mov", ".webm", ".mkv")
_ids = itertools.count(1)


def safe(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|\r\n\t]+', " ", str(name or "")).strip(" .")
    return name[:50] or "Залипалка"


def unique_path(folder: str, base: str) -> str:
    os.makedirs(folder, exist_ok=True)
    for i in range(1, 10000):
        p = os.path.join(folder, f"{base} {i:03d}.mp4")
        if not os.path.exists(p):
            return p
    return os.path.join(folder, f"{base} {next(_ids)}.mp4")


def count_videos(folder: str) -> int:
    if not folder or not os.path.isdir(folder):
        return 0
    return sum(1 for n in os.listdir(folder) if n.lower().endswith(VIDEO_EXT))


class Writer:
    """Принимает JPEG-кадры по порядку и пишет видео; в конце подмешивает звук."""

    def __init__(self, folder: str, name: str, w: int, h: int, fps: int):
        self.id = next(_ids)
        self.out = unique_path(folder, safe(name))
        fd, self.tmp = tempfile.mkstemp(suffix=".mp4", prefix="zalip_")
        os.close(fd)
        self.log = tempfile.TemporaryFile()
        self.frames = 0
        self.lock = threading.Lock()
        w, h = int(w) // 2 * 2, int(h) // 2 * 2
        self.proc = subprocess.Popen(
            [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y",
             "-f", "image2pipe", "-c:v", "mjpeg", "-framerate", str(int(fps)), "-i", "-",
             "-vf", f"scale={w}:{h}:flags=bicubic,format=yuv420p",
             "-c:v", "libx264", "-preset", "veryfast", "-crf", "18", "-r", str(int(fps)),
             "-movflags", "+faststart", self.tmp],
            stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=self.log, **popen_kwargs())

    def write(self, frames_b64):
        with self.lock:
            for b in frames_b64 or []:
                self.proc.stdin.write(base64.b64decode(b))
                self.frames += 1

    def _error(self) -> str:
        try:
            self.log.seek(0)
            return self.log.read().decode("utf-8", "replace").strip()[-600:]
        except Exception:  # noqa: BLE001
            return ""

    def finish(self, wav_b64: str | None) -> str:
        with self.lock:
            self.proc.stdin.close()
            code = self.proc.wait()
        if code != 0 or not self.frames:
            self.cleanup()
            raise RuntimeError("ffmpeg не собрал видео: " + (self._error() or f"код {code}"))
        if wav_b64:
            fd, wav = tempfile.mkstemp(suffix=".wav", prefix="zalip_")
            with os.fdopen(fd, "wb") as f:
                f.write(base64.b64decode(wav_b64))
            try:
                p = subprocess.run(
                    [ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-i", self.tmp, "-i", wav,
                     "-map", "0:v", "-map", "1:a", "-c:v", "copy", "-c:a", "aac", "-b:a", "160k", "-shortest",
                     "-movflags", "+faststart", self.out],
                    stdout=subprocess.DEVNULL, stderr=subprocess.PIPE, **popen_kwargs())
                if p.returncode != 0:
                    raise RuntimeError("не удалось добавить звук: " + p.stderr.decode("utf-8", "replace")[-300:])
            finally:
                for x in (wav, self.tmp):
                    try:
                        os.remove(x)
                    except OSError:
                        pass
        else:
            os.replace(self.tmp, self.out)
        return self.out

    def cleanup(self):
        try:
            if self.proc.poll() is None:
                self.proc.kill()
        except Exception:  # noqa: BLE001
            pass
        try:
            os.remove(self.tmp)
        except OSError:
            pass
