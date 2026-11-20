"""Скачивание видео с YouTube через yt-dlp."""
import os

from .ffmpeg_utils import Cancelled, ffmpeg_path


def download(url, out_dir, max_height=1080, on_progress=None, cancel_event=None):
    """Скачивает видео в out_dir и возвращает (путь_к_файлу, название)."""
    import yt_dlp

    os.makedirs(out_dir, exist_ok=True)
    h = int(max_height)

    def hook(d):
        if cancel_event is not None and cancel_event.is_set():
            raise Cancelled()
        if on_progress and d.get("status") == "downloading":
            total = d.get("total_bytes") or d.get("total_bytes_estimate") or 0
            done = d.get("downloaded_bytes") or 0
            if total:
                on_progress(min(1.0, done / total), d.get("info_dict", {}).get("format_id", ""))

    opts = {
        "format": (
            f"bv*[height<={h}][ext=mp4]+ba[ext=m4a]/"
            f"bv*[height<={h}]+ba/"
            f"b[height<={h}]/bv*+ba/b"
        ),
        "merge_output_format": "mp4",
        "outtmpl": os.path.join(out_dir, "%(title).70s [%(id)s].%(ext)s"),
        "ffmpeg_location": os.path.dirname(ffmpeg_path()),
        "noplaylist": True,
        "quiet": True,
        "no_warnings": True,
        "noprogress": True,
        "windowsfilenames": True,
        "progress_hooks": [hook],
        "retries": 5,
        "fragment_retries": 5,
        "concurrent_fragment_downloads": 4,
    }
    with yt_dlp.YoutubeDL(opts) as ydl:
        try:
            info = ydl.extract_info(url, download=True)
        except yt_dlp.utils.DownloadError as e:
            if cancel_event is not None and cancel_event.is_set():
                raise Cancelled()
            msg = str(e).replace("ERROR: ", "").split("; please report")[0]
            raise RuntimeError(
                f"Не получилось скачать видео: {msg}\n\n"
                "Что попробовать: проверьте ссылку и интернет; обновите yt-dlp "
                "(перезапустите через «Запустить.bat» — он обновляет его сам); "
                "установите Deno (нужен yt-dlp для YouTube): winget install DenoLand.Deno"
            ) from None
        if info.get("_type") == "playlist" and info.get("entries"):
            info = info["entries"][0]
        path = None
        for rd in info.get("requested_downloads") or []:
            path = rd.get("filepath") or rd.get("_filename")
            if path:
                break
        if not path:
            path = ydl.prepare_filename(info)
            base, _ = os.path.splitext(path)
            if not os.path.exists(path) and os.path.exists(base + ".mp4"):
                path = base + ".mp4"
    if not path or not os.path.exists(path):
        raise RuntimeError("Не удалось найти скачанный файл")
    return path, info.get("title") or os.path.splitext(os.path.basename(path))[0]
