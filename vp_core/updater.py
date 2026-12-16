"""Автообновление: программа сама проверяет релиз «latest» на GitHub, качает новую сборку и ставит её.

Как узнаём, что есть новая версия: при сборке в программу вшивается коммит (build_info.BUILD),
а рядом с каждым файлом в релизе лежит <файл>.sha с коммитом той сборки. Не совпали — есть обновление.
"""
import os
import platform
import subprocess
import sys
import tempfile
import threading
import time
import urllib.request

from . import build_info

REPO = "jklop7977-cell/videopajeee"
BASE = f"https://github.com/{REPO}/releases/download/latest/"
UA = "SlopMaker-updater"


def asset_name() -> str:
    if sys.platform == "win32":
        return "SlopMaker.exe"
    if sys.platform == "darwin":
        # Intel-сборка под Rosetta видит x86_64 — и обновляется той же Intel-сборкой
        return "SlopMaker-mac-apple-silicon.dmg" if platform.machine() == "arm64" else "SlopMaker-mac-intel.dmg"
    return ""


def current() -> str:
    return (build_info.BUILD or "").strip()


def can_update() -> bool:
    """Только для собранной программы (exe / .app); из исходников не обновляемся."""
    return bool(getattr(sys, "frozen", False) and current() and asset_name())


def _get(url, timeout=20) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": UA})
    with urllib.request.urlopen(req, timeout=timeout) as r:  # noqa: S310
        return r.read()


class Updater:
    def __init__(self, log=print):
        self.log = log
        self.state = "idle"       # idle | checking | available | latest | downloading | installing | error
        self.latest = ""
        self.progress = 0.0
        self.error = ""
        self.checked_at = 0.0
        self._lock = threading.Lock()

    def view(self):
        return {"state": self.state, "current": current()[:7], "latest": self.latest[:7],
                "progress": round(self.progress, 3), "error": self.error, "can": can_update(),
                "asset": asset_name(), "url": BASE + asset_name() if asset_name() else ""}

    # ------------------------------------------------------------ проверка
    def check(self):
        if not can_update():
            self.state = "latest"
            return self.view()
        if self.state in ("downloading", "installing"):
            return self.view()
        self.state, self.error = "checking", ""
        try:
            sha = _get(BASE + asset_name() + ".sha").decode("utf-8", "replace").strip().split()[0]
            self.latest = sha
            self.state = "available" if sha and sha != current() else "latest"
        except Exception as e:  # noqa: BLE001
            self.state, self.error = "idle", f"Не удалось проверить обновления: {e}"
        self.checked_at = time.time()
        return self.view()

    # ------------------------------------------------------------ установка
    def start(self):
        with self._lock:
            if self.state in ("downloading", "installing") or not can_update():
                return False
            self.state, self.progress, self.error = "downloading", 0.0, ""
        threading.Thread(target=self._run, daemon=True).start()
        return True

    def _download(self, dest):
        req = urllib.request.Request(BASE + asset_name(), headers={"User-Agent": UA})
        with urllib.request.urlopen(req, timeout=60) as r, open(dest, "wb") as f:  # noqa: S310
            total = int(r.headers.get("Content-Length") or 0)
            got = 0
            while True:
                chunk = r.read(1 << 20)
                if not chunk:
                    break
                f.write(chunk)
                got += len(chunk)
                if total:
                    self.progress = got / total
        if total and got < total:
            raise OSError("файл скачался не полностью")
        if got < 5 * 1024 * 1024:
            raise OSError("скачанный файл слишком маленький — похоже, это не программа")

    def _run(self):
        try:
            if sys.platform == "win32":
                self._install_windows()
            else:
                self._install_mac()
        except Exception as e:  # noqa: BLE001
            self.state, self.error = "error", f"Обновление не удалось: {e}"
            self.log(f"[обновление] {self.error}")

    def _install_windows(self):
        exe = os.path.abspath(sys.executable)
        new = exe + ".new"
        self._download(new)
        self.state = "installing"
        bat = os.path.join(tempfile.gettempdir(), "slopmaker_update.bat")
        # ждём, пока старая программа закроется, подменяем exe и запускаем новый
        pid = os.getpid()
        script = (
            "@echo off\r\nchcp 65001 >nul\r\n"
            f":wait\r\ntasklist /FI \"PID eq {pid}\" | find \"{pid}\" >nul\r\n"
            "if errorlevel 1 goto go\r\nping -n 2 127.0.0.1 >nul\r\ngoto wait\r\n"
            ":go\r\nset n=0\r\n"
            f":move\r\nmove /y \"{new}\" \"{exe}\" >nul 2>&1\r\n"
            "if not errorlevel 1 goto run\r\nset /a n+=1\r\nif %n% geq 30 goto run\r\n"
            "ping -n 2 127.0.0.1 >nul\r\ngoto move\r\n"
            f":run\r\nstart \"\" \"{exe}\"\r\n"
            "del \"%~f0\"\r\n"
        )
        with open(bat, "w", encoding="utf-8") as f:
            f.write(script)
        flags = 0x00000200 | 0x08000000  # CREATE_NEW_PROCESS_GROUP | CREATE_NO_WINDOW
        subprocess.Popen(["cmd", "/c", bat], creationflags=flags, close_fds=True)  # noqa: S603,S607
        self.log("[обновление] новая версия скачана, перезапускаю программу")
        time.sleep(0.8)
        os._exit(0)

    def _install_mac(self):
        exe = os.path.abspath(sys.executable)          # …/SlopMaker.app/Contents/MacOS/SlopMaker
        app = os.path.dirname(os.path.dirname(os.path.dirname(exe)))
        if not app.endswith(".app"):
            raise OSError("не нашёл SlopMaker.app — обновите вручную")
        tmp = tempfile.mkdtemp(prefix="slopmaker_upd_")
        dmg = os.path.join(tmp, "SlopMaker.dmg")
        self._download(dmg)
        self.state = "installing"
        mnt = os.path.join(tmp, "mnt")
        subprocess.run(["hdiutil", "attach", "-nobrowse", "-quiet", "-mountpoint", mnt, dmg], check=True, timeout=120)  # noqa: S603,S607
        src = os.path.join(mnt, "SlopMaker.app")
        if not os.path.isdir(src):
            subprocess.run(["hdiutil", "detach", "-quiet", mnt], timeout=60)  # noqa: S603,S607
            raise OSError("в скачанном .dmg нет SlopMaker.app")
        staged = os.path.join(tmp, "SlopMaker.app")
        subprocess.run(["ditto", src, staged], check=True, timeout=600)  # noqa: S603,S607
        subprocess.run(["hdiutil", "detach", "-quiet", mnt], timeout=60)  # noqa: S603,S607
        if not os.access(os.path.dirname(app), os.W_OK):
            raise OSError(f"нет прав на запись в {os.path.dirname(app)}")
        sh = os.path.join(tmp, "update.sh")
        with open(sh, "w", encoding="utf-8") as f:
            f.write(
                "#!/bin/bash\n"
                f"while kill -0 {os.getpid()} 2>/dev/null; do sleep 0.5; done\n"
                f'rm -rf "{app}.old"; mv "{app}" "{app}.old" && ditto "{staged}" "{app}" && rm -rf "{app}.old" '
                f'|| {{ rm -rf "{app}"; mv "{app}.old" "{app}"; }}\n'
                f'xattr -dr com.apple.quarantine "{app}" 2>/dev/null\n'
                f'open "{app}"\nrm -rf "{tmp}"\n'
            )
        os.chmod(sh, 0o755)
        subprocess.Popen(["/bin/bash", sh], start_new_session=True, close_fds=True)  # noqa: S603
        self.log("[обновление] новая версия скачана, перезапускаю программу")
        time.sleep(0.8)
        os._exit(0)
