"""Настройки приложения и их сохранение на диск."""
import json
import os
import sys
from dataclasses import asdict, dataclass, field, fields

APP_NAME = "SlopMaker"
OLD_APP_NAME = "VideoPajeee"


def app_dir() -> str:
    if sys.platform == "win32":
        base = os.environ.get("APPDATA") or os.path.expanduser("~")
    elif sys.platform == "darwin":
        base = os.path.expanduser("~/Library/Application Support")
    else:
        base = os.environ.get("XDG_CONFIG_HOME") or os.path.expanduser("~/.config")
    d = os.path.join(base, APP_NAME)
    if not os.path.isdir(d):
        os.makedirs(d, exist_ok=True)
        # перенос настроек и аккаунтов со старого названия программы
        old = os.path.join(base, OLD_APP_NAME)
        for name in ("settings.json", "tiktok_accounts.json"):
            src = os.path.join(old, name)
            if os.path.isfile(src):
                try:
                    import shutil

                    shutil.copy2(src, os.path.join(d, name))
                except OSError:
                    pass
    return d


def default_output_dir() -> str:
    # на Mac папка для видео — «Фильмы» (~/Movies)
    videos = os.path.join(os.path.expanduser("~"), "Movies" if sys.platform == "darwin" else "Videos")
    base = videos if os.path.isdir(videos) else os.path.expanduser("~")
    return os.path.join(base, APP_NAME)


@dataclass
class Banner:
    path: str
    start: float = 0.0          # секунда начала показа
    duration: float = 3.0       # сколько секунд показывать
    position: str = "frame"     # frame (строго по центру кадра) | seam | top | center | bottom
    width_pct: int = 80         # ширина баннера в % от ширины кадра
    # видео-баннер на зелёном фоне
    chroma: bool = False        # вырезать фон (хромакей)
    key_color: str = "auto"     # цвет фона: auto (определить по краям) или #RRGGBB
    similarity: float = 0.14    # насколько похожие на фон цвета вырезать (0.01–0.6)
    blend: float = 0.08         # мягкость края
    audio: bool = True          # звук баннера в ролик
    duck: bool = True           # приглушать основное видео, пока идёт баннер
    duck_level: int = 25        # громкость основного видео во время баннера, %
    start_pct: float = -1.0     # начало в % от длины (если >= 0, вместо start)
    group: str = ""             # ротация: из баннеров одной группы в каждый ролик идёт следующий по очереди
    # что происходит с основным видео, пока идёт баннер
    pause: bool = False         # стоп-кадр: видео замирает и продолжается с того же места после баннера
    dim: int = 0                # затемнить видео под баннером, % (0 — не затемнять)
    blur: bool = False          # размыть видео под баннером
    # скорость видео-баннера
    speed: float = 1.0          # 0.25–4×
    speed_fit: bool = False     # подобрать скорость так, чтобы весь баннер уложился во «Секунд»


@dataclass
class Settings:
    # --- нарезка ---
    split_mode: str = "length"  # parts | length | both | ranges | best | stream
    parts: int = 5
    seg_seconds: float = 60.0
    both_spread: bool = False   # для режима both: раскидать отрывки по всему видео
    ranges: str = ""            # для режима ranges: строки вида "1:20 - 2:05"
    ranges_split: bool = False  # для режима ranges: длинные куски дорезать по seg_seconds
    skip_start: float = 0.0
    skip_end: float = 0.0
    min_tail: float = 10.0      # хвост короче этого приклеивается к предыдущему отрывку
    max_height: int = 1080

    # --- оформление ---
    filler_enabled: bool = True
    filler_dir: str = ""
    main_position: str = "top"  # top | bottom
    main_ratio: int = 50        # % высоты кадра под основное видео (для main_format = ratio)
    # формат верхней части: ratio — доля экрана, source — как у самого видео (без обрезки краёв),
    # или фиксированный 16:9 | 4:3 | 1:1 | 4:5
    main_format: str = "ratio"
    main_fit: str = "crop"      # crop | blur | fit
    layout: str = "filler"      # filler — основное + сдвг-видео | cam — вебка сверху, геймплей снизу
                                # | camover — геймплей на весь кадр, вебка в рамке поверх | full — только видео
    cam_auto: bool = True       # искать вебку в каждом видео самому (по лицу и рамке); иначе — cam_rect
    camover_size: int = 46      # «вебка поверх»: ширина окна вебки, % ширины кадра
    camover_pos: str = "top"    # top | bottom — где окно вебки
    cam_rect: list = field(default_factory=lambda: [0.0, 0.0, 0.26, 0.34])  # где вебка в кадре: x, y, ш, в (доли)
    cam_ratio: int = 40         # % высоты ролика под вебку
    out_width: int = 1080
    out_height: int = 1920
    fps: int = 30
    crf: int = 20
    preset: str = "veryfast"

    # --- баннеры ---
    banners: list = field(default_factory=list)
    banner_mode: str = "clip"   # clip (таймкод внутри каждого отрывка) | source (таймкод исходника)

    # --- вывод ---
    output_dir: str = field(default_factory=default_output_dir)
    parallel: int = 2
    keep_source: bool = True

    # --- TikTok ---
    tt_client_key: str = ""
    tt_client_secret: str = ""
    tt_port: int = 8765
    tt_stats: bool = False            # запрашивать доступ video.list (нужен продукт Display API)
    tt_auto: bool = False             # выкладывать готовые ролики автоматически
    yt_no_mat: bool = True            # ролики с матом в речи не выкладывать на YouTube
    yt_active: bool = False           # служебное: подключён хотя бы один канал YouTube (нужно ли слушать речь на мат)
    tt_distribution: str = "round"    # round — по очереди на аккаунты, all — во все аккаунты
    tt_caption: str = "{title} | часть {part}"
    tt_hashtags: str = "#fyp #рекомендации"
    tt_interval: float = 15.0         # минут между публикациями в одном аккаунте

    # --- YouTube Shorts ---
    yt_client_id: str = ""
    yt_client_secret: str = ""
    yt_port: int = 8766
    yt_title: str = "{title} — часть {part}"
    yt_description: str = "{title}\nЧасть {part} из {total}"
    yt_tags: str = "#shorts"

    tt_schedule: str = "interval"     # interval — пауза между постами | slots — в заданное время | smart — прогрев и случайное время
    tt_win_from: str = "10:00"        # «Умно»: выкладывать только в это окно дня
    tt_win_to: str = "22:00"
    warm_days: int = 7                # первые N дней аккаунта — прогрев
    warm_start: int = 2               # роликов в день на прогреве
    warm_full: int = 5                # роликов в день после прогрева
    tt_slots: str = "10:00, 14:00, 19:00"

    # --- субтитры по речи ---
    snap_speech: bool = True          # моменты стрима и «лучшие»: начинать и заканчивать на паузе в речи, не на полуслове
    sub_enabled: bool = False
    sub_model: str = "small"          # tiny | base | small | medium | large-v3
    sub_lang: str = "auto"            # auto | ru | en | uk | ...
    sub_translate: bool = False       # перевести речь на английский
    sub_font: str = "Montserrat ExtraBold"
    sub_size: int = 78                # px при ширине кадра 1080
    sub_color: str = "#FFFFFF"
    sub_hl: bool = True               # подсвечивать текущее слово
    sub_hl_color: str = "#FFE135"
    sub_outline_color: str = "#000000"
    sub_outline: int = 6
    sub_shadow: int = 2
    sub_box: bool = False             # плашка под текстом вместо обводки
    sub_box_color: str = "#000000"
    sub_box_opacity: int = 60
    sub_position: str = "seam"        # frame | seam | top | center | bottom
    sub_offset: int = 0               # сдвиг по вертикали, % высоты кадра (минус — выше)
    sub_words: int = 3                # слов в одной строке субтитров
    sub_upper: bool = True
    sub_anim: str = "pop"             # pop | fade | none
    sub_hide_on_banner: bool = True   # прятать субтитры, пока идёт реклама

    # --- надписи поверх видео ---
    hook_enabled: bool = False        # заголовок в начале каждого ролика
    hook_text: str = "{title}"
    hook_duration: float = 3.0
    hook_size: int = 64
    hook_color: str = "#FFFFFF"
    hook_bg_color: str = "#FF2D55"
    hook_position: str = "top"
    hook_style: str = "box"           # box — текст на плашке | outline — белая и жёлтая строки с чёрной обводкой
    hook_color2: str = "#FFD400"      # цвет второй строки (стиль outline)
    hook_font: str = "Montserrat Black"
    ai_hook: bool = False             # подпись придумывает ИИ по речи, чату и названию эфира
    ai_provider: str = "gemini"       # claude | gemini | deepseek | openrouter | ollama
    ai_keys: dict = field(default_factory=dict)    # ключи по провайдерам
    ai_models: dict = field(default_factory=dict)  # своя модель по провайдерам (пусто — по умолчанию)
    ai_key: str = ""                  # старое поле: ключ Anthropic (переносится в ai_keys["claude"])
    ai_name: str = ""                 # как называть стримера в подписях (если пусто — ник канала)
    ai_hint: str = ""                 # свои пожелания к подписям
    # контекст для подписи (заполняется программой для каждой задачи)
    ctx_streamer: str = ""
    ctx_game: str = ""
    ctx_title: str = ""
    ctx_sid: int = 0                  # служебное: из какого стримера ролик (для «Обзора»)
    texts: list = field(default_factory=list)  # свои надписи: {text, start, duration, position, size, color, box}

    # --- хайлайты стрима ---
    stream_rights: bool = False       # подтверждение: автор разрешил нарезку
    stream_source: str = "auto"       # auto — чат, если есть, иначе звук | chat | audio
    stream_chat_delay: float = 5.0    # чат реагирует на момент с задержкой, сек
    stream_chat_file: str = ""        # свой файл чата (TwitchDownloader JSON, live_chat.json, текст)
    stream_strict: int = 0            # 0 — всегда брать N лучших моментов; 1–3 — только если момент правда яркий
    stream_ranges: list = field(default_factory=list)  # служебное: моменты, выбранные во «Записях стримов» [[начало, длина, оценка]]

    # --- слежка за стримерами (страница «Стримеры») ---
    mon_on: bool = False              # слежка включена (запускается сама при старте программы)
    mon_rights: bool = False          # подтверждение: стримеры разрешили нарезку
    mon_mode: str = "clips"           # clips — нарезать моменты | save — просто сохранять записи
    mon_chunk_min: float = 10.0       # запись режется на куски по N минут, каждый кусок разбирается сразу
    mon_parts: int = 2                # до N моментов из каждого куска
    mon_seconds: float = 30.0         # длина ролика-момента, сек
    mon_strict: int = 2               # 1 — мягко, 2 — средне, 3 — только самое яркое
    mon_max_rec: int = 5              # одновременно записывать не больше N стримов
    mon_height: int = 720             # качество записи
    mon_poll: int = 60                # проверять, кто в эфире, раз в N секунд
    mon_keep: bool = False            # оставлять записи после нарезки
    mon_upload: bool = False          # выкладывать моменты автоматически (TikTok/YouTube)
    mon_layout: str = "same"          # same — как в нарезке | cam | camover | full | filler
    mon_ai: bool = False              # ИИ-подпись на стыке (белая + жёлтая строка)

    # --- генератор залипалок (режим, параметры, настройки выгрузки) ---
    zalip: dict = field(default_factory=dict)

    # --- проверка роликов ---
    qc_enabled: bool = True

    # --- внешний вид ---
    theme: str = "dark"

    def banner_objs(self):
        return [b if isinstance(b, Banner) else banner_from_dict(b) for b in self.banners]


def banner_from_dict(d: dict) -> Banner:
    names = {f.name for f in fields(Banner)}
    return Banner(**{k: v for k, v in d.items() if k in names})


def _settings_path() -> str:
    return os.path.join(app_dir(), "settings.json")


def load_settings() -> Settings:
    s = Settings()
    try:
        with open(_settings_path(), "r", encoding="utf-8") as f:
            data = json.load(f)
        names = {f.name for f in fields(Settings)}
        for k, v in data.items():
            if k in names:
                setattr(s, k, v)
        s.banners = [banner_from_dict(b) if isinstance(b, dict) else b for b in s.banners]
    except Exception:
        pass
    return s


def save_settings(s: Settings) -> None:
    data = asdict(s)
    try:
        with open(_settings_path(), "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def parse_time(text) -> float:
    """'90' -> 90, '1:30' -> 90, '1:02:03' -> 3723, '2,5' -> 2.5"""
    if isinstance(text, (int, float)):
        return float(text)
    t = str(text).strip().replace(",", ".")
    if not t:
        return 0.0
    parts = t.split(":")
    total = 0.0
    for p in parts:
        total = total * 60 + float(p or 0)
    if total < 0:
        raise ValueError("Время не может быть отрицательным")
    return total


def fmt_time(sec: float) -> str:
    sec = max(0.0, float(sec))
    h = int(sec // 3600)
    m = int(sec % 3600 // 60)
    s = sec % 60
    s_txt = f"{s:04.1f}" if abs(s - round(s)) > 1e-6 else f"{int(round(s)):02d}"
    if h:
        return f"{h}:{m:02d}:{s_txt}"
    return f"{m}:{s_txt}"
