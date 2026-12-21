"""Записи стримов: список прошлых эфиров стримера на Twitch и разбор записи по реакции чата.

Каждому моменту ставится оценка «насколько смешно» 0–100: во сколько раз чат оживился против
обычного фона, сколько в нём смеха и хайпа. Плюс самые частые реакции и примеры сообщений,
чтобы было видно, на что реагировали.
"""
from __future__ import annotations

import collections
import json
import re
import threading
import time
import urllib.request

from . import stream as st
from .ffmpeg_utils import Cancelled
from .monitor import CLIENT_ID, GQL, UA

_LOGIN = re.compile(r"^[A-Za-z0-9_]{2,25}$")
_TW = re.compile(r"(?:https?://)?(?:www\.|m\.)?twitch\.tv/([A-Za-z0-9_]{2,25})", re.I)
_TOKEN = re.compile(r"[\wА-Яа-яЁё]+|[\U0001F300-\U0001FAFF]", re.U)


def _gql(query: str):
    req = urllib.request.Request(GQL, data=json.dumps({"query": query}).encode(), method="POST",
                                 headers={"Client-Id": CLIENT_ID, "Content-Type": "application/json", "User-Agent": UA})
    with urllib.request.urlopen(req, timeout=20) as r:  # noqa: S310
        return json.loads(r.read().decode("utf-8"))


def login_from(text: str) -> str:
    t = (text or "").strip().strip("@")
    m = _TW.search(t)
    if m:
        t = m.group(1)
    if not _LOGIN.match(t):
        raise ValueError("Впишите ник на Twitch или ссылку на канал")
    return t.lower()


def list_vods(login: str, first: int = 30):
    """Прошедшие эфиры стримера (записи), новые сверху."""
    q = ('query{user(login:"%s"){displayName profileImageURL(width:70) '
         'videos(first:%d,type:ARCHIVE,sort:TIME){edges{node{id title lengthSeconds createdAt viewCount '
         'previewThumbnailURL(width:320,height:180) game{displayName}}}}}}' % (login, int(first)))
    data = _gql(q)
    u = (data.get("data") or {}).get("user")
    if not u:
        if data.get("errors"):
            raise RuntimeError("Twitch не ответил: " + str(data["errors"])[:200])
        raise RuntimeError(f"Канал «{login}» на Twitch не найден")
    out = []
    for e in ((u.get("videos") or {}).get("edges") or []):
        n = e.get("node") or {}
        thumb = n.get("previewThumbnailURL") or ""
        if "404_processing" in thumb:
            thumb = ""
        out.append({"id": n.get("id"), "title": n.get("title") or "", "duration": n.get("lengthSeconds") or 0,
                    "created": n.get("createdAt") or "", "views": n.get("viewCount") or 0, "thumb": thumb,
                    "game": (n.get("game") or {}).get("displayName") or ""})
    return {"name": u.get("displayName") or login, "avatar": u.get("profileImageURL") or "", "vods": out}


# ------------------------------------------------------------------ оценка моментов
def _top_reactions(texts, n=4):
    c = collections.Counter()
    for t in texts:
        low = str(t).lower()
        seen = set()
        for w in _TOKEN.findall(low):
            if re.fullmatch(r"[ахaxh]{4,}", w) or (len(w) >= 5 and w.count("х") + w.count("x") >= 2
                                                       and sum(ch in "ахaxhпвэзжы" for ch in w) >= len(w) - 1):
                w = "ахаха"      # «ахахах», «ахаххаха», «xaxa» — одна и та же реакция
            elif re.fullmatch(r"(?:ха|хе|хи){2,}х?", w):
                w = "хаха"
            if (st.LAUGH.fullmatch(w) or st.HYPE.fullmatch(w) or st.LAUGH.search(w) and len(w) <= 12) and w not in seen:
                seen.add(w)
                c[w] += 1
    return [(w.upper() if len(w) <= 8 else w, k) for w, k in c.most_common(n)]


def label(score: int) -> str:
    return "Угар" if score >= 80 else "Смешно" if score >= 55 else "Норм" if score >= 30 else "Слабо"


def score_moments(messages, duration: float, length: float = 45.0, delay: float = 5.0, count: int = 30):
    """[{start, len, score, label, mood, msgs, laughs, hype, ratio, top, sample}] — лучшие сверху.
    И график активности чата (по 30 секунд) для шкалы."""
    if not messages or duration <= 0:
        return [], []
    w, cnt, lol = st.chat_series(messages, duration)
    hype = [0] * len(cnt)
    for t, text in messages:
        i = int(t)
        if 0 <= i < len(hype) and st.HYPE.search(str(text).lower()):
            hype[i] += 1
    sm = st._smooth(w, 4)
    base = st._smooth(w, 240)
    ratio = [s / (b + 0.5) for s, b in zip(sm, base)]
    raw = [s / (b + 0.5) * (1 + s) ** 0.5 for s, b in zip(sm, base)]
    L = max(5.0, float(length))
    post = min(8.0, L * 0.3)
    order = sorted(range(len(raw)), key=lambda i: raw[i], reverse=True)
    chosen = []
    for i in order:
        if len(chosen) >= count or raw[i] <= 0:
            break
        a = max(0.0, min(i - delay - (L - post), duration - L))
        b = a + L
        if any(not (b + 4 <= x["start"] or x["start"] + x["len"] + 4 <= a) for x in chosen):
            continue
        lo, hi = max(0, int(a + delay)), min(len(cnt), int(b + delay) + 1)
        msgs, laughs, hy = sum(cnt[lo:hi]), sum(lol[lo:hi]), sum(hype[lo:hi])
        texts = [t for x, t in messages if lo <= x <= hi]
        chosen.append({"start": round(a, 1), "len": round(L, 1), "raw": raw[i], "ratio": round(ratio[i], 1),
                       "msgs": msgs, "laughs": laughs, "hype": hy, "top": _top_reactions(texts),
                       "sample": [t for t in texts if st.LAUGH.search(str(t).lower()) or st.HYPE.search(str(t).lower())][:3]
                       or texts[:3]})
    if not chosen:
        return [], []
    # оценка 0–100: сила всплеска относительно лучшего момента стрима и доля смеха
    top = max(c["raw"] for c in chosen) or 1.0
    for c in chosen:
        lshare = c["laughs"] / max(1, c["msgs"])
        s = 100 * (c["raw"] / top) ** 0.6 * (0.75 + 0.35 * min(1.0, lshare * 2))
        c["score"] = int(max(1, min(100, round(s))))
        c["label"] = label(c["score"])
        c["mood"] = ("чат оживился" if not c["laughs"] and not c["hype"] else "смех" if c["laughs"] >= c["hype"] * 1.2
                     else "хайп" if c["hype"] > c["laughs"] else "смех и хайп")
        del c["raw"]
    chosen.sort(key=lambda c: -c["score"])
    # график: активность чата по 30 секунд, 0–1
    step = 30
    buckets = [sum(w[i:i + step]) for i in range(0, len(w), step)]
    mx = max(buckets) or 1.0
    return chosen, [round(b / mx, 3) for b in buckets]


# ------------------------------------------------------------------ разбор в фоне
class Analysis:
    def __init__(self, vid, duration, length, delay):
        self.vid = str(vid).lstrip("v")
        self.duration = float(duration or 0)
        self.length = float(length)
        self.delay = float(delay)
        self.state = "chat"      # chat | done | error | cancelled
        self.progress = 0.0
        self.error = ""
        self.moments = []
        self.chart = []
        self.messages = []
        self.cancel = threading.Event()
        self.started = time.time()

    def view(self):
        return {"vid": self.vid, "state": self.state, "progress": round(self.progress, 3), "error": self.error,
                "moments": self.moments, "chart": self.chart, "count": len(self.messages), "duration": self.duration}

    def run(self):
        try:
            self.messages = st.twitch_chat(self.vid, self.duration, lambda f: setattr(self, "progress", f), self.cancel)
            if not st.enough_chat(self.messages, self.duration):
                raise RuntimeError("В записи слишком мало сообщений чата — оценить моменты не по чему")
            self.rescore(self.length, self.delay)
            self.state = "done"
        except Cancelled:
            self.state = "cancelled"
        except Exception as e:  # noqa: BLE001
            self.state, self.error = "error", str(e)

    def rescore(self, length, delay=None):
        self.length = float(length)
        if delay is not None:
            self.delay = float(delay)
        self.moments, self.chart = score_moments(self.messages, self.duration, self.length, self.delay, 40)

    def chat_file(self, path):
        """Чат в текстовом виде «[ч:мм:сс] текст» — для нарезки (подписи от ИИ, оценка)."""
        with open(path, "w", encoding="utf-8") as f:
            for t, text in self.messages:
                s = int(t)
                f.write(f"[{s // 3600}:{s % 3600 // 60:02d}:{s % 60:02d}] {str(text).replace(chr(10), ' ')}\n")
        return path
