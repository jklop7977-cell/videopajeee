"""SlopMaker — нарезка YouTube-видео на ролики для TikTok.

Запуск:            python app.py
В браузере:        python app.py --browser   (если окно не открывается)
"""
from __future__ import annotations

import json
import os
import secrets
import sys
import threading
import time
import webbrowser
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

from vp_core.api import Api

APP_NAME = "SlopMaker"


def resource(*parts) -> str:
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.abspath(__file__)))
    return os.path.join(base, *parts)


UI_DIR = resource("ui")
PUBLIC = {n for n in dir(Api) if not n.startswith("_") and callable(getattr(Api, n))}


# ------------------------------------------------------------------ режим браузера
def serve_browser(api: Api, open_browser=True, port=0):
    """Интерфейс в обычном браузере: локальный сервер только на 127.0.0.1 с секретным токеном."""
    token = secrets.token_urlsafe(24)
    mime = {".html": "text/html; charset=utf-8", ".css": "text/css; charset=utf-8",
            ".js": "text/javascript; charset=utf-8", ".png": "image/png", ".ico": "image/x-icon",
            ".ttf": "font/ttf", ".otf": "font/otf"}

    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *_a):
            pass

        def _send(self, code, body: bytes, ctype="application/json; charset=utf-8"):
            self.send_response(code)
            self.send_header("Content-Type", ctype)
            self.send_header("Content-Length", str(len(body)))
            self.send_header("Cache-Control", "no-store")
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self):  # noqa: N802
            from urllib.parse import unquote

            path = unquote(self.path.split("?", 1)[0])
            name = "index.html" if path in ("/", "/index.html") else path.lstrip("/")
            is_font = name.startswith("fonts/") and "/" not in name[6:] and name.lower().endswith((".ttf", ".otf"))
            if name not in ("index.html", "style.css", "app.js", "zalip.js") and not is_font:
                return self._send(404, b"not found", "text/plain")
            if is_font and not os.path.isfile(os.path.join(UI_DIR, name)):
                return self._send(404, b"not found", "text/plain")
            with open(os.path.join(UI_DIR, name), "rb") as f:
                data = f.read()
            if name == "index.html":
                bridge = f"<script>window.__SLOP__={{token:{json.dumps(token)}}};</script>"
                data = data.replace(b"<!--BRIDGE-->", bridge.encode("utf-8"))
            self._send(200, data, mime[os.path.splitext(name)[1].lower()])

        def do_POST(self):  # noqa: N802
            name = self.path.split("?", 1)[0].removeprefix("/api/")
            if self.headers.get("X-Slop-Token") != token or name not in PUBLIC:
                return self._send(403, b'{"__error":"forbidden"}')
            try:
                n = int(self.headers.get("Content-Length") or 0)
                args = json.loads(self.rfile.read(n) or b"[]")
                result = getattr(api, name)(*args)
                body = json.dumps(result, ensure_ascii=False).encode("utf-8")
            except Exception as e:  # noqa: BLE001
                body = json.dumps({"__error": str(e)}, ensure_ascii=False).encode("utf-8")
            self._send(200, body)

    srv = ThreadingHTTPServer(("127.0.0.1", port), Handler)
    url = f"http://127.0.0.1:{srv.server_address[1]}/"
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    if open_browser:
        webbrowser.open(url)
    return srv, url


def run_browser(api: Api):
    srv, url = serve_browser(api)
    print(f"SlopMaker открыт в браузере: {url}\nЗакройте вкладку — программа завершится сама.", flush=True)
    # программа живёт, пока открыта вкладка (она опрашивает состояние)
    start = time.time()
    while True:
        time.sleep(2)
        idle = time.time() - (api.last_ping or start)
        if idle > (90 if api.last_ping else 120) and not api._busy():
            break
    api._shutdown()
    srv.shutdown()


# ------------------------------------------------------------------ окно
WEBVIEW2_URL = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"


def run_window(api: Api, selftest=False):
    """Открывает окно программы. Возвращает None при успехе или текст ошибки."""
    try:
        import webview
    except Exception as e:  # noqa: BLE001
        return f"не найден модуль окна (pywebview): {e}"
    result = {"ok": False}
    try:
        window = webview.create_window(
            APP_NAME, url=os.path.join(UI_DIR, "index.html"), js_api=api,
            width=1360, height=880, min_size=(1100, 700), background_color="#121316",
            confirm_close=not selftest, text_select=True,
        )
        api._window = window

        def check():
            # самопроверка для сборки: окно открылось, интерфейс загрузился и поговорил с Python
            for _ in range(80):
                time.sleep(0.5)
                try:
                    r = window.evaluate_js("document.querySelectorAll('#rows .row').length > 0 ? document.title : ''")
                except Exception:  # noqa: BLE001
                    r = ""
                if r == APP_NAME:
                    result["ok"] = True
                    break
            if result["ok"]:
                result["ok"] = zalip_check(window)
            window.destroy()

        kw = {
            "debug": bool(os.environ.get("SLOP_DEBUG")),
            "localization": {"global.quitConfirmation": "Закрыть SlopMaker? Незаконченная нарезка и публикации остановятся.",
                             "global.ok": "Закрыть", "global.cancel": "Отмена"},
        }
        if sys.platform != "win32":
            kw["icon"] = resource("assets", "icon.png")  # на Windows иконка берётся из самого .exe
        if selftest:
            kw["func"] = check
        if sys.platform == "win32":
            kw["gui"] = "edgechromium"  # только современный движок Edge (WebView2), без старого IE
        try:
            webview.start(**kw)
        except TypeError:  # старая версия pywebview без какого-то параметра
            kw.pop("icon", None)
            webview.start(**kw)
    except Exception as e:  # noqa: BLE001
        api._window = None
        return str(e) or type(e).__name__
    if selftest and not result["ok"]:
        return "интерфейс не загрузился в окне"
    return None


def zalip_check(window) -> bool:
    """Самопроверка генератора залипалок в настоящем окне: рендер 2 секунд со звуком в mp4."""
    import json
    import logging

    log = logging.getLogger("slopmaker")
    try:
        window.evaluate_js(
            "window.__zres = null; Zalip.exportVideo({mode: 'rings', params: {}, seed: 1, w: 360, h: 360, fps: 30,"
            " seconds: 2, sound: true, name: 'selftest'}, api, () => {}, () => false)"
            ".then((r) => { window.__zres = r || {ok: false}; }, (e) => { window.__zres = {ok: false, error: String(e)}; });"
            " 1")
    except Exception as e:  # noqa: BLE001
        log.error("SELFTEST zalip: не запустился: %s", e)
        return False
    for _ in range(120):
        time.sleep(0.5)
        try:
            raw = window.evaluate_js("JSON.stringify(window.__zres)")
        except Exception:  # noqa: BLE001
            continue
        res = json.loads(raw) if raw and raw != "null" else None
        if res is None:
            continue
        path = res.get("path", "")
        ok = bool(res.get("ok")) and os.path.isfile(path) and os.path.getsize(path) > 1000
        log.info("SELFTEST zalip %s %s", "OK" if ok else "FAIL", res.get("error", path))
        if ok:
            try:
                os.remove(path)
            except OSError:
                pass
        return ok
    log.error("SELFTEST zalip: не дождались результата")
    return False


def ask_after_window_error(err: str) -> str:
    """Окно не открылось: на Windows спрашиваем, что делать. Возвращает 'install' | 'browser' | 'quit'."""
    if sys.platform != "win32":
        return "browser"
    import ctypes

    text = ("Не удалось открыть окно SlopMaker.\n\n"
            "Скорее всего, на компьютере нет Microsoft Edge WebView2 Runtime — это бесплатный компонент Windows, "
            "на котором работает окно программы.\n\n"
            "Да — открыть страницу загрузки WebView2 (установите и запустите SlopMaker снова).\n"
            "Нет — пока открыть SlopMaker в браузере.\n"
            "Отмена — выйти.\n\n"
            f"Подробности: {err}")
    r = ctypes.windll.user32.MessageBoxW(0, text, APP_NAME, 0x03 | 0x30)  # Да/Нет/Отмена + значок «внимание»
    return {6: "install", 7: "browser"}.get(r, "quit")


def setup_log():
    """Журнал запуска в папке настроек: slopmaker.log (помогает понять, почему окно не открылось)."""
    import faulthandler
    import logging

    from vp_core.config import app_dir

    path = os.path.join(app_dir(), "slopmaker.log")
    try:
        f = open(path, "w", encoding="utf-8", buffering=1)  # noqa: SIM115
    except OSError:
        return
    faulthandler.enable(f)
    logging.basicConfig(stream=f, level=logging.DEBUG if os.environ.get("SLOP_DEBUG") else logging.INFO,
                        format="%(asctime)s %(name)s %(levelname)s %(message)s")
    if sys.stderr is None:
        sys.stderr = f
    if sys.stdout is None:
        sys.stdout = f
    logging.getLogger("slopmaker").info("запуск: python %s, frozen=%s", sys.version.split()[0],
                                        getattr(sys, "frozen", False))


def headless_selftest(kind: str) -> int:
    """Проверки для сборки на Windows без окна: render — монтаж с надписями (шрифты libass),
    speech — распознавание речи из SLOP_SPEECH_WAV. 0 — успех."""
    import logging
    import subprocess
    import tempfile

    from vp_core.config import Settings
    from vp_core.ffmpeg_utils import ffmpeg_path, popen_kwargs, probe
    from vp_core.jobs import DONE, Job

    log = logging.getLogger("slopmaker")
    tmp = tempfile.mkdtemp(prefix="slop_selftest_")
    if kind == "render":
        src = os.path.join(tmp, "src.mp4")
        subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-y", "-f", "lavfi", "-i",
                        "testsrc2=s=640x360:r=30:d=8", "-f", "lavfi", "-i", "sine=f=440:d=8", "-shortest",
                        "-c:v", "libx264", "-pix_fmt", "yuv420p", "-c:a", "aac", src],
                       check=True, **popen_kwargs())
        s = Settings()
        s.output_dir = os.path.join(tmp, "out")
        s.filler_enabled = False
        s.preset = "ultrafast"
        s.split_mode = "length"
        s.seg_seconds = 8
        s.hook_enabled = True
        s.hook_text = "Проверка шрифтов: {title}"
        s.texts = [{"text": "Подпишись!", "start": "50%", "duration": 2, "position": "bottom", "size": 60,
                    "color": "#FFFFFF", "box": True, "box_color": "#FF2D55"}]
        j = Job(src, s)
        j.run(log.info)
        ok = j.state == DONE and j.files and probe(j.files[0])["duration"] > 5
        log.info("SELFTEST render %s %s", "OK" if ok else "FAIL", j.error)
        return 0 if ok else 6
    if kind == "speech":
        from vp_core.transcribe import transcribe

        wav = os.environ.get("SLOP_SPEECH_WAV", "")
        dur = probe(wav)["duration"]
        words = transcribe(wav, [(0, dur)], "tiny", "en", False, on_status=log.info)
        text = " ".join(w for w, _a, _b in words).lower()
        log.info("SELFTEST speech words=%d text=%s", len(words), text)
        ok = any(k in text for k in ("subtitle", "testing", "hello", "friends"))
        log.info("SELFTEST speech %s", "OK" if ok else "FAIL")
        return 0 if ok else 7
    return 8


def main():
    setup_log()
    kind = os.environ.get("SLOP_SELFTEST", "")
    if kind in ("render", "speech"):
        import logging

        try:
            code = headless_selftest(kind)
        except Exception:  # noqa: BLE001
            logging.getLogger("slopmaker").exception("SELFTEST %s FAIL", kind)
            code = 9
        os._exit(code)
    if sys.platform == "win32":
        try:
            import ctypes

            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("SlopMaker.App")
        except Exception:  # noqa: BLE001
            pass
    selftest = os.environ.get("SLOP_SELFTEST") == "1"
    if selftest:
        threading.Timer(120, lambda: os._exit(5)).start()  # страховка от зависания
    from vp_core.ffmpeg_utils import ffmpeg_path

    threading.Thread(target=lambda: _safe(ffmpeg_path), daemon=True).start()
    api = Api()
    if "--browser" in sys.argv:
        run_browser(api)
    else:
        err = run_window(api, selftest)
        if selftest:
            print("SELFTEST", "OK" if err is None else f"FAIL: {err}", flush=True)
            import logging

            logging.getLogger("slopmaker").info("SELFTEST %s", "OK" if err is None else f"FAIL: {err}")
            os._exit(0 if err is None else 4)
        if err is not None:
            import logging

            logging.getLogger("slopmaker").error("Окно не открылось: %s", err)
            choice = ask_after_window_error(err)
            if choice == "install":
                webbrowser.open(WEBVIEW2_URL)
            elif choice == "browser":
                run_browser(api)
    api._shutdown()
    os._exit(0)


def _safe(fn):
    try:
        fn()
    except Exception:  # noqa: BLE001
        pass


if __name__ == "__main__":
    main()
