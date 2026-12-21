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
  cam: '<rect x="3" y="7" width="13" height="10" rx="2"/><path d="M16 11l5-3v8l-5-3z"/>',
  film: '<rect x="3" y="5" width="18" height="14" rx="2"/><path d="M7 5v14M17 5v14"/>',
  edit: '<path d="M4 20h4L19 9l-4-4L4 16z"/>',
  trash: '<path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13"/>',
  scissors: '<circle cx="6" cy="6" r="3"/><circle cx="6" cy="18" r="3"/><path d="M20 4L8.1 15.9M14.5 14.5L20 20M8.1 8.1L12 12"/>',
  play: '<path d="M7 5l12 7-12 7z"/>',
  eye: '<path d="M2 12s3.6-7 10-7 10 7 10 7-3.6 7-10 7S2 12 2 12z"/><circle cx="12" cy="12" r="3"/>',
  clock: '<circle cx="12" cy="12" r="9"/><path d="M12 7v5l3 2"/>',
  chat: '<path d="M4 5h16v11H9l-5 4z"/>',
  link: '<path d="M14 4h6v6M20 4l-9 9M18 14v5a1 1 0 0 1-1 1H5a1 1 0 0 1-1-1V7a1 1 0 0 1 1-1h5"/>',
  up: '<path d="M12 19V5M6 11l6-6 6 6"/>',
  palette: '<path d="M12 3a9 9 0 1 0 0 18c1.1 0 1.6-.8 1.6-1.6 0-.5-.2-.8-.5-1.2-.3-.3-.5-.7-.5-1.2 0-.9.7-1.6 1.6-1.6H16a5 5 0 0 0 5-5c0-4-4-7.4-9-7.4z"/><circle cx="7.5" cy="11" r="1"/><circle cx="10" cy="7" r="1"/><circle cx="14.5" cy="7" r="1"/><circle cx="17" cy="11" r="1"/>',
};
const icon = (n, s = 16) => `<svg width="${s}" height="${s}" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true">${ICON[n]}</svg>`;

// ------------------------------------------------------------ состояние
let S = {};          // настройки (как в Settings)
let FILLERS = -1;    // сколько роликов в папке сдвг
let REDIRECT = "";
let LOG_N = 0;
let ACCOUNTS = [];
let LAST = { jobs: [], uploads: [] };
let FONTS = [];       // [{family, file}]
let SPEECH = true;    // установлен ли модуль распознавания речи
let MODELS = [];
let PRESETS = [];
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
  $(".modal").classList.remove("wide");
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
  if (["mon_strict", "mon_height"].includes(k)) v = Number(v);
  S[k] = v;
  if (k === "mon_mode" || k === "mon_upload" || k === "mon_layout") { renderMonHints(); if (LAST.monitor) renderMonitor(LAST.monitor); }
  scheduleSave();
  if (k === "main_format") updateRatio();
  if (k === "hook_style" && v === "outline" && (+S.hook_size || 0) < 80) { S.hook_size = 88; fillForm(); fillShowk(); }
  if (rerender) { renderSegs(); renderModeParams(); renderSide(); renderSchedule(); }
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
  const sh = el.dataset.k && $(`[data-showk="${el.dataset.k}"]`);
  if (sh) sh.textContent = showkText(el.dataset.k, S[el.dataset.k]);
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
function showkText(k, v) {
  if (k === "sub_box_opacity" || k === "cam_ratio") return v + "%";
  if (k === "sub_offset") return (v > 0 ? "+" : "") + v + "%";
  if (k === "stream_chat_delay") return v + " с";
  return String(v);
}
function fillShowk(root = document) {
  for (const el of $$("[data-showk]", root)) el.textContent = showkText(el.dataset.showk, S[el.dataset.showk]);
}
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
      best: `${parts}<span>лучших моментов по</span>${secs}<span>сек</span>`,
      stream: `${parts}<span>моментов стрима по</span>${secs}<span>сек</span>`,
    }[mode] || "";
    box.dataset.mode = mode;
    fillForm(box);
  }
  $("#ranges-box").hidden = mode !== "ranges";
  $("#stream-box").hidden = mode !== "stream";
  fillShowk($("#stream-box"));
  $("#ranges-x").textContent = secsLabel(S.seg_seconds);
}

// ------------------------------------------------------------ правая панель: кадр
const POS = { frame: "Строго по центру кадра", seam: "На стыке видео", top: "Сверху основного", center: "По центру основного", bottom: "Снизу основного" };
const FIT = { crop: "Обрезать края", blur: "Целиком + размытый фон", fit: "Целиком + чёрные полосы" };
const PRIV = { PUBLIC_TO_EVERYONE: "Всем", MUTUAL_FOLLOW_FRIENDS: "Друзьям", FOLLOWER_OF_CREATOR: "Подписчикам", SELF_ONLY: "Только мне" };
const YT_PRIV = { public: "Всем", unlisted: "По ссылке", private: "Только мне" };
let YT_REDIRECT = "";
const isYT = (a) => a && a.platform === "youtube";
const QUALITY = { 18: "максимальное", 20: "высокое", 23: "среднее", 26: "экономное" };
const PRESET = { ultrafast: "очень быстро", veryfast: "быстро", fast: "средне", medium: "медленно, файлы меньше" };

// доля высоты кадра (в %) под основное видео — так же, как считает монтаж (render.main_height)
const MAIN_FORMATS = { "16:9": 16 / 9, "4:3": 4 / 3, "1:1": 1, "4:5": 0.8 };
const FORMAT_LABEL = { ratio: "Доля экрана", source: "Как в видео", "16:9": "16:9", "4:3": "4:3", "1:1": "1:1", "4:5": "4:5" };
function mainPct() {
  const f = S.main_format || "ratio";
  if (f === "ratio") return Number(S.main_ratio) || 50;
  const W = Number(S.out_width) || 1080, H = Number(S.out_height) || 1920;
  const a = MAIN_FORMATS[f] || 16 / 9; // «как в видео»: в макете показываем обычное горизонтальное 16:9
  return Math.round(Math.max(20, Math.min(80, (W / a) / H * 100)));
}
const PIC = (body) => `<svg viewBox="0 0 36 64" width="30" height="54" aria-hidden="true"><rect x="1" y="1" width="34" height="62" rx="5" fill="none" stroke="currentColor" stroke-width="1.5" opacity=".5"/>${body}</svg>`;
const LAYOUTS = [
  ["cam", "Вебка + игра", "Вебка стримера сверху, геймплей снизу", PIC('<rect x="3" y="3" width="30" height="22" rx="3" fill="#FF7A59"/><rect x="3" y="27" width="30" height="34" rx="3" fill="#5B8CFF"/>')],
  ["camover", "Игра + окно вебки", "Геймплей на весь кадр, вебка в рамке поверх", PIC('<rect x="3" y="3" width="30" height="58" rx="3" fill="#5B8CFF"/><rect x="8" y="7" width="20" height="13" rx="2" fill="#FF7A59" stroke="#fff" stroke-width="1"/>')],
  ["filler", "Видео + залипалка", "Основное видео и сдвг-видео / залипалка", PIC('<rect x="3" y="3" width="30" height="29" rx="3" fill="#5B8CFF"/><rect x="3" y="34" width="30" height="27" rx="3" fill="#B26BFF" opacity=".75"/>')],
  ["full", "Только видео", "Одно видео на весь кадр (обрезка или размытый фон)", PIC('<rect x="3" y="3" width="30" height="58" rx="3" fill="#5B8CFF" opacity=".35"/><rect x="3" y="20" width="30" height="24" rx="2" fill="#5B8CFF"/>')],
];
function renderPhone() {
  const ph = $("#phone");
  const cam = S.layout === "cam";
  if (S.layout === "camover" || S.layout === "full") return renderPhoneSolo(ph);
  const ratio = cam ? 100 - (Number(S.cam_ratio) || 40) : mainPct();
  const filler = cam || !!S.filler_enabled;
  const mainFirst = cam ? false : S.main_position !== "bottom";
  const fitCls = S.main_fit === "crop" ? "" : S.main_fit;
  const inner = S.main_fit === "crop" ? "" : '<div class="inner"></div>';
  const mainZone = `<div class="zone main ${fitCls}" style="flex: ${filler ? ratio : 100} 1 0">${inner}<span>${cam ? "Геймплей" : "Основное видео"}</span></div>`;
  const fillZone = !filler ? "" : cam ? `<div class="zone cam" style="flex: ${100 - ratio} 1 0"><span>Вебка стримера</span></div>`
    : `<div class="zone filler" style="flex: ${100 - ratio} 1 0"><span>Сдвг-видео</span></div>`;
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
  const yFor = (pos, off = 0) => {
    let y;
    if (pos === "top") y = mainTop + mainH * 0.16;
    else if (pos === "bottom") y = mainTop + mainH * 0.84;
    else if (pos === "center") y = mainTop + mainH / 2;
    else if (pos === "seam") y = seam;
    else y = 50;
    return Math.max(5, Math.min(95, y + Number(off || 0)));
  };
  const k = 154 / 1080;
  let extra = "";
  if (S.sub_enabled) {
    const sample = ["ВОТ", "ТАК", "БУДУТ", "ВЫГЛЯДЕТЬ", "СУБТИТРЫ", "ПОД", "РЕЧЬ", "ВИДЕО"].slice(0, Math.max(1, Math.min(8, +S.sub_words || 3)));
    const words = sample.map((w, i) => {
      const t = S.sub_upper ? w : w.charAt(0) + w.slice(1).toLowerCase();
      return i === 1 && S.sub_hl ? `<span style="color:${esc(S.sub_hl_color)}">${esc(t)}</span>` : esc(t);
    }).join(" ");
    const size = Math.max(5, S.sub_size * k);
    const ol = Math.max(0.5, S.sub_outline * k);
    const boxCss = S.sub_box ? `background:${hexA(S.sub_box_color, S.sub_box_opacity)};padding:1px 3px;border-radius:2px;` :
      `-webkit-text-stroke:${ol}px ${esc(S.sub_outline_color)};paint-order:stroke fill;text-shadow:${S.sub_shadow * k}px ${S.sub_shadow * k}px 0 rgba(0,0,0,.6);`;
    extra += `<div class="cap" style="top:${yFor(S.sub_position, S.sub_offset)}%;font-family:'${esc(S.sub_font)}',sans-serif;font-size:${size}px;color:${esc(S.sub_color)};${boxCss}">${words}</div>`;
  }
  if (S.hook_enabled) {
    const src = S.ai_hook ? "ЭВЕЛОН С ВХ УГАРАЕТ|НАД СИМПЛОМ" : String(S.hook_text || "");
    const lines = src.split("|").map((t) => t.replace("{title}", "Название видео").replace("{part}", "1").replace("{total}", "5").trim()).filter(Boolean);
    if (S.hook_style === "outline") {
      const longest = Math.max(1, ...lines.slice(0, 3).map((t) => t.length));
      const sz = Math.max(4, Math.min(S.hook_size, 980 / (0.5 * longest)) * k);
      const html = lines.slice(0, 3).map((t, i) => `<div style="color:${esc(i ? S.hook_color2 : S.hook_color)}">${esc(t.toUpperCase())}</div>`).join("");
      extra += `<div class="hook outline" style="top:${yFor(S.hook_position)}%;font-family:'${esc(S.hook_font || S.sub_font)}',sans-serif;font-size:${sz}px;-webkit-text-stroke:${Math.max(1, sz * 0.26)}px #000">${html}</div>`;
    } else {
      extra += `<div class="hook" style="top:${yFor(S.hook_position)}%;font-family:'${esc(S.sub_font)}',sans-serif;font-size:${Math.max(5, S.hook_size * k)}px;color:${esc(S.hook_color)};background:${esc(S.hook_bg_color)}">${lines.map(esc).join("<br>")}</div>`;
    }
  }
  ph.innerHTML = (mainFirst ? mainZone + fillZone : fillZone + mainZone) + bns + extra;
  $("#frame-size").textContent = `${S.out_width} × ${S.out_height}`;
  $("#frame-facts").innerHTML = [
    ["Формат", cam ? `Вебка ${100 - ratio} / игра ${ratio}` : filler ? (S.main_format && S.main_format !== "ratio" ? `${FORMAT_LABEL[S.main_format]} · ${ratio} / ${100 - ratio}` : `${ratio} / ${100 - ratio}`) : "100% основное"],
    ["Вписать", FIT[S.main_fit] || ""],
    ["Основное", cam ? "Геймплей снизу" : filler ? (mainFirst ? "Сверху" : "Снизу") : "На весь кадр"],
    ["Баннеры", (S.banners || []).length ? `${S.banners.length} шт.` : "нет"],
  ].map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("");
}

// «игра + окно вебки» и «только видео»: одно видео на весь кадр
function renderPhoneSolo(ph) {
  const over = S.layout === "camover";
  const fitCls = S.main_fit === "crop" ? "" : S.main_fit;
  const inner = S.main_fit === "crop" ? "" : '<div class="inner"></div>';
  const w = Math.max(30, Math.min(80, +S.camover_size || 46));
  const box = over ? `<div class="zone cam over" style="width:${w}%;${S.camover_pos === "bottom" ? "bottom" : "top"}:6%"><span>Вебка</span></div>` : "";
  ph.innerHTML = `<div class="zone main ${fitCls}" style="flex:100 1 0">${inner}<span>${over ? "Геймплей" : "Основное видео"}</span></div>${box}`;
  $("#frame-size").textContent = `${S.out_width} × ${S.out_height}`;
  $("#frame-facts").innerHTML = [["Формат", over ? "Игра + окно вебки" : "Только видео"], ["Вписать", FIT[S.main_fit] || ""],
    ["Вебка", over ? `${w}% ширины, ${S.camover_pos === "bottom" ? "снизу" : "сверху"}` : "нет"], ["Баннеры", (S.banners || []).length ? `${S.banners.length} шт.` : "нет"]]
    .map(([k, v]) => `<div><div class="k">${k}</div><div class="v">${esc(v)}</div></div>`).join("");
}

function hexA(hex, opacity) {
  const h = String(hex || "#000000").replace("#", "");
  const n = parseInt(h.length === 6 ? h : "000000", 16);
  return `rgba(${(n >> 16) & 255},${(n >> 8) & 255},${n & 255},${Math.max(0, Math.min(100, +opacity || 0)) / 100})`;
}
function modeSummary() {
  const x = secsLabel(S.seg_seconds);
  return {
    length: `По ${x}`, parts: `${S.parts} равных частей`,
    both: `${S.parts} отрывков по ${x}${S.both_spread ? ", по всему видео" : ""}`,
    ranges: `Свои моменты${S.ranges_split ? `, дорезка по ${x}` : ""}`,
    best: `${S.parts} лучших моментов по ${x}`,
    stream: `Хайлайты стрима: ${S.parts} × ${x}`,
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
    ["subs", "Субтитры", !S.sub_enabled ? "Выключены" : !SPEECH ? "Нет модуля распознавания речи" :
      `${S.sub_font} · ${S.sub_words} сл. · модель ${S.sub_model}${S.sub_translate ? " · перевод на англ." : ""}`],
    ["texts", "Надписи", [S.hook_enabled ? (S.ai_hook ? "подпись от ИИ" : "заголовок") : "", (S.texts || []).length ? `${S.texts.length} своих` : ""].filter(Boolean).join(" · ") || "Нет надписей"],
    ["filler", "Раскладка", S.layout === "cam" ? `Вебка сверху ${S.cam_ratio}% · геймплей снизу` : S.layout === "camover" ? "Игра на весь кадр, вебка поверх"
      : S.layout === "full" ? "Только видео на весь кадр" : "Видео + сдвг: " + fillerTxt],
    ["banners", "Баннеры", (S.banners || []).length ? `${S.banners.length} шт. · ${bmode}` : "Нет баннеров"],
    ["publish", "Публикация", accOn ? `${[ACCOUNTS.filter((a) => a.enabled && !isYT(a)).length ? ACCOUNTS.filter((a) => a.enabled && !isYT(a)).length + " TikTok" : "", ACCOUNTS.filter((a) => a.enabled && isYT(a)).length ? ACCOUNTS.filter((a) => a.enabled && isYT(a)).length + " YouTube" : ""].filter(Boolean).join(" + ")} · ${S.tt_auto ? "авто" : "вручную"} · ${S.tt_distribution === "all" ? "во все" : "по очереди"} · ${S.tt_schedule === "slots" ? "в " + S.tt_slots : S.tt_schedule === "smart" ? `прогрев ${S.warm_start}→${S.warm_full} в день` : "пауза " + S.tt_interval + " мин"}` : "Аккаунты не подключены"],
    ["quality", "Качество", `${S.out_width}p · ${QUALITY[S.crf] || "CRF " + S.crf} · ${S.fps} кадров · до ${S.max_height}p с YouTube`],
    ["output", "Сохранение", `${shortPath(S.output_dir)} · одновременно ${S.parallel}`],
  ];
  $("#rows").innerHTML = rows.map(([id, k, v]) =>
    `<button class="row" data-drawer="${id}"><span><span class="row-k">${k}</span><span class="row-v">${esc(v)}</span></span><span class="row-a">${id === "publish" ? "Открыть" : "Изменить"}</span></button>`).join("");
  if ($("#lay-filler")) {
    const L = S.layout || "filler";
    $("#lay-filler").hidden = L !== "filler"; $("#lay-full").hidden = L !== "full";
    $("#lay-cam").hidden = !["cam", "camover"].includes(L);
    $("#lay-camh").hidden = L !== "cam"; $("#lay-camover").hidden = L !== "camover";
  }
  if ($("#ai-box")) { $("#ai-box").hidden = !S.ai_hook; renderAI(); }
  if ($("#hook-outline")) { $("#hook-outline").hidden = S.hook_style !== "outline"; $("#hook-box").hidden = S.hook_style === "outline"; }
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
  filler: ["Раскладка", () => `
    <div class="field"><span class="field-label">Формат ролика</span>
      <div class="fmt-cards">${LAYOUTS.map(([v, n, d, pic]) => `<button class="fmt-card" data-seg="layout" data-v="${v}" title="${esc(d)}"><i class="fmt-pic">${pic}</i><b>${n}</b><span>${d}</span></button>`).join("")}</div></div>
    <div id="lay-cam" class="lay" hidden>
      <div class="field"><span class="field-label">Где вебка на стриме</span>
        <div class="seg block small">${CAM_PRESETS.map(([n, r]) => `<button data-campreset="${r.join(",")}">${n}</button>`).join("")}</div>
        <label class="switch-row" style="margin-top:8px"><span>Искать вебку автоматически<br><span class="hint">в каждом видео по лицу и рамке; не нашёл — берётся область ниже</span></span><input type="checkbox" class="switch" data-k="cam_auto"></label>
        <button class="btn ghost wide" id="btn-cam-pick" style="margin-top:8px">${icon("cam", 14)} Выделить вебку на кадре из видео…</button>
        <span class="hint" id="cam-hint"></span></div>
      <div class="field" id="lay-camh"><span class="field-label">Высота вебки</span><div class="range-row"><input type="range" min="25" max="55" data-k="cam_ratio" data-live aria-label="Высота вебки"><b data-showk="cam_ratio"></b></div></div>
      <div id="lay-camover" hidden>
        <div class="field"><span class="field-label">Ширина окна вебки, %</span><div class="range-row"><input type="range" min="30" max="80" data-k="camover_size" data-live aria-label="Ширина окна вебки"><b data-showk="camover_size"></b></div></div>
        <div class="field"><span class="field-label">Где окно вебки</span><div class="seg block small"><button data-seg="camover_pos" data-v="top">Сверху</button><button data-seg="camover_pos" data-v="bottom">Снизу</button></div></div>
      </div>
      <div class="field"><span class="field-label">Как вписать геймплей</span>
        <div class="seg block small"><button data-seg="main_fit" data-v="crop">Обрезать</button><button data-seg="main_fit" data-v="blur">Размытый фон</button><button data-seg="main_fit" data-v="fit">Полосы</button></div></div>
      <p class="note">Сверху — вебка стримера крупно, снизу — игра. Подпись удобно ставить на стык (Надписи → Где → Стык). Для слежки за стримерами вебку можно задать каждому отдельно — кнопка с камерой у стримера.</p>
    </div>
    <div id="lay-full" class="lay" hidden>
      <div class="field"><span class="field-label">Как вписать видео в вертикальный кадр</span>
        <div class="seg block small"><button data-seg="main_fit" data-v="crop">Обрезать края</button><button data-seg="main_fit" data-v="blur">Размытый фон</button><button data-seg="main_fit" data-v="fit">Полосы</button></div></div>
      <p class="note">Только основное видео на весь кадр, без вебки и залипалки. Для горизонтального видео лучше «Размытый фон» — видно всё, а сверху и снизу размытая копия.</p>
    </div>
    <div id="lay-filler" class="lay">
    <label class="switch-row"><span>Добавлять сдвг-видео</span><input type="checkbox" class="switch" data-k="filler_enabled" data-live></label>
    <div class="field"><label class="field-label" for="d-fdir">Папка с роликами</label>
      <div class="pick"><input id="d-fdir" data-k="filler_dir" spellcheck="false"><button class="btn ghost small" data-pick="filler_dir">Обзор</button><button class="btn ghost small" data-open="filler_dir">Открыть</button></div>
      <span class="hint" id="filler-count"></span></div>
    <div class="field"><span class="field-label">Основное видео</span>
      <div class="seg block small"><button data-seg="main_position" data-v="top">Сверху</button><button data-seg="main_position" data-v="bottom">Снизу</button></div></div>
    <div class="field"><span class="field-label">Формат основного видео</span>
      <div class="seg block small fmt-seg"><button data-seg="main_format" data-v="ratio">Доля экрана</button><button data-seg="main_format" data-v="source">Как в видео</button><button data-seg="main_format" data-v="16:9">16:9</button><button data-seg="main_format" data-v="4:3">4:3</button><button data-seg="main_format" data-v="1:1">1:1</button><button data-seg="main_format" data-v="4:5">4:5</button></div>
      <span class="hint" id="fmt-hint"></span></div>
    <div class="field" id="ratio-field"><span class="field-label">Доля экрана под основное</span>
      <div class="range-row"><input type="range" min="30" max="70" step="1" data-k="main_ratio" data-live aria-label="Доля экрана"><b id="ratio-v"></b></div></div>
    <div class="field"><span class="field-label">Как вписать основное видео</span>
      <div class="seg block small"><button data-seg="main_fit" data-v="crop">Обрезать</button><button data-seg="main_fit" data-v="blur">Размытый фон</button><button data-seg="main_fit" data-v="fit">Полосы</button></div></div>
    <p class="note">Ролики берутся из папки случайно, подряд не повторяются, со случайного места и без звука. Короткие зацикливаются. Подпапки тоже читаются.</p>
    </div>`],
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
    <div class="field"><label class="field-label" for="d-mh">Качество скачивания с YouTube</label><select id="d-mh" data-k="max_height" data-num><option value="720">720p</option><option value="1080">1080p</option><option value="1440">1440p</option><option value="2160">4K</option></select></div>
    <label class="switch-row"><span>Проверять готовые ролики (звук, длина, чёрный экран, тишина)</span><input type="checkbox" class="switch" data-k="qc_enabled"></label>
    <p class="note">Перед публикацией в TikTok ролик проверяется всегда: размер, видео, длина для аккаунта.</p>`],
  subs: ["Субтитры", () => `
    <label class="switch-row"><span>Субтитры по речи</span><input type="checkbox" class="switch" data-k="sub_enabled" data-live></label>
    ${SPEECH ? "" : `<div class="sub-warn">Модуль распознавания речи не установлен. Скачайте свежий SlopMaker.exe или запустите через «Запустить.bat».</div>`}
    <div class="grid2">
      <div class="field"><label class="field-label" for="d-model">Распознавание</label><select id="d-model" data-k="sub_model">${MODELS.map(([k, v]) => `<option value="${k}">${k} — ${esc(v)}</option>`).join("")}</select></div>
      <div class="field"><label class="field-label" for="d-lang">Язык речи</label><select id="d-lang" data-k="sub_lang">${[["auto", "Определить сам"], ["ru", "Русский"], ["en", "Английский"], ["uk", "Украинский"], ["kk", "Казахский"], ["de", "Немецкий"], ["es", "Испанский"], ["fr", "Французский"], ["tr", "Турецкий"]].map(([k, v]) => `<option value="${k}">${v}</option>`).join("")}</select></div>
    </div>
    <label class="check"><input type="checkbox" data-k="sub_translate"><span>Перевести субтитры на английский</span></label>
    <div class="field"><span class="field-label">Шрифт</span>
      <div class="pick"><select data-k="sub_font" data-live style="flex:1">${FONTS.map((f) => `<option value="${esc(f.family)}" style="font-family:'${esc(f.family)}'">${esc(f.family)}</option>`).join("")}</select><button class="btn ghost small" id="btn-add-font">+ Свой</button></div></div>
    <div class="field"><span class="field-label">Размер</span><div class="range-row"><input type="range" min="36" max="150" data-k="sub_size" data-live aria-label="Размер"><b data-showk="sub_size"></b></div></div>
    <div class="field"><span class="field-label">Слов в строке</span><div class="range-row"><input type="range" min="1" max="6" data-k="sub_words" data-live aria-label="Слов в строке"><b data-showk="sub_words"></b></div></div>
    <div class="colors">
      <div class="field"><span class="field-label">Текст</span><input type="color" class="color" data-k="sub_color" data-live></div>
      <div class="field"><span class="field-label">Текущее слово</span><input type="color" class="color" data-k="sub_hl_color" data-live></div>
      <div class="field"><span class="field-label">Обводка</span><input type="color" class="color" data-k="sub_outline_color" data-live></div>
      <div class="field"><span class="field-label">Плашка</span><input type="color" class="color" data-k="sub_box_color" data-live></div>
    </div>
    <label class="check"><input type="checkbox" data-k="sub_hl" data-live><span>Подсвечивать слово, которое сейчас звучит</span></label>
    <label class="check"><input type="checkbox" data-k="sub_upper" data-live><span>ЗАГЛАВНЫМИ БУКВАМИ</span></label>
    <label class="check"><input type="checkbox" data-k="sub_box" data-live><span>Плашка под текстом вместо обводки</span></label>
    <div class="grid2">
      <div class="field"><span class="field-label">Толщина обводки</span><div class="range-row"><input type="range" min="0" max="16" data-k="sub_outline" data-live aria-label="Обводка"><b data-showk="sub_outline"></b></div></div>
      <div class="field"><span class="field-label">Плашка, непрозрачность</span><div class="range-row"><input type="range" min="10" max="100" step="5" data-k="sub_box_opacity" data-live aria-label="Плашка"><b data-showk="sub_box_opacity"></b></div></div>
    </div>
    <div class="field"><span class="field-label">Где</span>
      <div class="seg block small"><button data-seg="sub_position" data-v="top">Верх</button><button data-seg="sub_position" data-v="center">Центр</button><button data-seg="sub_position" data-v="seam">Стык</button><button data-seg="sub_position" data-v="bottom">Низ</button><button data-seg="sub_position" data-v="frame">Кадр</button></div></div>
    <div class="field"><span class="field-label">Сдвиг вверх / вниз</span><div class="range-row"><input type="range" min="-30" max="30" data-k="sub_offset" data-live aria-label="Сдвиг"><b data-showk="sub_offset"></b></div></div>
    <div class="field"><span class="field-label">Появление</span>
      <div class="seg block small"><button data-seg="sub_anim" data-v="pop">Прыжок</button><button data-seg="sub_anim" data-v="fade">Плавно</button><button data-seg="sub_anim" data-v="none">Сразу</button></div></div>
    <label class="check"><input type="checkbox" data-k="sub_hide_on_banner"><span>Прятать субтитры, пока идёт реклама</span></label>
    <p class="note">Речь распознаётся на этом компьютере, без интернета. Модель скачивается один раз. «small» хорошо понимает русский; первая нарезка видео длиной в час может занять 10–20 минут, повторная — мгновенно.</p>`],
  texts: ["Надписи", () => `
    <label class="switch-row"><span>Заголовок / подпись ролика</span><input type="checkbox" class="switch" data-k="hook_enabled" data-live></label>
    <div class="field"><span class="field-label">Стиль</span>
      <div class="seg block small"><button data-seg="hook_style" data-v="outline">Белый + жёлтый, обводка</button><button data-seg="hook_style" data-v="box">На плашке</button></div></div>
    <label class="switch-row"><span>Придумывать подпись ИИ<br><span class="hint">по речи, чату и названию стрима: «ЭВЕЛОН С ВХ УГАРАЕТ / НАД СИМПЛОМ»</span></span><input type="checkbox" class="switch" data-k="ai_hook" data-live></label>
    <div id="ai-box" class="ai-box" hidden>
      <div class="field"><span class="field-label">Какой ИИ</span>
        <select data-k="ai_provider" data-live aria-label="Какой ИИ">${Object.entries(AI_PROV).map(([k, p]) => `<option value="${k}">${p.name}${p.tag ? " — " + p.tag : ""}</option>`).join("")}</select>
        <span class="hint" id="ai-about"></span></div>
      <div class="grid2">
        <div class="field" id="ai-key-f"><label class="field-label" for="d-aikey">Ключ</label><input id="d-aikey" type="password" data-aikey spellcheck="false" autocomplete="off"></div>
        <div class="field"><label class="field-label" for="d-aimodel">Модель</label><input id="d-aimodel" data-aimodel spellcheck="false" list="ai-models"><datalist id="ai-models"></datalist></div>
      </div>
      <div class="pick"><button class="btn ghost small" id="btn-ai-test">Проверить</button><span class="hint" id="ai-test-res"></span></div>
      <div class="grid2">
        <div class="field"><label class="field-label" for="d-ainame">Как звать стримера</label><input id="d-ainame" data-k="ai_name" spellcheck="false" placeholder="Эвелон"></div>
        <div class="field"><label class="field-label" for="d-aihint">Пожелания</label><input id="d-aihint" data-k="ai_hint" spellcheck="false" placeholder="больше иронии"></div>
      </div>
      <span class="hint">Имя можно не писать — у стримеров со слежки оно берётся из списка, у ссылок — из канала.</span>
    </div>
    <div class="field"><label class="field-label" for="d-hook">Текст (если ИИ выключен)</label><input id="d-hook" data-k="hook_text" data-live spellcheck="false">
      <span class="hint">{title} — название видео · {part} — номер части · {total} — всего частей · <b>|</b> — новая строка (вторая — жёлтая)</span></div>
    <div class="grid2">
      <div class="field"><label class="field-label" for="d-hookd">Сколько секунд (0 — весь ролик)</label><input id="d-hookd" class="num" style="width:100%" data-k="hook_duration"></div>
      <div class="field"><span class="field-label">Размер</span><div class="range-row"><input type="range" min="30" max="120" data-k="hook_size" data-live aria-label="Размер заголовка"><b data-showk="hook_size"></b></div></div>
    </div>
    <div id="hook-outline" class="field"><span class="field-label">Шрифт подписи</span>
      <select data-k="hook_font" data-live>${FONTS.map((f) => `<option value="${esc(f.family)}" style="font-family:'${esc(f.family)}'">${esc(f.family)}</option>`).join("")}</select></div>
    <div class="colors">
      <div class="field"><span class="field-label">Текст</span><input type="color" class="color" data-k="hook_color" data-live></div>
      <div class="field"><span class="field-label">2-я строка</span><input type="color" class="color" data-k="hook_color2" data-live></div>
      <div class="field" id="hook-box"><span class="field-label">Плашка</span><input type="color" class="color" data-k="hook_bg_color" data-live></div>
    </div>
    <div class="field"><span class="field-label">Где</span>
      <div class="seg block small"><button data-seg="hook_position" data-v="top">Верх</button><button data-seg="hook_position" data-v="center">Центр</button><button data-seg="hook_position" data-v="seam">Стык</button><button data-seg="hook_position" data-v="bottom">Низ</button></div></div>
    <div class="field"><span class="field-label">Свои надписи</span></div>
    <div id="text-list" style="display:flex;flex-direction:column;gap:10px"></div>
    <button class="btn accent wide" id="btn-add-text">+ Добавить надпись</button>
    <p class="note">Например, «Подпишись!» на 80% ролика или «Часть {part}» в начале. Время можно писать в секундах, мм:сс или процентах. Шрифт — как у субтитров.</p>`],
  output: ["Сохранение", () => `
    <div class="field"><label class="field-label" for="d-out">Куда сохранять ролики</label>
      <div class="pick"><input id="d-out" data-k="output_dir" spellcheck="false"><button class="btn ghost small" data-pick="output_dir">Обзор</button><button class="btn ghost small" data-open="output_dir">Открыть</button></div></div>
    <div class="field inline"><label class="field-label" for="d-par">Сколько видео обрабатывать одновременно</label><input id="d-par" class="num" data-k="parallel"></div>
    <label class="switch-row"><span>Хранить скачанные оригиналы (папка «_исходники»)</span><input type="checkbox" class="switch" data-k="keep_source"></label>
    <p class="note">Для каждого видео создаётся своя папка: «Название / Название - часть 01.mp4». 2–3 видео одновременно обычно оптимально.</p>`],
};
const AI_PROV = {
  gemini: { name: "Gemini", tag: "бесплатно", model: "gemini-2.5-flash", ph: "AIza…", models: ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro"],
    about: "Бесплатно с лимитом в день. Ключ: aistudio.google.com → Get API key. Из России — только через VPN." },
  deepseek: { name: "DeepSeek", tag: "копейки", model: "deepseek-chat", ph: "sk-…", models: ["deepseek-chat"],
    about: "Почти даром (тысяча подписей — центы), нужно пополнить баланс. Работает из России. Ключ: platform.deepseek.com → API keys." },
  openrouter: { name: "OpenRouter", tag: "есть бесплатные", model: "", ph: "sk-or-…", models: [],
    about: "Есть бесплатные модели (:free) с дневным лимитом. Модель можно не писать — возьмётся бесплатная. Ключ: openrouter.ai → Keys." },
  claude: { name: "Claude", tag: "платно", model: "claude-opus-5-5", ph: "sk-ant-…", models: ["claude-opus-5-5", "claude-sonnet-5-5", "claude-haiku-5-5"],
    about: "Платно: Opus — около цента за подпись, Haiku — в 50 раз дешевле. Ключ: console.anthropic.com → API Keys." },
  ollama: { name: "Ollama", tag: "бесплатно, на компьютере", model: "qwen2.5:7b", ph: "", models: ["qwen2.5:7b", "qwen2.5:14b", "llama3.1:8b", "gemma2:9b"], nokey: true,
    about: "Бесплатно и без интернета, на этом компьютере. Установите Ollama с ollama.com и выполните «ollama pull qwen2.5:7b». Маленькие модели пишут попроще." },
};
function renderAI() {
  const pv = AI_PROV[S.ai_provider] ? S.ai_provider : "gemini";
  const P = AI_PROV[pv];
  if (!$("#ai-about")) return;
  $("#ai-about").textContent = P.about;
  $("#ai-key-f").hidden = !!P.nokey;
  const k = $("#d-aikey"), m = $("#d-aimodel");
  k.placeholder = P.ph;
  m.placeholder = P.model || "бесплатная сама";
  if (document.activeElement !== k) k.value = (S.ai_keys || {})[pv] || (pv === "claude" ? S.ai_key || "" : "");
  if (document.activeElement !== m) m.value = (S.ai_models || {})[pv] || "";
  $("#ai-models").innerHTML = P.models.map((x) => `<option value="${esc(x)}">`).join("");
}
document.addEventListener("input", (e) => {
  const k = e.target.closest("[data-aikey]"), m = e.target.closest("[data-aimodel]");
  if (!k && !m) return;
  const pv = S.ai_provider;
  if (k) S.ai_keys = { ...(S.ai_keys || {}), [pv]: k.value.trim() };
  if (m) S.ai_models = { ...(S.ai_models || {}), [pv]: m.value.trim() };
  scheduleSave();
});
document.addEventListener("click", async (e) => {
  if (!e.target.closest("#btn-ai-test")) return;
  const res = $("#ai-test-res");
  res.textContent = "Спрашиваю ИИ…"; res.classList.remove("bad");
  await flushSave();
  const r = await api("ai_test");
  res.textContent = r.ok ? "Работает: " + r.text : r.error;
  res.classList.toggle("bad", !r.ok);
});
const CAM_PRESETS = [["Слева вверху", [0, 0, 0.26, 0.34]], ["Справа вверху", [0.74, 0, 0.26, 0.34]], ["Слева внизу", [0, 0.66, 0.26, 0.34]], ["Справа внизу", [0.74, 0.66, 0.26, 0.34]]];
function sameRect(a, b) { return a && b && a.length === 4 && a.every((v, i) => Math.abs(v - b[i]) < 0.002); }
function camHint() {
  const h = $("#cam-hint");
  if (!h) return;
  let r = (Array.isArray(S.cam_rect) ? S.cam_rect : []).map(Number);
  if (r.length !== 4 || r.some((v) => !isFinite(v))) r = CAM_PRESETS[0][1];
  const p = CAM_PRESETS.find(([, x]) => sameRect(x, r));
  h.textContent = p ? `Сейчас: ${p[0].toLowerCase()}` : `Своя область: ${Math.round(r[2] * 100)}% × ${Math.round(r[3] * 100)}% кадра`;
  for (const b of $$("[data-campreset]")) b.classList.toggle("on", sameRect(b.dataset.campreset.split(",").map(Number), r));
}
// превью ролика в окне выбора: вебка сверху (как в монтаже — обрезка по центру), игра снизу
function camPreview(cv, img, r, camPct) {
  const W = cv.width, H = cv.height, ch = Math.round(H * camPct / 100);
  const g = cv.getContext("2d");
  const iw = img.naturalWidth, ih = img.naturalHeight;
  const fill = (sx, sy, sw, sh, dy, dh) => {
    const k = Math.max(W / sw, dh / sh), cw = W / k, chh = dh / k;
    g.drawImage(img, sx + (sw - cw) / 2, sy + (sh - chh) / 2, cw, chh, 0, dy, W, dh);
  };
  g.fillStyle = "#000"; g.fillRect(0, 0, W, H);
  fill(r[0] * iw, r[1] * ih, r[2] * iw, r[3] * ih, 0, ch);
  fill(0, 0, iw, ih, ch, H - ch);
}
async function camModal(sid = null) {
  const st = sid == null ? null : (LAST.monitor.streamers || []).find((x) => x.id === sid) || {};
  toast("Беру кадр…");
  const r = await api("cam_frame", sid);
  if (!r.ok) { if (r.error) toast(r.error, true); else $("#toast").hidden = true; return; }
  $("#toast").hidden = true;
  let rect = [...((st ? st.cam : S.cam_rect) || S.cam_rect || CAM_PRESETS[0][1])];
  const pct = Number(S.cam_ratio) || 40;
  modal(st ? `Где вебка у ${st.name}` : "Где вебка на стриме", `
    <div class="cam-wrap">
      <div class="cam-pick" id="cam-pick"><img id="cam-img" src="${r.img}" alt="Кадр стрима" draggable="false"><div class="cam-rect" id="cam-rect"><i></i></div></div>
      <canvas id="cam-prev" width="135" height="240" aria-label="Как будет выглядеть ролик"></canvas>
    </div>
    <div class="cam-auto-row"><button class="btn ghost small" id="cam-find">${icon("cam", 14)} Найти вебку автоматически</button><span class="hint" id="cam-find-res"></span></div>
    <div class="seg block small">${CAM_PRESETS.map(([n, x]) => `<button data-camset="${x.join(",")}">${n}</button>`).join("")}</div>
    <p class="note">Обведите мышью лицо стримера вместе с рамкой вебки. Рамку можно двигать, а за правый нижний угол — менять размер. Справа — как получится ролик.</p>`,
    [{ text: "Отмена" },
      ...(st && st.cam ? [{ text: "Как в общих настройках", on: () => api("mon_cam", sid, null).then(poll) }] : []),
      { text: "Сохранить", cls: "accent", on: () => {
        const v = rect.map((x) => Math.round(x * 10000) / 10000);
        if (st) { api("mon_cam", sid, v).then(poll); toast("Область вебки сохранена"); }
        else {
          const wasAuto = S.cam_auto;
          S.cam_rect = v; S.cam_auto = false; flushSave(); camHint(); fillForm();
          toast(wasAuto ? "Область сохранена. Автопоиск выключен — во всех видео будет эта область" : "Область вебки сохранена");
        }
      } }]);
  $(".modal").classList.add("wide");
  const box = $("#cam-pick"), el = $("#cam-rect"), img = $("#cam-img"), cv = $("#cam-prev");
  const draw = () => {
    el.style.left = rect[0] * 100 + "%"; el.style.top = rect[1] * 100 + "%";
    el.style.width = rect[2] * 100 + "%"; el.style.height = rect[3] * 100 + "%";
    if (img.complete && img.naturalWidth) camPreview(cv, img, rect, pct);
    for (const b of $$("[data-camset]")) b.classList.toggle("on", sameRect(b.dataset.camset.split(",").map(Number), rect));
  };
  img.onload = draw;
  draw();
  for (const b of $$("[data-camset]")) b.onclick = () => { rect = b.dataset.camset.split(",").map(Number); draw(); };
  // автопоиск: по кнопке, а сразу — если вебка ещё не задана вручную
  const find = async () => {
    const out = $("#cam-find-res");
    if (!r.src) { out.textContent = "Автопоиск работает по видео — выберите файл"; return; }
    out.textContent = "Ищу лицо и рамку вебки…";
    const f = await api("cam_find", r.src);
    if (!$("#cam-find-res")) return;
    if (f.full) { out.textContent = "Стример на весь кадр — отдельной вебки нет, лучше формат «Только видео»"; return; }
    if (!f.rect) { out.textContent = f.error || "Не нашёл — выделите вручную"; out.classList.add("bad"); return; }
    rect = f.rect.slice(); draw();
    out.classList.remove("bad");
    out.textContent = `Нашёл ✓ — проверьте рамку и нажмите «Сохранить»${f.edges < 2 ? " (рамка вебки нечёткая, область взята вокруг лица)" : ""}`;
  };
  $("#cam-find").onclick = find;
  if (st ? !st.cam || st.camAuto : true) find();
  const clamp = (v, a, b) => Math.max(a, Math.min(b, v));
  let drag = null;
  box.onpointerdown = (e) => {
    e.preventDefault();
    const bb = box.getBoundingClientRect();
    const px = (e.clientX - bb.left) / bb.width, py = (e.clientY - bb.top) / bb.height;
    const [x, y, w, h] = rect;
    const inside = px >= x && px <= x + w && py >= y && py <= y + h;
    const corner = Math.abs(px - (x + w)) < 0.03 && Math.abs(py - (y + h)) < 0.05;
    drag = { mode: corner ? "size" : inside ? "move" : "new", px, py, r0: [...rect], bb };
    box.setPointerCapture(e.pointerId);
  };
  box.onpointermove = (e) => {
    if (!drag) return;
    const { bb, r0 } = drag;
    const px = clamp((e.clientX - bb.left) / bb.width, 0, 1), py = clamp((e.clientY - bb.top) / bb.height, 0, 1);
    if (drag.mode === "move") {
      rect = [clamp(r0[0] + px - drag.px, 0, 1 - r0[2]), clamp(r0[1] + py - drag.py, 0, 1 - r0[3]), r0[2], r0[3]];
    } else if (drag.mode === "size") {
      rect = [r0[0], r0[1], clamp(px - r0[0], 0.05, 1 - r0[0]), clamp(py - r0[1], 0.05, 1 - r0[1])];
    } else {
      const x0 = Math.min(px, drag.px), y0 = Math.min(py, drag.py);
      rect = [x0, y0, Math.max(0.05, Math.abs(px - drag.px)), Math.max(0.05, Math.abs(py - drag.py))];
      rect[0] = Math.min(rect[0], 1 - rect[2]); rect[1] = Math.min(rect[1], 1 - rect[3]);
    }
    draw();
  };
  box.onpointerup = box.onpointercancel = () => { drag = null; };
}
document.addEventListener("click", (e) => {
  const p = e.target.closest("[data-campreset]");
  if (p) { S.cam_rect = p.dataset.campreset.split(",").map(Number); flushSave(); camHint(); renderSide(); return; }
  if (e.target.closest("#btn-cam-pick")) camModal(null);
});
let openDrawerId = null;
function openDrawer(id) {
  if (id === "publish") { showPage("publish"); return; }
  const d = DRAWERS[id];
  if (!d) return;
  openDrawerId = id;
  $("#drawer-title").textContent = d[0];
  $("#drawer-body").innerHTML = d[1]();
  // панель открывается под макетом кадра, чтобы превью было видно во время настройки
  const sb = $(".side-body");
  sb.scrollTop = 0;
  const fw = $(".frame-wrap");
  $("#drawer").style.top = (fw.offsetTop + fw.offsetHeight + 12) + "px";
  $("#drawer").hidden = false;
  fillForm($("#drawer-body"));
  renderSegs();
  if (id === "quality") $("#d-res").value = `${S.out_width}x${S.out_height}`;
  if (id === "banners") renderBanners();
  if (id === "filler") updateRatio();
  if (id === "texts") renderTexts();
  fillShowk($("#drawer-body"));
  camHint();
  renderSide();
}
function closeDrawer() { $("#drawer").hidden = true; openDrawerId = null; }
function updateRatio() {
  const r = $("#ratio-v"); if (r) r.textContent = `${S.main_ratio} / ${100 - S.main_ratio}`;
  const f = S.main_format || "ratio";
  const rf = $("#ratio-field"); if (rf) rf.hidden = f !== "ratio";
  const h = $("#fmt-hint");
  if (h) h.textContent = f === "ratio"
    ? "Высоту задаёте сами. Если видео шире этой части, края обрежутся (или выберите «Размытый фон» / «Полосы» ниже)."
    : f === "source"
      ? "Высота подстраивается под каждое видео: горизонтальное 16:9 встанет целиком, без обрезки и без полос. Остальное место — сдвг-видео."
      : `Верх всегда ${f}. Видео с другими пропорциями впишется по правилу ниже.`;
}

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
        ${!b.audio || b.pause ? "" : `
        <label class="switch-row"><span>Приглушать звук основного видео</span><input type="checkbox" class="switch" data-bk="duck" ${b.duck ? "checked" : ""}></label>
        ${!b.duck ? "" : `<div class="range-row"><input type="range" min="0" max="100" step="5" data-bk="duck_level" value="${esc(b.duck_level)}" aria-label="Громкость основного видео"><b data-show="duck_level">${esc(b.duck_level)}%</b></div>`}`}
        ${m.info && m.info.isVideo && !m.info.hasAudio ? `<span class="hint">В этом видео нет звука.</span>` : ""}
      </div>
      <div class="bsec">
        <span class="field-label">Скорость баннера</span>
        <label class="switch-row"><span>Подогнать под «Секунд» — весь баннер успеет проиграться</span><input type="checkbox" class="switch" data-bk="speed_fit" ${b.speed_fit ? "checked" : ""}></label>
        ${b.speed_fit ? `<span class="hint" data-show="speedhint">${speedHint(b, m)}</span>` : `
        <div class="range-row"><input type="range" min="0.25" max="4" step="0.05" data-bk="speed" value="${esc(b.speed || 1)}" aria-label="Скорость баннера"><b data-show="speed">${fmtSpeed(b.speed || 1)}</b></div>
        <div class="seg small block">${[0.5, 1, 1.25, 1.5, 2, 3].map((v) => `<button data-bact="speed" data-v="${v}" class="${Math.abs((b.speed || 1) - v) < 1e-3 ? "on" : ""}">${fmtSpeed(v)}</button>`).join("")}</div>
        <span class="hint" data-show="speedhint">${speedHint(b, m)}</span>`}
      </div>`;
    return `<div class="bcard" data-bi="${i}">
      <div class="bcard-head"><span class="chip">${vid ? "Видео" : "Картинка"}</span><span class="bcard-name" title="${esc(b.path)}">${esc(name)}</span>
        <button class="btn ghost small" data-bact="file">Файл</button>
        <button class="icon-btn" data-bact="dup" aria-label="Копия" title="Копия на следующий таймкод">${icon("film")}</button>
        <button class="icon-btn" data-bact="del" aria-label="Удалить">${icon("trash")}</button></div>
      <div class="grid2">
        <div class="field"><span class="field-label">Показать с (сек, мм:сс или %)</span><input class="time" style="width:100%" data-bk="start" value="${esc(b.start_pct >= 0 && typeof b.start === "number" ? b.start_pct + "%" : typeof b.start === "number" ? fmtTime(b.start) : b.start)}"></div>
        <div class="field"><span class="field-label">Секунд${vid && m.info && m.info.duration ? ` · видео ${Math.round(m.info.duration)} с` : ""}</span><input class="num" style="width:100%" data-bk="duration" value="${esc(b.duration)}"></div>
      </div>
      <div class="field"><span class="field-label">Где</span><select data-bk="position">${Object.entries(POS).map(([k, v]) => `<option value="${k}"${b.position === k ? " selected" : ""}>${v}</option>`).join("")}</select></div>
      <div class="field"><span class="field-label">Ширина</span><div class="range-row"><input type="range" min="10" max="100" data-bk="width_pct" value="${esc(b.width_pct)}"><b data-show="width_pct">${esc(b.width_pct)}%</b></div></div>
      <div class="field"><span class="field-label">Группа ротации (необязательно)</span><input data-bk="group" value="${esc(b.group || "")}" placeholder="например: впн" spellcheck="false">
        <span class="hint">Баннеры одной группы чередуются: в 1-й ролик первый, во 2-й второй… Удобно для разных рекламодателей и промокодов.</span></div>
      <div class="bsec">
        <span class="field-label">Пока идёт баннер, основное видео</span>
        <div class="seg small block"><button data-bact="pause" data-v="0" class="${b.pause ? "" : "on"}">Играет дальше</button><button data-bact="pause" data-v="1" class="${b.pause ? "on" : ""}">Пауза (стоп-кадр)</button></div>
        ${b.pause ? `<span class="hint">Видео замрёт на время баннера и продолжится с того же места, ничего не пропадёт. Ролик станет длиннее на ${esc(b.duration)} с, звук видео в паузе выключен.</span>` : ""}
        <div class="field"><span class="field-label">Затемнить видео под баннером</span>
          <div class="range-row"><input type="range" min="0" max="90" step="5" data-bk="dim" value="${esc(b.dim || 0)}" aria-label="Затемнение"><b data-show="dim">${b.dim ? esc(b.dim) + "%" : "нет"}</b></div></div>
        <label class="switch-row"><span>Размыть видео под баннером</span><input type="checkbox" class="switch" data-bk="blur" ${b.blur ? "checked" : ""}></label>
      </div>
      ${video}
    </div>`;
  }).join("") || `<div class="empty small">Баннеров нет. Добавьте рекламное видео на зелёном фоне или картинку и укажите, когда показывать.</div>`;
  (S.banners || []).forEach((b, i) => { if (b.chroma && isVideoPath(b.path)) schedulePreview(i); });
}
const BOOL_BK = new Set(["chroma", "audio", "duck", "blur", "speed_fit"]);
const NUM_BK = new Set(["width_pct", "similarity", "blend", "duck_level", "dim", "speed"]);
const fmtSpeed = (v) => `${String(+Number(v).toFixed(2)).replace(".", ",")}×`;
function speedHint(b, m) {
  const d = m && m.info && m.info.duration;
  const show = Number(b.duration) || 0;
  if (b.speed_fit) {
    if (!d || !show) return "Скорость подберётся сама при монтаже.";
    const sp = Math.max(0.25, Math.min(4, d / show));
    return `Скорость ${fmtSpeed(sp)}: видео ${Math.round(d * 10) / 10} с уложится в ${show} с.` + (d / show > 4 ? " Больше 4× нельзя — конец обрежется." : d / show < 0.25 ? " Меньше 0,25× нельзя — баннер закончится раньше." : "");
  }
  if (!d) return "";
  const sp = Number(b.speed) || 1;
  const full = d / sp;
  return `Весь баннер на ${fmtSpeed(sp)} длится ${Math.round(full * 10) / 10} с` + (full > show + 0.05 ? `, а показ — ${show} с: конец обрежется.` : ".");
}
document.addEventListener("input", (e) => {
  const el = e.target.closest("[data-bk]");
  if (!el || el.tagName === "SELECT") return;
  const card = el.closest("[data-bi]");
  const i = Number(card.dataset.bi), k = el.dataset.bk, b = S.banners[i];
  if (BOOL_BK.has(k)) { b[k] = el.checked; scheduleSave(); renderBanners(); renderPhone(); return; }
  b[k] = NUM_BK.has(k) ? Number(el.value) : el.value;
  const show = $(`[data-show="${k}"]`, card);
  if (show) show.textContent = k === "similarity" || k === "blend" ? Math.round(b[k] * 100) : k === "speed" ? fmtSpeed(b[k]) : k === "dim" && !b[k] ? "нет" : b[k] + "%";
  if (k === "speed" || k === "duration") {
    const h = $('[data-show="speedhint"]', card); if (h) h.textContent = speedHint(b, metaFor(b));
    for (const x of $$('[data-bact="speed"]', card)) x.classList.toggle("on", Math.abs(Number(x.dataset.v) - b.speed) < 1e-3);
  }
  if (k === "key_color") { const a = $('[data-bact="auto"]', card); if (a) { a.textContent = "Авто"; a.classList.remove("on"); } }
  if (["similarity", "blend", "key_color"].includes(k)) schedulePreview(i);
  scheduleSave(); renderPhone();
});
document.addEventListener("change", (e) => {
  const el = e.target.closest("select[data-bk]");
  if (!el) return;
  S.banners[Number(el.closest("[data-bi]").dataset.bi)][el.dataset.bk] = el.value;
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
  if (a.dataset.bact === "speed") b.speed = Number(a.dataset.v);
  if (a.dataset.bact === "pause") b.pause = a.dataset.v === "1";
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
  if (j.key === "done" && j.outDir) a.push(["open", "folder", "Открыть папку"]);
  if (j.key === "failed") a.push(["error", "info", "Что пошло не так"]);
  if (j.key === "done" && j.warnings && j.warnings.length) a.push(["warnings", "info", "Предупреждения проверки"]);
  if (j.key === "failed" || j.key === "cancelled") a.push(["retry", "retry", "Повторить"]);
  if (["done", "failed", "cancelled"].includes(j.key) && !j.stream) a.push(["trim", "scissors", "Обрезать начало/конец и нарезать заново"]);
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
    const meta = [j.detail, j.mode].filter(Boolean).join(" · ") + (j.warnings && j.warnings.length ? ` · ⚠ ${j.warnings.length}` : "");
    if (meta !== prev.meta) r.meta.textContent = meta;
    const wn = (j.warnings || []).length;
    if (j.key !== prev.key || wn !== (prev.warnings || []).length) { r.pill.className = "pill " + j.key; r.act.innerHTML = jobActions(j); }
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
  if (b.dataset.act === "warnings") {
    const j = LAST.jobs.find((x) => x.id === Number(b.dataset.job));
    return showText("Проверка роликов", (j && j.warnings || []).join("\n") || "Всё в порядке");
  }
  if (b.dataset.act === "trim") return trimModal(Number(b.dataset.job));
  const r = await api("job_action", Number(b.dataset.job), b.dataset.act);
  if (b.dataset.act === "error" && r) showText("Что пошло не так", r);
  if (b.dataset.act === "open" && !r) toast("Папка не найдена", true);
});

// ------------------------------------------------------------ публикация
function renderAccounts() {
  const box = $("#accounts");
  box.innerHTML = ACCOUNTS.map((a) => `
    <div class="acc${a.enabled ? "" : " off"}">
      <div class="avatar${isYT(a) ? " yt" : ""}">${esc((a.name || a.username || "?").trim().charAt(0).toUpperCase())}</div>
      <div style="min-width:0"><div class="acc-name">${esc(a.title)}</div>
        <div class="acc-sub"><span class="pbadge ${isYT(a) ? "yt" : "tt"}">${isYT(a) ? "YouTube" : "TikTok"}</span>${isYT(a)
          ? `<span class="chip">${esc(YT_PRIV[a.privacy] || a.privacy)}</span>`
          : `<span class="chip">${a.mode === "inbox" ? "В черновики" : "Сразу пост"}</span>${a.mode === "inbox" ? "" : `<span class="chip">${esc(PRIV[a.privacy] || a.privacy)}</span>`}`}${a.extra_tags ? `<span class="chip">${esc(a.extra_tags)}</span>` : ""}</div></div>
      <div class="row-gap">
        <input type="checkbox" class="switch" data-acc-toggle="${esc(a.open_id)}" ${a.enabled ? "checked" : ""} aria-label="Публиковать в этот аккаунт" title="Публиковать в этот аккаунт">
        <button class="icon-btn" data-acc-edit="${esc(a.open_id)}" aria-label="Настроить" title="Настроить">${icon("edit")}</button>
        <button class="icon-btn" data-acc-del="${esc(a.open_id)}" aria-label="Удалить" title="Удалить">${icon("trash")}</button>
      </div>
    </div>`).join("");
  $("#accounts-empty").hidden = ACCOUNTS.length > 0;
  $("#keys-warn").hidden = !!((S.tt_client_key && S.tt_client_secret) || (S.yt_client_id && S.yt_client_secret));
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
    const meta = [(t.platform === "youtube" ? "YouTube · " : "TikTok · ") + t.account, t.detail].filter(Boolean).join(" · ");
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
  const td = dayStart(new Date()).getTime(), nToday = ups.filter((t) => ["wait", "queued"].includes(t.key) && calWhen(t) * 1000 >= td && calWhen(t) * 1000 < td + 86400000).length;
  const bc = $("#badge-cal"); bc.hidden = !nToday; bc.textContent = nToday;
  renderCalendar(ups);
}

// ------------------------------------------------------------ календарь публикаций (отдельная вкладка)
let CAL_START = null;    // понедельник показанной недели (в режиме «месяц» — любой день месяца)
let CAL_VIEW = "week";   // week | month
const THUMBS = new Map(); // путь ролика → кадр (data:image), "" — грузится
function dayStart(d) { const x = new Date(d); x.setHours(0, 0, 0, 0); return x; }
function weekStart(d) { const x = dayStart(d); x.setDate(x.getDate() - ((x.getDay() + 6) % 7)); return x; }
const DOW = ["Пн", "Вт", "Ср", "Чт", "Пт", "Сб", "Вс"];
const DOW_FULL = ["Понедельник", "Вторник", "Среда", "Четверг", "Пятница", "Суббота", "Воскресенье"];
const MON = ["янв", "фев", "мар", "апр", "мая", "июн", "июл", "авг", "сен", "окт", "ноя", "дек"];
const MON_FULL = ["Январь", "Февраль", "Март", "Апрель", "Май", "Июнь", "Июль", "Август", "Сентябрь", "Октябрь", "Ноябрь", "Декабрь"];
const hhmm = (d) => `${String(d.getHours()).padStart(2, "0")}:${String(d.getMinutes()).padStart(2, "0")}`;
function calWhen(t) { return t.key === "done" ? t.doneAt : (t.at && t.key !== "upload" ? t.at : t.eta); }
function calItems(ups) {
  return (ups || []).filter((t) => !["failed", "cancelled"].includes(t.key) && calWhen(t))
    .map((t) => ({ ...t, when: new Date(calWhen(t) * 1000) })).sort((a, b) => a.when - b.when);
}
function calThumb(path) {
  if (!path) return "";
  if (!THUMBS.has(path)) {
    THUMBS.set(path, "");
    api("up_thumb", path).then((u) => {
      THUMBS.set(path, u || "-");
      clearTimeout(THUMBS.t);
      // перерисовываем пачкой, когда подгрузилось несколько превью
      THUMBS.t = setTimeout(() => { calRefresh(); const g = $("#gal-grid"); if (g) { g._h = null; renderGallery(); } }, 120);
    }).catch(() => THUMBS.set(path, "-"));
  }
  const u = THUMBS.get(path);
  return u && u !== "-" ? `<img src="${u}" alt="" loading="lazy">` : `<i>${icon("film", 14)}</i>`;
}
function inText(sec) {
  if (sec < 60) return "меньше минуты";
  const m = Math.round(sec / 60);
  if (m < 60) return `${m} мин`;
  const h = Math.floor(m / 60), r = m % 60;
  if (h < 24) return r ? `${h} ч ${r} мин` : `${h} ч`;
  const d = Math.floor(h / 24);
  return `${d} ${d === 1 ? "день" : d < 5 ? "дня" : "дней"}${h % 24 ? ` ${h % 24} ч` : ""}`;
}
const PLAT = (t, short) => t.platform === "youtube" ? `<em class="pl yt">${short ? "YT" : "YouTube"}</em>` : `<em class="pl tt">${short ? "TT" : "TikTok"}</em>`;
function calCard(t) {
  const st = t.key === "done" ? "done" : t.key === "upload" ? "run" : t.at ? "fixed" : "auto";
  const name = t.file.replace(/\.[^.]+$/, "");
  const drag = ["done", "upload"].includes(t.key) ? "" : 'draggable="true"';
  const badge = st === "done" ? '<span class="cs ok">вышло</span>' : st === "run" ? '<span class="cs run">грузится</span>' : st === "auto" ? '<span class="cs">≈ по очереди</span>' : "";
  return `<div class="cal-item ${st} ${t.platform}" ${drag} data-calid="${t.id}" title="${esc(t.file)} — ${esc(t.account)}">
    <div class="ci-thumb">${calThumb(t.path)}</div>
    <div class="ci-body"><div class="ci-top"><b>${hhmm(t.when)}</b>${PLAT(t, true)}</div><span class="ci-name">${esc(name)}</span><small>${esc(t.account)}</small>${badge}</div></div>`;
}
function renderCalendar(ups) {
  if ($("#page-calendar").hidden) return;
  if (!CAL_START) CAL_START = weekStart(new Date());
  const items = calItems(ups), now = new Date(), today = dayStart(now).getTime();
  // сводка
  const future = items.filter((t) => !["done"].includes(t.key));
  const next = future.find((t) => t.when >= now - 60000) || future[0];
  const wk = weekStart(now).getTime();
  const sum = [
    ["Сегодня", items.filter((t) => t.when >= today && t.when < today + 86400000).length, "публикаций"],
    ["На этой неделе", items.filter((t) => t.when >= wk && t.when < wk + 7 * 86400000).length, "всего в плане"],
    ["Вышло", items.filter((t) => t.key === "done").length, "за эту сессию"],
  ];
  const sumHtml = sum.map(([a, b, c]) => `<div class="ov-tile"><span>${a}</span><b>${b}</b><small>${c}</small></div>`).join("")
    + `<div class="ov-tile cal-next"><span>Следующая публикация</span>${next
      ? `<b>${next.when < now ? "сейчас" : "через " + inText((next.when - now) / 1000)}</b><small>${esc(next.file)} · ${hhmm(next.when)}</small>`
      : "<b>—</b><small>ничего не запланировано</small>"}</div>`;
  setHTML($("#cal-sum"), sumHtml);
  // сетка
  let html = "", range = "";
  if (CAL_VIEW === "week") {
    const days = [...Array(7)].map((_, i) => { const d = new Date(CAL_START); d.setDate(d.getDate() + i); return d; });
    range = days[0].getMonth() === days[6].getMonth()
      ? `${days[0].getDate()}–${days[6].getDate()} ${MON[days[6].getMonth()]} ${days[6].getFullYear()}`
      : `${days[0].getDate()} ${MON[days[0].getMonth()]} — ${days[6].getDate()} ${MON[days[6].getMonth()]} ${days[6].getFullYear()}`;
    html = `<div class="cal-week">` + days.map((d, i) => {
      const ds = d.getTime(), list = items.filter((t) => t.when >= ds && t.when < ds + 86400000);
      const add = ds >= today ? `<button class="cal-add" data-caladd="${ds}" title="Запланировать ролики на этот день" aria-label="Запланировать на ${d.getDate()} ${MON[d.getMonth()]}">+</button>` : "";
      return `<div class="cal-day${ds === today ? " today" : ""}${ds < today ? " past" : ""}" data-calday="${ds}">
        <div class="cal-dh"><span>${DOW_FULL[i]}</span><b>${d.getDate()}</b>${list.length ? `<em>${list.length}</em>` : ""}${add}</div>
        <div class="cal-list">${list.map(calCard).join("") || `<div class="cal-empty">${ds < today ? "" : "свободно"}</div>`}</div></div>`;
    }).join("") + `</div>`;
  } else {
    const m0 = new Date(CAL_START.getFullYear(), CAL_START.getMonth(), 1), g0 = weekStart(m0);
    range = `${MON_FULL[m0.getMonth()]} ${m0.getFullYear()}`;
    html = `<div class="cal-month"><div class="cal-mh">${DOW.map((x) => `<span>${x}</span>`).join("")}</div><div class="cal-mg">` + [...Array(42)].map((_, i) => {
      const d = new Date(g0); d.setDate(d.getDate() + i);
      const ds = d.getTime(), list = items.filter((t) => t.when >= ds && t.when < ds + 86400000);
      const pills = list.slice(0, 3).map((t) => `<span class="mp ${t.key === "done" ? "done" : ""} ${t.platform}">${hhmm(t.when)} ${esc(t.file.replace(/\.[^.]+$/, ""))}</span>`).join("");
      return `<button class="cal-cell${d.getMonth() !== m0.getMonth() ? " other" : ""}${ds === today ? " today" : ""}${ds < today ? " past" : ""}" data-calgo="${ds}" data-calday="${ds}">
        <b>${d.getDate()}</b>${pills}${list.length > 3 ? `<span class="mp more">ещё ${list.length - 3}</span>` : ""}</button>`;
    }).join("") + `</div></div>`;
  }
  $("#cal-range").textContent = range;
  const g = $("#cal-grid");
  if (g._h !== html && !g._drag) { g._h = html; g.innerHTML = html; }
  // ближайшие
  const soon = future.filter((t) => t.when >= now - 3600000).slice(0, 8);
  setHTML($("#cal-soon"), soon.length ? soon.map((t) => `<button class="cal-soon-it" data-calid="${t.id}">
      <div class="ci-thumb">${calThumb(t.path)}</div>
      <div><b>${esc(t.file.replace(/\.[^.]+$/, ""))}</b><span>${t.when.toDateString() === now.toDateString() ? "сегодня" : `${t.when.getDate()} ${MON[t.when.getMonth()]}`} в ${hhmm(t.when)} · ${t.when < now ? "сейчас" : "через " + inText((t.when - now) / 1000)}</span>
      <small>${PLAT(t)} ${esc(t.account)}</small></div></button>`).join("")
    : `<div class="empty small">Пока ничего не запланировано. Нажмите «+ Запланировать» или «+» у нужного дня.</div>`);
  for (const b of $$("[data-calview]")) b.classList.toggle("on", b.dataset.calview === CAL_VIEW);
}
function calRefresh() { const g = $("#cal-grid"); if (g) g._h = null; renderCalendar(LAST.uploads); }
function calShift(n) {
  if (CAL_VIEW === "week") CAL_START.setDate(CAL_START.getDate() + 7 * n);
  else CAL_START = new Date(CAL_START.getFullYear(), CAL_START.getMonth() + n, 1);
  calRefresh();
}
function toLocalInput(ts) { const d = new Date(ts * 1000); return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-${String(d.getDate()).padStart(2, "0")}T${hhmm(d)}`; }
async function calSet(id, ts) {
  if (!(await api("up_schedule", id, ts))) return toast("Этот ролик уже публикуется — время не поменять", true);
  calRefresh(); poll();
}
function calModal(t) {
  const when = calWhen(t) || Date.now() / 1000;
  modal("Публикация", `<div class="cal-modal"><div class="ci-thumb big">${calThumb(t.path)}</div><div>
      <p class="note"><b>${esc(t.file)}</b><br>${PLAT(t)} ${esc(t.account)}</p>
      <div class="field"><label class="field-label" for="cal-dt">Когда выложить</label><input type="datetime-local" id="cal-dt" value="${toLocalInput(when)}"></div>
      <p class="hint">${t.at ? "Время задано вручную." : "Сейчас ролик идёт по общей очереди, время примерное."}</p>
      ${t.caption ? `<div class="field"><span class="field-label">Подпись</span><div class="example">${esc(t.caption)}</div></div>` : ""}
      <button class="link danger" id="cal-cancel" data-id="${t.id}">Отменить эту публикацию</button></div></div>`, [
    ...(t.at ? [{ text: "По общей очереди", on: () => calSet(t.id, 0) }] : []),
    { text: "Выложить сейчас", on: async () => { await api("up_now", t.id); poll(); } },
    { text: "Сохранить время", cls: "accent", on: () => {
      const v = $("#cal-dt").value;
      if (!v) return;
      const ts = new Date(v).getTime() / 1000;
      if (ts < Date.now() / 1000 - 60) return toast("Это время уже прошло — выберите будущее", true);
      calSet(t.id, ts);
    } },
  ]);
}
function firstSlot() {
  const m = S.tt_schedule === "slots" ? String(S.tt_slots || "").match(/(\d{1,2})[:.](\d{2})/) : null;
  return m ? `${m[1].padStart(2, "0")}:${m[2]}` : "12:00";
}
function calAddModal(ds) {
  const now = Date.now();
  const [h0, m0] = firstSlot().split(":").map(Number);
  let t = new Date(Number(ds || dayStart(new Date()).getTime())); t.setHours(h0, m0, 0, 0);
  if (t.getTime() < now) t = new Date(now + 10 * 60000);
  const rule = S.tt_schedule === "slots" ? "по вашим слотам: " + esc(S.tt_slots || "") : S.tt_schedule === "smart" ? `в случайное время с ${esc(S.tt_win_from)} до ${esc(S.tt_win_to)}, с учётом прогрева` : `каждые ${S.tt_interval || 0} мин`;
  modal("Запланировать ролики", `<div class="grid2"><div class="field"><label class="field-label" for="cal-sd">День</label><input type="date" id="cal-sd" value="${toLocalInput(t.getTime() / 1000).slice(0, 10)}"></div>
    <div class="field"><label class="field-label" for="cal-start">Первый ролик в</label><input type="time" id="cal-start" value="${hhmm(t)}"></div></div>
    <p class="hint">Следующие — ${rule} на каждом аккаунте (меняется на странице «Публикация» → «Как выкладывать»).</p>`, [
    { text: "Отмена" },
    { text: "Выбрать ролики…", cls: "accent", on: async () => {
      const st = new Date(`${$("#cal-sd").value}T${$("#cal-start").value || "12:00"}`);
      if (isNaN(st)) return toast("Укажите день и время", true);
      await flushSave();
      const r = await api("tt_upload_files", Math.max(st.getTime(), Date.now()) / 1000);
      if (r.ok) { toast(`Запланировано роликов: ${r.added}`); poll(); } else if (r.error) toast(r.error, true);
    } },
  ]);
}
document.addEventListener("click", (e) => {
  if (e.target.closest("#cal-prev")) return calShift(-1);
  if (e.target.closest("#cal-next")) return calShift(1);
  if (e.target.closest("#cal-today")) { CAL_START = weekStart(new Date()); return calRefresh(); }
  const v = e.target.closest("[data-calview]");
  if (v) { CAL_VIEW = v.dataset.calview; if (CAL_VIEW === "week") CAL_START = weekStart(CAL_START); return calRefresh(); }
  const go = e.target.closest("[data-calgo]");
  if (go) { CAL_VIEW = "week"; CAL_START = weekStart(new Date(Number(go.dataset.calgo))); return calRefresh(); }
  const add = e.target.closest("[data-caladd], #cal-plan");
  if (add) { if (!ACCOUNTS.length) return toast("Сначала подключите TikTok или YouTube на странице «Публикация»", true); return calAddModal(add.dataset.caladd); }
  if (e.target.closest("#cal-cancel")) {
    const id = Number($("#cal-cancel").dataset.id);
    closeModal();
    return api("upload_action", id, "cancel").then(poll);
  }
  const it = e.target.closest("[data-calid]");
  if (it) {
    const t = (LAST.uploads || []).find((x) => x.id === Number(it.dataset.calid));
    if (t && !["done", "upload"].includes(t.key)) calModal(t);
  }
});
// перетаскивание ролика на другой день: время суток сохраняется
document.addEventListener("dragstart", (e) => {
  const it = e.target.closest && e.target.closest("[data-calid]");
  if (!it) return;
  e.dataTransfer.setData("text/plain", it.dataset.calid);
  e.dataTransfer.effectAllowed = "move";
  $("#cal-grid")._drag = true;
  it.classList.add("dragging");
});
document.addEventListener("dragend", () => {
  const g = $("#cal-grid");
  if (g) { g._drag = false; g._h = null; }
  for (const x of $$(".over")) x.classList.toggle("over", false);
});
document.addEventListener("dragover", (e) => {
  const d = e.target.closest && e.target.closest("[data-calday]");
  if (!d || (d.classList.contains("past") && !d.classList.contains("today"))) return;
  e.preventDefault();
  for (const x of $$(".over")) if (x !== d) x.classList.toggle("over", false);
  d.classList.add("over");
});
document.addEventListener("drop", (e) => {
  const d = e.target.closest && e.target.closest("[data-calday]");
  if (!d) return;
  e.preventDefault();
  const id = Number(e.dataTransfer.getData("text/plain"));
  const t = (LAST.uploads || []).find((x) => x.id === id);
  $("#cal-grid")._drag = false;
  if (!t) return;
  const old = new Date((calWhen(t) || Date.now() / 1000) * 1000), nd = new Date(Number(d.dataset.calday));
  nd.setHours(old.getHours(), old.getMinutes(), 0, 0);
  let ts = nd.getTime() / 1000;
  if (ts < Date.now() / 1000) ts = Date.now() / 1000 + 120;
  calSet(id, ts);
});

// ------------------------------------------------------------ версия и ручная проверка обновлений
async function manualUpdateCheck() {
  toast("Проверяю обновления…");
  const u = await api("update_check");
  poll();
  if (!u.can) return toast(`Версия ${u.current || "из исходников"}: автообновление работает только в собранной программе (exe / dmg)`, true);
  if (u.state === "available") { UPD_HIDE = false; return toast(`Есть новая версия ${u.latest} — нажмите «Обновить» сверху`); }
  if (u.state === "latest") return toast(`У вас последняя версия (${u.current})`);
  return toast(u.error || "Не удалось проверить обновления", true);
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
  if (isYT(a)) {
    modal(a.title, `
      <label class="switch-row"><span>Публиковать на этот канал</span><input type="checkbox" class="switch" id="m-on" ${a.enabled ? "checked" : ""}></label>
      <div class="field"><label class="field-label" for="m-priv">Кто видит Shorts</label><select id="m-priv">${opt(YT_PRIV, a.privacy)}</select>
        <span class="hint">Пока проект Google не прошёл проверку YouTube, загруженные через API ролики будут приватными.</span></div>
      <div class="field"><label class="field-label" for="m-tags">Доп. хэштеги этого канала</label><input id="m-tags" value="${esc(a.extra_tags)}" spellcheck="false"></div>
      <div class="note" id="m-info"></div>`,
      [{ text: "Проверить канал", on: () => {
          $("#m-info").textContent = "Спрашиваю YouTube…";
          api("tt_account_check", openId).then((r) => { $("#m-info").textContent = r.ok ? `Канал: ${r.username} · Shorts до ${r.maxSec} сек` : "Ошибка: " + r.error; });
          return false;
        } },
       { text: "Отмена" },
       { text: "Сохранить", cls: "accent", on: () => {
          api("tt_account_update", openId, { enabled: $("#m-on").checked, privacy: $("#m-priv").value, extra_tags: $("#m-tags").value.trim() }).then(poll);
        } }]);
    return;
  }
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
  modal("Ключи API", `
    <div class="plat-label"><span class="pbadge tt">TikTok</span></div>
    <ol class="steps">
      <li>Откройте developers.tiktok.com → Manage apps → Connect an app.</li>
      <li>Добавьте Login Kit (платформа Desktop) и Content Posting API с Direct Post. Скоупы: user.info.basic, video.upload, video.publish.</li>
      <li>В Login Kit впишите Redirect URI из поля ниже.</li>
      <li>Скопируйте сюда Client key и Client secret.</li>
    </ol>
    <div class="field"><label class="field-label" for="k-key">Client key</label><input id="k-key" value="${esc(S.tt_client_key)}" spellcheck="false"></div>
    <div class="field"><label class="field-label" for="k-sec">Client secret</label><input id="k-sec" type="password" value="${esc(S.tt_client_secret)}"></div>
    <label class="switch-row"><span>Статистика роликов (нужен продукт Display API, права video.list)</span><input type="checkbox" class="switch" id="k-stats" ${S.tt_stats ? "checked" : ""}></label>
    <div class="grid2">
      <div class="field"><label class="field-label" for="k-port">Порт для входа</label><input id="k-port" class="num" style="width:100%" value="${esc(S.tt_port)}"></div>
      <div class="field"><span class="field-label">Redirect URI</span><div class="pick"><input id="k-uri" readonly value="${esc(REDIRECT)}"><button class="btn ghost small" id="k-copy">Копировать</button></div></div>
    </div>
    <div class="plat-label" style="margin-top:8px"><span class="pbadge yt">YouTube Shorts</span></div>
    <ol class="steps">
      <li>Откройте console.cloud.google.com, создайте проект и включите «YouTube Data API v3».</li>
      <li>«OAuth consent screen»: тип External, добавьте себя в Test users (или нажмите Publish app — тогда вход не будет слетать каждые 7 дней).</li>
      <li>«Credentials» → Create credentials → OAuth client ID → тип «Desktop app».</li>
      <li>Скопируйте сюда Client ID и Client secret.</li>
    </ol>
    <div class="field"><label class="field-label" for="g-id">Client ID</label><input id="g-id" value="${esc(S.yt_client_id)}" spellcheck="false"></div>
    <div class="field"><label class="field-label" for="g-sec">Client secret</label><input id="g-sec" type="password" value="${esc(S.yt_client_secret)}"></div>
    <div class="field inline"><label class="field-label" for="g-port">Порт для входа Google</label><input id="g-port" class="num" value="${esc(S.yt_port)}"></div>
    <p class="note">Ключи и токены хранятся только на этом компьютере.</p>`,
    [{ text: "Отмена" }, { text: "Сохранить", cls: "accent", on: () => {
        S.tt_client_key = $("#k-key").value.trim(); S.tt_client_secret = $("#k-sec").value.trim(); S.tt_port = $("#k-port").value.trim(); S.tt_stats = $("#k-stats").checked;
        S.yt_client_id = $("#g-id").value.trim(); S.yt_client_secret = $("#g-sec").value.trim(); S.yt_port = $("#g-port").value.trim();
        flushSave().then((r) => { if (r.ok) { renderAccounts(); if (thenConnect) connect(thenConnect === "youtube" ? "youtube" : "tiktok"); } else toast(r.error, true); });
      } }]);
  $("#k-port").addEventListener("input", (e) => ($("#k-uri").value = `http://localhost:${e.target.value}/callback/`));
  $("#k-copy").addEventListener("click", () => { const i = $("#k-uri"); i.select(); navigator.clipboard && navigator.clipboard.writeText(i.value).catch(() => {}); toast("Скопировано"); });
}
let loginTimer = null;
async function connect(platform = "tiktok") {
  const yt = platform === "youtube";
  if (yt ? !(S.yt_client_id && S.yt_client_secret) : !(S.tt_client_key && S.tt_client_secret)) return keysModal(yt ? "youtube" : true);
  const r = await api("tt_login_start", platform);
  if (!r.ok) return toast(r.error, true);
  const title = yt ? "Вход в YouTube" : "Вход в TikTok";
  modal(title, `<div style="display:flex;gap:16px;align-items:center"><div class="spinner"></div>
    <div class="note">${yt
      ? "Браузер открылся сам. Выберите аккаунт Google и канал, затем нажмите «Разрешить». Если Google пишет «приложение не проверено» — это ваш собственный проект: «Дополнительно» → «Перейти»."
      : "Браузер открылся сам. Войдите в нужный аккаунт и нажмите «Разрешить».<br>Чтобы подключить другой аккаунт, сначала выйдите из текущего на tiktok.com."}</div></div>`,
    [{ text: "Отмена", on: () => { api("tt_login_cancel"); } }]);
  clearInterval(loginTimer);
  loginTimer = setInterval(async () => {
    const st = (await api("state", LOG_N)).login;
    if (st.state === "waiting") return;
    clearInterval(loginTimer);
    if ($("#modal-title").textContent.startsWith("Вход в ")) closeModal();
    if (st.state === "done") toast("Подключён аккаунт: " + st.title);
    else if (st.state === "error") toast(st.error, true);
    poll();
  }, 800);
}

// ------------------------------------------------------------ страницы и опрос
function showPage(p) {
  for (const b of $$(".rail-btn")) b.classList.toggle("active", b.dataset.page === p);
  for (const s of $$(".page")) s.hidden = s.id !== "page-" + p;
  // панель «Кадр и настройки» нужна только нарезке и стримерам — остальным страницам отдаём всю ширину
  const app = $(".app"); if (app) app.classList.toggle("wide", !["cut", "streamers", "vods"].includes(p));
  if (p === "publish") { renderAccounts(); renderCaptionExample(); renderSchedule(); }
  if (p === "calendar") calRefresh();
  if (p === "vods") { renderVodChips(); if (VOD.an && VOD.an.state === "chat") vodPoll(); }
  if (p === "stats") { renderStatsAccounts(); renderWorkStats(); }
  if (p === "gallery") galLoad();
  if (p === "streamers") renderMonitor(LAST.monitor);
  if (p === "zalip") { const first = !ZP.inited; zInit(); if (!first) zCanvasSize(); zCount(); }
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
    renderMonitor(st.monitor);
    renderUpdate(st.update);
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

// ------------------------------------------------------------ автообновление
let UPD_HIDE = false;
function renderUpdate(u) {
  const bar = $("#upd-bar");
  const rv = $("#rail-ver");
  if (u && rv) { const v = u.current || "dev"; if (rv.textContent !== v) rv.textContent = v; rv.classList.toggle("new", u.state === "available"); }
  if (!u || !u.can) { bar.hidden = true; return; }
  let html = "";
  if (u.state === "available" && !UPD_HIDE) html = `<span>${icon("retry", 15)}<b>Вышла новая версия SlopMaker</b><span class="hint">сборка ${esc(u.latest)}, у вас ${esc(u.current)}</span></span><button class="btn accent small" data-upd="go">Обновить</button><button class="link" data-upd="later">Позже</button>`;
  else if (u.state === "downloading") html = `<span>${icon("retry", 15)}<b>Скачиваю обновление… ${Math.round(u.progress * 100)}%</b></span><div class="bar"><b style="width:${Math.round(u.progress * 100)}%"></b></div>`;
  else if (u.state === "installing") html = `<span>${icon("retry", 15)}<b>Устанавливаю — программа сейчас перезапустится</b></span>`;
  else if (u.state === "error") html = `<span class="err-t"><b>${esc(u.error)}</b></span><button class="link" data-upd="manual">Скачать вручную</button><button class="link" data-upd="later">Скрыть</button>`;
  bar.hidden = !html;
  if (bar._h !== html) { bar._h = html; bar.innerHTML = html; }
}
try { if (localStorage.getItem("slop-slim") === "1") document.querySelector(".app").classList.add("slim"); } catch (e) { /* нет хранилища */ }
document.addEventListener("click", (e) => {
  if (e.target.closest("#rail-fold")) {
    const slim = $(".app").classList.toggle("slim");
    try { localStorage.setItem("slop-slim", slim ? "1" : "0"); } catch (err) { /* нет хранилища */ }
    return;
  }
  if (e.target.closest("#rail-ver")) return manualUpdateCheck();
  const gt = e.target.closest("[data-goto]");
  if (gt) return showPage(gt.dataset.goto);
  const b = e.target.closest("[data-upd]");
  if (!b) return;
  const u = LAST.update || {};
  if (b.dataset.upd === "later") { UPD_HIDE = true; $("#upd-bar").hidden = true; return; }
  if (b.dataset.upd === "manual") return api("open_url", u.url);
  const busy = (LAST.jobs || []).some((j) => !["done", "failed", "cancelled"].includes(j.key)) || (LAST.monitor && LAST.monitor.recording);
  const go = () => api("update_apply").then(poll);
  if (busy) return modal("Обновить сейчас?", '<p class="note">Программа перезапустится: текущая нарезка и запись эфиров прервутся. Готовые ролики останутся.</p>',
    [{ text: "Позже" }, { text: "Обновить", cls: "accent", on: go }]);
  go();
});
function checkUpdates() { api("update_check").then(poll).catch(() => {}); }
setTimeout(checkUpdates, 4000);
setInterval(() => { UPD_HIDE = false; checkUpdates(); }, 30 * 60 * 1000);

// ------------------------------------------------------------ стримеры
const MON_STATUS = {
  recording: ["Запись", "rec"], live: ["В эфире", "live"], waiting: ["Ждёт места", "wait"],
  offline: ["Оффлайн", "off"], checking: ["Проверяю…", "chk"], error: ["Ошибка", "err"],
};
function initials(n) { return String(n || "?").replace(/^https?:\/\//, "").replace(/[^A-Za-zА-Яа-я0-9]/g, "").slice(0, 2).toUpperCase() || "?"; }
function fmtNum(n) { n = Number(n) || 0; return n >= 1000 ? (n / 1000).toFixed(n >= 10000 ? 0 : 1).replace(".", ",") + "K" : String(n); }
// «Обзор» стримеров: плитки-счётчики, лента карточек и подробная панель «Эфир → Монтаж → Публикация»
let MON_SEL = null;
const LIVE_ST = ["recording", "live", "waiting"];
function agoText(sec) {
  if (sec < 0) return "—";
  if (sec < 60) return "только что";
  if (sec < 3600) return `${Math.floor(sec / 60)} мин назад`;
  if (sec < 86400) return `${Math.floor(sec / 3600)} ч назад`;
  return "больше суток";
}
function pubTargets() { return (ACCOUNTS || []).filter((a) => a.enabled !== false); }
// [текст, цвет] для трёх этапов; цвет: red | yellow | green | grey | blue
function stageLive(st, m) {
  if (!st.enabled) return ["слежка выключена", "grey"];
  if (st.status === "recording") return [`пишется · ${st.recFor}`, "red"];
  if (st.status === "live") return [m.running ? "в эфире" : "в эфире, не пишется", "red"];
  if (st.status === "waiting") return ["в эфире, ждёт места", "yellow"];
  if (st.status === "error") return [st.error || "ошибка", "yellow"];
  if (st.status === "checking") return ["проверяю…", "grey"];
  return ["не в эфире", "grey"];
}
function stageEdit(st, m) {
  if (S.mon_mode === "save" || !st.edit) return ["только запись", "grey"];
  if (st.inWork) return [`в работе: ${st.inWork}`, "blue"];
  if (st.clipsDay) return [`${st.clipsDay} за сутки · ${agoText(st.lastClip)}`, "green"];
  if (!m.running) return ["слежка не запущена", "grey"];
  return [LIVE_ST.includes(st.status) ? "ждёт первый кусок" : "ждёт эфир", "grey"];
}
function stagePub(st) {
  if (S.mon_mode === "save" || !st.edit) return ["нечего выкладывать", "grey"];
  if (!S.mon_upload) return ["автовыкладка выключена", "grey"];
  if (!st.pub) return ["выключена", "grey"];
  if (!pubTargets().length) return ["соцсети не подключены", "yellow"];
  if (st.upFail) return [`ошибки: ${st.upFail}`, "red"];
  if (st.upPlan) return [`в плане: ${st.upPlan}`, "blue"];
  return [st.upDay ? `вышло за сутки: ${st.upDay}` : "ждёт ролики", st.upDay ? "green" : "grey"];
}
function monProblems(st, m) {
  const p = [];
  if (st.status === "error") p.push(st.error || "Не получается проверить эфир");
  if (st.enabled && LIVE_ST.includes(st.status) && !m.running) p.push("Идёт эфир, но слежка не запущена — запись не ведётся.");
  if (st.fails > 1) p.push(`Запись прерывалась ${st.fails} раз — проверьте интернет.`);
  if (st.upFail) p.push(`Не выложилось роликов: ${st.upFail}. Подробности — на странице «Публикация».`);
  if (S.mon_mode !== "save" && st.edit && S.mon_upload && st.pub && !pubTargets().length) p.push("Соцсети не подключены — клипы копятся, но не публикуются.");
  return p;
}
const dotRow = (label, [text, c]) => `<div class="ov-row"><span>${label}</span><b class="c-${c}"><i></i>${esc(text)}</b></div>`;
function ovMini(st, m) {
  const [, cls] = MON_STATUS[st.status] || ["—", "off"];
  const probs = monProblems(st, m).length;
  const ava = st.avatar ? `<img src="${esc(st.avatar)}" alt="" loading="lazy">` : `<span>${esc(initials(st.name))}</span>`;
  const tag = st.status === "recording" ? '<em class="t-live">эфир</em>' : st.status === "live" ? '<em class="t-live">эфир</em>'
    : !st.enabled ? '<em class="t-off">выкл</em>' : st.status === "error" ? '<em class="t-warn">ошибка</em>' : '<em class="t-off">оффлайн</em>';
  return `<button class="ov-mini s-${cls}${st.id === MON_SEL ? " sel" : ""}${st.enabled ? "" : " disabled"}" role="tab" aria-selected="${st.id === MON_SEL}" data-ovsel="${st.id}">
    <div class="ov-mini-top"><span class="mon-ava sm ${cls}">${ava}</span><b>${esc(st.name)}</b>${tag}${probs ? `<span class="ov-warn" title="Проблем: ${probs}">!${probs}</span>` : ""}</div>
    ${dotRow("Эфир", stageLive(st, m))}${dotRow("Монтаж", stageEdit(st, m))}${dotRow("Публикация", stagePub(st))}
    ${!pubTargets().length && S.mon_upload && st.pub ? '<span class="ov-mini-link">Подключить соцсети →</span>' : ""}
  </button>`;
}
function ovTile(label, value, sub, c = "") {
  return `<div class="ov-tile"><span>${label}</span><b class="${c}">${value}</b><small>${sub}</small></div>`;
}
function ovPill([text, c]) { return `<span class="ov-pill c-${c}"><i></i>${esc(text)}</span>`; }
function ovDetail(st, m) {
  const ava = st.avatar ? `<img src="${esc(st.avatar)}" alt="">` : `<span>${esc(initials(st.name))}</span>`;
  const [, cls] = MON_STATUS[st.status] || ["—", "off"];
  const lay = { same: "как в нарезке", cam: "вебка + геймплей", filler: "со сдвг-видео" }[S.mon_layout] || "как в нарезке";
  const probs = monProblems(st, m);
  const save = S.mon_mode === "save";
  const live = LIVE_ST.includes(st.status);
  const accs = pubTargets();
  const recent = (st.recent || []).map((p) => {
    const name = p.split(/[\\/]/).pop();
    return `<div class="ov-clip"><span title="${esc(p)}">${esc(name)}</span><button class="link" data-mact="manual" data-path="${esc(p)}">Выложить вручную</button></div>`;
  }).join("");
  return `<div class="ov-panel" data-sid="${st.id}">
    <div class="ov-head">
      <span class="mon-ava ${cls}">${ava}</span>
      <div class="ov-head-t"><b>${esc(st.name)}</b>
        <div class="ov-chips"><button class="ov-chip" data-mact="web">${st.kind === "twitch" ? "Twitch" : "Ссылка"} ${icon("link", 11)}</button><span class="ov-chip">оформление: ${lay}</span>${st.fullCam ? '<span class="ov-chip">без отдельной вебки</span>' : st.cam ? `<span class="ov-chip">вебка: ${st.camAuto ? "найдена сама" : "задана"}</span>` : ""}</div></div>
      <div class="ov-head-act">
        <button class="icon-btn${st.cam ? " on" : ""}" data-mact="cam" title="Где у него вебка" aria-label="Где вебка">${icon("cam")}</button>
        <button class="icon-btn" data-mact="open" title="Папка с моментами" aria-label="Папка с моментами">${icon("folder")}</button>
        <button class="icon-btn" data-mact="up" title="Выше в очереди записи" aria-label="Выше">${icon("up")}</button>
        <button class="icon-btn" data-mact="del" title="Убрать" aria-label="Убрать">${icon("trash")}</button>
        <button class="btn ghost small" data-mact="settings">Настройки</button>
      </div>
    </div>
    ${probs.map((p) => `<div class="ov-alert">${esc(p)}</div>`).join("")}
    ${S.mon_mode !== "save" && st.edit && S.mon_layout === "cam" && !st.cam ? '<div class="ov-tip">Не задано, где у него вебка — возьмётся общая область из «Раскладки». <button class="link" data-mact="cam">Указать</button></div>' : ""}
    <div class="ov-stages">
      <div class="ov-stage">
        <div class="ov-stage-h"><i>1</i><div><b>Эфир</b><small>${st.kind === "twitch" ? "Twitch" : "ссылка"} · запись</small></div>
          <input type="checkbox" class="switch" data-mflag="enabled" ${st.enabled ? "checked" : ""} aria-label="Следить за эфиром"></div>
        <div class="ov-pills">${ovPill(stageLive(st, m))}${!m.running && st.enabled ? ovPill(["слежка не запущена", "grey"]) : ""}</div>
        <div class="ov-kv"><span>Трансляция</span><b title="${esc(st.title)}">${live ? esc(st.title || "в эфире") : "не в эфире"}</b></div>
        ${st.game ? `<div class="ov-kv"><span>Игра</span><b>${esc(st.game)}</b></div>` : ""}
        <div class="ov-kv"><span>Зрители</span><b>${live && st.viewers ? Number(st.viewers).toLocaleString("ru-RU") : "—"}</b></div>
        <div class="ov-kv"><span>В эфире с</span><b>${st.liveSince ? `${st.liveSince} · ${esc(st.liveFor)}` : "—"}</b></div>
        ${st.status === "recording" ? `<div class="ov-kv"><span>Записано</span><b>${esc(st.recFor)} · ${st.recMb} МБ</b></div>` : ""}
        ${st.status === "recording" && st.kind === "twitch" ? `<div class="ov-kv"><span>Чат</span><b>${st.chat} сообщ./мин</b></div>` : ""}
      </div>
      <div class="ov-stage${save ? " off" : ""}">
        <div class="ov-stage-h"><i>2</i><div><b>Монтаж</b><small>поиск моментов и оформление</small></div>
          <input type="checkbox" class="switch" data-mflag="edit" ${st.edit && !save ? "checked" : ""} ${save ? "disabled" : ""} aria-label="Монтировать моменты"></div>
        <div class="ov-pills">${ovPill(stageEdit(st, m))}</div>
        <div class="ov-kv"><span>Клипов за сутки</span><b>${st.clipsDay}</b></div>
        <div class="ov-kv"><span>Последний</span><b>${agoText(st.lastClip)}</b></div>
        <div class="ov-kv"><span>В работе</span><b>${st.inWork}</b></div>
        <div class="ov-kv"><span>Всего ${save || !st.edit ? "кусков записи" : "моментов"}</span><b>${save || !st.edit ? st.saved : st.clips}</b></div>
      </div>
      <div class="ov-stage${save || !st.edit ? " off" : ""}">
        <div class="ov-stage-h"><i>3</i><div><b>Публикация</b><small>TikTok, YouTube Shorts</small></div>
          <input type="checkbox" class="switch" data-mflag="pub" ${st.pub && S.mon_upload ? "checked" : ""} aria-label="Выкладывать ролики"></div>
        <div class="ov-pills">${ovPill(stagePub(st))}</div>
        ${!accs.length ? '<button class="btn ghost small" data-mact="connect">Подключить соцсети</button>' : `<div class="ov-kv"><span>Куда</span><b>${accs.length} ${accs.length === 1 ? "аккаунт" : accs.length < 5 ? "аккаунта" : "аккаунтов"}</b></div>`}
        <div class="ov-kv"><span>В плане</span><b>${st.upPlan}</b></div>
        <div class="ov-kv"><span>Ошибок</span><b>${st.upFail}</b></div>
        <div class="ov-kv"><span>Вышло за сутки</span><b>${st.upDay}</b></div>
        ${recent ? `<div class="ov-clips"><span class="field-label">Последние ролики — можно выложить вручную, без API</span>${recent}</div>` : ""}
      </div>
    </div>
  </div>`;
}
function setHTML(el, html) { if (el._h !== html) { el._h = html; el.innerHTML = html; } }
function renderMonitor(m) {
  if (!m) return;
  const bl = $("#badge-live");
  bl.hidden = !m.running || !m.recording; bl.textContent = m.recording;
  if ($("#page-streamers").hidden) return;
  const go = $("#mon-go");
  go.classList.toggle("running", m.running);
  go.classList.toggle("accent", !m.running);
  go.classList.toggle("ghost", m.running);
  go.lastElementChild.textContent = m.running ? "Остановить слежку" : "Начать слежку";
  const er = $("#mon-error");
  er.hidden = !m.error; er.textContent = m.error || "";
  const list = m.streamers;
  $("#mon-empty").hidden = list.length > 0;
  const order = { recording: 0, live: 1, waiting: 2, error: 3, checking: 4, offline: 5 };
  const rows = list.map((s, i) => ({ ...s, i })).sort((a, b) => (a.enabled === b.enabled ? 0 : a.enabled ? -1 : 1) || (order[a.status] - order[b.status]) || (a.i - b.i));
  if (!rows.some((r) => r.id === MON_SEL)) MON_SEL = rows.length ? rows[0].id : null;
  const probs = rows.filter((r) => monProblems(r, m).length).length;
  const idleLive = rows.filter((r) => r.enabled && LIVE_ST.includes(r.status)).length;
  setHTML($("#ov-banner"), !m.running && idleLive
    ? `<div class="ov-banner"><span class="ov-banner-ic">${icon("info", 16)}</span><div><b>Эфиры идут, но не пишутся</b><span>В эфире ${idleLive} из ${rows.length}. Запустите слежку — запись и монтаж включатся сами.</span></div><button class="btn small" data-mact="startmon">Начать слежку</button></div>`
    : "");
  setHTML($("#ov-stats"), list.length ? [
    ovTile("Клипов за сутки", m.clipsDay, "собрано монтажом"),
    ovTile("В очереди публикации", m.upPlan, "запланировано"),
    ovTile("Вышло за сутки", m.upDay, "опубликовано", "c-green"),
    ovTile("В эфире", `${m.live} из ${list.length}`, m.running ? `пишется: ${m.recording}` : "стримеров"),
    ovTile("Проблемы", probs, probs ? (probs === 1 ? "стример требует внимания" : "стримеров требуют внимания") : "всё в порядке", probs ? "c-yellow" : ""),
  ].join("") : "");
  // карточки обновляем по одной и только изменившиеся — иначе клик попадает в момент перерисовки и теряется
  const strip = $("#ov-cards"), tmp = document.createElement("div");
  const keep = new Set();
  rows.forEach((r, idx) => {
    const html = ovMini(r, m);
    let el = strip.querySelector(`[data-ovsel="${r.id}"]`);
    if (!el) { tmp.innerHTML = html; el = tmp.firstElementChild; el._h = html; }
    else if (el._h !== html) { tmp.innerHTML = html; const n = tmp.firstElementChild; el.className = n.className; el.setAttribute("aria-selected", n.getAttribute("aria-selected")); el.innerHTML = n.innerHTML; el._h = html; }
    keep.add(el);
    if (strip.children[idx] !== el) strip.insertBefore(el, strip.children[idx] || null);
  });
  for (const el of [...strip.children]) if (!keep.has(el)) el.remove();
  const sel = rows.find((r) => r.id === MON_SEL);
  const det = $("#ov-detail");
  // не перерисовываем панель, пока по ней кликают — иначе слетает нажатие
  if (!det.querySelector("button:hover, input:hover, textarea:hover") || det._sel !== MON_SEL) { det._sel = MON_SEL; setHTML(det, sel ? ovDetail(sel, m) : ""); }
  $("#mon-note").innerHTML = m.running
    ? `<span class="live-dot"></span> Слежка идёт. Следующая проверка через ${m.nextPoll} с. Моменты появятся в очереди на странице «Нарезка».`
    : "Ролики оформляются по настройкам «Нарезки»: формат, сдвг-видео, баннеры, субтитры.";
}
function renderMonHints() {
  const save = S.mon_mode === "save";
  for (const el of $$(".mon-clip-opts")) el.hidden = save;
  $("#mon-mode-hint").textContent = save
    ? "Эфир пишется кусками в папку «_записи стримов». Ничего не режется и не выкладывается."
    : "Эфир пишется кусками. Каждый кусок сразу разбирается: по всплескам смеха в чате и громким реакциям находятся смешные моменты, из них делаются ролики по настройкам ниже и справа.";
}
async function monAdd() {
  const inp = $("#mon-input");
  if (!inp.value.trim()) return inp.focus();
  const r = await api("mon_add", inp.value);
  if (!r.ok) return toast(r.error, true);
  inp.value = "";
  toast(`Добавлено: ${r.added}` + (r.bad && r.bad.length ? `. Не понял: ${r.bad.join(", ")}` : ""), !!(r.bad && r.bad.length));
  poll();
}
async function copyText(t) {
  try { await navigator.clipboard.writeText(t); return true; } catch (e) { /* в окне программы буфер может быть закрыт */ }
  const ta = document.createElement("textarea");
  ta.value = t; ta.style.position = "fixed"; ta.style.opacity = "0";
  document.body.appendChild(ta); ta.select();
  let ok = false;
  try { ok = document.execCommand("copy"); } catch (e) { ok = false; }
  ta.remove();
  return ok;
}
document.addEventListener("click", async (e) => {
  const sel = e.target.closest("[data-ovsel]");
  if (sel) { MON_SEL = Number(sel.dataset.ovsel); return renderMonitor(LAST.monitor); }
  const a = e.target.closest("[data-mact]");
  if (!a) return;
  const act = a.dataset.mact;
  if (act === "startmon") return $("#mon-go").click();
  if (act === "connect") return showPage("publish");
  if (act === "settings") { const d = $("#mon-settings"); d.open = true; return d.scrollIntoView({ behavior: "smooth", block: "start" }); }
  const id = Number(a.closest("[data-sid]").dataset.sid);
  const st = (LAST.monitor.streamers || []).find((x) => x.id === id) || {};
  if (act === "del") {
    return modal("Убрать стримера?", `<p class="note">${esc(st.name)} пропадёт из списка${st.status === "recording" ? ", запись остановится, уже записанное разберётся" : ""}. Готовые моменты останутся в папке.</p>`,
      [{ text: "Отмена" }, { text: "Убрать", cls: "accent", on: () => api("mon_remove", id).then(poll) }]);
  }
  if (act === "up") { await api("mon_move", id, -1); return poll(); }
  if (act === "open") { if (!(await api("mon_open", id))) toast("Моментов пока нет", true); return; }
  if (act === "web") return api("open_url", st.url);
  if (act === "cam") return camModal(id);
  if (act === "manual") {
    const r = await api("manual_post", a.dataset.path);
    if (!r.ok) return toast(r.error, true);
    const copied = await copyText(r.caption);
    modal("Выложить вручную", `<ol class="steps">
        <li>В браузере открылась загрузка TikTok — войдите в нужный аккаунт.</li>
        <li>Перетащите туда ролик из открывшейся папки (он уже выделен).</li>
        <li>${copied ? "Подпись уже скопирована — вставьте её в описание (Ctrl/⌘ + V)." : "Скопируйте подпись ниже в описание."}</li></ol>
      <textarea class="ov-cap" readonly>${esc(r.caption)}</textarea>`, [{ text: "Готово", cls: "accent" }]);
  }
});
document.addEventListener("change", async (e) => {
  const f = e.target.closest("[data-mflag]");
  if (!f) return;
  const id = Number(f.closest("[data-sid]").dataset.sid);
  const k = f.dataset.mflag;
  if (k === "enabled") await api("mon_enable", id, f.checked);
  else {
    // главный выключатель автовыкладки — в общих настройках; включаем его, если включили у стримера
    if (k === "pub" && f.checked && !S.mon_upload) { setVal("mon_upload", true); fillForm(); }
    await api("mon_flag", id, k, f.checked);
  }
  f.blur();
  $("#ov-detail")._h = null;
  poll();
});

// ------------------------------------------------------------ оформление
const THEMES = [
  { id: "dark", name: "Студия", desc: "Графит и оранжевый, как раньше", c: ["#0D0E10", "#121316", "#18191D", "#FF8A3D", "#2E3038"] },
  { id: "neon", name: "Неон", desc: "Фиолетовый неон со свечением", c: ["#06030D", "#0A0613", "#130C22", "linear-gradient(135deg,#A64DFF,#FF4FC3)", "#36255C"] },
  { id: "mint", name: "Мята", desc: "Спокойный тёмно-бирюзовый", c: ["#091010", "#0D1514", "#13201E", "#3DDC97", "#2A403C"] },
];
function applyTheme(t) {
  if (!THEMES.some((x) => x.id === t)) t = "dark";
  document.documentElement.dataset.theme = t;
  try { localStorage.setItem("slop-theme", t); } catch (e) { /* нет хранилища */ }
}
function themeModal() {
  const card = (t) => `<button class="theme-card${S.theme === t.id ? " on" : ""}" data-theme-pick="${t.id}">
      <div class="tprev" style="background:${t.c[1]}"><i style="background:${t.c[0]}"></i>
        <div class="c"><u style="background:${t.c[4]};width:80%"></u><u style="background:${t.c[4]};width:55%"></u><em style="background:${t.c[3]}"></em></div>
        <i style="background:${t.c[2]};border-left:1px solid ${t.c[4]}"></i></div>
      <b>${t.name}</b><span>${t.desc}</span></button>`;
  modal("Оформление", `<div class="theme-grid">${THEMES.map(card).join("")}</div><p class="note">Меняется только вид программы, ролики не меняются.</p>`, [{ text: "Готово", cls: "accent" }]);
  $(".modal").classList.add("wide");
}
document.addEventListener("click", (e) => {
  const b = e.target.closest("[data-theme-pick]");
  if (!b) return;
  S.theme = b.dataset.themePick;
  applyTheme(S.theme);
  for (const x of $$("[data-theme-pick]")) x.classList.toggle("on", x === b);
  flushSave();
});
try { applyTheme(localStorage.getItem("slop-theme") || "dark"); } catch (e) { /* нет хранилища */ }

// ------------------------------------------------------------ кнопки
function autoGrow(t) { t.style.height = "auto"; t.style.height = Math.min(160, t.scrollHeight + 2) + "px"; }
// обрезка начала и конца для видео, которые добавляются прямо сейчас
function trimNow() { return { start: $("#trim-start").value.trim(), end: $("#trim-end").value.trim() }; }
function trimClear() { $("#trim-start").value = ""; $("#trim-end").value = ""; $("#trim-row").classList.remove("on"); }
function trimModal(id) {
  const j = LAST.jobs.find((x) => x.id === id);
  modal("Обрезать видео и нарезать заново", `
    <p class="note">${esc(j ? j.title : "")}${j && j.duration ? ` · длина ${esc(j.duration)}` : ""}</p>
    <div class="grid2">
      <div class="field"><label class="field-label" for="t-start">Убрать с начала</label><input id="t-start" class="time" style="width:100%" placeholder="0:30" spellcheck="false"></div>
      <div class="field"><label class="field-label" for="t-end">Убрать с конца</label><input id="t-end" class="time" style="width:100%" placeholder="1:00" spellcheck="false"></div>
    </div>
    <p class="note">Время: 30, 1:30 или 1:02:03. Пустое поле — как в общих настройках. Видео нарежется заново в новую папку, старые ролики останутся.</p>`,
    [{ text: "Отмена" }, { text: "Нарезать", cls: "accent", on: () => {
      api("job_trim", id, { start: $("#t-start").value.trim(), end: $("#t-end").value.trim() }).then((r) => {
        if (!r.ok) toast(r.error, true); else { toast("Добавлено в очередь с новой обрезкой"); poll(); }
      });
    } }]);
}
async function cut() {
  const txt = $("#urls").value;
  const r1 = await flushSave();
  if (!r1.ok) return toast(r1.error || "Проверьте настройки", true);
  const r = await api("add_sources", txt, trimNow());
  if (!r.ok) return toast(r.error, true);
  $("#urls").value = ""; autoGrow($("#urls")); trimClear();
  toast(`Добавлено в очередь: ${r.added}` + (r.warnings && r.warnings.length ? ". " + r.warnings.join(". ") : ""), !!(r.warnings && r.warnings.length));
  poll();
}
function wire() {
  for (const b of $$(".rail-btn")) b.addEventListener("click", () => showPage(b.dataset.page));
  $("#btn-cut").addEventListener("click", cut);
  $("#urls").addEventListener("input", (e) => autoGrow(e.target));
  for (const id of ["trim-start", "trim-end"]) $("#" + id).addEventListener("input", () => $("#trim-row").classList.toggle("on", !!($("#trim-start").value.trim() || $("#trim-end").value.trim())));
  $("#urls").addEventListener("keydown", (e) => { if (e.key === "Enter" && (e.ctrlKey || e.metaKey)) { e.preventDefault(); cut(); } });
  $("#btn-files").addEventListener("click", async () => {
    const r1 = await flushSave();
    if (!r1.ok) return toast(r1.error, true);
    const r = await api("pick_videos", trimNow());
    if (r.ok) { toast(`Добавлено в очередь: ${r.added}`); trimClear(); poll(); } else if (r.error) toast(r.error, true);
  });
  $("#btn-clear").addEventListener("click", () => api("clear_finished").then(poll));
  $("#btn-list").addEventListener("click", async () => {
    const txt = await api("import_links");
    if (!txt) return;
    const t = $("#urls");
    t.value = (t.value.trim() ? t.value.trim() + "\n" : "") + txt.trim();
    autoGrow(t);
    toast(`Загружено строк: ${txt.trim().split(/\r?\n/).filter((x) => x.trim()).length}. Нажмите «Нарезать».`);
  });
  $("#preset").addEventListener("change", async (e) => {
    if (!e.target.value) return;
    await flushSave();
    const r = await api("preset_load", e.target.value);
    if (!r.ok) return toast(r.error, true);
    await applyLoaded(r);
    toast("Пресет загружен: " + e.target.value);
  });
  $("#btn-preset-save").addEventListener("click", () => {
    modal("Сохранить пресет", `<div class="field"><label class="field-label" for="p-name">Название</label><input id="p-name" value="${esc($("#preset").value)}" placeholder="например: ВПН + мыло + субтитры"></div>
      <p class="note">В пресет попадают все настройки нарезки, оформления, баннеров, субтитров и публикации. Ключи TikTok не сохраняются.</p>`,
      [{ text: "Отмена" }, { text: "Сохранить", cls: "accent", on: () => {
        const name = $("#p-name").value;
        flushSave().then(() => api("preset_save", name)).then((r) => {
          if (!r.ok) return toast(r.error, true);
          PRESETS = r.presets; renderPresets(r.name); toast("Пресет сохранён: " + r.name);
        });
      } }]);
  });
  $("#btn-preset-del").addEventListener("click", () => {
    const name = $("#preset").value;
    if (!name) return toast("Выберите пресет в списке");
    modal("Удалить пресет?", `<p class="note">Пресет «${esc(name)}» будет удалён. Текущие настройки не изменятся.</p>`,
      [{ text: "Отмена" }, { text: "Удалить", cls: "danger", on: () => { api("preset_delete", name).then((l) => { PRESETS = l; renderPresets(); }); } }]);
  });
  $("#btn-chat-file").addEventListener("click", async () => {
    const r = await api("pick_chat_file");
    if (!r.ok) { if (r.error) toast(r.error, true); return; }
    S.stream_chat_file = r.path; fillForm($("#stream-box")); flushSave();
    toast(`Чат загружен: ${r.count} сообщений`);
  });
  $("#btn-chat-clear").addEventListener("click", () => { S.stream_chat_file = ""; $("#chat-file").value = ""; flushSave(); });
  $("#btn-pub-log").addEventListener("click", async () => { if (!(await api("open_publications_log"))) toast("Пока ничего не опубликовано"); });
  $("#btn-stats").addEventListener("click", async () => {
    const id = $("#stats-acc").value;
    if (!id) return toast("Сначала подключите аккаунт TikTok", true);
    $("#btn-stats").disabled = true;
    const r = await api("tt_stats", id);
    $("#btn-stats").disabled = false;
    if (!r.ok) return toast(r.error, true);
    STATS_ROWS = r.rows; renderStats();
  });
  $("#btn-stats-csv").addEventListener("click", () => {
    const a = ACCOUNTS.find((x) => x.open_id === $("#stats-acc").value);
    api("tt_stats_export", STATS_ROWS, a ? a.title : "").then((p) => toast("Сохранено: " + p));
  });
  $("#btn-clear-up").addEventListener("click", () => api("clear_finished").then(poll));
  $("#drawer-back").addEventListener("click", closeDrawer);
  $("#btn-theme").addEventListener("click", themeModal);
  $("#mon-add").addEventListener("click", monAdd);
  $("#mon-input").addEventListener("keydown", (e) => { if (e.key === "Enter") monAdd(); });
  $("#mon-check").addEventListener("click", () => { api("mon_check"); toast("Проверяю, кто в эфире…"); setTimeout(poll, 1500); });
  $("#mon-folder").addEventListener("click", () => api("mon_open"));
  $("#mon-go").addEventListener("click", async () => {
    await flushSave();
    const running = LAST.monitor && LAST.monitor.running;
    const r = await api(running ? "mon_stop" : "mon_start");
    if (!r.ok) return toast(r.error, true);
    toast(running ? "Слежка остановлена" : "Слежка запущена — проверяю, кто в эфире");
    setTimeout(poll, 600);
  });
  $("#btn-keys").addEventListener("click", () => keysModal(false));
  $("#btn-connect").addEventListener("click", () => connect("tiktok"));
  $("#btn-connect-yt").addEventListener("click", () => connect("youtube"));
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

// ------------------------------------------------------------ надписи
function renderTexts() {
  const box = $("#text-list");
  if (!box) return;
  const opt = (cur) => Object.entries({ top: "Верх", center: "Центр", seam: "Стык", bottom: "Низ", frame: "Центр кадра" })
    .map(([k, v]) => `<option value="${k}"${cur === k ? " selected" : ""}>${v}</option>`).join("");
  box.innerHTML = (S.texts || []).map((t, i) => `<div class="bcard" data-ti="${i}">
      <div class="bcard-head"><input data-tk="text" value="${esc(t.text)}" placeholder="Текст надписи" style="flex:1" spellcheck="false">
        <button class="icon-btn" data-tact="del" aria-label="Удалить надпись">${icon("trash")}</button></div>
      <div class="grid2">
        <div class="field"><span class="field-label">Показать с</span><input class="time" style="width:100%" data-tk="start" value="${esc(t.start)}"></div>
        <div class="field"><span class="field-label">Секунд</span><input class="num" style="width:100%" data-tk="duration" value="${esc(t.duration)}"></div>
      </div>
      <div class="grid2">
        <div class="field"><span class="field-label">Где</span><select data-tk="position">${opt(t.position)}</select></div>
        <div class="field"><span class="field-label">Размер</span><input class="num" style="width:100%" data-tk="size" value="${esc(t.size)}"></div>
      </div>
      <div class="colors">
        <div class="field"><span class="field-label">Текст</span><input type="color" class="color" data-tk="color" value="${esc(t.color)}"></div>
        <div class="field"><span class="field-label">Плашка</span><input type="color" class="color" data-tk="box_color" value="${esc(t.box_color)}"></div>
      </div>
      <label class="check"><input type="checkbox" data-tk="box" ${t.box ? "checked" : ""}><span>С плашкой</span></label>
    </div>`).join("") || `<div class="empty small">Своих надписей нет.</div>`;
}
document.addEventListener("input", (e) => {
  const el = e.target.closest("[data-tk]");
  if (!el) return;
  const t = S.texts[Number(el.closest("[data-ti]").dataset.ti)];
  t[el.dataset.tk] = el.type === "checkbox" ? el.checked : el.value;
  scheduleSave(); renderSide();
});
document.addEventListener("click", (e) => {
  if (e.target.closest("#btn-add-text")) {
    S.texts = S.texts || [];
    S.texts.push({ text: "Подпишись!", start: "80%", duration: 2.5, position: "bottom", size: 60, color: "#FFFFFF", box: true, box_color: "#FF2D55" });
    renderTexts(); renderSide(); flushSave();
    return;
  }
  const a = e.target.closest("[data-tact]");
  if (a) { S.texts.splice(Number(a.closest("[data-ti]").dataset.ti), 1); renderTexts(); renderSide(); flushSave(); }
});

// ------------------------------------------------------------ шрифты
function injectFonts() {
  let st = $("#font-faces");
  if (!st) { st = document.createElement("style"); st.id = "font-faces"; document.head.appendChild(st); }
  st.textContent = FONTS.map((f) => `@font-face{font-family:'${f.family.replace(/'/g, "")}';src:url('fonts/${encodeURIComponent(f.file)}');}`).join("\n");
}
document.addEventListener("click", async (e) => {
  if (!e.target.closest("#btn-add-font")) return;
  const r = await api("add_font");
  if (!r.ok) { if (r.error) toast(r.error, true); return; }
  FONTS = r.fonts; injectFonts();
  S.sub_font = r.family; flushSave();
  openDrawer("subs");
  toast("Шрифт добавлен: " + r.family);
});

// ------------------------------------------------------------ пресеты
function renderPresets(selected = "") {
  const sel = $("#preset");
  sel.innerHTML = `<option value="">Пресет…</option>` + PRESETS.map((p) => `<option value="${esc(p)}"${p === selected ? " selected" : ""}>${esc(p)}</option>`).join("");
}
async function applyLoaded(r) {
  S = r.settings; FILLERS = r.fillers;
  fillForm(); renderSegs(); renderModeParams(); renderSide(); renderMonHints();
  $("#preview-line").textContent = r.preview || "";
  if (openDrawerId) openDrawer(openDrawerId);
}

// ------------------------------------------------------------ расписание
function renderSchedule() {
  $("#sched-interval").hidden = S.tt_schedule !== "interval";
  $("#sched-slots").hidden = S.tt_schedule !== "slots";
  if ($("#sched-smart")) $("#sched-smart").hidden = S.tt_schedule !== "smart";
}

// ------------------------------------------------------------ статистика
let STATS_ROWS = [];
function renderStatsAccounts() {
  const sel = $("#stats-acc");
  const cur = sel.value;
  sel.innerHTML = ACCOUNTS.map((a) => `<option value="${esc(a.open_id)}"${a.open_id === cur ? " selected" : ""}>${isYT(a) ? "YouTube" : "TikTok"} · ${esc(a.title)}</option>`).join("") || `<option value="">Нет аккаунтов</option>`;
}
function renderStats() {
  const fmt = (n) => Number(n || 0).toLocaleString("ru-RU");
  const sum = (k) => STATS_ROWS.reduce((a, r) => a + (Number(r[k]) || 0), 0);
  $("#stat-tiles").innerHTML = STATS_ROWS.length ? [["Роликов", STATS_ROWS.length], ["Просмотры", sum("views")], ["Лайки", sum("likes")],
    ["Средне просмотров", Math.round(sum("views") / STATS_ROWS.length)]].map(([k, v]) => `<div class="tile"><div class="k">${k}</div><div class="v">${fmt(v)}</div></div>`).join("") : "";
  $("#stats-table").innerHTML = STATS_ROWS.length ? `<tr><th>Дата</th><th>Ролик</th><th class="n">Просмотры</th><th class="n">Лайки</th><th class="n">Комм.</th><th class="n">Репосты</th></tr>` +
    STATS_ROWS.map((r) => `<tr><td>${esc(r.date)}</td><td class="t">${esc(r.title || "—")}</td><td class="n">${fmt(r.views)}</td><td class="n">${fmt(r.likes)}</td><td class="n">${fmt(r.comments)}</td><td class="n">${fmt(r.shares)}</td></tr>`).join("") : "";
  $("#stats-empty").hidden = STATS_ROWS.length > 0;
  $(".table-wrap").hidden = !STATS_ROWS.length;
  $("#btn-stats-csv").disabled = !STATS_ROWS.length;
}

// ------------------------------------------------------------ генератор залипалок
const ZP = { inited: false, preview: null, busy: false, stop: false };
const Z_LIVE = new Set(["bg", "ballColor", "trail", "speed", "palette", "colorIn", "colorOut", "hue", "ringColor", "spin",
  "gravity", "lineW", "thick", "rainbowBalls", "counter", "hueStep", "ghosts", "lines", "bgStyle", "title", "title2",
  "skin", "emoji", "soundSet", "melody", "finale", "score"]);
function zState() {
  if (!S.zalip || typeof S.zalip !== "object") S.zalip = {};
  const z = S.zalip;
  z.mode = Zalip.MODES[z.mode] ? z.mode : "rings";
  z.params = z.params || {};
  z.seed = z.seed || 12345;
  return z;
}
function zParams() {
  const z = zState();
  z.params[z.mode] = { ...Zalip.defaults(z.mode), ...(z.params[z.mode] || {}) };
  return z.params[z.mode];
}
function zRestart() { const z = zState(); ZP.preview.set(z.mode, zParams(), z.seed); }
function zInit() {
  if (ZP.inited) return;
  ZP.inited = true;
  const box = $("#z-modes");
  box.innerHTML = Object.entries(Zalip.MODES).map(([k, m]) =>
    `<button class="z-mode" data-zmode="${k}"><canvas width="160" height="160"></canvas><b>${esc(m.name)}</b><span>${esc(m.desc)}</span></button>`).join("");
  for (const b of $$("[data-zmode]")) Zalip.thumb($("canvas", b), b.dataset.zmode);
  ZP.preview = new Zalip.Preview($("#z-canvas"));
  box.addEventListener("click", (e) => {
    const b = e.target.closest("[data-zmode]");
    if (!b) return;
    zState().mode = b.dataset.zmode;
    zRender(); zRestart(); scheduleSave();
  });
  $("#z-fields").addEventListener("input", (e) => {
    const el = e.target.closest("[data-zk]");
    if (!el) return;
    const k = el.dataset.zk, p = zParams();
    p[k] = el.type === "checkbox" ? el.checked : el.type === "range" ? Number(el.value) : el.value;
    const out = $(`[data-zv="${k}"]`);
    if (out) out.textContent = zFmt(p[k]);
    if (Z_LIVE.has(k) && ZP.preview.run) ZP.preview.run.p[k] = p[k];
    else { clearTimeout(ZP.t); ZP.t = setTimeout(zRestart, 150); }
    scheduleSave();
  });
  $("#z-random").addEventListener("click", () => {
    const z = zState();
    z.seed = (Math.random() * 1e9) | 0;
    z.params[z.mode] = Zalip.randomize(z.mode, z.seed);
    zRender(); zRestart(); scheduleSave();
  });
  $("#z-default").addEventListener("click", () => { const z = zState(); z.params[z.mode] = Zalip.defaults(z.mode); zRender(); zRestart(); scheduleSave(); });
  $("#z-play").addEventListener("click", () => { ZP.preview.playing = !ZP.preview.playing; $("#z-play").textContent = ZP.preview.playing ? "Пауза" : "Пуск"; });
  $("#z-restart").addEventListener("click", () => { zState().seed = (Math.random() * 1e9) | 0; zRestart(); });
  $("#z-sound").addEventListener("change", (e) => ZP.preview.setSound(e.target.checked));
  $("#z-format").addEventListener("change", () => { zSaveExport(); zCanvasSize(); });
  for (const id of ["z-seconds", "z-n", "z-fps", "z-snd", "z-vary", "z-use"]) $("#" + id).addEventListener("change", zSaveExport);
  $("#z-open").addEventListener("click", async () => { const i = await api("zalip_info"); api("open_path", i.folder); });
  $("#z-go").addEventListener("click", zGenerate);
  $("#z-stop").addEventListener("click", () => { ZP.stop = true; $("#z-status").textContent = "Останавливаю…"; });
  const ex = zState().export || {};
  if (ex.format) $("#z-format").value = ex.format === "1080x1080" ? "under" : ex.format;
  if (ex.seconds) $("#z-seconds").value = ex.seconds;
  if (ex.n) $("#z-n").value = ex.n;
  if (ex.fps) $("#z-fps").value = ex.fps;
  for (const [id, k] of [["z-snd", "sound"], ["z-vary", "vary"], ["z-use", "use"]]) if (k in ex) $("#" + id).checked = ex[k];
  zCanvasSize(); zRender(); zRestart(); zCount();
}
function zSaveExport() {
  zState().export = { format: $("#z-format").value, seconds: $("#z-seconds").value, n: $("#z-n").value, fps: $("#z-fps").value,
    sound: $("#z-snd").checked, vary: $("#z-vary").checked, use: $("#z-use").checked };
  scheduleSave();
}
// «Под нарезку» — ровно размер нижней части кадра из настроек монтажа, чтобы ничего не обрезалось
function zSize(v = $("#z-format").value) {
  if (v !== "under") return v.split("x").map(Number);
  const [W, H] = String(S.out_width && S.out_height ? `${S.out_width}x${S.out_height}` : "1080x1920").split("x").map(Number);
  const ev = (x) => Math.round(x / 2) * 2;
  const f = S.main_format || "ratio";
  const mh = f === "ratio" ? ev((H * Math.max(10, Math.min(90, Number(S.main_ratio) || 50))) / 100)
    : ev(Math.max(H * 0.2, Math.min(H * 0.8, W / (MAIN_FORMATS[f] || 16 / 9))));
  return [ev(W), ev(H - mh)];
}
function zFormatLabel() {
  const o = $('#z-format option[value="under"]');
  if (o) { const [w, h] = zSize("under"); o.textContent = `Под нарезку, ${w} × ${h}`; }
}
function zCanvasSize() {
  zFormatLabel();
  const [w, h] = zSize();
  const c = $("#z-canvas");
  c.width = Math.round(540 * w / Math.max(w, h)); c.height = Math.round(540 * h / Math.max(w, h));
  $(".z-canvas-wrap").classList.toggle("tall", h > w);
}
const zFmt = (v) => (typeof v === "number" ? (Math.abs(v) < 1 && v !== 0 ? v.toFixed(3).replace(/0+$/, "") : String(+v.toFixed(2))) : String(v));
function zRender() {
  const z = zState(), p = zParams();
  for (const b of $$("[data-zmode]")) b.classList.toggle("on", b.dataset.zmode === z.mode);
  $("#z-mode-name").textContent = Zalip.MODES[z.mode].name;
  $("#z-mode-desc").textContent = Zalip.MODES[z.mode].desc;
  const fields = Zalip.schema(z.mode);
  const colors = fields.filter((f) => f.type === "color");
  const other = fields.filter((f) => f.type !== "color");
  $("#z-fields").innerHTML = other.map((f) => {
    if (f.type === "range") return `<div class="field"><span class="field-label">${esc(f.label)}</span><div class="range-row"><input type="range" min="${f.min}" max="${f.max}" step="${f.step}" value="${esc(p[f.k])}" data-zk="${f.k}" aria-label="${esc(f.label)}"><b data-zv="${f.k}">${zFmt(p[f.k])}</b></div></div>`;
    if (f.type === "bool") return `<label class="switch-row"><span>${esc(f.label)}</span><input type="checkbox" class="switch" data-zk="${f.k}" ${p[f.k] ? "checked" : ""}></label>`;
    if (f.type === "select") return `<div class="field"><span class="field-label">${esc(f.label)}</span><select data-zk="${f.k}">${f.options.map(([v, l]) => `<option value="${v}"${p[f.k] === v ? " selected" : ""}>${esc(l)}</option>`).join("")}</select></div>`;
    if (f.type === "text") return `<div class="field"><span class="field-label">${esc(f.label)}</span><input type="text" data-zk="${f.k}" value="${esc(p[f.k] || "")}" placeholder="${esc(f.ph || "")}" spellcheck="false"></div>`;
    return "";
  }).join("") + `<div class="colors">${colors.map((f) => `<div class="field"><span class="field-label">${esc(f.label)}</span><input type="color" class="color" data-zk="${f.k}" value="${esc(p[f.k])}"></div>`).join("")}</div>`;
}
async function zCount() {
  const i = await api("zalip_info");
  $("#z-count").textContent = `В папке роликов: ${i.count}`;
}
async function zGenerate() {
  if (ZP.busy) return;
  await flushSave();
  const z = zState();
  const [w, h] = zSize();
  const seconds = Math.max(3, Math.min(600, Number($("#z-seconds").value) || 60));
  const n = Math.max(1, Math.min(200, Number($("#z-n").value) || 1));
  const fps = Number($("#z-fps").value) || 30;
  const vary = $("#z-vary").checked;
  ZP.busy = true; ZP.stop = false;
  $("#z-go").disabled = true; $("#z-stop").hidden = false;
  let done = 0;
  try {
    for (let i = 0; i < n && !ZP.stop; i++) {
      const params = { ...zParams() };
      const seed = vary ? (Date.now() + i * 7919) | 0 : z.seed;
      if (vary) {
        // другой старт и другие цвета, остальное как настроено
        const r = Zalip.randomize(z.mode, seed);
        for (const f of Zalip.schema(z.mode)) if ((f.type === "color" && f.k !== "bg") || f.k === "hue" || f.k === "palette") params[f.k] = r[f.k];
      }
      const t0 = performance.now();
      const res = await Zalip.exportVideo({ mode: z.mode, params, seed, w, h, fps, seconds, sound: $("#z-snd").checked, name: Zalip.MODES[z.mode].name },
        api, (f) => {
          $("#z-bar").style.width = `${((i + f) / n) * 100}%`;
          const el = (performance.now() - t0) / 1000, left = f > 0.02 ? el / f - el : 0;
          $("#z-status").textContent = `Ролик ${i + 1} из ${n}: ${Math.round(f * 100)}%` + (left ? ` · осталось ~${Math.ceil(left)} с` : "");
        }, () => ZP.stop);
      if (res && res.ok) { done++; zCount(); }
      else if (res && !res.cancelled) { toast("Не получилось: " + (res.error || "ошибка"), true); break; }
    }
    if (done && $("#z-use").checked) {
      const r = await api("zalip_use_as_filler");
      S.filler_dir = r.settings.filler_dir; S.filler_enabled = true; FILLERS = r.fillers; renderSide();
    }
    $("#z-status").textContent = done ? `Готово роликов: ${done}.` + ($("#z-use").checked ? " Папка подставлена как сдвг-видео для нарезки." : "") : "Остановлено.";
    if (done) toast(`Залипалок готово: ${done}`);
  } catch (e) {
    toast("Ошибка генератора: " + e.message, true);
  } finally {
    ZP.busy = false;
    $("#z-go").disabled = false; $("#z-stop").hidden = true;
    $("#z-bar").style.width = done ? "100%" : "0";
  }
}

async function boot() {
  wire();
  const init = await api("init");
  // пока настройки грузились, на странице залипалок уже могли что-то выбрать — не затираем это
  const early = S.zalip;
  S = init.settings;
  if (early) S.zalip = { ...(S.zalip || {}), ...early };
  applyTheme(S.theme);
  FILLERS = init.fillers;
  REDIRECT = init.redirect;
  FONTS = init.fonts || [];
  SPEECH = init.speech !== false;
  MODELS = init.models || [];
  PRESETS = init.presets || [];
  injectFonts();
  renderPresets();
  renderStats();
  fillForm();
  renderSegs();
  renderModeParams();
  renderMonHints();
  $("#preview-line").textContent = init.preview;
  renderSide();
  await poll();
  setInterval(poll, 600);
}

if (window.__SLOP__) boot();
else window.addEventListener("pywebviewready", boot);

// ------------------------------------------------------------ записи стримов: выбор прошлого эфира и разбор по реакции чата
const VOD = { login: "", name: "", avatar: "", list: [], cur: null, sel: new Set(), timer: null, minScore: 30 };
const fmtHMS = (sec) => { sec = Math.max(0, Math.round(sec)); const h = Math.floor(sec / 3600), m = Math.floor(sec % 3600 / 60), s = sec % 60; return (h ? h + ":" + String(m).padStart(2, "0") : m) + ":" + String(s).padStart(2, "0"); };
const fmtDate = (iso) => { const d = new Date(iso); return isNaN(d) ? "" : `${d.getDate()} ${MON[d.getMonth()]} ${d.getFullYear()}`; };
function vodTwitchT(sec) { sec = Math.round(sec); return `${Math.floor(sec / 3600)}h${Math.floor(sec % 3600 / 60)}m${sec % 60}s`; }
function scoreColor(s) { return s >= 80 ? "var(--live)" : s >= 55 ? "var(--accent)" : s >= 30 ? "var(--warn)" : "var(--faint)"; }
function renderVodChips() {
  const names = ((LAST.monitor && LAST.monitor.streamers) || []).filter((s) => s.kind === "twitch");
  setHTML($("#vod-chips"), names.length ? `<span class="hint">Из «Стримеров»:</span>` + names.map((s) =>
    `<button class="vod-chip${s.key === VOD.login ? " on" : ""}" data-vodlogin="${esc(s.key)}">${s.avatar ? `<img src="${esc(s.avatar)}" alt="">` : ""}${esc(s.name)}</button>`).join("") : "");
}
async function vodLoad(text) {
  text = (text || $("#vod-input").value || "").trim();
  if (!text) return $("#vod-input").focus();
  $("#vod-input").value = text;
  setHTML($("#vod-list"), `<div class="empty small">Загружаю записи…</div>`);
  const r = await api("vod_list", text);
  if (!r.ok) { setHTML($("#vod-list"), ""); return toast(r.error, true); }
  Object.assign(VOD, { login: r.login, name: r.name, avatar: r.avatar, list: r.vods });
  renderVodChips();
  setHTML($("#vod-list"), r.vods.length ? r.vods.map((v) => `<button class="vod-card" data-vodid="${esc(v.id)}">
      <div class="vod-thumb">${v.thumb ? `<img src="${esc(v.thumb)}" alt="" loading="lazy">` : icon("film", 22)}<em>${fmtHMS(v.duration)}</em></div>
      <b title="${esc(v.title)}">${esc(v.title || "Без названия")}</b>
      <span>${fmtDate(v.created)}${v.game ? " · " + esc(v.game) : ""}${v.views ? " · " + fmtNum(v.views) + " просм." : ""}</span></button>`).join("")
    : `<div class="empty small">У ${esc(r.name)} нет сохранённых записей. Twitch хранит записи 7–60 дней, и стример может их выключить.</div>`);
  $("#vod-list-head").textContent = `Записи ${r.name}`;
  $("#vod-pick").hidden = false; $("#vod-an").hidden = true;
}
async function vodAnalyze(id) {
  const v = VOD.list.find((x) => String(x.id) === String(id));
  if (!v) return;
  VOD.cur = v; VOD.sel = new Set();
  $("#vod-pick").hidden = true; $("#vod-an").hidden = false;
  setHTML($("#vod-an-head"), `<button class="icon-btn" id="vod-back" title="К списку записей" aria-label="Назад">‹</button>
    <div class="vod-thumb sm">${v.thumb ? `<img src="${esc(v.thumb)}" alt="">` : ""}</div>
    <div class="vod-an-t"><b>${esc(v.title || "Без названия")}</b><span>${esc(VOD.name)} · ${fmtDate(v.created)} · ${fmtHMS(v.duration)}${v.game ? " · " + esc(v.game) : ""}</span></div>
    <button class="btn ghost small" data-vodopen="0">Открыть на Twitch</button>`);
  await api("vod_analyze", v.id, v.duration, Number($("#vod-len").value) || 45);
  vodPoll();
}
async function vodPoll() {
  clearTimeout(VOD.timer);
  const a = await api("vod_state");
  if (!a) return;
  renderVodAnalysis(a);
  if (a.state === "chat" && !$("#page-vods").hidden) VOD.timer = setTimeout(vodPoll, 700);
}
function renderVodAnalysis(a) {
  VOD.an = a;
  const busy = a.state === "chat";
  $("#vod-progress").hidden = !busy;
  if (busy) {
    $("#vod-bar").style.width = `${Math.round(a.progress * 100)}%`;
    $("#vod-pstatus").textContent = `Собираю чат записи… ${Math.round(a.progress * 100)}% · сообщений: ${fmtNum(a.count)}`;
  }
  if (a.state === "error") { setHTML($("#vod-moments"), `<div class="mon-error">${esc(a.error)}</div>`); return; }
  if (a.state !== "done") { setHTML($("#vod-moments"), ""); drawVodChart(null); return; }
  drawVodChart(a);
  const list = a.moments.filter((m) => m.score >= VOD.minScore);
  $("#vod-found").textContent = `Найдено моментов: ${a.moments.length} · по чату (${fmtNum(a.count)} сообщений)`;
  setHTML($("#vod-moments"), list.map((m) => {
    const on = VOD.sel.has(m.start);
    return `<div class="vm${on ? " on" : ""}" data-vm="${m.start}">
      <label class="vm-check"><input type="checkbox" data-vmsel="${m.start}" ${on ? "checked" : ""} aria-label="Выбрать момент"></label>
      <div class="vm-score" style="--c:${scoreColor(m.score)};--p:${m.score}"><b>${m.score}</b><span>${esc(m.label)}</span></div>
      <div class="vm-body">
        <div class="vm-top"><b>${fmtHMS(m.start)} – ${fmtHMS(m.start + m.len)}</b><em class="vm-mood">${esc(m.mood)}</em>
          <span class="hint">чат ×${m.ratio} от обычного · ${m.msgs} сообщ. · смех ${m.laughs}${m.hype ? ` · хайп ${m.hype}` : ""}</span></div>
        <div class="vm-parts">${vmParts(m)}</div>
        <div class="vm-tags">${m.top.map(([w, k]) => `<span>${esc(w)} <i>×${k}</i></span>`).join("")}</div>
        <div class="vm-sample">${m.sample.map((t) => `<span>${esc(t)}</span>`).join("")}</div>
      </div>
      <button class="btn ghost small" data-vodopen="${m.start}" title="Посмотреть этот момент на Twitch">Смотреть</button>
    </div>`;
  }).join("") || `<div class="empty small">Нет моментов с оценкой от ${VOD.minScore}.</div>`);
  vodSelInfo();
}
// составляющие оценки: реакция чата, смех, хайп
function vmParts(m) {
  const n = Math.max(1, m.msgs);
  const parts = [["Реакция чата", Math.min(100, Math.round(m.ratio * 8))], ["Смех", Math.min(100, Math.round(m.laughs / n * 160))], ["Хайп", Math.min(100, Math.round(m.hype / n * 200))]];
  return parts.map(([k, v]) => `<span class="vp"><i>${k}</i><u><b style="width:${v}%"></b></u><em>${v}</em></span>`).join("");
}
function vodSelInfo() {
  const n = VOD.sel.size;
  $("#vod-cut").disabled = !n;
  $("#vod-cut").textContent = n ? `Нарезать выбранные (${n})` : "Отметьте моменты";
}
function drawVodChart(a) {
  const cv = $("#vod-chart"), ctx = cv.getContext("2d");
  const W = cv.width = cv.clientWidth * 2, H = cv.height = cv.clientHeight * 2;
  ctx.clearRect(0, 0, W, H);
  if (!a || !a.chart.length) return;
  const css = getComputedStyle(document.documentElement), v = (k) => css.getPropertyValue(k).trim();
  const col = (s) => s >= 80 ? v("--live") : s >= 55 ? v("--accent") : s >= 30 ? v("--warn") || "#F2B544" : v("--faint");
  const n = a.chart.length, bw = W / n, top = 26;
  // активность чата — заливка под кривой
  const g = ctx.createLinearGradient(0, top, 0, H);
  g.addColorStop(0, "rgba(160,170,255,0.55)"); g.addColorStop(1, "rgba(160,170,255,0.06)");
  ctx.fillStyle = g;
  ctx.beginPath(); ctx.moveTo(0, H);
  a.chart.forEach((y, i) => ctx.lineTo(i * bw + bw / 2, H - y * (H - top)));
  ctx.lineTo(W, H); ctx.closePath(); ctx.fill();
  // моменты: высота отметки — оценка
  for (const m of [...a.moments].sort((x, y) => x.score - y.score)) {
    if (m.score < VOD.minScore) continue;
    const x = (m.start + m.len / 2) / a.duration * W, sel = VOD.sel.has(m.start), c = sel ? "#ffffff" : col(m.score);
    const y = H - (H - top) * (0.25 + 0.75 * m.score / 100);
    ctx.globalAlpha = m.score >= 30 || sel ? 1 : 0.45;
    ctx.fillStyle = c; ctx.fillRect(x - 1.5, y, 3, H - y);
    ctx.beginPath(); ctx.arc(x, y, sel ? 9 : 7, 0, Math.PI * 2); ctx.fill();
  }
  ctx.globalAlpha = 1;
}
document.addEventListener("click", async (e) => {
  if (e.target.closest("#vod-go")) return vodLoad();
  const lg = e.target.closest("[data-vodlogin]");
  if (lg) return vodLoad(lg.dataset.vodlogin);
  const card = e.target.closest("[data-vodid]");
  if (card) return vodAnalyze(card.dataset.vodid);
  if (e.target.closest("#vod-back")) { api("vod_cancel"); $("#vod-pick").hidden = false; $("#vod-an").hidden = true; return; }
  const op = e.target.closest("[data-vodopen]");
  if (op && VOD.cur) return api("open_url", `https://www.twitch.tv/videos/${VOD.cur.id}` + (Number(op.dataset.vodopen) ? `?t=${vodTwitchT(op.dataset.vodopen)}` : ""));
  const top = e.target.closest("[data-vodtop]");
  if (top && VOD.an) {
    const k = Number(top.dataset.vodtop);
    VOD.sel = new Set(VOD.an.moments.filter((m) => m.score >= VOD.minScore).slice(0, k || 999).map((m) => m.start));
    if (top.dataset.vodtop === "0") VOD.sel = new Set();
    return renderVodAnalysis(VOD.an);
  }
  if (e.target.closest("#vod-cut")) {
    const picks = VOD.an.moments.filter((m) => VOD.sel.has(m.start)).sort((x, y) => x.start - y.start).map((m) => [m.start, m.len, m.score]);
    await flushSave();
    const r = await api("vod_cut", picks, `${VOD.name} — ${VOD.cur.title}`.slice(0, 90));
    if (!r.ok) return toast(r.error, true);
    toast(`В нарезку отправлено моментов: ${r.added}. Оформление — по настройкам справа`);
    poll();
  }
  const row = e.target.closest("[data-vm]");
  if (row && !e.target.closest("button, input, label")) { const cb = $("[data-vmsel]", row); cb.checked = !cb.checked; cb.dispatchEvent(new Event("change", { bubbles: true })); }
});
document.addEventListener("change", async (e) => {
  const cb = e.target.closest("[data-vmsel]");
  if (cb) {
    const k = Number(cb.dataset.vmsel);
    if (cb.checked) VOD.sel.add(k); else VOD.sel.delete(k);
    cb.closest(".vm").classList.toggle("on", cb.checked);
    drawVodChart(VOD.an); vodSelInfo();
    return;
  }
  if (e.target.id === "vod-len" && VOD.an && VOD.an.state === "done") {
    const a = await api("vod_rescore", Number(e.target.value) || 45);
    VOD.sel = new Set();
    if (a) renderVodAnalysis(a);
  }
  if (e.target.id === "vod-min") { VOD.minScore = Number(e.target.value) || 0; if (VOD.an) renderVodAnalysis(VOD.an); }
});
document.addEventListener("keydown", (e) => { if (e.target.id === "vod-input" && e.key === "Enter") vodLoad(); });

// ------------------------------------------------------------ готовые ролики: галерея
const GAL = { items: [], sel: new Set(), filter: "all", q: "" };
async function galLoad() {
  const r = await api("gallery");
  GAL.items = r.items || [];
  GAL.root = r.root;
  for (const p of [...GAL.sel]) if (!GAL.items.some((x) => x.path === p)) GAL.sel.delete(p);
  renderGallery();
}
function galVisible() {
  const q = GAL.q.trim().toLowerCase();
  return GAL.items.filter((it) => (GAL.filter === "all" || (GAL.filter === "new" ? !it.published && !it.queued : GAL.filter === "posted" ? it.published : GAL.filter === "zalip" ? it.zalip : !it.zalip))
    && (!q || (it.name + " " + it.folder).toLowerCase().includes(q)));
}
function renderGallery() {
  if ($("#page-gallery").hidden) return;
  const list = galVisible();
  const n = (f) => GAL.items.filter(f).length;
  $("#gal-stats").textContent = GAL.items.length ? `${GAL.items.length} роликов · выложено ${n((x) => x.published)} · в очереди ${n((x) => x.queued)}` : "";
  for (const b of $$("[data-galf]")) b.classList.toggle("on", b.dataset.galf === GAL.filter);
  const html = list.map((it) => {
    const on = GAL.sel.has(it.path);
    const d = new Date(it.mtime * 1000);
    const badge = it.published ? `<em class="gb ok">выложен${it.published > 1 ? ` ×${it.published}` : ""}</em>` : it.queued ? '<em class="gb q">в очереди</em>' : '<em class="gb new">новый</em>';
    return `<div class="gal-card${on ? " on" : ""}" data-gal="${esc(it.path)}">
      <div class="gal-thumb">${calThumb(it.path)}<label class="gal-check"><input type="checkbox" data-galsel="${esc(it.path)}" ${on ? "checked" : ""} aria-label="Выбрать"></label>
        ${badge}${it.mat ? '<em class="gb mat" title="В речи есть мат — на YouTube не пойдёт">мат</em>' : ""}
        <button class="gal-play" data-galopen="${esc(it.path)}" title="Посмотреть" aria-label="Посмотреть">▶</button></div>
      <b title="${esc(it.name)}">${esc(it.name)}</b>
      <span>${d.getDate()} ${MON[d.getMonth()]}, ${hhmm(d)} · ${it.mb} МБ${it.folder ? " · " + esc(it.folder) : ""}</span>
      <div class="gal-act"><button class="link" data-galreveal="${esc(it.path)}">Папка</button><button class="link" data-galpost="${esc(it.path)}">Выложить</button><button class="link" data-galplan="${esc(it.path)}">В календарь</button></div>
    </div>`;
  }).join("");
  const g = $("#gal-grid");
  if (g._h !== html) { g._h = html; g.innerHTML = html; }
  $("#gal-empty").hidden = list.length > 0;
  const k = GAL.sel.size;
  $("#gal-bar").hidden = !k;
  $("#gal-selinfo").textContent = `Выбрано: ${k}`;
}
async function galPost(paths, start) {
  if (!ACCOUNTS.length) return toast("Сначала подключите TikTok или YouTube на странице «Публикация»", true);
  await flushSave();
  const r = await api("tt_upload_files", start || 0, paths);
  if (!r.ok) return r.error && toast(r.error, true);
  toast(start ? `Запланировано публикаций: ${r.added}` : `В очередь публикаций: ${r.added}`);
  GAL.sel.clear(); poll(); galLoad();
}
function galPlanModal(paths) {
  const t = new Date(Date.now() + 30 * 60000);
  const rule = S.tt_schedule === "slots" ? "по вашим слотам" : S.tt_schedule === "smart" ? "в случайное время окна, с учётом прогрева" : `каждые ${S.tt_interval || 0} мин`;
  modal(`Запланировать ${paths.length} ${paths.length === 1 ? "ролик" : paths.length < 5 ? "ролика" : "роликов"}`, `<div class="grid2">
      <div class="field"><label class="field-label" for="gp-d">Начиная с дня</label><input type="date" id="gp-d" value="${toLocalInput(t.getTime() / 1000).slice(0, 10)}"></div>
      <div class="field"><label class="field-label" for="gp-t">и времени</label><input type="time" id="gp-t" value="${hhmm(t)}"></div></div>
    <p class="hint">Дальше — ${rule} на каждом аккаунте. Поменять можно в «Календаре».</p>`, [
    { text: "Отмена" },
    { text: "Запланировать", cls: "accent", on: () => {
      const st = new Date(`${$("#gp-d").value}T${$("#gp-t").value || "12:00"}`);
      if (isNaN(st)) return toast("Укажите день и время", true);
      galPost(paths, Math.max(st.getTime(), Date.now()) / 1000);
    } },
  ]);
}
document.addEventListener("click", async (e) => {
  const f = e.target.closest("[data-galf]");
  if (f) { GAL.filter = f.dataset.galf; return renderGallery(); }
  const o = e.target.closest("[data-galopen]");
  if (o) return api("gallery_open", o.dataset.galopen, false);
  const rv = e.target.closest("[data-galreveal]");
  if (rv) return api("gallery_open", rv.dataset.galreveal, true);
  const ps = e.target.closest("[data-galpost]");
  if (ps) return galPost([ps.dataset.galpost]);
  const pl = e.target.closest("[data-galplan]");
  if (pl) return galPlanModal([pl.dataset.galplan]);
  if (e.target.closest("#gal-refresh")) return galLoad();
  if (e.target.closest("#gal-folder")) return api("open_path", GAL.root);
  if (e.target.closest("#gal-all")) { for (const it of galVisible()) GAL.sel.add(it.path); return renderGallery(); }
  if (e.target.closest("#gal-none")) { GAL.sel.clear(); return renderGallery(); }
  if (e.target.closest("#gal-bpost")) return galPost([...GAL.sel]);
  if (e.target.closest("#gal-bplan")) return galPlanModal([...GAL.sel]);
  if (e.target.closest("#gal-bdel")) {
    const k = GAL.sel.size;
    return modal("Удалить ролики?", `<p class="note">${k} ${k === 1 ? "файл" : "файлов"} будет удалено с диска без корзины.</p>`, [
      { text: "Отмена" },
      { text: "Удалить", cls: "accent", on: async () => { const n = await api("gallery_delete", [...GAL.sel]); toast(`Удалено: ${n}`); GAL.sel.clear(); galLoad(); } },
    ]);
  }
  const card = e.target.closest("[data-gal]");
  if (card && !e.target.closest("button, input, label")) {
    const p = card.dataset.gal;
    if (GAL.sel.has(p)) GAL.sel.delete(p); else GAL.sel.add(p);
    renderGallery();
  }
});
document.addEventListener("change", (e) => {
  const c = e.target.closest("[data-galsel]");
  if (!c) return;
  if (c.checked) GAL.sel.add(c.dataset.galsel); else GAL.sel.delete(c.dataset.galsel);
  renderGallery();
});
document.addEventListener("input", (e) => { if (e.target.id === "gal-q") { GAL.q = e.target.value; renderGallery(); } });

// ------------------------------------------------------------ статистика: своя работа по дням
async function renderWorkStats() {
  const w = await api("work_stats", 14);
  const box = $("#work-chart");
  if (!box) return;
  const mx = Math.max(1, ...w.made, ...w.posted);
  const bars = w.days.map((d, i) => {
    const dd = new Date(d + "T12:00:00");
    return `<div class="wc-col" title="${dd.getDate()} ${MON[dd.getMonth()]}: сделано ${w.made[i]}, выложено ${w.posted[i]}">
      <div class="wc-bars"><i class="m" style="height:${w.made[i] / mx * 100}%"></i><i class="p" style="height:${w.posted[i] / mx * 100}%"></i></div>
      <span>${dd.getDate()}</span></div>`;
  }).join("");
  const sum = (a) => a.reduce((x, y) => x + y, 0);
  setHTML(box, `<div class="wc-head"><h2>Моя работа за 2 недели</h2>
      <div class="wc-leg"><span><i class="m"></i>сделано роликов: <b>${sum(w.made)}</b></span><span><i class="p"></i>выложено: <b>${sum(w.posted)}</b></span>
      <span>всего в папке: <b>${w.total}</b>, из них выложено <b>${w.published}</b></span></div></div>
    <div class="wc-grid">${bars}</div>`);
}
