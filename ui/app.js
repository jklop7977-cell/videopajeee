/* SlopMaker — логика окна. Все действия идут в Python через api(). */
"use strict";

// ------------------------------------------------------------ мост в Python
function api(name, ...args) {
  if (window.pywebview && window.pywebview.api && window.pywebview.api[name]) {
    return window.pywebview.api[name](...args);
  }
  return fetch("/api/" + name, {
    method: "POST",
    headers: { "Content-Type": "application/json", "X-Slop-Token": (window.__SLOP__ || {}).token || "" },
    body: JSON.stringify(args),
  }).then((r) => r.json()).then((d) => {
    if (d && d.__error) throw new Error(d.__error);
    return d;
  });
}

const $ = (s, r = document) => r.querySelector(s);
const $$ = (s, r = document) => Array.from(r.querySelectorAll(s));
const esc = (v) => String(v == null ? "" : v).replace(/[&<>"']/g, (c) => ({ "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[c]));
const TIME_KEYS = new Set(["seg_seconds", "skip_start", "skip_end", "min_tail"]);

function fmtTime(sec) {
  sec = Math.max(0, Number(sec) || 0);
  const h = Math.floor(sec / 3600), m = Math.floor((sec % 3600) / 60), s = sec % 60;
  const ss = Math.abs(s - Math.round(s)) > 1e-6 ? s.toFixed(1).padStart(4, "0") : String(Math.round(s)).padStart(2, "0");
  return h ? `${h}:${String(m).padStart(2, "0")}:${ss}` : `${m}:${ss}`;
}
function secsLabel(v) {
  const n = Number(String(v).replace(",", "."));
  if (!isNaN(n) && String(v).indexOf(":") < 0) return n >= 60 ? fmtTime(n) : `${n} сек`;
  return String(v);
}
function displayVal(k, v) {
  if (!TIME_KEYS.has(k) || typeof v !== "number") return v;
  if (k === "seg_seconds" || k === "min_tail") return v >= 60 ? fmtTime(v) : String(+v.toFixed(2));
  return fmtTime(v);
}

const ICON = {
  folder: '<path d="M3 7a2 2 0 0 1 2-2h4l2 2h8a2 2 0 0 1 2 2v8a2 2 0 0 1-2 2H5a2 2 0 0 1-2-2z"/>',
  retry: '<path d="M4 12a8 8 0 0 1 14-5.3L20 9M20 4v5h-5M20 12a8 8 0 0 1-14 5.3L4 15M4 20v-5h5"/>',
  stop: '<rect x="6" y="6" width="12" height="12" rx="2"/>',
  x: '<path d="M6 6l12 12M18 6L6 18"/>',
  info: '<circle cx="12" cy="12" r="9"/><path d="M12 8h.01M11 12h1v5h1"/>',
  film: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
};
const icon = (n, s = 16) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[n]}</svg>`;

// ------------------------------------------------------------ состояние
let S = {};          // настройки (как в Settings)
let FILLERS = -1;    // сколько роликов в папке сдвг
let REDIRECT = "";
let LOG_N = 0;
let ACCOUNTS = [];
let LAST = { jobs: [], uploads: [] };
let saveTimer = null, savePromise = Promise.resolve();

// ------------------------------------------------------------ тосты и модалки
let toastTimer;
function toast(msg, bad = false) {
  const t = $("#toast");
  t.textContent = msg;
  t.className = "toast" + (bad ? " bad" : "");
  t.hidden = false;
  clearTimeout(toastTimer);
  toastTimer = setTimeout(() => (t.hidden = true), bad ? 6000 : 3200);
}
let modalClose = null;
function modal(title, bodyHtml, buttons) {
  $("#modal-title").textContent = title;
  $("#modal-body").innerHTML = bodyHtml;
  const foot = $("#modal-foot");
  foot.innerHTML = "";
  for (const b of buttons) {
    const el = document.createElement("button");
    el.className = "btn " + (b.cls || "ghost");
    el.textContent = b.text;
    el.onclick = () => b.on && b.on() === false ? null : closeModal();
    foot.appendChild(el);
  }
  $("#modal-bg").hidden = false;
  const first = $("#modal-body input, #modal-body select");
  if (first) setTimeout(() => first.focus(), 30);
}
function closeModal() {
  $("#modal-bg").hidden = true;
  if (modalClose) { const f = modalClose; modalClose = null; f(); }
}
function showText(title, text) { modal(title, `<pre>${esc(text)}</pre>`, [{ text: "Закрыть", cls: "accent" }]); }

// ------------------------------------------------------------ сохранение настроек
function scheduleSave() {
  clearTimeout(saveTimer);
  saveTimer = setTimeout(flushSave, 350);
}
function flushSave() {
  clearTimeout(saveTimer);
  savePromise = api("save_settings", S).then((r) => {
    const pl = $("#preview-line");
    pl.textContent = r.preview || "";
    pl.classList.toggle("bad", !r.ok);
    if (r.ok) { FILLERS = r.fillers; REDIRECT = r.redirect; }
    renderSide();
    return r;
  }).catch((e) => { toast("Не удалось сохранить настройки: " + e.message, true); return { ok: false }; });
  return savePromise;
}
function setVal(k, v, rerender = true) {
  S[k] = v;
  scheduleSave();
  if (rerender) { renderSegs(); renderModeParams(); renderSide(); }
}

// привязка полей с data-k
function fillForm(root = document) {
  for (const el of $$("[data-k]", root)) {
    const k = el.dataset.k;
    if (!(k in S) || document.activeElement === el) continue;
    if (el.type === "checkbox") el.checked = !!S[k];
    else el.value = displayVal(k, S[k]);
  }
}
document.addEventListener("input", (e) => {
  const el = e.target.closest("[data-k]");
  if (!el) return;
  const k = el.dataset.k;
  let v = el.type === "checkbox" ? el.checked : el.value;
  if (el.type === "range") v = Number(v);
  S[k] = v;
  scheduleSave();
  if (el.dataset.live !== undefined) { renderSide(); renderModeParams(true); }
  if (k === "tt_caption" || k === "tt_hashtags") renderCaptionExample();
  if (k === "seg_seconds") $("#ranges-x") && ($("#ranges-x").textContent = secsLabel(S.seg_seconds));
});
document.addEventListener("change", (e) => {
  const el = e.target.closest("[data-k]");
  if (el && (el.type === "checkbox" || el.tagName === "SELECT")) { renderSide(); renderModeParams(true); }
});
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-seg]");
  if (!b) return;
  setVal(b.dataset.seg, b.dataset.v);
  if (b.dataset.seg === "tt_distribution") renderCaptionExample();
});
function renderSegs() {
  for (const b of $$("[data-seg]")) b.classList.toggle("on", String(S[b.dataset.seg]) === b.dataset.v);
}

// ------------------------------------------------------------ нарезка: параметры режима
function renderModeParams(keepFocus = false) {
  const box = $("#mode-params");
  const mode = S.split_mode;
  if (!(keepFocus && box.contains(document.activeElement)) && box.dataset.mode !== mode) {
    const secs = `<input class="time" data-k="seg_seconds" aria-label="Длительность отрывка" title="Секунды или мм:сс">`;
    const parts = `<input class="num" data-k="parts" aria-label="Количество частей">`;
    box.innerHTML = {
      length: `<span>Каждый отрывок по</span>${secs}<span>сек</span>`,
      parts: `<span>Разделить на</span>${parts}<span>равных частей</span>`,
      both: `${parts}<span>отрывков по</span>${secs}<span>сек</span><label class="check"><input type="checkbox" data-k="both_spread"><span>по всему видео</span></label>`,
      ranges: `<span>Каждая строка ниже — отдельный ролик</span>`,
    }[mode] || "";
    box.dataset.mode = mode;
    fillForm(box);
  }
  $("#ranges-box").hidden = mode !== "ranges";
  $("#ranges-x").textContent = secsLabel(S.seg_seconds);
}

// ------------------------------------------------------------ правая панель: кадр
const POS = { frame: "Строго по центру кадра", seam: "На стыке видео", top: "Сверху основного", center: "По центру основного", bottom: "Снизу основного" };
const FIT = { crop: "Обрезать края", blur: "Целиком + размытый фон", fit: "Целиком + чёрные полосы" };
const PRIV = { PUBLIC_TO_EVERYONE: "Всем", MUTUAL_FOLLOW_FRIENDS: "Друзьям", FOLLOWER_OF_CREATOR: "Подписчикам", SELF_ONLY: "Только мне" };
const QUALITY = { 18: "максимальное", 20: "высокое", 23: "среднее", 26: "экономное" };
const PRESET = { ultrafast: "очень быстро", veryfast: "быстро", fast: "средне", medium: "медленно, файлы меньше" };

function renderPhone() {
  const ph = $("#phone");
  const ratio = Number(S.main_ratio) || 50;
  const filler = !!S.filler_enabled;
  const mainFirst = S.main_position !== "bottom";
  const fitCls = S.main_fit === "crop" ? "" : S.main_fit;
  const inner = S.main_fit === "crop" ? "" : '<div class="inner"></div>';
  const mainZone = `<div class="zone main ${fitCls}" style="flex: ${filler ? ratio : 100} 1 0">${inner}<span>Основное видео</span></div>`;
  const fillZone = filler ? `<div class="zone filler" style="flex: ${100 - ratio} 1 0"><span>Сдвг-видео</span></div>` : "";
  // баннеры
  const H = 100, mainTop = filler && !mainFirst ? 100 - ratio : 0, mainH = filler ? ratio : 100;
  const seam = filler ? (mainFirst ? ratio : 100 - ratio) : 50;
  const bns = (S.banners || []).map((b) => {
    let y;
    if (b.position === "top") y = mainTop + 6;
    else if (b.position === "bottom") y = mainTop + mainH - 6;
    else if (b.position === "center") y = mainTop + mainH / 2;
    else if (b.position === "seam") y = seam;
    else y = 50;
    const st = Number(String(b.start).indexOf(":") >= 0 ? 0 : b.start) || 0;
    const label = String(b.start).indexOf(":") >= 0 ? `${b.start}` : fmtTime(st);
    const vid = isVideoPath(b.path);
    return `<div class="bn${vid ? " vid" : ""}" style="top:${y / H * 100}%; width:${Math.max(14, Number(b.width_pct) || 80)}%">${vid ? "▶ " : ""}${esc(label)}</div>`;
  }).join("");
  ph.innerHTML = (mainFirst ? mainZone + fillZone : fillZone + mainZone) + bns;
  $("#frame-size").textContent = `${S.out_width} × ${S.out_height}`;
  $("#frame-facts").innerHTML = [
    ["Доля экрана", filler ? `${ratio} / ${100 - ratio}` : "100% основное"],
    ["Вписать", FIT[S.main_fit] || ""],
    ["Основное", filler ? (mainFirst ? "Сверху" : "Снизу") : "На весь кадр"],
    ["Баннеры", (S.banners || []).length ? `${S.banners.length} шт.` : "нет"],
  ].map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("");
}

function modeSummary() {
  const x = secsLabel(S.seg_seconds);
  return {
    length: `По ${x}`, parts: `${S.parts} равных частей`,
    both: `${S.parts} отрывков по ${x}${S.both_spread ? ", по всему видео" : ""}`,
    ranges: `Свои моменты${S.ranges_split ? `, дорезка по ${x}` : ""}`,
  }[S.split_mode] || "";
}

function renderSide() {
  renderPhone();
  const accOn = ACCOUNTS.filter((a) => a.enabled).length;
  const fillerTxt = !S.filler_enabled ? "Выключено" : !S.filler_dir ? "Папка не выбрана" :
    FILLERS < 0 ? "Папка не найдена" : `${shortPath(S.filler_dir)} · ${FILLERS} видео`;
  const bmode = S.banner_mode === "source" ? "по таймкоду исходника" : "в каждом ролике";
  const rows = [
    ["cut", "Нарезка", S.split_mode === "ranges" || !(+S.skip_start || +S.skip_end) ? modeSummary() : `${modeSummary()} · пропуск ${fmtTime(+S.skip_start || 0)} / ${fmtTime(+S.skip_end || 0)}`],
    ["filler", "Сдвг-видео", fillerTxt],
    ["banners", "Баннеры", (S.banners || []).length ? `${S.banners.length} шт. · ${bmode}` : "Нет баннеров"],
    ["publish", "Публикация в TikTok", accOn ? `${accOn} акк. · ${S.tt_auto ? "авто" : "вручную"} · ${S.tt_distribution === "all" ? "во все" : "по очереди"}` : "Аккаунты не подключены"],
    ["quality", "Качество", `${S.out_width}p · ${QUALITY[S.crf] || "CRF " + S.crf} · ${S.fps} кадров · до ${S.max_height}p с YouTube`],
    ["output", "Сохранение", `${shortPath(S.output_dir)} · одновременно ${S.parallel}`],
  ];
  $("#rows").innerHTML = rows.map(([id, k, v]) =>
    `<button class="row" data-drawer="${id}"><span><span class="row-k">${k}</span><span class="row-v">${esc(v)}</span></span><span class="row-a">${id === "publish" ? "Открыть" : "Изменить"}</span></button>`).join("");
  if (!$("#filler-count")) return;
  $("#filler-count").textContent = !S.filler_dir ? "Папка не выбрана" : FILLERS < 0 ? "Такой папки нет" : `Найдено видео: ${FILLERS}${FILLERS === 0 ? " — добавьте туда ролики" : ""}`;
}
function shortPath(p) {
  p = String(p || "");
  if (p.length <= 34) return p || "—";
  const parts = p.split(/[\\/]/);
  return "…" + (p.includes("\\") ? "\\" : "/") + parts.slice(-2).join(p.includes("\\") ? "\\" : "/");
}

// ------------------------------------------------------------ выдвижные панели настроек
const DRAWERS = {
  cut: ["Нарезка", () => `
    <div class="field"><span class="field-label">Как резать</span>
      <div class="seg block small">
        <button data-seg="split_mode" data-v="length">По длит.</button><button data-seg="split_mode" data-v="parts">На части</button>
        <button data-seg="split_mode" data-v="both">N × X</button><button data-seg="split_mode" data-v="ranges">Свои</button>
      </div></div>
    <div class="grid2">
      <div class="field"><label class="field-label" for="d-seg">Длительность отрывка</label><input id="d-seg" class="time" data-k="seg_seconds" style="width:100%"></div>
      <div class="field"><label class="field-label" for="d-parts">Количество частей</label><input id="d-parts" class="num" data-k="parts" style="width:100%"></div>
      <div class="field"><label class="field-label" for="d-ss">Пропустить в начале</label><input id="d-ss" class="time" data-k="skip_start" style="width:100%"></div>
      <div class="field"><label class="field-label" for="d-se">Пропустить в конце</label><input id="d-se" class="time" data-k="skip_end" style="width:100%"></div>
    </div>
    <div class="field inline"><label class="field-label" for="d-tail">Хвост короче — приклеить к прошлому, сек</label><input id="d-tail" class="num" data-k="min_tail"></div>
    <label class="check"><input type="checkbox" data-k="both_spread"><span>N × X: брать отрывки по всему видео, а не подряд</span></label>
    <p class="note">Время можно писать как <b>90</b> или <b>1:30</b>. Пропуск начала и конца не действует в режиме «Свои моменты».</p>`],
  filler: ["Сдвг-видео", () => `
    <label class="switch-row"><span>Добавлять сдвг-видео</span><input type="checkbox" class="switch" data-k="filler_enabled" data-live></label>
    <div class="field"><label class="field-label" for="d-fdir">Папка с роликами</label>
      <div class="pick"><input id="d-fdir" data-k="filler_dir" spellcheck="false"><button class="btn ghost small" data-pick="filler_dir">Обзор</button><button class="btn ghost small" data-open="filler_dir">Открыть</button></div>
      <span class="hint" id="filler-count"></span></div>
    <div class="field"><span class="field-label">Основное видео</span>
      <div class="seg block small"><button data-seg="main_position" data-v="top">Сверху</button><button data-seg="main_position" data-v="bottom">Снизу</button></div></div>
    <div class="field"><span class="field-label">Доля экрана под основное</span>
      <div class="range-row"><input type="range" min="30" max="70" step="1" data-k="main_ratio" data-live aria-label="Доля экрана"><b id="ratio-v"></b></div></div>
    <div class="field"><span class="field-label">Как вписать основное видео</span>
      <div class="seg block small"><button data-seg="main_fit" data-v="crop">Обрезать</button><button data-seg="main_fit" data-v="blur">Размытый фон</button><button data-seg="main_fit" data-v="fit">Полосы</button></div></div>
    <p class="note">Ролики берутся из папки случайно, подряд не повторяются, со случайного места и без звука. Короткие зацикливаются. Подпапки тоже читаются.</p>`],
  banners: ["Баннеры", () => `
    <div class="field"><span class="field-label">Таймкоды баннеров</span>
      <div class="seg block small"><button data-seg="banner_mode" data-v="clip">В каждом ролике</button><button data-seg="banner_mode" data-v="source">По исходнику</button></div>
      <span class="hint" id="bmode-hint"></span></div>
    <div id="banner-list" style="display:flex;flex-direction:column;gap:10px"></div>
    <button class="btn accent wide" id="btn-add-banner">+ Добавить баннер</button>
    <p class="note">Рекламное видео на зелёном фоне: программа сама найдёт цвет фона и вырежет его, звук рекламы попадёт в ролик. Картинки PNG/JPG тоже подходят.</p>`],
  quality: ["Качество", () => `
    <div class="field"><label class="field-label" for="d-res">Разрешение ролика</label>
      <select id="d-res" data-res><option value="1080x1920">1080 × 1920 (TikTok)</option><option value="720x1280">720 × 1280</option></select></div>
    <div class="grid2">
      <div class="field"><label class="field-label" for="d-fps">Кадров в секунду</label><select id="d-fps" data-k="fps" data-num><option>30</option><option>60</option></select></div>
      <div class="field"><label class="field-label" for="d-crf">Качество</label><select id="d-crf" data-k="crf" data-num><option value="18">Максимальное</option><option value="20">Высокое</option><option value="23">Среднее</option><option value="26">Экономное</option></select></div>
    </div>
    <div class="field"><label class="field-label" for="d-preset">Скорость обработки</label><select id="d-preset" data-k="preset"><option value="ultrafast">Очень быстро (файлы больше)</option><option value="veryfast">Быстро</option><option value="fast">Средне</option><option value="medium">Медленно (файлы меньше)</option></select></div>
    <div class="field"><label class="field-label" for="d-mh">Качество скачивания с YouTube</label><select id="d-mh" data-k="max_height" data-num><option value="720">720p</option><option value="1080">1080p</option><option value="1440">1440p</option><option value="2160">4K</option></select></div>`],
  output: ["Сохранение", () => `
    <div class="field"><label class="field-label" for="d-out">Куда сохранять ролики</label>
      <div class="pick"><input id="d-out" data-k="output_dir" spellcheck="false"><button class="btn ghost small" data-pick="output_dir">Обзор</button><button class="btn ghost small" data-open="output_dir">Открыть</button></div></div>
    <div class="field inline"><label class="field-label" for="d-par">Сколько видео обрабатывать одновременно</label><input id="d-par" class="num" data-k="parallel"></div>
    <label class="switch-row"><span>Хранить скачанные оригиналы (папка «_исходники»)</span><input type="checkbox" class="switch" data-k="keep_source"></label>
    <p class="note">Для каждого видео создаётся своя папка: «Название / Название - часть 01.mp4». 2–3 видео одновременно обычно оптимально.</p>`],
};
let openDrawerId = null;
function openDrawer(id) {
  if (id === "publish") { showPage("publish"); return; }
  const d = DRAWERS[id];
  if (!d) return;
  openDrawerId = id;
  $("#drawer-title").textContent = d[0];
  $("#drawer-body").innerHTML = d[1]();
  $("#drawer").hidden = false;
  fillForm($("#drawer-body"));
  renderSegs();
  if (id === "quality") $("#d-res").value = `${S.out_width}x${S.out_height}`;
  if (id === "banners") renderBanners();
  if (id === "filler") updateRatio();
  renderSide();
}
function closeDrawer() { $("#drawer").hidden = true; openDrawerId = null; }
function updateRatio() { const r = $("#ratio-v"); if (r) r.textContent = `${S.main_ratio} / ${100 - S.main_ratio}`; }

document.addEventListener("click", async (e) => {
  const row = e.target.closest("[data-drawer]");
  if (row) return openDrawer(row.dataset.drawer);
  const pk = e.target.closest("[data-pick]");
  if (pk) {
    const k = pk.dataset.pick;
    const p = await api("pick_folder", S[k] || "");
    if (p) { S[k] = p; if (k === "filler_dir") S.filler_enabled = true; fillForm($("#drawer-body")); await flushSave(); }
    return;
  }
  const op = e.target.closest("[data-open]");
  if (op) { await flushSave(); if (!(await api("open_path", S[op.dataset.open]))) toast("Папка не найдена", true); }
});
document.addEventListener("change", (e) => {
  if (e.target.matches("[data-res]")) {
    const [w, h] = e.target.value.split("x").map(Number);
    S.out_width = w; S.out_height = h; scheduleSave(); renderSide();
  }
  if (e.target.matches("select[data-num]")) { S[e.target.dataset.k] = Number(e.target.value); scheduleSave(); renderSide(); }
});
document.addEventListener("input", (e) => { if (e.target.dataset && e.target.dataset.k === "main_ratio") updateRatio(); });

// ------------------------------------------------------------ баннеры
const IMG_EXT = ["png", "jpg", "jpeg", "webp", "bmp", "gif"];
function isVideoPath(p) { const e = String(p || "").split(".").pop().toLowerCase(); return !!p && !IMG_EXT.includes(e); }
const bannerMeta = new Map();   // путь → {info, preview}
const previewTimers = {};

function newBanner(info) {
  const v = info.isVideo;
  return { path: info.path, start: 0, duration: v ? (info.duration || 5) : 3, position: "frame", width_pct: v ? 90 : 80,
    chroma: !!(v && info.greenish), key_color: "auto", similarity: 0.14, blend: 0.08,
    audio: !!(v && info.hasAudio), duck: true, duck_level: 25 };
}
function metaFor(b) {
  if (!isVideoPath(b.path)) return {};
  let m = bannerMeta.get(b.path);
  if (!m) {
    m = { info: null };
    bannerMeta.set(b.path, m);
    api("banner_info", b.path).then((info) => { m.info = info; renderBanners(); });
  }
  return m;
}
function schedulePreview(i) {
  clearTimeout(previewTimers[i]);
  previewTimers[i] = setTimeout(() => {
    const b = (S.banners || [])[i];
    if (!b || !isVideoPath(b.path)) return;
    const img = $(`[data-bi="${i}"] .bprev`);
    if (img) img.classList.add("busy");
    api("banner_preview", b).then((url) => {
      const el = $(`[data-bi="${i}"] .bprev`);
      if (el && url) { el.src = url; el.classList.remove("busy"); }
    });
  }, 300);
}
function renderBanners() {
  const box = $("#banner-list");
  if (!box) return;
  const hint = $("#bmode-hint");
  if (hint) hint.textContent = S.banner_mode === "source"
    ? "12:30 — баннер только в том ролике, куда попал этот момент оригинала"
    : "0:05 — баннер на 5-й секунде каждого ролика";
  box.innerHTML = (S.banners || []).map((b, i) => {
    const name = String(b.path || "").split(/[\\/]/).pop() || "файл не выбран";
    const vid = isVideoPath(b.path);
    const m = metaFor(b);
    const detected = m.info && m.info.keyColor ? m.info.keyColor : "#00FF00";
    const keyVal = b.key_color && b.key_color !== "auto" ? b.key_color : detected;
    const video = !vid ? "" : `
      <div class="bsec">
        <label class="switch-row"><span>Убрать зелёный фон</span><input type="checkbox" class="switch" data-bk="chroma" ${b.chroma ? "checked" : ""}></label>
        ${!b.chroma ? "" : `
        <img class="bprev" alt="Как будет выглядеть баннер без фона" src="">
        <div class="field inline"><span class="field-label">Цвет фона</span>
          <div class="row-gap"><input type="color" class="color" data-bk="key_color" value="${esc(keyVal)}" aria-label="Цвет фона">
          <button class="btn ghost small${b.key_color === "auto" ? " on" : ""}" data-bact="auto">${b.key_color === "auto" ? "Авто ✓" : "Авто"}</button></div></div>
        <div class="field"><span class="field-label">Чувствительность — больше значит вырезать смелее</span>
          <div class="range-row"><input type="range" min="0.02" max="0.5" step="0.01" data-bk="similarity" value="${esc(b.similarity)}"><b data-show="similarity">${Math.round(b.similarity * 100)}</b></div></div>
        <div class="field"><span class="field-label">Мягкость края</span>
          <div class="range-row"><input type="range" min="0" max="0.3" step="0.01" data-bk="blend" value="${esc(b.blend)}"><b data-show="blend">${Math.round(b.blend * 100)}</b></div></div>`}
      </div>
      <div class="bsec">
        <label class="switch-row"><span>Звук рекламы в ролике</span><input type="checkbox" class="switch" data-bk="audio" ${b.audio ? "checked" : ""}></label>
        ${!b.audio ? "" : `
        <label class="switch-row"><span>Приглушать основное видео</span><input type="checkbox" class="switch" data-bk="duck" ${b.duck ? "checked" : ""}></label>
        ${!b.duck ? "" : `<div class="range-row"><input type="range" min="0" max="100" step="5" data-bk="duck_level" value="${esc(b.duck_level)}" aria-label="Громкость основного видео"><b data-show="duck_level">${esc(b.duck_level)}%</b></div>`}`}
        ${m.info && m.info.isVideo && !m.info.hasAudio ? `<span class="hint">В этом видео нет звука.</span>` : ""}
      </div>`;
    return `<div class="bcard" data-bi="${i}">
      <div class="bcard-head"><span class="chip">${vid ? "Видео" : "Картинка"}</span><span class="bcard-name" title="${esc(b.path)}">${esc(name)}</span>
        <button class="btn ghost small" data-bact="file">Файл</button>
        <button class="icon-btn" data-bact="dup" aria-label="Копия" title="Копия на следующий таймкод">${icon("film")}</button>
        <button class="icon-btn" data-bact="del" aria-label="Удалить">${icon("trash")}</button></div>
      <div class="grid2">
        <div class="field"><span class="field-label">Показать с</span><input class="time" style="width:100%" data-bk="start" value="${esc(typeof b.start === "number" ? fmtTime(b.start) : b.start)}"></div>
        <div class="field"><span class="field-label">Секунд${vid && m.info && m.info.duration ? ` · видео ${Math.round(m.info.duration)} с` : ""}</span><input class="num" style="width:100%" data-bk="duration" value="${esc(b.duration)}"></div>
      </div>
      <div class="field"><span class="field-label">Где</span><select data-bk="position">${Object.entries(POS).map(([k, v]) => `<option value="${k}"${b.position === k ? " selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><span class="field-label">Ширина</span><div class="range-row"><input type="range" min="10" max="100" data-bk="width_pct" value="${esc(b.width_pct)}"><b data-show="width_pct">${esc(b.width_pct)}%</b></div></div>
      ${video}
    </div>`;
  }).join("") || `<div class="empty small">Баннеров нет. Добавьте рекламное видео на зелёном фоне или картинку и укажите, когда показывать.</div>`;
  (S.banners || []).forEach((b, i) => { if (b.chroma && isVideoPath(b.path)) schedulePreview(i); });
}
const BOOL_BK = new Set(["chroma", "audio", "duck"]);
const NUM_BK = new Set(["width_pct", "similarity", "blend", "duck_level"]);
document.addEventListener("input", (e) => {
  const el = e.target.closest("[data-bk]");
  if (!el || el.tagName === "SELECT") return;
  const card = el.closest("[data-bi]");
  const i = Number(card.dataset.bi), k = el.dataset.bk, b = S.banners[i];
  if (BOOL_BK.has(k)) { b[k] = el.checked; scheduleSave(); renderBanners(); renderPhone(); return; }
  b[k] = NUM_BK.has(k) ? Number(el.value) : el.value;
  const show = $(`[data-show="${k}"]`, card);
  if (show) show.textContent = k === "similarity" || k === "blend" ? Math.round(b[k] * 100) : b[k] + "%";
  if (k === "key_color") { const a = $('[data-bact="auto"]', card); if (a) { a.textContent = "Авто"; a.classList.remove("on"); } }
  if (["similarity", "blend", "key_color"].includes(k)) schedulePreview(i);
  scheduleSave(); renderPhone();
});
document.addEventListener("change", (e) => {
  const el = e.target.closest("select[data-bk]");
  if (!el) return;
  S.banners[Number(el.closest("[data-bi]").dataset.bi)].position = el.value;
  scheduleSave(); renderSide();
});
document.addEventListener("click", async (e) => {
  if (e.target.closest("#btn-add-banner")) {
    const info = await api("pick_banner");
    if (!info) return;
    bannerMeta.set(info.path, { info });
    S.banners = S.banners || [];
    S.banners.push(newBanner(info));
    renderBanners(); renderSide(); flushSave();
    if (info.isVideo && !info.greenish) toast("Фон у этого видео не похож на зелёный, вырезание выключено. Его можно включить вручную.");
    return;
  }
  const a = e.target.closest("[data-bact]");
  if (!a) return;
  const i = Number(a.closest("[data-bi]").dataset.bi), b = S.banners[i];
  if (a.dataset.bact === "del") S.banners.splice(i, 1);
  if (a.dataset.bact === "dup") {
    const st = typeof b.start === "number" ? b.start : 0;
    S.banners.splice(i + 1, 0, { ...b, start: st + (Number(b.duration) || 3) });
  }
  if (a.dataset.bact === "auto") b.key_color = "auto";
  if (a.dataset.bact === "file") {
    const info = await api("pick_banner");
    if (!info) return;
    bannerMeta.set(info.path, { info });
    Object.assign(b, newBanner(info), { start: b.start, position: b.position });
  }
  renderBanners(); renderSide(); flushSave();
});

// ------------------------------------------------------------ очередь нарезки
const jobEls = new Map();
function jobActions(j) {
  const a = [];
  if (j.key === "done") a.push(["open", "folder", "Открыть папку"]);
  if (j.key === "failed") a.push(["error", "info", "Что пошло не так"]);
  if (j.key === "failed" || j.key === "cancelled") a.push(["retry", "retry", "Повторить"]);
  if (["queued", "download", "cut"].includes(j.key)) a.push(["cancel", "stop", "Отменить"]);
  if (["done", "failed", "cancelled"].includes(j.key)) a.push(["remove", "x", "Убрать из списка"]);
  return a.map(([act, ic, t]) => `<button class="icon-btn" data-job="${j.id}" data-act="${act}" title="${t}" aria-label="${t}">${icon(ic)}</button>`).join("");
}
function clipsHtml(j) {
  if (!j.total) return j.key === "download" ? `<div class="bar info"><b style="width:${(j.progress / 0.3) * 100}%"></b></div>` : "";
  if (j.total > 60) return `<div class="bar${j.key === "done" ? " ok" : ""}"><b style="width:${(j.done / j.total) * 100}%"></b></div>`;
  let h = "";
  for (let i = 0; i < j.total; i++) h += i < j.done ? '<i class="d"></i>' : (i === j.done && j.key === "cut" ? '<i class="r"></i>' : "<i></i>");
  return h;
}
function renderJobs(jobs) {
  const list = $("#jobs");
  const seen = new Set();
  for (const j of jobs) {
    seen.add(j.id);
    let el = jobEls.get(j.id);
    if (!el) {
      el = document.createElement("div");
      el.className = "job";
      el.innerHTML = `<div class="thumb">${icon("film", 22)}<span class="dur" hidden></span></div>
        <div class="job-main"><div class="job-title"></div><div class="clips"></div><div class="job-meta"></div></div>
        <div class="job-side"><span class="pill"></span><span class="pct"></span><div class="actions"></div></div>`;
      el._ = { thumb: $(".thumb", el), dur: $(".dur", el), title: $(".job-title", el), clips: $(".clips", el), meta: $(".job-meta", el), pill: $(".pill", el), pct: $(".pct", el), act: $(".actions", el) };
      list.appendChild(el);
      jobEls.set(j.id, el);
    }
    const r = el._, prev = el._prev || {};
    if (j.thumb !== prev.thumb && j.thumb) { r.thumb.style.backgroundImage = `url("${j.thumb.replace(/"/g, "%22")}")`; r.thumb.firstChild.nodeType === 1 && r.thumb.firstChild.tagName === "svg" && r.thumb.firstChild.remove(); }
    if (j.duration !== prev.duration) { r.dur.textContent = j.duration; r.dur.hidden = !j.duration; }
    if (j.title !== prev.title) { r.title.textContent = j.title; r.title.title = j.title; }
    const cs = `${j.key}|${j.done}|${j.total}|${j.total ? "" : Math.round(j.progress * 100)}`;
    if (cs !== prev.cs) r.clips.innerHTML = clipsHtml(j);
    const meta = [j.detail, j.mode].filter(Boolean).join(" · ");
    if (meta !== prev.meta) r.meta.textContent = meta;
    if (j.key !== prev.key) { r.pill.className = "pill " + j.key; r.act.innerHTML = jobActions(j); }
    if (j.label !== prev.label) r.pill.textContent = j.label;
    const pct = j.key === "queued" || j.key === "cancelled" ? "—" : `${Math.round(j.progress * 100)}%`;
    if (pct !== prev.pct) r.pct.textContent = pct;
    el._prev = { ...j, cs, meta, pct };
  }
  for (const [id, el] of jobEls) if (!seen.has(id)) { el.remove(); jobEls.delete(id); }
  $("#jobs-empty").hidden = jobs.length > 0;
  const n = (k) => jobs.filter((j) => k.includes(j.key)).length;
  const run = n(["download", "cut"]), q = n(["queued"]), clips = jobs.reduce((a, j) => a + (j.done || 0), 0);
  $("#cut-stats").textContent = jobs.length ? `${run} в работе · ${q} в очереди · ${clips} роликов готово` : "";
  const bc = $("#badge-cut"); bc.hidden = !(run + q); bc.textContent = run + q;
}
document.addEventListener("click", async (e) => {
  const b = e.target.closest("[data-job]");
  if (!b) return;
  const r = await api("job_action", Number(b.dataset.job), b.dataset.act);
  if (b.dataset.act === "error" && r) showText("Что пошло не так", r);
  if (b.dataset.act === "open" && !r) toast("Папка не найдена", true);
});

// ------------------------------------------------------------ публикация
function renderAccounts() {
  const box = $("#accounts");
  box.innerHTML = ACCOUNTS.map((a) => `
    <div class="acc${a.enabled ? "" : " off"}">
      <div class="avatar">${esc((a.name || a.username || "?").trim().charAt(0).toUpperCase())}</div>
      <div style="min-width:0"><div class="acc-name">${esc(a.title)}</div>
        <div class="acc-sub"><span class="chip">${a.mode === "inbox" ? "В черновики" : "Сразу пост"}</span>${a.mode === "inbox" ? "" : `<span class="chip">${esc(PRIV[a.privacy] || a.privacy)}</span>`}${a.extra_tags ? `<span class="chip">${esc(a.extra_tags)}</span>` : ""}</div></div>
      <div class="row-gap">
        <input type="checkbox" class="switch" data-acc-toggle="${esc(a.open_id)}" ${a.enabled ? "checked" : ""} aria-label="Публиковать в этот аккаунт" title="Публиковать в этот аккаунт">
        <button class="icon-btn" data-acc-edit="${esc(a.open_id)}" aria-label="Настроить" title="Настроить">${icon("edit")}</button>
        <button class="icon-btn" data-acc-del="${esc(a.open_id)}" aria-label="Удалить" title="Удалить">${icon("trash")}</button>
      </div>
    </div>`).join("");
  $("#accounts-empty").hidden = ACCOUNTS.length > 0;
  $("#keys-warn").hidden = !!(S.tt_client_key && S.tt_client_secret);
}
function renderCaptionExample() {
  api("caption_example", S.tt_caption, S.tt_hashtags).then((c) => { $("#caption-example").innerHTML = `<b>Пример:</b> ${esc(c)}`; });
}
const upEls = new Map();
function renderUploads(ups) {
  const list = $("#uploads");
  const seen = new Set();
  for (const t of ups) {
    seen.add(t.id);
    let el = upEls.get(t.id);
    if (!el) {
      el = document.createElement("div");
      el.className = "up";
      el.innerHTML = `<div style="min-width:0;display:flex;flex-direction:column;gap:6px"><div class="job-title"></div><div class="job-meta"></div></div>
        <div class="bar"><b></b></div><div class="job-side" style="min-width:120px"><span class="pill"></span><div class="actions"></div></div>`;
      el._ = { title: $(".job-title", el), meta: $(".job-meta", el), bar: $(".bar", el), fill: $(".bar b", el), pill: $(".pill", el), act: $(".actions", el) };
      list.appendChild(el);
      upEls.set(t.id, el);
    }
    const r = el._, p = el._prev || {};
    if (t.file !== p.file) r.title.textContent = t.file;
    const meta = [t.account, t.detail].filter(Boolean).join(" · ");
    if (meta !== p.meta) r.meta.textContent = meta;
    r.fill.style.width = `${Math.round(t.progress * 100)}%`;
    r.bar.className = "bar" + (t.key === "done" ? " ok" : "");
    if (t.key !== p.key) {
      r.pill.className = "pill " + t.key;
      const acts = [];
      acts.push(["error", "info", "Подпись и ошибка"]);
      if (t.key === "failed" || t.key === "cancelled") acts.push(["retry", "retry", "Повторить"]);
      if (["queued", "wait", "upload"].includes(t.key)) acts.push(["cancel", "stop", "Отменить"]);
      if (["done", "failed", "cancelled"].includes(t.key)) acts.push(["remove", "x", "Убрать из списка"]);
      r.act.innerHTML = acts.map(([a, ic, tt]) => `<button class="icon-btn" data-up="${t.id}" data-act="${a}" title="${tt}" aria-label="${tt}">${icon(ic)}</button>`).join("");
    }
    if (t.label !== p.label) r.pill.textContent = t.label;
    el._prev = { ...t, meta };
  }
  for (const [id, el] of upEls) if (!seen.has(id)) { el.remove(); upEls.delete(id); }
  $("#uploads-empty").hidden = ups.length > 0;
  const n = (k) => ups.filter((t) => k.includes(t.key)).length;
  const active = n(["upload", "wait", "queued"]);
  $("#pub-stats").textContent = ups.length ? `${n(["upload"])} загружается · ${n(["wait", "queued"])} ждёт · ${n(["done"])} готово` : "";
  const bp = $("#badge-publish"); bp.hidden = !active; bp.textContent = active;
}
document.addEventListener("click", async (e) => {
  const u = e.target.closest("[data-up]");
  if (u) {
    const r = await api("upload_action", Number(u.dataset.up), u.dataset.act);
    if (u.dataset.act === "error" && r) showText("Публикация", r);
    return;
  }
  const ed = e.target.closest("[data-acc-edit]");
  if (ed) return editAccount(ed.dataset.accEdit);
  const del = e.target.closest("[data-acc-del]");
  if (del) {
    const a = ACCOUNTS.find((x) => x.open_id === del.dataset.accDel);
    modal("Удалить аккаунт?", `<p class="note">${esc(a ? a.title : "")} будет отключён от SlopMaker. В самом TikTok ничего не удалится.</p>`,
      [{ text: "Отмена" }, { text: "Удалить", cls: "danger", on: () => { api("tt_account_remove", del.dataset.accDel).then(poll); } }]);
  }
});
document.addEventListener("change", (e) => {
  const t = e.target.closest("[data-acc-toggle]");
  if (t) api("tt_account_update", t.dataset.accToggle, { enabled: t.checked }).then(poll);
});

function editAccount(openId) {
  const a = ACCOUNTS.find((x) => x.open_id === openId);
  if (!a) return;
  const opt = (obj, cur) => Object.entries(obj).map(([k, v]) => `<option value="${k}"${k === cur ? " selected" : ""}>${v}</option>`).join("");
  modal(a.title, `
    <label class="switch-row"><span>Публиковать в этот аккаунт</span><input type="checkbox" class="switch" id="m-on" ${a.enabled ? "checked" : ""}></label>
    <div class="field"><label class="field-label" for="m-mode">Режим</label><select id="m-mode">${opt({ direct: "Сразу публиковать", inbox: "В черновики (доделать в приложении TikTok)" }, a.mode)}</select></div>
    <div class="field"><label class="field-label" for="m-priv">Кто видит ролик</label><select id="m-priv">${opt(PRIV, a.privacy)}</select>
      <span class="hint">Пока TikTok не одобрил ваше приложение, доступно только «Только мне».</span></div>
    <div class="field"><label class="field-label" for="m-tags">Доп. хэштеги этого аккаунта</label><input id="m-tags" value="${esc(a.extra_tags)}" spellcheck="false"></div>
    <label class="check"><input type="checkbox" id="m-nc" ${a.disable_comment ? "checked" : ""}><span>Запретить комментарии</span></label>
    <label class="check"><input type="checkbox" id="m-nd" ${a.disable_duet ? "checked" : ""}><span>Запретить дуэты</span></label>
    <label class="check"><input type="checkbox" id="m-ns" ${a.disable_stitch ? "checked" : ""}><span>Запретить стичи</span></label>
    <div class="note" id="m-info"></div>`,
    [{ text: "Проверить аккаунт", on: () => {
        $("#m-info").textContent = "Спрашиваю TikTok…";
        api("tt_account_check", openId).then((r) => {
          $("#m-info").textContent = r.ok ? `@${r.username} · доступно: ${r.privacy.map((p) => PRIV[p] || p).join(", ") || "—"} · ролик до ${r.maxSec || "?"} сек` : "Ошибка: " + r.error;
        });
        return false;
      } },
     { text: "Отмена" },
     { text: "Сохранить", cls: "accent", on: () => {
        api("tt_account_update", openId, { enabled: $("#m-on").checked, mode: $("#m-mode").value, privacy: $("#m-priv").value,
          extra_tags: $("#m-tags").value.trim(), disable_comment: $("#m-nc").checked, disable_duet: $("#m-nd").checked, disable_stitch: $("#m-ns").checked }).then(poll);
      } }]);
}

function keysModal(thenConnect = false) {
  modal("Ключи TikTok API", `
    <ol class="steps">
      <li>Откройте developers.tiktok.com → Manage apps → Connect an app.</li>
      <li>Добавьте Login Kit (платформа Desktop) и Content Posting API с Direct Post. Скоупы: user.info.basic, video.upload, video.publish.</li>
      <li>В Login Kit впишите Redirect URI из поля ниже.</li>
      <li>Скопируйте сюда Client key и Client secret.</li>
    </ol>
    <div class="field"><label class="field-label" for="k-key">Client key</label><input id="k-key" value="${esc(S.tt_client_key)}" spellcheck="false"></div>
    <div class="field"><label class="field-label" for="k-sec">Client secret</label><input id="k-sec" type="password" value="${esc(S.tt_client_secret)}"></div>
    <div class="grid2">
      <div class="field"><label class="field-label" for="k-port">Порт для входа</label><input id="k-port" class="num" style="width:100%" value="${esc(S.tt_port)}"></div>
      <div class="field"><span class="field-label">Redirect URI</span><div class="pick"><input id="k-uri" readonly value="${esc(REDIRECT)}"><button class="btn ghost small" id="k-copy">Копировать</button></div></div>
    </div>
    <p class="note">Ключи и токены хранятся только на этом компьютере.</p>`,
    [{ text: "Отмена" }, { text: "Сохранить", cls: "accent", on: () => {
        S.tt_client_key = $("#k-key").value.trim(); S.tt_client_secret = $("#k-sec").value.trim(); S.tt_port = $("#k-port").value.trim();
        flushSave().then((r) => { if (r.ok) { renderAccounts(); if (thenConnect) connect(); } else toast(r.error, true); });
      } }]);
  $("#k-port").addEventListener("input", (e) => ($("#k-uri").value = `http://localhost:${e.target.value}/callback/`));
  $("#k-copy").addEventListener("click", () => { const i = $("#k-uri"); i.select(); navigator.clipboard && navigator.clipboard.writeText(i.value).catch(() => {}); toast("Скопировано"); });
}
let loginTimer = null;
async function connect() {
  if (!(S.tt_client_key && S.tt_client_secret)) return keysModal(true);
  const r = await api("tt_login_start");
  if (!r.ok) return toast(r.error, true);
  modal("Вход в TikTok", `<div style="display:flex;gap:16px;align-items:center"><div class="spinner"></div>
    <div class="note">Браузер открылся сам. Войдите в нужный аккаунт и нажмите «Разрешить».<br>Чтобы подключить другой аккаунт, сначала выйдите из текущего на tiktok.com.</div></div>`,
    [{ text: "Отмена", on: () => { api("tt_login_cancel"); } }]);
  clearInterval(loginTimer);
  loginTimer = setInterval(async () => {
    const st = (await api("state", LOG_N)).login;
    if (st.state === "waiting") return;
    clearInterval(loginTimer);
    if ($("#modal-title").textContent === "Вход в TikTok") closeModal();
    if (st.state === "done") toast("Подключён аккаунт: " + st.title);
    else if (st.state === "error") toast(st.error, true);
    poll();
  }, 800);
}

// ------------------------------------------------------------ страницы и опрос
function showPage(p) {
  for (const b of $$(".rail-btn")) b.classList.toggle("active", b.dataset.page === p);
  for (const s of $$(".page")) s.hidden = s.id !== "page-" + p;
  if (p === "publish") { renderAccounts(); renderCaptionExample(); }
}
let polling = false;
async function poll() {
  if (polling) return;
  polling = true;
  try {
    const st = await api("state", LOG_N);
    LAST = st;
    renderJobs(st.jobs);
    renderUploads(st.uploads);
    if (JSON.stringify(st.accounts) !== JSON.stringify(ACCOUNTS)) { ACCOUNTS = st.accounts; renderAccounts(); renderSide(); }
    if (st.log.length) {
      const log = $("#log");
      const atEnd = log.scrollTop + log.clientHeight >= log.scrollHeight - 10;
      log.textContent += st.log.join("\n") + "\n";
      if (atEnd) log.scrollTop = log.scrollHeight;
    }
    LOG_N = st.logTotal;
  } catch (e) { /* окно закрывается или мост ещё не готов */ }
  polling = false;
}

// ------------------------------------------------------------ кнопки
function autoGrow(t) { t.style.height = "auto"; t.style.height = Math.min(160, t.scrollHeight + 2) + "px"; }
async function cut() {
  const txt = $("#urls").value;
  const r1 = await flushSave();
  if (!r1.ok) return toast(r1.error || "Проверьте настройки", true);
  const r = await api("add_sources", txt);
  if (!r.ok) return toast(r.error, true);
  $("#urls").value = ""; autoGrow($("#urls"));
  toast(`Добавлено в очередь: ${r.added}` + (r.warnings && r.warnings.length ? ". " + r.warnings.join(". ") : ""), !!(r.warnings && r.warnings.length));
  poll();
}
function wire() {
  for (const b of $$(".rail-btn")) b.addEventListener("click", () => showPage(b.dataset.page));
  $("#btn-cut").addEventListener("click", cut);
  $("#urls").addEventListener("input", (e) => autoGrow(e.target));
  $("#urls").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); cut(); } });
  $("#btn-files").addEventListener("click", async () => {
    const r1 = await flushSave();
    if (!r1.ok) return toast(r1.error, true);
    const r = await api("pick_videos");
    if (r.ok) { toast(`Добавлено в очередь: ${r.added}`); poll(); } else if (r.error) toast(r.error, true);
  });
  $("#btn-clear").addEventListener("click", () => api("clear_finished").then(poll));
  $("#btn-clear-up").addEventListener("click", () => api("clear_finished").then(poll));
  $("#drawer-back").addEventListener("click", closeDrawer);
  $("#btn-keys").addEventListener("click", () => keysModal(false));
  $("#btn-connect").addEventListener("click", connect);
  $("#btn-upload-files").addEventListener("click", async () => {
    await flushSave();
    const r = await api("tt_upload_files");
    if (r.ok) { toast(`В очередь публикаций: ${r.added}`); poll(); } else if (r.error) toast(r.error, true);
  });
  $("#modal-bg").addEventListener("click", (e) => { if (e.target.id === "modal-bg") closeModal(); });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!$("#modal-bg").hidden) closeModal(); else if (!$("#drawer").hidden) closeDrawer();
  });
}

async function boot() {
  wire();
  const init = await api("init");
  S = init.settings;
  FILLERS = init.fillers;
  REDIRECT = init.redirect;
  fillForm();
  renderSegs();
  renderModeParams();
  $("#preview-line").textContent = init.preview;
  renderSide();
  await poll();
  setInterval(poll, 600);
}

if (window.__SLOP__) boot();
else window.addEventListener("pywebviewready", boot);
