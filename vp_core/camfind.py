"""Автопоиск вебки стримера в кадре.

1) Берём несколько кадров видео и ищем лицо маленькой нейросетью (Ultra-Light Face Detector, MIT, ~1 МБ).
   Кадр проверяется целиком и по четвертям — вебка в углу обычно мелкая.
2) Лицо, которое стоит на одном месте на большинстве кадров, — это вебка (лица в игре/на видео гуляют).
3) Вокруг лица ищем рамку вебки: прямые вертикальные и горизонтальные края, которые есть на всех кадрах.
   Если рамки не видно, а лицо у края кадра — вебка упирается в край; иначе берём область вокруг лица.
Если лицо крупное (стрим «только вебка»), сообщаем об этом — раскладка с вебкой там не нужна.
"""
from __future__ import annotations

import os
import subprocess
import sys

from .ffmpeg_utils import ffmpeg_path, popen_kwargs, probe

_SESSION = None
FW, FH = 640, 360          # кадр для анализа


def _model_path():
    base = getattr(sys, "_MEIPASS", os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    return os.path.join(base, "assets", "models", "face-rfb-320.onnx")


def available() -> bool:
    try:
        import numpy  # noqa: F401
        import onnxruntime  # noqa: F401
    except Exception:  # noqa: BLE001
        return False
    return os.path.isfile(_model_path())


def _session():
    global _SESSION
    if _SESSION is None:
        import onnxruntime as ort

        so = ort.SessionOptions()
        so.log_severity_level = 3
        _SESSION = ort.InferenceSession(_model_path(), so, providers=["CPUExecutionProvider"])
    return _SESSION


def grab_frames(path: str, n: int = 6):
    """n кадров (RGB, FW×FH) равномерно по видео."""
    import numpy as np

    try:
        dur = float(probe(path)["duration"] or 0)
    except Exception:  # noqa: BLE001
        dur = 0.0
    times = [dur * (i + 1) / (n + 1) for i in range(n)] if dur > 2 else [0.0]
    frames = []
    for t in times:
        try:
            p = subprocess.run([ffmpeg_path(), "-hide_banner", "-loglevel", "error", "-ss", f"{t:.2f}", "-i", path,
                                "-frames:v", "1", "-vf", f"scale={FW}:{FH}", "-f", "rawvideo", "-pix_fmt", "rgb24", "pipe:1"],
                               stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=40, **popen_kwargs())
        except Exception:  # noqa: BLE001
            continue
        if len(p.stdout) == FW * FH * 3:
            frames.append(np.frombuffer(p.stdout, np.uint8).reshape(FH, FW, 3))
    return frames


def _detect(img, thr=0.75):
    """Лица на картинке: [(x1, y1, x2, y2, score)] в долях картинки."""
    import numpy as np

    h, w = img.shape[:2]
    # 320×240 с сохранением пропорций (поля — серые)
    k = min(320 / w, 240 / h)
    nw, nh = max(1, int(w * k)), max(1, int(h * k))
    ys = (np.arange(nh) / k).astype(int).clip(0, h - 1)
    xs = (np.arange(nw) / k).astype(int).clip(0, w - 1)
    small = img[ys][:, xs]
    canvas = np.full((240, 320, 3), 127, np.uint8)
    canvas[:nh, :nw] = small
    x = ((canvas.astype(np.float32) - 127.0) / 128.0).transpose(2, 0, 1)[None]
    scores, boxes = _session().run(None, {"input": x})
    sc, bx = scores[0][:, 1], boxes[0]
    keep = sc > thr
    out = []
    for (x1, y1, x2, y2), s in zip(bx[keep], sc[keep]):
        # обратно в доли исходной картинки
        out.append((x1 * 320 / nw, y1 * 240 / nh, x2 * 320 / nw, y2 * 240 / nh, float(s)))
    return _nms(out)


def _nms(boxes, iou=0.3):
    boxes = sorted(boxes, key=lambda b: -b[4])
    keep = []
    for b in boxes:
        if all(_iou(b, k) < iou for k in keep):
            keep.append(b)
    return keep


def _iou(a, b):
    ix = max(0.0, min(a[2], b[2]) - max(a[0], b[0]))
    iy = max(0.0, min(a[3], b[3]) - max(a[1], b[1]))
    inter = ix * iy
    u = (a[2] - a[0]) * (a[3] - a[1]) + (b[2] - b[0]) * (b[3] - b[1]) - inter
    return inter / u if u > 0 else 0.0


def faces_in_frame(img):
    """Лица во всём кадре и в четвертях (мелкие лица в углу видны только так). Доли кадра."""
    out = list(_detect(img))
    h, w = img.shape[:2]
    for oy in (0, h // 2):
        for ox in (0, w // 2):
            tile = img[oy:oy + h // 2, ox:ox + w // 2]
            for x1, y1, x2, y2, s in _detect(tile):
                out.append(((ox + x1 * w / 2) / w, (oy + y1 * h / 2) / h, (ox + x2 * w / 2) / w, (oy + y2 * h / 2) / h, s))
    return _nms(out)


def _stable_face(per_frame):
    """Лицо, которое на большинстве кадров стоит примерно на одном месте."""
    best, best_n = None, 0
    all_faces = [f for fr in per_frame for f in fr]
    for f in all_faces:
        cx, cy, fw = (f[0] + f[2]) / 2, (f[1] + f[3]) / 2, f[2] - f[0]
        near = [g for fr in per_frame for g in fr
                if abs((g[0] + g[2]) / 2 - cx) < max(0.04, fw) and abs((g[1] + g[3]) / 2 - cy) < max(0.06, fw * 1.5)]
        frames_hit = sum(1 for fr in per_frame if any(g in fr for g in near))
        if frames_hit > best_n or (frames_hit == best_n and best and f[4] > best[4]):
            best_n = frames_hit
            # усреднённый прямоугольник
            best = tuple(sum(g[i] for g in near) / len(near) for i in range(4)) + (f[4],)
    return best, best_n


def _line(grad, axis_pos, span, lo, hi, step):
    """Ближайшая к лицу «сплошная» линия: идём от лица наружу (step = ±1) и берём первую позицию,
    где сильный перепад есть почти по всей длине рамки. Края внутри картинки вебки обычно короткие."""
    import numpy as np

    a, b = int(max(0, span[0])), int(min(grad.shape[1 - axis_pos], span[1]))
    if b - a < 6:
        return None
    thr = max(6.0, float(np.percentile(grad, 90)))
    lo, hi = int(max(1, lo)), int(min(grad.shape[axis_pos] - 2, hi))
    rng_ = range(hi, lo - 1, -1) if step < 0 else range(lo, hi + 1)
    for i in rng_:
        line = grad[i, a:b] if axis_pos == 0 else grad[a:b, i]
        # линия толщиной 1–2 пикселя: берём максимум из соседних
        if axis_pos == 0:
            line = np.maximum(line, grad[min(i + 1, grad.shape[0] - 1), a:b])
        else:
            line = np.maximum(line, grad[a:b, min(i + 1, grad.shape[1] - 1)])
        if float((line > thr).mean()) >= 0.85:
            return i + 1
    return None


def find_cam(path: str, frames=None):
    """{"rect": [x, y, w, h] доли кадра, "face": [...], "conf": 0..1, "full": bool} или {"error": ...}."""
    import numpy as np

    if not available():
        return {"error": "Модуль поиска вебки не установлен"}
    frames = frames if frames is not None else grab_frames(path)
    if not frames:
        return {"error": "Не удалось взять кадры из видео"}
    per = [faces_in_frame(f) for f in frames]
    face, hits = _stable_face(per)
    if not face or hits < max(1, len(frames) // 3):
        return {"error": "Лицо стримера в кадре не найдено — выделите вебку вручную"}
    x1, y1, x2, y2, _s = face
    fw, fh = x2 - x1, y2 - y1
    conf = round(hits / len(frames), 2)
    if fw > 0.15:
        # крупное лицо — стрим «только вебка», отдельного окна нет
        return {"rect": [0.0, 0.0, 1.0, 1.0], "face": [x1, y1, fw, fh], "conf": conf, "full": True}
    # края, которые держатся на всех кадрах: градиент среднего кадра
    g = np.mean([f.astype(np.float32).mean(axis=2) for f in frames], axis=0)
    gx = np.abs(np.diff(g, axis=1))   # вертикальные линии: [строка, столбец]
    gy = np.abs(np.diff(g, axis=0))   # горизонтальные линии
    H, W = g.shape
    px1, px2, py1, py2 = x1 * W, x2 * W, y1 * H, y2 * H
    pfw, pfh = px2 - px1, py2 - py1
    # сначала верх и низ (по столбцам вокруг лица), потом бока — по найденной высоте
    cols = (px1 - pfw * 0.5, px2 + pfw * 0.5)
    T = _line(gy, 0, cols, py1 - pfh * 3, py1 - pfh * 0.3, -1)
    B = _line(gy, 0, cols, py2 + pfh * 0.4, py2 + pfh * 4.5, +1)
    top = T if T is not None else (0 if py1 < pfh * 3.5 else py1 - pfh * 1.0)
    bottom = B if B is not None else (H if H - py2 < pfh * 4.5 else py2 + pfh * 2.0)
    rows = (top + (bottom - top) * 0.1, bottom - (bottom - top) * 0.1)
    L = _line(gx, 1, rows, px1 - pfw * 4, px1 - pfw * 0.3, -1)
    Rr = _line(gx, 1, rows, px2 + pfw * 0.3, px2 + pfw * 4, +1)
    left = L if L is not None else (0 if px1 < pfw * 4.5 else px1 - pfw * 1.6)
    right = Rr if Rr is not None else (W if W - px2 < pfw * 4.5 else px2 + pfw * 1.6)
    # линия у самого края кадра — это и есть край
    left = 0 if left < W * 0.015 else left
    top = 0 if top < H * 0.02 else top
    right = W if right > W * 0.985 else right
    bottom = H if bottom > H * 0.98 else bottom
    found = sum(v is not None for v in (L, Rr, T, B))
    rect = [left / W, top / H, (right - left) / W, (bottom - top) / H]
    rect = [round(min(1.0, max(0.0, v)), 4) for v in rect]
    if found == 0 and rect[2] * rect[3] > 0.45:
        # рамки нет и область огромная — стрим «только вебка»
        return {"rect": [0.0, 0.0, 1.0, 1.0], "face": [x1, y1, fw, fh], "conf": conf, "full": True}
    if rect[2] < 0.05 or rect[3] < 0.05:
        return {"error": "Рамку вебки не удалось определить — выделите вручную"}
    return {"rect": rect, "face": [round(x1, 4), round(y1, 4), round(fw, 4), round(fh, 4)],
            "conf": round(min(1.0, conf * (0.6 + 0.1 * found)), 2), "edges": found, "full": False}
