/* SlopMaker — генератор залипалок.
   Физика, отрисовка и звук в одном месте: этот же код крутит живой предпросмотр
   и рендерит кадры ролика, поэтому в видео будет ровно то, что видно в превью.
   Мир: контейнер радиусом ~1, ось Y вниз (гравитация +y). */
"use strict";

const Zalip = (() => {
  const TAU = Math.PI * 2;

  // ---------------------------------------------------------- утилиты
  function rng(seed) {
    let a = seed >>> 0;
    return () => {
      a = (a + 0x6D2B79F5) | 0;
      let t = Math.imul(a ^ (a >>> 15), 1 | a);
      t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t;
      return ((t ^ (t >>> 14)) >>> 0) / 4294967296;
    };
  }
  const clamp = (x, a, b) => Math.max(a, Math.min(b, x));
  const wrap = (a) => { a %= TAU; if (a > Math.PI) a -= TAU; if (a < -Math.PI) a += TAU; return a; };
  function hex2rgb(h) {
    const n = parseInt(String(h || "#ffffff").replace("#", "").padEnd(6, "0").slice(0, 6), 16);
    return [(n >> 16) & 255, (n >> 8) & 255, n & 255];
  }
  function mix(c1, c2, t) {
    const a = hex2rgb(c1), b = hex2rgb(c2);
    return `rgb(${Math.round(a[0] + (b[0] - a[0]) * t)},${Math.round(a[1] + (b[1] - a[1]) * t)},${Math.round(a[2] + (b[2] - a[2]) * t)})`;
  }
  const hsl = (h, s = 90, l = 60, a = 1) => `hsla(${((h % 360) + 360) % 360},${s}%,${l}%,${a})`;
  function ringColor(p, i, n, t) {
    if (p.palette === "rainbow") return hsl(p.hue + (i / Math.max(1, n)) * 300 + t * 20);
    return mix(p.colorIn, p.colorOut, n > 1 ? i / (n - 1) : 0);
  }

  // общие параметры для всех режимов
  const COMMON = [
    { k: "bg", label: "Фон", type: "color", def: "#07080B" },
    { k: "ballColor", label: "Цвет шарика", type: "color", def: "#7CFFB2" },
    { k: "trail", label: "След шарика", type: "range", min: 0, max: 60, step: 1, def: 16 },
    { k: "speed", label: "Скорость времени", type: "range", min: 0.4, max: 2.5, step: 0.05, def: 1 },
    { k: "bgStyle", label: "Фон", type: "select", def: "glow", options: [["solid", "Однотонный"], ["glow", "Мягкое свечение"], ["stars", "Звёзды"], ["grid", "Сетка"], ["aurora", "Переливы"]] },
    { k: "title", label: "Заголовок сверху (белый)", type: "text", def: "", ph: "СМОЖЕТ ЛИ ШАРИК" },
    { k: "title2", label: "Вторая строка (жёлтая)", type: "text", def: "", ph: "ВЫБРАТЬСЯ?" },
  ];
  const PALETTE = [
    { k: "palette", label: "Цвета колец", type: "select", def: "gradient", options: [["gradient", "Переход изнутри наружу"], ["rainbow", "Радуга"]] },
    { k: "colorIn", label: "Цвет внутри", type: "color", def: "#FFD23F" },
    { k: "colorOut", label: "Цвет снаружи", type: "color", def: "#FF5E1A" },
    { k: "hue", label: "Оттенок радуги", type: "range", min: 0, max: 360, step: 1, def: 200 },
  ];

  // ---------------------------------------------------------- шарик и столкновения
  function makeBall(x, y, vx, vy, r, color) { return { x, y, vx, vy, r, color, trail: [], alive: true }; }

  function stepBall(b, g, dt) {
    b.vy += g * dt;
    b.x += b.vx * dt;
    b.y += b.vy * dt;
  }
  // отражение от окружности радиуса R изнутри; true — был удар
  function bounceInside(b, R, minSpeed, kick = 1) {
    const d = Math.hypot(b.x, b.y);
    if (d + b.r < R) return false;
    const nx = b.x / (d || 1), ny = b.y / (d || 1);
    const vn = b.vx * nx + b.vy * ny;
    if (vn > 0) {
      b.vx -= 2 * vn * nx;
      b.vy -= 2 * vn * ny;
      const sp = Math.hypot(b.vx, b.vy);
      const want = Math.max(minSpeed, sp * kick);
      b.vx *= want / (sp || 1);
      b.vy *= want / (sp || 1);
    }
    b.x = nx * (R - b.r - 1e-4);
    b.y = ny * (R - b.r - 1e-4);
    return true;
  }
  // попадает ли шарик в проход (угол прохода gapAng, полуширина half)
  function inGap(b, R, gapAng, half) {
    const a = Math.atan2(b.y, b.x);
    const marg = Math.asin(clamp(b.r / R, 0, 1));
    return Math.abs(wrap(a - gapAng)) < half - marg;
  }
  function pushTrail(b, n) {
    if (n <= 0) { b.trail.length = 0; return; }
    b.trail.push(b.x, b.y);
    while (b.trail.length > n * 2) b.trail.splice(0, 2);
  }

  // ---------------------------------------------------------- отрисовка
  // стиль фона задаёт Run.draw перед отрисовкой кадра (общий для всех режимов)
  let BG_STYLE = "solid", BG_T = 0;
  function paintBackground(ctx, W, H, bg) {
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);
    const m = Math.min(W, H);
    if (BG_STYLE === "glow" || BG_STYLE === "aurora") {
      const g = ctx.createRadialGradient(W / 2, H / 2, 0, W / 2, H / 2, Math.max(W, H) * 0.7);
      g.addColorStop(0, "rgba(120,140,255,0.10)"); g.addColorStop(0.6, "rgba(60,40,120,0.05)"); g.addColorStop(1, "rgba(0,0,0,0.35)");
      ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    }
    if (BG_STYLE === "aurora") {
      for (let i = 0; i < 3; i++) {
        const x = W * (0.5 + 0.35 * Math.sin(BG_T * 0.21 + i * 2.1)), y = H * (0.5 + 0.35 * Math.cos(BG_T * 0.17 + i * 1.7));
        const g = ctx.createRadialGradient(x, y, 0, x, y, m * 0.6);
        g.addColorStop(0, `hsla(${(BG_T * 12 + i * 120) % 360},90%,60%,0.13)`); g.addColorStop(1, "rgba(0,0,0,0)");
        ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
      }
    }
    if (BG_STYLE === "stars") {
      const r = rng(7);
      for (let i = 0; i < 160; i++) {
        const x = r() * W, y = r() * H, tw = 0.35 + 0.65 * Math.abs(Math.sin(BG_T * (0.5 + r()) + i));
        ctx.globalAlpha = tw * (0.3 + r() * 0.7);
        ctx.fillStyle = "#fff";
        const sz = m * (0.0015 + r() * 0.0025);
        ctx.fillRect(x, y, sz, sz);
      }
      ctx.globalAlpha = 1;
    }
    if (BG_STYLE === "grid") {
      const step = m / 14, off = (BG_T * step * 0.25) % step;
      ctx.strokeStyle = "rgba(255,255,255,0.05)"; ctx.lineWidth = Math.max(1, m * 0.0015);
      ctx.beginPath();
      for (let x = (W / 2) % step; x < W; x += step) { ctx.moveTo(x, 0); ctx.lineTo(x, H); }
      for (let y = off; y < H; y += step) { ctx.moveTo(0, y); ctx.lineTo(W, y); }
      ctx.stroke();
      const g = ctx.createRadialGradient(W / 2, H / 2, m * 0.2, W / 2, H / 2, Math.max(W, H) * 0.75);
      g.addColorStop(0, "rgba(0,0,0,0)"); g.addColorStop(1, "rgba(0,0,0,0.6)");
      ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);
    }
  }
  // заголовок над ареной: белая и жёлтая строки, жирный шрифт с обводкой — как у клип-каналов
  function drawTitle(ctx, W, H, t1, t2) {
    const lines = [[String(t1 || "").trim().toUpperCase(), "#FFFFFF"], [String(t2 || "").trim().toUpperCase(), "#FFD400"]].filter((x) => x[0]);
    if (!lines.length) return;
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    const m = Math.min(W, H), tall = H > W * 1.2;
    let size = m * (tall ? 0.085 : 0.07);
    const font = (s) => `900 ${s}px "Montserrat Black", "Montserrat ExtraBold", Inter, sans-serif`;
    ctx.font = font(size);
    const widest = Math.max(...lines.map((l) => ctx.measureText(l[0]).width));
    if (widest > W * 0.9) size *= W * 0.9 / widest;
    ctx.font = font(size);
    ctx.textAlign = "center"; ctx.textBaseline = "middle"; ctx.lineJoin = "round";
    const top = tall ? H * 0.13 : H * 0.075;
    lines.forEach(([txt, col], i) => {
      const y = top + i * size * 1.12;
      ctx.lineWidth = size * 0.2; ctx.strokeStyle = "#000";
      ctx.strokeText(txt, W / 2, y);
      ctx.fillStyle = col; ctx.fillText(txt, W / 2, y);
    });
    ctx.restore();
  }
  function frame(ctx, W, H, bg) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    paintBackground(ctx, W, H, bg);
    const s = Math.min(W, H) * 0.46;
    ctx.setTransform(s, 0, 0, s, W / 2, H / 2);
    return s;
  }
  function drawBall(ctx, b, scale, trail = true) {
    if (trail && b.trail.length > 2) {
      const n = b.trail.length / 2;
      for (let i = 0; i < n; i++) {
        const a = (i + 1) / n;
        ctx.globalAlpha = a * 0.45;
        ctx.fillStyle = b.color;
        ctx.beginPath();
        ctx.arc(b.trail[i * 2], b.trail[i * 2 + 1], b.r * (0.35 + 0.65 * a), 0, TAU);
        ctx.fill();
      }
      ctx.globalAlpha = 1;
    }
    ctx.save();
    ctx.shadowColor = b.color;
    ctx.shadowBlur = Math.max(4, b.r * scale * 1.6);
    ctx.fillStyle = b.color;
    ctx.beginPath();
    ctx.arc(b.x, b.y, b.r, 0, TAU);
    ctx.fill();
    ctx.restore();
    ctx.fillStyle = "rgba(255,255,255,.55)";
    ctx.beginPath();
    ctx.arc(b.x - b.r * 0.3, b.y - b.r * 0.3, b.r * 0.32, 0, TAU);
    ctx.fill();
  }
  function arcWithGap(ctx, R, gapAng, half) {
    ctx.beginPath();
    ctx.arc(0, 0, R, gapAng + half, gapAng - half + TAU);
    ctx.stroke();
  }
  function drawParticles(ctx, parts) {
    for (const q of parts) {
      ctx.globalAlpha = clamp(q.life, 0, 1);
      ctx.fillStyle = q.c;
      ctx.fillRect(q.x - q.s / 2, q.y - q.s / 2, q.s, q.s);
    }
    ctx.globalAlpha = 1;
  }
  function stepParticles(parts, g, dt) {
    for (const q of parts) { q.vy += g * dt; q.x += q.vx * dt; q.y += q.vy * dt; q.life -= dt / q.ttl; }
    for (let i = parts.length - 1; i >= 0; i--) if (parts[i].life <= 0 || parts[i].y > 2.5) parts.splice(i, 1);
  }
  // текст в точке мира (x, y), размер в пикселях экрана
  function screenText(ctx, txt, x, y, px, color, W, H, s) {
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.font = `700 ${Math.max(10, Math.round(px))}px Inter, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.fillStyle = color;
    ctx.fillText(txt, W / 2 + x * s, H / 2 + y * s);
    ctx.restore();
  }
  function bigText(ctx, txt, color) {
    ctx.save();
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    const W = ctx.canvas.width, H = ctx.canvas.height;
    ctx.font = `800 ${Math.round(Math.min(W, H) * 0.09)}px "Montserrat ExtraBold", Inter, sans-serif`;
    ctx.textAlign = "center";
    ctx.textBaseline = "middle";
    ctx.lineWidth = Math.min(W, H) * 0.012;
    ctx.strokeStyle = "rgba(0,0,0,.8)";
    ctx.strokeText(txt, W / 2, H / 2);
    ctx.fillStyle = color;
    ctx.fillText(txt, W / 2, H / 2);
    ctx.restore();
  }

  // стенки спирали над и под точкой (rho, локальный угол phiL): радиусы ближайших витков и их наклон q = (dr/dθ)/r.
  // Снаружи спирали — кольцо до невидимой границы bound; хвост спирали уходит от конца до этой границы
  // и превращает кольцо в тупик, от которого шарик разворачивается обратно.
  function spiralGap(st, rho, phiL) {
    const ph = (((phiL % TAU) + TAU) % TAU) / TAU;
    const nb = Math.floor((rho - st.r0) / st.k - ph);
    let below, qb = 0, above, qa = 0, ins = true;
    if (nb < 0) below = -1;
    else { below = st.r0 + st.k * (ph + Math.min(nb, st.turns - 1)); qb = st.b / below; }
    const na = Math.max(0, nb + 1), out = na >= st.turns;
    if (!out) { above = Math.min(st.rim, st.r0 + st.k * (ph + na)); qa = st.b / above; }
    else {
      above = st.bound; ins = false;
      const a = ph * TAU;
      if (a < st.tailA) {
        const rt = st.rim + a * (st.b + a * st.tailC), sl = (st.b + 2 * a * st.tailC) / rt;   // плавно продолжает виток
        if (rho >= rt) { below = rt; qb = sl; } else { above = rt; qa = sl; ins = true; }
      }
    }
    return { below, above, qb, qa, out, ins };   // out — вне витков, ins — внутри спирали или под хвостом
  }

  // ---- «Спираль»: путь шарика, длина пути, удары
  function spiralPath(st, u) {
    if (u < 0) {   // в центре — к кристаллу
      const r = (st.r0 + st.k / 2) * Math.max(0, 1 + u), a = u * TAU * 0.15;
      return [r * Math.cos(a), r * Math.sin(a)];
    }
    const e = u - st.uTail, r = st.r0 + st.k * (u + 0.5) + (e > 0 ? st.tailC * e * e : 0), a = u * TAU;
    return [r * Math.cos(a), r * Math.sin(a)];
  }
  function spiralWorld(st, x, y) {
    const cr = Math.cos(st.rot), sr = Math.sin(st.rot);
    return [x * cr + y * sr, x * sr - y * cr];   // сначала зеркало по y, потом поворот
  }
  function spiralDebris(st, p, T, rnd, n, sp) {
    const [tx, ty] = spiralWorld(st, T.x, T.y), d = Math.hypot(tx, ty) || 1;
    const col = ringColor(p, T.ch / 4, st.turns, st.t);
    for (let q = 0; q < n; q++) {
      const a = rnd() * TAU, v = sp * (0.2 + rnd() * 0.8);
      st.parts.push({ x: tx, y: ty, vx: tx / d * v * 0.8 + Math.cos(a) * v * 0.6, vy: ty / d * v * 0.8 + Math.sin(a) * v * 0.6,
        life: 1, ttl: 1.2 + rnd() * 1.8, s: st.c * (0.1 + rnd() * 0.22), c: q % 3 ? col : "#CFE8FF" });
    }
  }
  // отскок от стенок спирали: ближайший виток снизу и сверху, нормаль учитывает наклон витка
  function spiralWalls(st, B, e) {
    const rho = Math.hypot(B.x, B.y);
    if (rho < 1e-6) return;
    const ur = [B.x / rho, B.y / rho], ut = [-ur[1], ur[0]];
    const g = spiralGap(st, rho, Math.atan2(B.y, B.x)), lim = st.br + st.half;
    const hit = (nx, ny, pen) => {
      B.x += nx * pen; B.y += ny * pen;
      const vn = B.vx * nx + B.vy * ny;
      if (vn < 0) { B.vx -= (1 + e) * vn * nx; B.vy -= (1 + e) * vn * ny; }
    };
    if (g.below >= 0) {
      const c = 1 / Math.sqrt(1 + g.qb * g.qb), d = (rho - g.below) * c;
      if (d < lim) hit((ur[0] - g.qb * ut[0]) * c, (ur[1] - g.qb * ut[1]) * c, lim - d);
    }
    if (g.above < 5) {
      const c = 1 / Math.sqrt(1 + g.qa * g.qa), d = (g.above - rho) * c;
      if (d < lim) hit(-(ur[0] - g.qa * ut[0]) * c, -(ur[1] - g.qa * ut[1]) * c, lim - d);
    }
  }
  // плитки: отскок от первой задетой, разбиваем пачку рядом с местом удара; кристалл — конец раунда
  function spiralTiles(st, B, p, ev, rnd, e) {
    if (Math.hypot(B.x, B.y) < st.gem + st.br) {
      st.gemOn = false; st.end = 1e-6;
      ev.push({ t: st.t, kind: "break", i: st.hits });
      const [gx, gy] = spiralWorld(st, 0, 0);
      for (let q = 0; q < 70; q++) {
        const a = rnd() * TAU, s = 0.3 + rnd() * 1.1;
        st.parts.push({ x: gx, y: gy, vx: Math.cos(a) * s, vy: Math.sin(a) * s, life: 1, ttl: 0.8 + rnd(),
          s: 0.012 + rnd() * 0.02, c: hsl(rnd() * 360, 80, 60) });
      }
      for (const b of st.balls) { b.vx = b.x * 2.5; b.vy = b.y * 2.5; }
      return true;
    }
    const tr = st.c * 0.47, reach = st.br + tr, span = Math.ceil(reach / st.c) + 1;
    const gx = Math.floor(B.x / st.c), gy = Math.floor(B.y / st.c);
    let best = null, bd = reach;
    for (let i = -span; i <= span; i++) {
      for (let j = -span; j <= span; j++) {
        const arr = st.grid.get((gx + i) * 4096 + gy + j);
        if (!arr) continue;
        for (const id of arr) {
          const T = st.tiles[id];
          if (T.hp <= 0) continue;
          const d = Math.hypot(B.x - T.x, B.y - T.y);
          if (d < bd) { bd = d; best = T; }
        }
      }
    }
    if (!best) return false;
    const nx = (B.x - best.x) / (bd || 1), ny = (B.y - best.y) / (bd || 1);
    B.x += nx * (reach - bd); B.y += ny * (reach - bd);
    const vn = B.vx * nx + B.vy * ny;
    if (vn < 0) { B.vx -= (1 + e) * vn * nx; B.vy -= (1 + e) * vn * ny; }
    if (st.cool > 0) return false;
    st.cool = 0.06;
    // разбиваем ближайшие к удару плитки
    const near = [];
    for (let i = -span - 1; i <= span + 1; i++) {
      for (let j = -span - 1; j <= span + 1; j++) {
        const arr = st.grid.get((gx + i) * 4096 + gy + j);
        if (arr) for (const id of arr) if (st.tiles[id].hp > 0) near.push(st.tiles[id]);
      }
    }
    near.sort((a, b) => Math.hypot(a.x - best.x, a.y - best.y) - Math.hypot(b.x - best.x, b.y - best.y));
    for (const T of near.slice(0, st.batch)) {
      T.hp--; st.hits++;
      if (!T.hp) st.left--;
      spiralDebris(st, p, T, rnd, T.hp ? 2 : 5, 0.35);
    }
    ev.push({ t: st.t, kind: "bounce", i: st.hits });
    return false;
  }

  // ---------------------------------------------------------- режимы
  const MODES = {
    // --------------------------------------------- 1. побег из колец
    rings: {
      name: "Побег из колец",
      desc: "Шарик пробивает кольца по одному через проходы, кольцо осыпается",
      params: [
        { k: "rings", label: "Колец", type: "range", min: 3, max: 40, step: 1, def: 16 },
        { k: "outer", label: "Внешний радиус", type: "range", min: 0.5, max: 1, step: 0.01, def: 0.95 },
        { k: "inner", label: "Внутренний радиус", type: "range", min: 0.12, max: 0.5, step: 0.01, def: 0.22 },
        { k: "gap", label: "Размер прохода, °", type: "range", min: 14, max: 120, step: 1, def: 42 },
        { k: "twist", label: "Сдвиг проходов (спираль), °", type: "range", min: 0, max: 45, step: 1, def: 14 },
        { k: "spin", label: "Вращение колец", type: "range", min: 0, max: 3, step: 0.05, def: 0.9 },
        { k: "alt", label: "Кольца крутятся в разные стороны", type: "bool", def: false },
        { k: "thick", label: "Толщина колец", type: "range", min: 0.2, max: 0.9, step: 0.05, def: 0.55 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.012, max: 0.08, step: 0.002, def: 0.028 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.4 },
        { k: "crumble", label: "Разрушение кольца", type: "select", def: "dots", options: [["dots", "Осыпается точками"], ["fade", "Тает"], ["none", "Исчезает"]] },
        ...PALETTE,
      ],
      create(p, rnd) {
        const n = p.rings | 0;
        const base = rnd() * TAU;
        const rings = [];
        for (let i = 0; i < n; i++) {
          const r = p.inner + (p.outer - p.inner) * (n > 1 ? i / (n - 1) : 0);
          rings.push({ r, gap0: base + (i * p.twist * Math.PI) / 180, dir: p.alt && i % 2 ? -1 : 1, alive: true, fade: 1 });
        }
        const a = rnd() * TAU;
        const ball = makeBall(0, 0, Math.cos(a) * 1.1, Math.sin(a) * 1.1 - 0.5, p.ballR, p.ballColor);
        const spacing = n > 1 ? (p.outer - p.inner) / (n - 1) : 0.1;
        return { rings, ball, parts: [], t: 0, spacing, left: n };
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        const half = (p.gap * Math.PI) / 360;
        const b = st.ball;
        stepBall(b, p.gravity, dt);
        const d = Math.hypot(b.x, b.y);
        // кольцо, внутри которого сейчас шарик
        let ring = null, idx = -1;
        for (let i = 0; i < st.rings.length; i++) {
          const R = st.rings[i];
          if (R.alive && R.r > d - b.r) { ring = R; idx = i; break; }
        }
        if (ring) {
          const ang = ring.gap0 + ring.dir * p.spin * st.t;
          if (d + b.r >= ring.r) {
            if (inGap(b, ring.r, ang, half)) {
              ring.alive = false;
              st.left--;
              ev.push({ t: st.t, kind: "break", i: idx, n: st.rings.length });
              if (p.crumble === "dots") {
                const cnt = Math.round(40 + ring.r * 90);
                const col = ringColor(p, idx, st.rings.length, st.t);
                for (let k = 0; k < cnt; k++) {
                  const th = ang + half + (k / cnt) * (TAU - 2 * half);
                  const out = 0.15 + rnd() * 0.5;
                  st.parts.push({ x: Math.cos(th) * ring.r, y: Math.sin(th) * ring.r, vx: Math.cos(th) * out + (rnd() - 0.5) * 0.3,
                    vy: Math.sin(th) * out - rnd() * 0.4, life: 1, ttl: 0.8 + rnd() * 0.8, s: 0.012 + rnd() * 0.012, c: col });
                }
              }
            } else if (bounceInside(b, ring.r, 1.0, 1.0)) {
              ev.push({ t: st.t, kind: "bounce", i: idx });
            }
          }
        }
        for (const R of st.rings) if (!R.alive && R.fade > 0) R.fade -= dt * (p.crumble === "fade" ? 1.6 : 100);
        stepParticles(st.parts, p.gravity * 0.6, dt);
        if (!st.left && (Math.abs(b.x) > 1.6 || b.y > 1.6) && !st.parts.length) st.done = true;
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        const half = (p.gap * Math.PI) / 360;
        ctx.lineCap = "round";
        ctx.lineWidth = Math.max(0.004, st.spacing * p.thick);
        st.rings.forEach((R, i) => {
          if (!R.alive && R.fade <= 0) return;
          ctx.globalAlpha = R.alive ? 1 : clamp(R.fade, 0, 1);
          ctx.strokeStyle = ringColor(p, i, st.rings.length, st.t);
          arcWithGap(ctx, R.r, R.gap0 + R.dir * p.spin * st.t, half);
        });
        ctx.globalAlpha = 1;
        drawParticles(ctx, st.parts);
        pushTrail(st.ball, p.trail);
        drawBall(ctx, st.ball, s);
      },
    },

    // --------------------------------------------- 2. размножение
    multiply: {
      name: "Размножение",
      desc: "Каждый шарик, вылетевший через проход, превращается в два новых",
      params: [
        { k: "gap", label: "Размер прохода, °", type: "range", min: 15, max: 120, step: 1, def: 75 },
        { k: "spin", label: "Вращение круга", type: "range", min: 0, max: 3, step: 0.05, def: 0.8 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.015, max: 0.07, step: 0.002, def: 0.032 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 0.5 },
        { k: "perEscape", label: "Новых шариков за вылет", type: "range", min: 1, max: 4, step: 1, def: 2 },
        { k: "maxBalls", label: "Сколько всего шариков за раунд", type: "range", min: 20, max: 400, step: 10, def: 150 },
        { k: "counter", label: "Счётчик в центре", type: "bool", def: true },
        { k: "rainbowBalls", label: "Разноцветные шарики", type: "bool", def: true },
        { k: "ringColor", label: "Цвет круга", type: "color", def: "#FFFFFF" },
      ],
      create(p, rnd) {
        const a = -Math.PI / 2 + (rnd() - 0.5) * 1.2;
        const b = makeBall(0, 0, Math.cos(a) * 1.2, Math.sin(a) * 1.2, p.ballR, p.ballColor);
        b.hue = rnd() * 360;
        return { balls: [b], t: 0, gap0: rnd() * TAU, born: 1, hits: 0, parts: [], ending: 0 };
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        const half = (p.gap * Math.PI) / 360;
        const ang = st.gap0 + p.spin * st.t;
        const add = [];
        for (const b of st.balls) {
          stepBall(b, p.gravity, dt);
          if (b.out) continue;
          const d = Math.hypot(b.x, b.y);
          if (d + b.r < 1) continue;
          if (inGap(b, 1, ang, half)) {
            b.out = true;
            ev.push({ t: st.t, kind: "break", i: st.born });
            for (let k = 0; k < 10; k++) {
              const th = rnd() * TAU;
              st.parts.push({ x: b.x, y: b.y, vx: Math.cos(th) * 0.5, vy: Math.sin(th) * 0.5, life: 1, ttl: 0.5, s: b.r * 0.5, c: hsl(b.hue, 95, 62) });
            }
            for (let k = 0; k < p.perEscape && st.born < p.maxBalls; k++) {
              const a = rnd() * TAU, sp = 0.9 + rnd() * 0.5;
              const nb = makeBall((rnd() - 0.5) * 0.06, (rnd() - 0.5) * 0.06, Math.cos(a) * sp, Math.sin(a) * sp, p.ballR, b.color);
              nb.hue = (b.hue + 30 + rnd() * 60) % 360;
              nb.born = st.t;
              add.push(nb);
              st.born++;
            }
          } else if (bounceInside(b, 1, 1.0, 1.0)) {
            st.hits++;
            ev.push({ t: st.t, kind: "bounce", i: st.hits });
          }
        }
        st.balls.push(...add);
        st.balls = st.balls.filter((b) => !(b.out && (b.y > 2.4 || Math.abs(b.x) > 2.4)));
        stepParticles(st.parts, 0, dt);
        // все шарики раунда родились и вылетели — конец раунда
        const inside = st.balls.filter((b) => !b.out).length;
        if (!inside) {
          if (st.born >= p.maxBalls) { st.ending += dt; if (st.ending > 1.2) st.done = true; }
          else {
            // страховка: внутри всегда есть хотя бы один шарик
            const a = rnd() * TAU;
            const nb = makeBall(0, 0, Math.cos(a), Math.sin(a), p.ballR, p.ballColor);
            nb.hue = rnd() * 360;
            st.balls.push(nb);
            st.born++;
          }
        }
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        const half = (p.gap * Math.PI) / 360;
        ctx.lineCap = "round";
        ctx.lineWidth = 0.024;
        ctx.strokeStyle = p.ringColor;
        ctx.save();
        ctx.shadowColor = p.ringColor;
        ctx.shadowBlur = 14;
        arcWithGap(ctx, 1.012, st.gap0 + p.spin * st.t, half);
        ctx.restore();
        drawParticles(ctx, st.parts);
        const many = st.balls.length > 80;
        for (const b of st.balls) {
          b.color = p.rainbowBalls ? hsl(b.hue, 95, 62) : p.ballColor;
          if (!many) pushTrail(b, Math.min(p.trail, 8)); else b.trail.length = 0;
          drawBall(ctx, b, s, !many);
        }
        if (p.counter) {
          const inside = st.balls.filter((b) => !b.out).length;
          bigText(ctx, st.born >= p.maxBalls && !inside ? `${st.born}!` : String(inside), "#FFFFFF");
        }
      },
    },

    // --------------------------------------------- 3. растущий шарик
    grow: {
      name: "Растущий шарик",
      desc: "Шарик растёт с каждым ударом о стенку, пока не заполнит весь круг",
      params: [
        { k: "growth", label: "Рост за удар", type: "range", min: 0.002, max: 0.03, step: 0.001, def: 0.014 },
        { k: "ballR", label: "Начальный размер", type: "range", min: 0.02, max: 0.15, step: 0.005, def: 0.04 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.4 },
        { k: "ghosts", label: "Контуры прошлых ударов", type: "range", min: 0, max: 80, step: 1, def: 30 },
        { k: "hueStep", label: "Смена цвета за удар", type: "range", min: 0, max: 60, step: 1, def: 9 },
        { k: "ringColor", label: "Цвет круга", type: "color", def: "#FFFFFF" },
      ],
      create(p, rnd) {
        const a = rnd() * TAU;
        const b = makeBall(0, -0.2, Math.cos(a) * 1.2, Math.sin(a) * 0.6, p.ballR, p.ballColor);
        return { ball: b, t: 0, hue: rnd() * 360, ghosts: [], hits: 0, lastGrow: -1, flash: 0 };
      },
      step(st, p, dt, ev) {
        st.t += dt;
        const b = st.ball;
        if (st.full) { st.flash += dt; if (st.flash > 1.4) st.done = true; return; }
        stepBall(b, p.gravity, dt);
        const d = Math.hypot(b.x, b.y);
        if (d + b.r < 1) return;
        const nx = b.x / (d || 1), ny = b.y / (d || 1);
        const vn = b.vx * nx + b.vy * ny;
        bounceInside(b, 1, 1.0, 1.0);
        // считаем только настоящий удар (а не касание лежащего шарика) и не чаще 8 раз в секунду
        if (vn > 0.35 && st.t - st.lastGrow > 0.12) {
          st.lastGrow = st.t;
          st.hits++;
          b.r = Math.min(0.97, b.r + p.growth * (0.35 + 0.65 * (1 - b.r)));
          st.hue += p.hueStep;
          st.ghosts.push({ x: b.x, y: b.y, r: b.r, h: st.hue });
          if (st.ghosts.length > p.ghosts) st.ghosts.shift();
          ev.push({ t: st.t, kind: "bounce", i: st.hits });
          if (b.r >= 0.96) { st.full = true; ev.push({ t: st.t, kind: "break", i: st.hits }); }
        }
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        ctx.lineWidth = 0.006;
        for (let i = 0; i < st.ghosts.length; i++) {
          const g = st.ghosts[i];
          ctx.strokeStyle = hsl(g.h, 90, 60, ((i + 1) / st.ghosts.length) * 0.7);
          ctx.beginPath();
          ctx.arc(g.x, g.y, g.r, 0, TAU);
          ctx.stroke();
        }
        ctx.lineWidth = 0.018;
        ctx.strokeStyle = p.ringColor;
        ctx.beginPath();
        ctx.arc(0, 0, 1.009, 0, TAU);
        ctx.stroke();
        st.ball.color = hsl(st.hue, 95, 60);
        pushTrail(st.ball, st.ball.r > 0.25 ? 0 : Math.min(p.trail, 8));
        drawBall(ctx, st.ball, s);
        if (st.full) {
          ctx.globalAlpha = clamp(1 - st.flash / 1.4, 0, 1) * 0.6;
          ctx.fillStyle = "#FFFFFF";
          ctx.beginPath(); ctx.arc(0, 0, 1, 0, TAU); ctx.fill();
          ctx.globalAlpha = 1;
          bigText(ctx, `${st.hits} ударов`, "#FFFFFF");
        }
      },
    },

    // --------------------------------------------- 4. струны (битва хвостов)
    strings: {
      name: "Битва струн",
      desc: "Шарики тянут за собой светящиеся струны. Пересёк чужую — проиграл. Последний живой побеждает",
      params: [
        { k: "count", label: "Шариков", type: "range", min: 2, max: 6, step: 1, def: 3 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.02, max: 0.07, step: 0.002, def: 0.032 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 2, step: 0.05, def: 0.35 },
        { k: "ballSpeed", label: "Скорость шариков", type: "range", min: 0.6, max: 2.5, step: 0.05, def: 0.9 },
        { k: "tailStart", label: "Длина струны в начале", type: "range", min: 0.1, max: 2, step: 0.05, def: 0.2 },
        { k: "tailGrow", label: "Струна растёт за 5 сек на", type: "range", min: 0, max: 1, step: 0.05, def: 0.1 },
        { k: "tailMax", label: "Максимальная длина струны", type: "range", min: 0.5, max: 8, step: 0.1, def: 4 },
        { k: "lineW", label: "Толщина струн", type: "range", min: 1, max: 8, step: 0.5, def: 3 },
        { k: "kill", label: "Пересёк чужую струну — проиграл", type: "bool", def: true },
        { k: "ringColor", label: "Цвет круга", type: "color", def: "#FFFFFF" },
      ],
      create(p, rnd) {
        const balls = [];
        const n = Math.round(p.count);
        const off = rnd() * TAU;
        for (let i = 0; i < n; i++) {
          const a = off + (i / n) * TAU + (rnd() - 0.5) * 0.5;
          const rad = 0.35 + rnd() * 0.3;
          // летят вбок (по касательной) в случайную сторону — иначе все одновременно сходятся в центре
          const va = a + (rnd() < 0.5 ? 1 : -1) * (Math.PI / 2) + (rnd() - 0.5) * 0.9;
          const b = makeBall(Math.cos(a) * rad, Math.sin(a) * rad, Math.cos(va) * p.ballSpeed, Math.sin(va) * p.ballSpeed,
            p.ballR, STR_COLORS[i % STR_COLORS.length][0]);
          b.name = STR_COLORS[i % STR_COLORS.length][1];
          b.tail = [b.x, b.y];
          b.alive = true;
          balls.push(b);
        }
        return { balls, t: 0, total: 0, parts: [], winner: null, endT: 0 };
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        stepParticles(st.parts, 0.6, dt);
        if (st.winner !== null) { st.endT += dt; if (st.endT > 2.4) st.done = true; return; }
        const maxLen = Math.min(p.tailMax, p.tailStart + (p.tailGrow * st.t) / 5);
        const live = st.balls.filter((b) => b.alive);
        for (const b of live) {
          stepBall(b, p.gravity, dt);
          const d = Math.hypot(b.x, b.y);
          if (d + b.r >= 1) {
            const nx = b.x / (d || 1), ny = b.y / (d || 1);
            const vn = b.vx * nx + b.vy * ny;
            bounceInside(b, 1, p.ballSpeed * 0.9, 1.0);
            if (vn > 0.05) { st.total++; ev.push({ t: st.t, kind: "bounce", i: st.total + st.balls.indexOf(b) * 2 }); }
          }
          // хвост: точки пути, обрезанные до нужной длины
          const lx = b.tail[b.tail.length - 2], ly = b.tail[b.tail.length - 1];
          if (Math.hypot(b.x - lx, b.y - ly) > 0.012) b.tail.push(b.x, b.y);
          let len = 0;
          for (let i = b.tail.length - 2; i >= 2; i -= 2) {
            len += Math.hypot(b.tail[i] - b.tail[i - 2], b.tail[i + 1] - b.tail[i - 1]);
            if (len > maxLen) { b.tail.splice(0, i - 2); break; }
          }
        }
        for (let i = 0; i < live.length; i++) for (let j = i + 1; j < live.length; j++) collideBalls(live[i], live[j]);
        // пересёк чужую струну
        if (p.kill && st.t > 2.0) {
          for (const v of live) {
            for (const a of live) {
              if (a === v || !v.alive || !a.alive) continue;
              const T = a.tail;
              // кусок струны у самой головы не считаем: столкновение шариков — это отскок, а не смерть
              let skip = a.r * 2.4, end = T.length - 2;
              while (end >= 2 && skip > 0) { skip -= Math.hypot(T[end] - T[end - 2], T[end + 1] - T[end - 1]); end -= 2; }
              for (let k = 0; k < end; k += 2) {
                if (segDist(v.x, v.y, T[k], T[k + 1], T[k + 2], T[k + 3]) < v.r * 0.9) {
                  v.alive = false;
                  v.killer = a.name;
                  ev.push({ t: st.t, kind: "break", i: st.total + 7 });
                  for (let q = 0; q < 28; q++) {
                    const th = rnd() * TAU, sp = 0.3 + rnd() * 0.9;
                    st.parts.push({ x: v.x, y: v.y, vx: Math.cos(th) * sp, vy: Math.sin(th) * sp, life: 1, ttl: 0.7 + rnd() * 0.5, s: v.r * 0.45, c: v.color });
                  }
                  break;
                }
              }
            }
          }
        }
        const alive = st.balls.filter((b) => b.alive);
        if (alive.length <= 1 && st.balls.length > 1) {
          st.winner = alive.length ? alive[0] : false;
          ev.push({ t: st.t, kind: "break", i: st.total + 12 });
        }
        if (st.t > 120 && st.winner === null) st.winner = false;
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        ctx.lineCap = "round";
        ctx.lineJoin = "round";
        for (const b of st.balls) {
          if (!b.alive || b.tail.length < 4) continue;
          const T = b.tail, n = T.length / 2;
          ctx.save();
          ctx.shadowColor = b.color;
          ctx.shadowBlur = 10;
          ctx.strokeStyle = b.color;
          ctx.lineWidth = p.lineW / s;
          // хвост ярче у головы и бледнее к концу
          const parts = 6;
          for (let q = 0; q < parts; q++) {
            const i0 = Math.floor((q / parts) * (n - 1)), i1 = Math.floor(((q + 1) / parts) * (n - 1));
            if (i1 <= i0) continue;
            ctx.globalAlpha = 0.3 + 0.7 * ((q + 1) / parts);
            ctx.beginPath();
            ctx.moveTo(T[i0 * 2], T[i0 * 2 + 1]);
            for (let i = i0 + 1; i <= i1; i++) ctx.lineTo(T[i * 2], T[i * 2 + 1]);
            ctx.stroke();
          }
          ctx.restore();
        }
        ctx.globalAlpha = 1;
        ctx.lineWidth = 0.016;
        ctx.strokeStyle = p.ringColor;
        ctx.beginPath();
        ctx.arc(0, 0, 1.008, 0, TAU);
        ctx.stroke();
        drawParticles(ctx, st.parts);
        for (const b of st.balls) if (b.alive) { b.trail.length = 0; drawBall(ctx, b, s, false); }
        // кто ещё жив — цветные точки сверху
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        const n = st.balls.length, r = Math.min(W, H) * 0.018, gap = r * 3.2;
        st.balls.forEach((b, i) => {
          ctx.globalAlpha = b.alive ? 1 : 0.22;
          ctx.fillStyle = b.color;
          ctx.beginPath();
          ctx.arc(W / 2 + (i - (n - 1) / 2) * gap, Math.min(W, H) * 0.035 + r, r, 0, TAU);
          ctx.fill();
        });
        ctx.restore();
        ctx.globalAlpha = 1;
        if (st.winner) bigText(ctx, `ПОБЕДИЛ ${st.winner.name}`, st.winner.color);
        else if (st.winner === false) bigText(ctx, "НИЧЬЯ", "#FFFFFF");
      },
    },

    // --------------------------------------------- 5. лабиринт колец
    hypno: {
      name: "Лабиринт колец",
      desc: "Шарик выбирается из вращающихся колец через проходы. Кольца не ломаются",
      params: [
        { k: "rings", label: "Колец", type: "range", min: 3, max: 20, step: 1, def: 7 },
        { k: "outer", label: "Внешний радиус", type: "range", min: 0.6, max: 1, step: 0.01, def: 0.95 },
        { k: "inner", label: "Внутренний радиус", type: "range", min: 0.12, max: 0.45, step: 0.01, def: 0.22 },
        { k: "gap", label: "Размер прохода, °", type: "range", min: 20, max: 120, step: 1, def: 58 },
        { k: "spin", label: "Вращение колец", type: "range", min: 0, max: 3, step: 0.05, def: 0.7 },
        { k: "spread", label: "Разница скоростей колец", type: "range", min: 0, max: 0.5, step: 0.01, def: 0.12 },
        { k: "alt", label: "Кольца крутятся в разные стороны", type: "bool", def: true },
        { k: "thick", label: "Толщина колец", type: "range", min: 0.15, max: 0.7, step: 0.05, def: 0.35 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.015, max: 0.06, step: 0.002, def: 0.03 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.5 },
        ...PALETTE,
      ],
      create(p, rnd) {
        const n = Math.round(p.rings);
        const rings = [];
        for (let i = 0; i < n; i++) {
          const r = p.inner + (p.outer - p.inner) * (n > 1 ? i / (n - 1) : 0);
          rings.push({ r, gap0: rnd() * TAU, dir: p.alt && i % 2 ? -1 : 1, k: 1 + i * p.spread });
        }
        const a = rnd() * TAU;
        const ball = makeBall(0, 0, Math.cos(a) * 1.1, Math.sin(a) * 1.1 - 0.4, p.ballR, p.ballColor);
        const spacing = n > 1 ? (p.outer - p.inner) / (n - 1) : 0.1;
        return { rings, ball, t: 0, spacing, best: -1, parts: [], escaped: 0, hits: 0 };
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        stepParticles(st.parts, p.gravity * 0.5, dt);
        const b = st.ball;
        stepBall(b, p.gravity, dt);
        if (st.escaped) {
          st.escaped += dt;
          if (st.escaped > 1.6) st.done = true;
          return;
        }
        const half0 = (p.gap * Math.PI) / 360;
        const th = Math.max(0.006, st.spacing * p.thick) / 2;
        // защита от застревания: если шарик долго не проходит следующее кольцо — проход в нём плавно растёт
        st.lvlT = (st.lvlT || 0) + dt;
        const nxt = st.rings[st.best + 1];
        if (nxt && st.lvlT > 6) nxt.extra = Math.min(1.0, (nxt.extra || 0) + dt * 0.05);
        let d = Math.hypot(b.x, b.y);
        st.rings.forEach((R, i) => {
          const half = half0 + (R.extra || 0);
          const ang = R.gap0 + R.dir * p.spin * R.k * st.t;
          const dr = d - R.r;
          if (Math.abs(dr) < th + b.r) {
            const a = Math.atan2(b.y, b.x);
            const off = Math.abs(wrap(a - ang));
            const margin = Math.asin(clamp((b.r + th) / R.r, 0, 1));
            if (off > half + margin * 0.15) {
              // тело кольца: отскок по радиусу, с той стороны, где шарик
              const side = dr >= 0 ? 1 : -1;
              const nx = (b.x / (d || 1)) * side, ny = (b.y / (d || 1)) * side;
              const vn = b.vx * nx + b.vy * ny;
              const target = R.r + side * (th + b.r + 1e-4);
              b.x = (b.x / (d || 1)) * target;
              b.y = (b.y / (d || 1)) * target;
              if (vn < 0) {
                b.vx -= 2 * vn * nx; b.vy -= 2 * vn * ny;
                const sp = Math.hypot(b.vx, b.vy);
                if (sp < 0.9) { b.vx *= 0.9 / (sp || 1); b.vy *= 0.9 / (sp || 1); }
                if (vn < -0.15 && st.t - (st.snd || -1) > 0.09) { st.snd = st.t; st.hits++; ev.push({ t: st.t, kind: "bounce", i: st.hits }); }
              }
              d = Math.hypot(b.x, b.y);
            } else {
              // в проходе: края прохода — круглые «колпачки»
              for (const e of [ang + half, ang - half]) {
                const cx = Math.cos(e) * R.r, cy = Math.sin(e) * R.r;
                const dx = b.x - cx, dy = b.y - cy, dd = Math.hypot(dx, dy);
                if (dd < th + b.r) {
                  const nx = dx / (dd || 1), ny = dy / (dd || 1);
                  b.x = cx + nx * (th + b.r + 1e-4); b.y = cy + ny * (th + b.r + 1e-4);
                  const vn = b.vx * nx + b.vy * ny;
                  if (vn < 0) {
                    b.vx -= 2 * vn * nx; b.vy -= 2 * vn * ny;
                    if (vn < -0.15 && st.t - (st.snd || -1) > 0.09) { st.snd = st.t; st.hits++; ev.push({ t: st.t, kind: "bounce", i: st.hits }); }
                  }
                  d = Math.hypot(b.x, b.y);
                }
              }
            }
          }
        });
        // прогресс: прошёл кольцо наружу — нота выше
        let level = -1;
        st.rings.forEach((R, i) => { if (d - b.r > R.r + th) level = i; });
        if (level > st.best) {
          st.best = level;
          ev.push({ t: st.t, kind: "break", i: level * 2 });
          st.lvlT = 0;
        }
        if (d > p.outer + th + b.r * 2) {
          st.escaped = 1e-6;
          for (let q = 0; q < 40; q++) {
            const a = rnd() * TAU, sp = 0.3 + rnd() * 0.9;
            st.parts.push({ x: b.x, y: b.y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp, life: 1, ttl: 0.8 + rnd() * 0.6, s: 0.014, c: b.color });
          }
        }
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        const half = (p.gap * Math.PI) / 360;
        ctx.lineCap = "round";
        ctx.lineWidth = Math.max(0.006, st.spacing * p.thick);
        st.rings.forEach((R, i) => {
          ctx.strokeStyle = ringColor(p, i, st.rings.length, st.t);
          ctx.globalAlpha = i <= st.best ? 0.45 : 1;
          arcWithGap(ctx, R.r, R.gap0 + R.dir * p.spin * R.k * st.t, half + (R.extra || 0));
        });
        ctx.globalAlpha = 1;
        drawParticles(ctx, st.parts);
        pushTrail(st.ball, p.trail);
        if (!st.escaped || st.escaped < 0.05) drawBall(ctx, st.ball, s);
        if (st.escaped) bigText(ctx, "ВЫБРАЛСЯ!", st.ball.color);
      },
    },

    // --------------------------------------------- 6. многоугольники
    polygon: {
      name: "Многоугольники",
      desc: "Шарик выбирается из вращающегося многоугольника через проход. Каждый раунд — на сторону больше",
      params: [
        { k: "sides", label: "Сторон в начале", type: "range", min: 3, max: 8, step: 1, def: 3 },
        { k: "maxSides", label: "Сторон в конце", type: "range", min: 4, max: 12, step: 1, def: 9 },
        { k: "size", label: "Размер фигуры", type: "range", min: 0.5, max: 0.98, step: 0.01, def: 0.9 },
        { k: "gapFrac", label: "Проход, доля стороны", type: "range", min: 0.15, max: 0.9, step: 0.01, def: 0.42 },
        { k: "spin", label: "Вращение", type: "range", min: 0, max: 3, step: 0.05, def: 0.85 },
        { k: "spinUp", label: "Ускорение вращения за раунд", type: "range", min: 0, max: 0.6, step: 0.01, def: 0.12 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.02, max: 0.09, step: 0.002, def: 0.045 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.5 },
        { k: "glow", label: "Свечение фигуры", type: "range", min: 0, max: 40, step: 1, def: 18 },
        ...PALETTE,
      ],
      create(p, rnd, prev) {
        const lo = Math.round(p.sides), hi = Math.max(lo, Math.round(p.maxSides));
        let n = prev && prev.n ? prev.n + 1 : lo;
        if (n > hi) n = lo;
        const a = rnd() * TAU;
        const b = makeBall(0, 0, Math.cos(a) * 0.9, Math.sin(a) * 0.9 - 0.3, p.ballR, p.ballColor);
        return { n, lvl: n - lo, lvls: hi - lo + 1, ball: b, t: 0, th0: rnd() * TAU, parts: [], extra: 0, out: 0, hits: 0 };
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        const b = st.ball, n = st.n, R = p.size;
        const w = (p.spin + p.spinUp * st.lvl) * (st.lvl % 2 ? -1 : 1);
        if (st.out) {
          st.out += dt;
          stepBall(b, p.gravity, dt);
          stepParticles(st.parts, p.gravity * 0.5, dt);
          if (st.out > 1.3) st.done = true;
          return;
        }
        stepBall(b, p.gravity, dt);
        // если долго не выходит — проход потихоньку растёт (чтобы раунд не залипал)
        if (st.t > 6) st.extra = Math.min(0.55, st.extra + dt * 0.07);
        const th = st.th0 + w * st.t;
        const apo = R * Math.cos(Math.PI / n);
        const side = 2 * R * Math.sin(Math.PI / n);
        const gapHalf = (Math.min(0.95, p.gapFrac + st.extra) * side) / 2;
        for (let k = 0; k < n; k++) {
          const phi = th + ((2 * k + 1) * Math.PI) / n;   // направление нормали стороны k
          const nx = Math.cos(phi), ny = Math.sin(phi);
          const dist = b.x * nx + b.y * ny;
          if (dist + b.r < apo) continue;
          const s = -b.x * ny + b.y * nx;                  // координата вдоль стороны
          if (Math.abs(s) > side / 2 + b.r) continue;
          if (k === 0 && Math.abs(s) < gapHalf - b.r * 0.9) continue;  // проход
          if (dist - b.r > apo) continue;
          // скорость стенки в точке удара (фигура вращается)
          const px = nx * apo, py = ny * apo;
          const wx = -w * py, wy = w * px;
          let rx = b.vx - wx, ry = b.vy - wy;
          const vn = rx * nx + ry * ny;
          if (vn > 0) {
            rx -= 2 * vn * nx; ry -= 2 * vn * ny;
            b.vx = rx + wx; b.vy = ry + wy;
            const sp = Math.hypot(b.vx, b.vy), want = clamp(sp, 1.05, 3.2);
            b.vx *= want / (sp || 1); b.vy *= want / (sp || 1);
            st.hits++;
            ev.push({ t: st.t, kind: "bounce", i: st.hits + st.lvl * 3 });
          }
          b.x -= nx * (dist + b.r - apo + 1e-4);
          b.y -= ny * (dist + b.r - apo + 1e-4);
        }
        if (Math.hypot(b.x, b.y) > R + b.r * 2.5) {
          st.out = 1e-6;
          ev.push({ t: st.t, kind: "break", i: st.lvl * 2 });
          const col = ringColor(p, st.lvl, st.lvls, st.t);
          for (let q = 0; q < 70; q++) {
            const a = rnd() * TAU, sp = 0.2 + rnd() * 1.1;
            st.parts.push({ x: b.x, y: b.y, vx: Math.cos(a) * sp, vy: Math.sin(a) * sp - 0.3, life: 1, ttl: 0.7 + rnd() * 0.7, s: 0.016, c: rnd() < 0.5 ? col : b.color });
          }
        }
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        const n = st.n, R = p.size;
        const w = (p.spin + p.spinUp * st.lvl) * (st.lvl % 2 ? -1 : 1);
        const th = st.th0 + w * st.t;
        const side = 2 * R * Math.sin(Math.PI / n);
        const gapHalf = (Math.min(0.95, p.gapFrac + st.extra) * side) / 2;
        const col = ringColor(p, st.lvl, st.lvls, st.t);
        // номер фигуры в центре
        ctx.save();
        ctx.setTransform(1, 0, 0, 1, 0, 0);
        ctx.globalAlpha = 0.13;
        ctx.fillStyle = col;
        ctx.font = `800 ${Math.round(Math.min(W, H) * 0.32)}px "Montserrat ExtraBold", Inter, sans-serif`;
        ctx.textAlign = "center"; ctx.textBaseline = "middle";
        ctx.fillText(String(n), W / 2, H / 2);
        ctx.restore();
        // фигура: вершины, сторона 0 с проходом
        const V = [];
        for (let k = 0; k <= n; k++) { const a = th + (2 * k * Math.PI) / n; V.push([Math.cos(a) * R, Math.sin(a) * R]); }
        ctx.save();
        ctx.lineWidth = 0.028;
        ctx.lineJoin = "round"; ctx.lineCap = "round";
        ctx.strokeStyle = col;
        ctx.shadowColor = col; ctx.shadowBlur = p.glow * (s / 250);
        ctx.globalAlpha = st.out ? clamp(1 - st.out / 1.2, 0, 1) : 1;
        const [ax, ay] = V[0], [bx, by] = V[1];
        const L = Math.hypot(bx - ax, by - ay), ux = (bx - ax) / L, uy = (by - ay) / L;
        const mx = (ax + bx) / 2, my = (ay + by) / 2;
        ctx.beginPath();
        ctx.moveTo(mx + ux * gapHalf, my + uy * gapHalf);
        for (let k = 1; k <= n; k++) ctx.lineTo(V[k % n][0], V[k % n][1]);
        ctx.lineTo(mx - ux * gapHalf, my - uy * gapHalf);
        ctx.stroke();
        ctx.restore();
        drawParticles(ctx, st.parts);
        pushTrail(st.ball, p.trail);
        if (!st.out || st.out < 0.25) drawBall(ctx, st.ball, s);
        if (st.out) bigText(ctx, st.n >= Math.round(p.maxSides) ? "ВСЕ ФИГУРЫ!" : `${st.n} → ${st.n + 1}`, "#FFFFFF");
      },
    },

    // --------------------------------------------- 7. плинко
    plinko: {
      name: "Плинко",
      desc: "Шарики сыплются сквозь гвоздики и раскладываются по корзинам. В конце — какая корзина победила",
      params: [
        { k: "balls", label: "Шариков за раунд", type: "range", min: 10, max: 120, step: 1, def: 60 },
        { k: "rows", label: "Рядов гвоздиков", type: "range", min: 5, max: 14, step: 1, def: 10 },
        { k: "every", label: "Шарик каждые, сек", type: "range", min: 0.05, max: 1, step: 0.01, def: 0.22 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.015, max: 0.04, step: 0.001, def: 0.026 },
        { k: "bounce", label: "Упругость", type: "range", min: 0.2, max: 0.9, step: 0.01, def: 0.5 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0.5, max: 4, step: 0.05, def: 2.2 },
        { k: "rainbowBalls", label: "Разноцветные шарики", type: "bool", def: true },
        { k: "pegColor", label: "Цвет гвоздиков", type: "color", def: "#FFFFFF" },
        ...PALETTE,
      ],
      create(p, rnd) {
        const rows = Math.round(p.rows);
        const W = 0.9, top = -0.78, bins = rows + 1;
        const dx = (2 * W) / (rows + 2);
        const binTop = 0.55, bottom = 0.98;
        const dy = (binTop - 0.16 - (top + 0.16)) / Math.max(1, rows - 1);
        const pegs = [];
        for (let j = 0; j < rows; j++) {
          const cnt = j + 3;
          for (let k = 0; k < cnt; k++) pegs.push({ x: (k - (cnt - 1) / 2) * dx, y: top + 0.16 + j * dy, row: j, hit: 0 });
        }
        const bw = (2 * W) / bins;
        return { pegs, balls: [], bins: new Array(bins).fill(0), bw, W, top, binTop, bottom, t: 0, spawned: 0, next: 0, hue: rnd() * 360, end: 0, settle: 0 };
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        if (st.end) { st.end += dt; if (st.end > 2.2) st.done = true; return; }
        const N = Math.round(p.balls), r = p.ballR, pr = 0.014, e = p.bounce;
        if (st.spawned < N && st.t >= st.next) {
          st.next = st.t + p.every;
          const col = p.rainbowBalls ? hsl(st.hue + st.spawned * 23, 90, 62) : p.ballColor;
          const b = makeBall((rnd() - 0.5) * 0.05, st.top, (rnd() - 0.5) * 0.15, 0, r, col);
          b.bin = -1; b.lastHit = -1;
          st.balls.push(b);
          st.spawned++;
        }
        for (const b of st.balls) {
          stepBall(b, p.gravity, dt);
          // стенки
          if (b.x - r < -st.W) { b.x = -st.W + r; b.vx = Math.abs(b.vx) * e; }
          if (b.x + r > st.W) { b.x = st.W - r; b.vx = -Math.abs(b.vx) * e; }
          if (b.y + r > st.bottom) { b.y = st.bottom - r; b.vy = -Math.abs(b.vy) * 0.25; b.vx *= 0.9; }
          // гвоздики
          if (b.y < st.binTop) {
            for (const g of st.pegs) {
              const ddx = b.x - g.x, ddy = b.y - g.y, d = Math.hypot(ddx, ddy);
              if (d < r + pr && d > 0) {
                const nx = ddx / d, ny = ddy / d;
                b.x = g.x + nx * (r + pr); b.y = g.y + ny * (r + pr);
                const vn = b.vx * nx + b.vy * ny;
                if (vn < 0) {
                  b.vx -= (1 + e) * vn * nx; b.vy -= (1 + e) * vn * ny;
                  b.vx += (rnd() - 0.5) * 0.12;   // крошечный случайный толчок, как у настоящей доски
                  g.hit = 1;
                  if (st.t - b.lastHit > 0.06 && st.t - (st.snd || -1) > 0.07) { b.lastHit = st.t; st.snd = st.t; ev.push({ t: st.t, kind: "bounce", i: g.row }); }
                }
              }
            }
          } else {
            // перегородки между корзинами
            for (let k = 1; k < st.bins.length; k++) {
              const x = -st.W + k * st.bw;
              if (Math.abs(b.x - x) < r + 0.005 && b.y > st.binTop) {
                const sgn = b.x < x ? -1 : 1;
                b.x = x + sgn * (r + 0.005);
                b.vx = sgn * Math.abs(b.vx) * e;
              }
            }
            if (b.bin < 0 && b.y > st.binTop + 0.04) {
              b.bin = clamp(Math.floor((b.x + st.W) / st.bw), 0, st.bins.length - 1);
              st.bins[b.bin]++;
              ev.push({ t: st.t, kind: "bounce", i: b.bin + 2 });
            }
            b.vx *= 1 - dt * 1.5;
          }
        }
        // шарики толкаются друг с другом
        const B = st.balls;
        for (let i = 0; i < B.length; i++) {
          for (let j = i + 1; j < B.length; j++) {
            const a = B[i], c = B[j];
            const dx = c.x - a.x, dy = c.y - a.y;
            if (Math.abs(dx) > 2 * r || Math.abs(dy) > 2 * r) continue;
            const d = Math.hypot(dx, dy);
            if (d >= 2 * r || d === 0) continue;
            const nx = dx / d, ny = dy / d, push = (2 * r - d) / 2;
            a.x -= nx * push; a.y -= ny * push; c.x += nx * push; c.y += ny * push;
            const rv = (c.vx - a.vx) * nx + (c.vy - a.vy) * ny;
            if (rv < 0) {
              const imp = (-(1 + e) * rv) / 2;
              a.vx -= imp * nx; a.vy -= imp * ny; c.vx += imp * nx; c.vy += imp * ny;
            }
          }
        }
        for (const g of st.pegs) g.hit = Math.max(0, g.hit - dt * 4);
        if (st.spawned >= N) {
          const moving = B.some((b) => b.bin < 0 || Math.hypot(b.vx, b.vy) > 0.25);
          st.settle = moving ? 0 : st.settle + dt;
          if (st.settle > 0.5 || st.t > N * p.every + 25) {
            st.end = 1e-6;
            ev.push({ t: st.t, kind: "break", i: 5 });
          }
        }
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        const nb = st.bins.length;
        const best = Math.max(...st.bins);
        // корзины
        for (let k = 0; k < nb; k++) {
          const x0 = -st.W + k * st.bw;
          const col = ringColor(p, k, nb, st.t);
          ctx.globalAlpha = st.end && st.bins[k] === best ? 0.35 + 0.25 * Math.sin(st.end * 12) : 0.14;
          ctx.fillStyle = col;
          ctx.fillRect(x0 + 0.006, st.binTop, st.bw - 0.012, st.bottom - st.binTop);
          ctx.globalAlpha = 1;
          screenText(ctx, String(st.bins[k]), x0 + st.bw / 2, st.binTop - 0.045, Math.min(0.07, st.bw * 0.5) * s, col, W, H, s);
        }
        ctx.strokeStyle = "rgba(255,255,255,.55)";
        ctx.lineWidth = 0.008;
        ctx.beginPath();
        for (let k = 0; k <= nb; k++) { const x = -st.W + k * st.bw; ctx.moveTo(x, st.binTop); ctx.lineTo(x, st.bottom); }
        ctx.moveTo(-st.W, st.bottom); ctx.lineTo(st.W, st.bottom);
        ctx.stroke();
        // гвоздики
        for (const g of st.pegs) {
          ctx.fillStyle = g.hit > 0 ? mix(p.pegColor, "#FFE27A", g.hit) : p.pegColor;
          ctx.beginPath(); ctx.arc(g.x, g.y, 0.014 + g.hit * 0.008, 0, TAU); ctx.fill();
        }
        for (const b of st.balls) { pushTrail(b, Math.min(p.trail, 6)); drawBall(ctx, b, s, p.trail > 0); }
        if (st.end) {
          const k = st.bins.indexOf(best);
          bigText(ctx, `КОРЗИНА ${k + 1}: ${best}`, "#FFFFFF");
        }
      },
    },

    // --------------------------------------------- 8. осколки
    shards: {
      name: "Осколки",
      desc: "Кольца собраны из кусочков. Каждый удар разбивает кусочек, шарик прогрызает путь наружу и разносит всё",
      params: [
        { k: "rings", label: "Колец", type: "range", min: 2, max: 10, step: 1, def: 5 },
        { k: "segs", label: "Кусочков в кольце", type: "range", min: 6, max: 40, step: 1, def: 14 },
        { k: "inner", label: "Внутренний радиус", type: "range", min: 0.15, max: 0.5, step: 0.01, def: 0.3 },
        { k: "outer", label: "Внешний радиус", type: "range", min: 0.55, max: 0.95, step: 0.01, def: 0.88 },
        { k: "thick", label: "Толщина колец", type: "range", min: 0.2, max: 0.9, step: 0.05, def: 0.55 },
        { k: "spin", label: "Вращение колец", type: "range", min: 0, max: 2, step: 0.05, def: 0.35 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.015, max: 0.07, step: 0.002, def: 0.032 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.3 },
        { k: "power", label: "Сила удара (мин. скорость)", type: "range", min: 0.8, max: 2.5, step: 0.05, def: 1.35 },
        ...PALETTE,
      ],
      create(p, rnd) {
        const n = Math.round(p.rings), m = Math.round(p.segs);
        const inner = Math.min(p.inner, p.outer - 0.1);
        const rings = [];
        const sp = n > 1 ? (p.outer - inner) / (n - 1) : 0.2;
        for (let i = 0; i < n; i++) {
          rings.push({ r: inner + sp * i, off: rnd() * TAU, dir: i % 2 ? -1 : 1, seg: new Array(m).fill(1) });
        }
        const a = rnd() * TAU;
        const b = makeBall(0, 0, Math.cos(a) * 1.2, Math.sin(a) * 1.2, p.ballR, p.ballColor);
        return { rings, ball: b, parts: [], t: 0, left: n * m, total: n * m, th: Math.max(0.01, sp * p.thick), end: 0, m };
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        const b = st.ball;
        stepBall(b, p.gravity, dt);
        stepParticles(st.parts, p.gravity * 0.6, dt);
        if (st.end) { st.end += dt; if (st.end > 1.6) st.done = true; }
        const stall = st.t - (st.lastHit || 0);
        if (!st.end && (stall > 1.5 || st.left <= Math.ceil(st.total * 0.08))) {
          let best = null, bd = 1e9;
          for (const R of st.rings) {
            const base = R.off + R.dir * p.spin * st.t;
            for (let k = 0; k < st.m; k++) {
              if (!R.seg[k]) continue;
              const a = base + (k + 0.5) * (TAU / st.m), x = Math.cos(a) * R.r, y = Math.sin(a) * R.r;
              const dd = Math.hypot(x - b.x, y - b.y);
              if (dd < bd) { bd = dd; best = [x, y]; }
            }
          }
          if (best) {
            // плавно подруливаем к цели (не притяжение — иначе шарик кружит вокруг кусочка как спутник)
            const sp = Math.max(p.power, Math.hypot(b.vx, b.vy));
            const k = Math.min(1, dt * Math.min(4, 0.4 + stall * 0.6));
            b.vx += (((best[0] - b.x) / (bd || 1)) * sp - b.vx) * k;
            b.vy += (((best[1] - b.y) / (bd || 1)) * sp - b.vy) * k - p.gravity * dt * Math.min(1, stall * 0.3);
          }
        }
        const d = Math.hypot(b.x, b.y) || 1e-6;
        const nx = b.x / d, ny = b.y / d;
        const vr = b.vx * nx + b.vy * ny;
        for (let i = 0; i < st.rings.length; i++) {
          const R = st.rings[i];
          if (Math.abs(d - R.r) > b.r + st.th / 2) continue;
          const ang = Math.atan2(b.y, b.x) - (R.off + R.dir * p.spin * st.t);
          const k = Math.floor((((ang % TAU) + TAU) % TAU) / (TAU / st.m)) % st.m;
          if (!R.seg[k]) continue;
          // удар: кусочек разбит, шарик отскакивает от кольца
          const fromInside = d < R.r;
          if ((fromInside && vr <= 0) || (!fromInside && vr >= 0)) continue;
          R.seg[k] = 0;
          st.left--;
          st.lastHit = st.t;
          b.vx -= 2 * vr * nx; b.vy -= 2 * vr * ny;
          const spd = Math.hypot(b.vx, b.vy), want = clamp(spd, p.power, 3.2);
          b.vx *= want / (spd || 1); b.vy *= want / (spd || 1);
          const lim = fromInside ? R.r - st.th / 2 - b.r - 1e-4 : R.r + st.th / 2 + b.r + 1e-4;
          b.x = nx * lim; b.y = ny * lim;
          ev.push({ t: st.t, kind: st.left ? "bounce" : "break", i: st.total - st.left });
          const col = ringColor(p, i, st.rings.length, st.t);
          const a0 = R.off + R.dir * p.spin * st.t + (k + 0.5) * (TAU / st.m);
          for (let q = 0; q < 14; q++) {
            const sp = 0.2 + rnd() * 0.6, a = a0 + (rnd() - 0.5) * (TAU / st.m);
            st.parts.push({ x: Math.cos(a) * R.r, y: Math.sin(a) * R.r, vx: Math.cos(a) * sp + (rnd() - 0.5) * 0.4, vy: Math.sin(a) * sp - rnd() * 0.3,
              life: 1, ttl: 0.5 + rnd() * 0.6, s: 0.012 + rnd() * 0.012, c: col });
          }
          if (!st.left && !st.end) st.end = 1e-6;
          break;
        }
        if (bounceInside(b, 1, p.power * 0.9, 1)) ev.push({ t: st.t, kind: "bounce", i: 0 });
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        ctx.lineWidth = 0.012;
        ctx.strokeStyle = "rgba(255,255,255,.35)";
        ctx.beginPath(); ctx.arc(0, 0, 1.006, 0, TAU); ctx.stroke();
        const seg = TAU / st.m, pad = Math.min(seg * 0.12, 0.04);
        ctx.lineWidth = st.th;
        ctx.lineCap = "butt";
        st.rings.forEach((R, i) => {
          ctx.strokeStyle = ringColor(p, i, st.rings.length, st.t);
          const base = R.off + R.dir * p.spin * st.t;
          for (let k = 0; k < st.m; k++) {
            if (!R.seg[k]) continue;
            ctx.beginPath();
            ctx.arc(0, 0, R.r, base + k * seg + pad, base + (k + 1) * seg - pad);
            ctx.stroke();
          }
        });
        drawParticles(ctx, st.parts);
        pushTrail(st.ball, p.trail);
        drawBall(ctx, st.ball, s);
        if (st.end) bigText(ctx, "ВСЁ РАЗБИТО!", "#FFFFFF");
        else if (p.counter !== false) {
          ctx.save(); ctx.setTransform(1, 0, 0, 1, 0, 0);
          ctx.globalAlpha = 0.85; ctx.fillStyle = "#FFFFFF";
          ctx.font = `700 ${Math.round(Math.min(W, H) * 0.05)}px Inter, sans-serif`;
          ctx.textAlign = "center"; ctx.textBaseline = "middle";
          ctx.fillText(String(st.left), W / 2, H / 2);
          ctx.restore();
        }
      },
    },
    // --------------------------------------------- 9. спираль
    // Как в вирусных роликах: спираль крутится, шарик падает под гравитацией, отскакивает от стенок
    // и разбивает плитки в коридоре. Из-за вращения «низ» коридора уезжает к центру, и шарик
    // постепенно скатывается внутрь, как в винте. В центре кристалл. Физика считается в системе спирали:
    // стенки там неподвижны, а гравитация поворачивается вместе со спиралью.
    spiral: {
      name: "Спираль",
      desc: "Спираль крутится, шарик падает под гравитацией, скачет по стенкам и разбивает плитки, пробиваясь к кристаллу в центре",
      params: [
        { k: "turns", label: "Витков", type: "range", min: 2, max: 8, step: 1, def: 4 },
        { k: "inner", label: "Размер центра", type: "range", min: 0.08, max: 0.25, step: 0.01, def: 0.13 },
        { k: "cells", label: "Плиток поперёк коридора", type: "range", min: 2, max: 6, step: 1, def: 4 },
        { k: "hp", label: "Прочность плиток (ударов)", type: "range", min: 1, max: 3, step: 1, def: 1 },
        { k: "hits", label: "Ударов до центра (примерно)", type: "range", min: 10, max: 300, step: 5, def: 45 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0.5, max: 6, step: 0.1, def: 3.6 },
        { k: "bounce", label: "Упругость отскока", type: "range", min: 0.3, max: 1, step: 0.01, def: 0.65 },
        { k: "spin", label: "Скорость вращения спирали", type: "range", min: 0.1, max: 2, step: 0.05, def: 0.9 },
        { k: "balls", label: "Шариков", type: "range", min: 1, max: 4, step: 1, def: 1 },
        { k: "ballFrac", label: "Размер шарика (доля коридора)", type: "range", min: 0.2, max: 0.7, step: 0.01, def: 0.42 },
        { k: "wall", label: "Толщина стенки", type: "range", min: 0.006, max: 0.03, step: 0.001, def: 0.012 },
        { k: "wallColor", label: "Цвет спирали", type: "color", def: "#FFD23F" },
        { k: "ballColor", label: "Цвет шарика", type: "color", def: "#59E3FF" },
        { k: "trail", label: "След шарика", type: "range", min: 0, max: 60, step: 1, def: 14 },
        ...PALETTE.map((x) => x.k === "colorIn" ? { ...x, label: "Плитки внутри", def: "#C53DFF" }
          : x.k === "colorOut" ? { ...x, label: "Плитки снаружи", def: "#FF9A3D" }
          : x.k === "palette" ? { ...x, label: "Цвета плиток" } : x),
      ],
      create(p, rnd) {
        const turns = Math.round(p.turns), r0 = p.inner, rim = 0.84;
        const k = (rim - r0) / turns, c = k / Math.round(p.cells), half = p.wall / 2;
        const st = { turns, r0, rim, k, b: k / TAU, c, half, rot: rnd() * TAU, t: 0, parts: [], hits: 0, end: 0,
          gem: r0 * 0.62, gemOn: true, wave: 0, hpMax: Math.round(p.hp), balls: [], next: 0.2, n: 0, cool: 0,
          br: k * p.ballFrac / 2, uTail: 1e9, uStart: turns - 1, tailC: 0, bound: 9, tailA: 0 };
        const tiles = [], grid = new Map(), dyRow = c * Math.sqrt(3) / 2, clear = c * 0.5 + half;
        for (let j = -Math.ceil(rim / dyRow); j <= Math.ceil(rim / dyRow); j++) {
          const y = j * dyRow, off = (j & 1) ? c / 2 : 0;
          for (let x = -rim - c + off; x <= rim + c; x += c) {
            const rho = Math.hypot(x, y);
            if (rho > rim - clear) continue;
            const g = spiralGap(st, rho, Math.atan2(y, x));
            if (g.below < 0 || g.out) continue;                // центр — кристалл, снаружи пусто
            if (rho - g.below < clear || g.above - rho < clear) continue;
            const ph = (((Math.atan2(y, x) % TAU) + TAU) % TAU) / TAU;
            const u = Math.floor((rho - r0) / k - ph) + ph;
            if (u > turns - 1.45) continue;                    // у входа коридор пустой — туда влетает шарик
            const id = tiles.length;
            tiles.push({ x, y, u, ch: Math.max(0, Math.round(u * 4)), hp: st.hpMax });
            const key = Math.floor(x / c) * 4096 + Math.floor(y / c);
            if (!grid.has(key)) grid.set(key, []);
            grid.get(key).push(id);
          }
        }
        st.tiles = tiles; st.grid = grid; st.left = tiles.length; st.total = tiles.length;
        st.batch = Math.max(1, Math.round(tiles.length * st.hpMax / Math.max(1, p.hits)));
        return st;
      },
      step(st, p, dt, ev, rnd) {
        st.t += dt;
        stepParticles(st.parts, 0, dt);
        for (const q of st.parts) { q.vx *= 1 - 0.6 * dt; q.vy *= 1 - 0.6 * dt; }
        if (st.parts.length > 3000) st.parts.splice(0, st.parts.length - 3000);
        if (st.end) {
          // финал: волна от центра разносит оставшиеся плитки, шарики разлетаются
          st.end += dt;
          st.wave = st.end * 1.1;
          for (const T of st.tiles) {
            if (!T.hp || Math.hypot(T.x, T.y) > st.wave) continue;
            T.hp = 0; st.left--;
            if (rnd() < 0.5) spiralDebris(st, p, T, rnd, 1, 0.5);
          }
          for (const B of st.balls) { B.x += B.vx * dt; B.y += B.vy * dt; }
          if (st.end > 2.2) st.done = true;
          return;
        }
        // крутим спираль: в её системе гравитация поворачивается так, что низ коридора уходит к центру
        st.rot -= p.spin * dt;
        const g = p.gravity, gx = g * Math.sin(st.rot), gy = -g * Math.cos(st.rot);
        // новые шарики влетают в устье спирали
        st.next -= dt;
        if (st.next <= 0 && st.balls.length < Math.round(p.balls)) {
          st.next = 0.9;
          const [x, y] = spiralPath(st, st.turns - 1.08);
          st.balls.push({ x, y, vx: 0, vy: 0, r: st.br, view: makeBall(0, 0, 0, 0, st.br, p.ballColor), id: st.n++ });
        }
        st.cool -= dt;
        const sub = 6, h = dt / sub, e = p.bounce, vmax = 4.5;
        for (let it = 0; it < sub; it++) {
          for (const B of st.balls) {
            B.vx += gx * h; B.vy += gy * h;
            const sp = Math.hypot(B.vx, B.vy);
            if (sp > vmax) { B.vx *= vmax / sp; B.vy *= vmax / sp; }
            B.x += B.vx * h; B.y += B.vy * h;
            spiralWalls(st, B, e);
            if (spiralTiles(st, B, p, ev, rnd, e)) return;
          }
          for (let i = 0; i < st.balls.length; i++) for (let j = i + 1; j < st.balls.length; j++) collideBalls(st.balls[i], st.balls[j]);
        }
        // вылетевший из спирали шарик возвращается в устье
        st.balls = st.balls.filter((B) => Math.hypot(B.x, B.y) < 1.6);
        if (st.t > 300) { st.end = 1e-6; st.gemOn = false; }   // страховка от вечного раунда
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        ctx.save();
        ctx.rotate(st.rot);
        ctx.scale(1, -1);
        const R = st.c / Math.sqrt(3) * 0.9, hx = [], hy = [];
        for (let i = 0; i < 6; i++) { hx.push(Math.cos(i * TAU / 6 + Math.PI / 6) * R); hy.push(Math.sin(i * TAU / 6 + Math.PI / 6) * R); }
        const maxCh = st.turns * 4 + 4;
        for (let hp = 1; hp <= st.hpMax; hp++) {
          ctx.globalAlpha = st.hpMax > 1 ? 0.4 + 0.6 * hp / st.hpMax : 1;
          for (let ch = 0; ch <= maxCh; ch++) {
            ctx.fillStyle = ringColor(p, ch / 4, st.turns, st.t);
            ctx.beginPath();
            let any = false;
            for (const T of st.tiles) {
              if (T.hp !== hp || T.ch !== ch) continue;
              any = true;
              ctx.moveTo(T.x + hx[0], T.y + hy[0]);
              for (let i = 1; i < 6; i++) ctx.lineTo(T.x + hx[i], T.y + hy[i]);
              ctx.closePath();
            }
            if (any) ctx.fill();
          }
        }
        ctx.globalAlpha = 1;
        ctx.strokeStyle = p.wallColor; ctx.lineWidth = p.wall; ctx.lineCap = "round"; ctx.lineJoin = "round";
        ctx.shadowColor = p.wallColor; ctx.shadowBlur = Math.max(4, s * 0.02);
        ctx.beginPath();
        const end = st.turns * TAU;
        for (let a = 0; a <= end + 1e-9; a += 0.035) {
          const rr = st.r0 + st.b * a;
          if (a === 0) ctx.moveTo(rr * Math.cos(a), rr * Math.sin(a)); else ctx.lineTo(rr * Math.cos(a), rr * Math.sin(a));
        }
        ctx.stroke();
        ctx.shadowBlur = 0;
        if (st.gemOn) {
          const gm = st.gem;
          ctx.save();
          ctx.rotate(Math.sin(st.t * 1.3) * 0.5 - st.rot);
          ctx.scale(1, -1);
          const pts = [[0, -gm], [gm * 0.85, -gm * 0.25], [0, gm], [-gm * 0.85, -gm * 0.25]];
          ctx.fillStyle = hsl(210 + st.t * 40, 75, 55);
          ctx.beginPath(); ctx.moveTo(...pts[3]); ctx.lineTo(...pts[1]); ctx.lineTo(...pts[2]); ctx.closePath(); ctx.fill();
          ctx.fillStyle = hsl(150 + st.t * 40, 75, 55);
          ctx.beginPath(); ctx.moveTo(...pts[3]); ctx.lineTo(...pts[0]); ctx.lineTo(...pts[1]); ctx.closePath(); ctx.fill();
          ctx.strokeStyle = "rgba(255,255,255,.85)"; ctx.lineWidth = 0.006;
          ctx.beginPath(); ctx.moveTo(...pts[0]); ctx.lineTo(...pts[1]); ctx.lineTo(...pts[2]); ctx.lineTo(...pts[3]); ctx.closePath();
          ctx.moveTo(...pts[3]); ctx.lineTo(...pts[1]); ctx.stroke();
          ctx.restore();
        }
        ctx.restore();
        drawParticles(ctx, st.parts);
        for (const B of st.balls) {
          const v = B.view;
          [v.x, v.y] = spiralWorld(st, B.x, B.y);
          v.color = p.ballColor;
          pushTrail(v, p.trail);
          drawBall(ctx, v, s);
        }
        if (st.end && !st.gemOn) bigText(ctx, "ДОБРАЛСЯ!", "#FFFFFF");
      },
    },
  };

  // цвета и названия шариков в «Битве струн»
  const STR_COLORS = [["#FF3B5C", "КРАСНЫЙ"], ["#3BC7FF", "ГОЛУБОЙ"], ["#7CFF6B", "ЗЕЛЁНЫЙ"], ["#FFD23F", "ЖЁЛТЫЙ"],
    ["#B26BFF", "ФИОЛЕТОВЫЙ"], ["#FF8A3D", "ОРАНЖЕВЫЙ"]];

  // упругое столкновение двух одинаковых шариков
  function collideBalls(a, b) {
    const dx = b.x - a.x, dy = b.y - a.y, d = Math.hypot(dx, dy), min = a.r + b.r;
    if (d >= min || d < 1e-9) return false;
    const nx = dx / d, ny = dy / d, push = (min - d) / 2;
    a.x -= nx * push; a.y -= ny * push; b.x += nx * push; b.y += ny * push;
    const rv = (b.vx - a.vx) * nx + (b.vy - a.vy) * ny;
    if (rv < 0) { a.vx += rv * nx; a.vy += rv * ny; b.vx -= rv * nx; b.vy -= rv * ny; }
    return true;
  }
  // расстояние от точки до отрезка
  function segDist(px, py, ax, ay, bx, by) {
    const vx = bx - ax, vy = by - ay, L = vx * vx + vy * vy;
    let t = L ? ((px - ax) * vx + (py - ay) * vy) / L : 0;
    t = clamp(t, 0, 1);
    return Math.hypot(px - (ax + vx * t), py - (ay + vy * t));
  }

  // ---------------------------------------------------------- параметры
  function schema(mode) { return [...MODES[mode].params, ...COMMON.filter((c) => !MODES[mode].params.some((x) => x.k === c.k))]; }
  function defaults(mode) {
    const o = {};
    for (const x of schema(mode)) o[x.k] = x.def;
    return o;
  }
  function randomize(mode, seed) {
    const r = rng(seed);
    const o = defaults(mode);
    for (const x of schema(mode)) {
      if (x.type === "range" && !["speed", "trail"].includes(x.k)) {
        const v = x.min + (x.max - x.min) * (0.2 + 0.6 * r());
        o[x.k] = Math.round(v / x.step) * x.step;
      } else if (x.type === "bool" && !["counter", "kill"].includes(x.k)) o[x.k] = r() < 0.5;
      else if (x.type === "color" && x.k !== "bg") {
        const h = Math.floor(r() * 360);
        o[x.k] = hslToHex(h, 90, x.k === "colorOut" ? 52 : 62);
      } else if (x.type === "select" && x.k === "palette") o[x.k] = r() < 0.5 ? "gradient" : "rainbow";
      else if (x.type === "select" && x.k === "bgStyle") o[x.k] = ["glow", "stars", "grid", "aurora", "solid"][Math.floor(r() * 5)];
    }
    if (mode === "rings") o.inner = Math.min(o.inner, o.outer - 0.2);
    if (mode === "spiral") {   // чтобы раунд не растягивался на минуты
      o.turns = Math.min(o.turns, 6); o.hp = 1; o.balls = Math.min(o.balls, 2);
      o.hits = Math.min(o.hits, 60); o.spin = clamp(o.spin, 0.6, 1.1); o.bounce = clamp(o.bounce, 0.5, 0.75); o.gravity = Math.max(o.gravity, 2.5);
    }
    return o;
  }
  function hslToHex(h, s, l) {
    s /= 100; l /= 100;
    const k = (n) => (n + h / 30) % 12, a = s * Math.min(l, 1 - l);
    const f = (n) => Math.round(255 * (l - a * Math.max(-1, Math.min(k(n) - 3, Math.min(9 - k(n), 1)))));
    return "#" + [f(0), f(8), f(4)].map((x) => x.toString(16).padStart(2, "0")).join("");
  }

  // ---------------------------------------------------------- запуск симуляции
  const SUB = 6;  // подшагов физики на кадр — чтобы шарик не проскакивал сквозь кольца
  class Run {
    constructor(mode, params, seed) {
      this.mode = mode; this.p = { ...defaults(mode), ...params }; this.seed = seed >>> 0;
      this.rnd = rng(this.seed); this.time = 0; this.events = []; this.round = 0;
      this.st = MODES[mode].create(this.p, this.rnd); this.pause = 0;
    }
    // продвинуть на dt секунд видео (с учётом «скорости времени»)
    advance(dt) {
      const M = MODES[this.mode];
      const h = (dt * this.p.speed) / SUB;
      for (let i = 0; i < SUB; i++) {
        if (this.st.done) {
          this.pause += h;
          if (this.pause > 0.6) { this.round++; this.st = M.create(this.p, this.rnd, this.st); this.pause = 0; }
          continue;
        }
        const ev = [];
        M.step(this.st, this.p, h, ev, this.rnd);
        for (const e of ev) this.events.push({ ...e, at: this.time + (i + 1) * (dt / SUB) });
      }
      this.time += dt;
    }
    draw(ctx, W, H) {
      BG_STYLE = this.p.bgStyle || "solid"; BG_T = this.time;
      MODES[this.mode].draw(ctx, this.st, this.p, W, H);
      drawTitle(ctx, W, H, this.p.title, this.p.title2);
    }
  }

  // ---------------------------------------------------------- звук
  const SCALE = [0, 2, 4, 7, 9, 12, 14, 16, 19, 21];  // пентатоника
  function noteFreq(i, base = 261.63) { const k = SCALE[((i % SCALE.length) + SCALE.length) % SCALE.length] + 12 * Math.floor((i % 20) / 10); return base * Math.pow(2, k / 12); }
  function scheduleSound(ac, dest, e, t0) {
    const isBreak = e.kind === "break";
    const f = isBreak ? noteFreq(e.i + 5, 523.25) : noteFreq(e.i);
    const o = ac.createOscillator(), g = ac.createGain();
    o.type = isBreak ? "sine" : "triangle";
    o.frequency.setValueAtTime(f, t0);
    g.gain.setValueAtTime(0.0001, t0);
    g.gain.exponentialRampToValueAtTime(isBreak ? 0.35 : 0.22, t0 + 0.006);
    g.gain.exponentialRampToValueAtTime(0.0001, t0 + (isBreak ? 0.9 : 0.35));
    o.connect(g).connect(dest);
    o.start(t0);
    o.stop(t0 + (isBreak ? 0.95 : 0.4));
    if (isBreak) {
      const o2 = ac.createOscillator(), g2 = ac.createGain();
      o2.type = "sine"; o2.frequency.setValueAtTime(f * 1.5, t0);
      g2.gain.setValueAtTime(0.0001, t0); g2.gain.exponentialRampToValueAtTime(0.15, t0 + 0.01); g2.gain.exponentialRampToValueAtTime(0.0001, t0 + 0.7);
      o2.connect(g2).connect(dest); o2.start(t0); o2.stop(t0 + 0.75);
    }
  }
  function thin(events, minGap = 0.035) {
    const out = []; let last = -1;
    for (const e of events) if (e.kind === "break" || e.at - last >= minGap) { out.push(e); last = e.at; }
    return out.slice(0, 4000);
  }
  async function renderAudio(events, seconds) {
    const sr = 44100;
    const ac = new OfflineAudioContext(2, Math.ceil(sr * seconds), sr);
    const comp = ac.createDynamicsCompressor();
    comp.connect(ac.destination);
    for (const e of thin(events)) if (e.at < seconds) scheduleSound(ac, comp, e, e.at);
    const buf = await ac.startRendering();
    return wavBase64(buf);
  }
  function wavBase64(buf) {
    const ch = buf.numberOfChannels, len = buf.length, sr = buf.sampleRate;
    const data = new DataView(new ArrayBuffer(44 + len * ch * 2));
    const w = (o, s) => { for (let i = 0; i < s.length; i++) data.setUint8(o + i, s.charCodeAt(i)); };
    w(0, "RIFF"); data.setUint32(4, 36 + len * ch * 2, true); w(8, "WAVE"); w(12, "fmt ");
    data.setUint32(16, 16, true); data.setUint16(20, 1, true); data.setUint16(22, ch, true);
    data.setUint32(24, sr, true); data.setUint32(28, sr * ch * 2, true); data.setUint16(32, ch * 2, true);
    data.setUint16(34, 16, true); w(36, "data"); data.setUint32(40, len * ch * 2, true);
    const chans = []; for (let c = 0; c < ch; c++) chans.push(buf.getChannelData(c));
    let o = 44;
    for (let i = 0; i < len; i++) for (let c = 0; c < ch; c++) { data.setInt16(o, clamp(chans[c][i], -1, 1) * 32767, true); o += 2; }
    const bytes = new Uint8Array(data.buffer);
    let s = "";
    for (let i = 0; i < bytes.length; i += 0x8000) s += String.fromCharCode.apply(null, bytes.subarray(i, i + 0x8000));
    return btoa(s);
  }

  // ---------------------------------------------------------- живой предпросмотр
  class Preview {
    constructor(canvas) {
      this.canvas = canvas; this.ctx = canvas.getContext("2d"); this.run = null;
      this.playing = true; this.sound = false; this.ac = null; this.last = 0; this.evIdx = 0;
      requestAnimationFrame((t) => this.loop(t));
    }
    set(mode, params, seed) { this.run = new Run(mode, params, seed); this.evIdx = 0; }
    loop(ts) {
      requestAnimationFrame((t) => this.loop(t));
      const dt = this.last ? Math.min(0.05, (ts - this.last) / 1000) : 0;
      this.last = ts;
      if (!this.run || !this.canvas.isConnected || this.canvas.offsetParent === null) return;
      if (this.playing) this.run.advance(dt);
      this.run.draw(this.ctx, this.canvas.width, this.canvas.height);
      if (this.sound && this.ac) {
        const evs = this.run.events;
        for (; this.evIdx < evs.length; this.evIdx++) {
          const e = evs[this.evIdx];
          if (e.kind === "break" || this.evIdx % 2 === 0) scheduleSound(this.ac, this.ac.destination, e, this.ac.currentTime + 0.01);
        }
      } else this.evIdx = this.run.events.length;
      if (this.run.events.length > 5000) { this.run.events.splice(0, 4000); this.evIdx = Math.max(0, this.evIdx - 4000); }
    }
    setSound(on) {
      this.sound = on;
      if (on && !this.ac) this.ac = new (window.AudioContext || window.webkitAudioContext)();
      if (on && this.ac.state === "suspended") this.ac.resume();
    }
  }

  // мини-картинка режима для карточки
  function thumb(canvas, mode) {
    const run = new Run(mode, defaults(mode), 7);
    for (let i = 0; i < 70; i++) run.advance(1 / 30);
    run.draw(canvas.getContext("2d"), canvas.width, canvas.height);
  }

  // ---------------------------------------------------------- рендер ролика
  async function exportVideo(opts, call, onProgress, isCancelled) {
    const { mode, params, seed, w, h, fps, seconds, sound, name } = opts;
    const cv = document.createElement("canvas");
    cv.width = w; cv.height = h;
    const ctx = cv.getContext("2d");
    const run = new Run(mode, params, seed);
    const total = Math.round(seconds * fps);
    const id = await call("zalip_begin", { w, h, fps, name });
    let batch = [];
    for (let f = 0; f < total; f++) {
      if (isCancelled()) { await call("zalip_cancel", id); return { ok: false, cancelled: true }; }
      if (f) run.advance(1 / fps);
      run.draw(ctx, w, h);
      batch.push(cv.toDataURL("image/jpeg", 0.92).slice(23));
      if (batch.length >= 6 || f === total - 1) {
        await call("zalip_frames", id, batch);
        batch = [];
        onProgress((f + 1) / total);
        await new Promise((r) => setTimeout(r, 0));
      }
    }
    const wav = sound ? await renderAudio(run.events, seconds) : null;
    return call("zalip_end", id, wav);
  }

  return { MODES, schema, defaults, randomize, Run, Preview, thumb, exportVideo, renderAudio };
})();
