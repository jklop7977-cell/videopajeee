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
  function frame(ctx, W, H, bg) {
    ctx.setTransform(1, 0, 0, 1, 0, 0);
    ctx.fillStyle = bg;
    ctx.fillRect(0, 0, W, H);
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
      desc: "Каждый шарик, вылетевший через проход, превращается в два новых в центре",
      params: [
        { k: "gap", label: "Размер прохода, °", type: "range", min: 10, max: 120, step: 1, def: 40 },
        { k: "spin", label: "Вращение круга", type: "range", min: 0, max: 3, step: 0.05, def: 0.7 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.012, max: 0.06, step: 0.002, def: 0.026 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.0 },
        { k: "perEscape", label: "Новых шариков за вылет", type: "range", min: 1, max: 4, step: 1, def: 2 },
        { k: "maxBalls", label: "Максимум шариков", type: "range", min: 20, max: 500, step: 10, def: 200 },
        { k: "counter", label: "Счётчик в центре", type: "bool", def: true },
        { k: "rainbowBalls", label: "Разноцветные шарики", type: "bool", def: true },
        { k: "ringColor", label: "Цвет круга", type: "color", def: "#FFFFFF" },
      ],
      create(p, rnd) {
        const a = rnd() * TAU;
        const b = makeBall(0, 0, Math.cos(a) * 1.0, Math.sin(a) * 1.0, p.ballR, p.ballColor);
        b.hue = rnd() * 360;
        return { balls: [b], t: 0, gap0: rnd() * TAU, born: 1, hits: 0 };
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
            for (let k = 0; k < p.perEscape && st.born < p.maxBalls; k++) {
              const a = rnd() * TAU, sp = 0.8 + rnd() * 0.5;
              const nb = makeBall((rnd() - 0.5) * 0.05, (rnd() - 0.5) * 0.05, Math.cos(a) * sp, Math.sin(a) * sp, b.r, b.color);
              nb.hue = (b.hue + 30 + rnd() * 60) % 360;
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
        if (!st.balls.length) st.done = true;
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        const half = (p.gap * Math.PI) / 360;
        ctx.lineCap = "round";
        ctx.lineWidth = 0.022;
        ctx.strokeStyle = p.ringColor;
        ctx.save();
        ctx.shadowColor = p.ringColor;
        ctx.shadowBlur = 12;
        arcWithGap(ctx, 1.011, st.gap0 + p.spin * st.t, half);
        ctx.restore();
        const many = st.balls.length > 60;
        for (const b of st.balls) {
          b.color = p.rainbowBalls ? hsl(b.hue, 95, 62) : p.ballColor;
          if (!many) pushTrail(b, Math.min(p.trail, 10)); else b.trail.length = 0;
          drawBall(ctx, b, s, !many);
        }
        if (p.counter) bigText(ctx, String(st.balls.filter((b) => !b.out).length), "#FFFFFF");
      },
    },

    // --------------------------------------------- 3. растущий шарик
    grow: {
      name: "Растущий шарик",
      desc: "Шарик растёт с каждым ударом, пока не заполнит весь круг",
      params: [
        { k: "growth", label: "Рост за удар", type: "range", min: 0.003, max: 0.04, step: 0.001, def: 0.015 },
        { k: "ballR", label: "Начальный размер", type: "range", min: 0.02, max: 0.15, step: 0.005, def: 0.05 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.6 },
        { k: "ghosts", label: "Контуры прошлых ударов", type: "range", min: 0, max: 80, step: 1, def: 40 },
        { k: "hueStep", label: "Смена цвета за удар", type: "range", min: 0, max: 60, step: 1, def: 14 },
        { k: "ringColor", label: "Цвет круга", type: "color", def: "#FFFFFF" },
      ],
      create(p, rnd) {
        const a = rnd() * TAU;
        const b = makeBall(0, -0.3, Math.cos(a) * 1.1, Math.sin(a) * 0.5, p.ballR, p.ballColor);
        return { ball: b, t: 0, hue: rnd() * 360, ghosts: [], hits: 0 };
      },
      step(st, p, dt, ev) {
        st.t += dt;
        const b = st.ball;
        stepBall(b, p.gravity, dt);
        if (bounceInside(b, 1, 0.9, 1.0)) {
          st.hits++;
          b.r = Math.min(0.985, b.r + p.growth * Math.pow(1 - b.r, 1.6) * 1.8);
          st.hue += p.hueStep;
          st.ghosts.push({ x: b.x, y: b.y, r: b.r, h: st.hue });
          if (st.ghosts.length > p.ghosts) st.ghosts.shift();
          ev.push({ t: st.t, kind: "bounce", i: st.hits });
          if (b.r >= 0.95) { st.full = (st.full || 0) + 1; }
        }
        if (st.full) { st.fullT = (st.fullT || 0) + dt; if (st.fullT > 0.8) st.done = true; }
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        ctx.lineWidth = 0.006;
        for (let i = 0; i < st.ghosts.length; i++) {
          const g = st.ghosts[i];
          ctx.strokeStyle = hsl(g.h, 90, 60, ((i + 1) / st.ghosts.length) * 0.8);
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
        pushTrail(st.ball, Math.min(p.trail, 8));
        drawBall(ctx, st.ball, s);
      },
    },

    // --------------------------------------------- 4. струны
    strings: {
      name: "Струны",
      desc: "Шарики тянут светящиеся линии к каждой точке удара о стенку",
      params: [
        { k: "count", label: "Шариков", type: "range", min: 1, max: 6, step: 1, def: 2 },
        { k: "ballR", label: "Размер шарика", type: "range", min: 0.015, max: 0.07, step: 0.002, def: 0.03 },
        { k: "gravity", label: "Гравитация", type: "range", min: 0, max: 4, step: 0.05, def: 1.3 },
        { k: "lines", label: "Линий на шарик", type: "range", min: 5, max: 200, step: 1, def: 70 },
        { k: "lineW", label: "Толщина линий", type: "range", min: 0.5, max: 4, step: 0.1, def: 1.2 },
        { k: "hue", label: "Оттенок", type: "range", min: 0, max: 360, step: 1, def: 280 },
        { k: "ringColor", label: "Цвет круга", type: "color", def: "#FFFFFF" },
      ],
      create(p, rnd) {
        const balls = [];
        for (let i = 0; i < p.count; i++) {
          const a = rnd() * TAU;
          const b = makeBall((rnd() - 0.5) * 0.5, (rnd() - 0.5) * 0.5, Math.cos(a) * 1.1, Math.sin(a) * 1.1, p.ballR, hsl(p.hue + i * (360 / p.count), 95, 62));
          b.hits = [];
          balls.push(b);
        }
        return { balls, t: 0, total: 0 };
      },
      step(st, p, dt, ev) {
        st.t += dt;
        st.balls.forEach((b, i) => {
          stepBall(b, p.gravity, dt);
          if (bounceInside(b, 1, 1.2, 1.0)) {
            const a = Math.atan2(b.y, b.x);
            b.hits.push(Math.cos(a), Math.sin(a));
            while (b.hits.length > p.lines * 2) b.hits.splice(0, 2);
            st.total++;
            ev.push({ t: st.t, kind: "bounce", i: st.total + i * 3 });
          }
        });
        if (st.t > 40) st.done = true;
      },
      draw(ctx, st, p, W, H) {
        const s = frame(ctx, W, H, p.bg);
        for (const b of st.balls) {
          ctx.strokeStyle = b.color;
          ctx.lineWidth = p.lineW / s;
          ctx.globalAlpha = 0.55;
          ctx.beginPath();
          for (let i = 0; i < b.hits.length; i += 2) { ctx.moveTo(b.x, b.y); ctx.lineTo(b.hits[i], b.hits[i + 1]); }
          ctx.stroke();
          ctx.globalAlpha = 1;
        }
        ctx.lineWidth = 0.016;
        ctx.strokeStyle = p.ringColor;
        ctx.beginPath();
        ctx.arc(0, 0, 1.008, 0, TAU);
        ctx.stroke();
        for (const b of st.balls) { pushTrail(b, Math.min(p.trail, 10)); drawBall(ctx, b, s); }
      },
    },

    // --------------------------------------------- 5. гипно-кольца
    hypno: {
      name: "Гипно-кольца",
      desc: "Кольца с проходами крутятся с разной скоростью и складываются в спирали",
      params: [
        { k: "rings", label: "Колец", type: "range", min: 6, max: 60, step: 1, def: 30 },
        { k: "outer", label: "Внешний радиус", type: "range", min: 0.5, max: 1.1, step: 0.01, def: 1 },
        { k: "gap", label: "Размер прохода, °", type: "range", min: 10, max: 300, step: 1, def: 70 },
        { k: "spin", label: "Скорость", type: "range", min: 0.05, max: 2, step: 0.05, def: 0.35 },
        { k: "spread", label: "Разница скоростей", type: "range", min: 0, max: 0.3, step: 0.005, def: 0.06 },
        { k: "thick", label: "Толщина колец", type: "range", min: 0.2, max: 0.95, step: 0.05, def: 0.7 },
        ...PALETTE,
      ],
      create() { return { t: 0 }; },
      step(st, p, dt) { st.t += dt; },
      draw(ctx, st, p, W, H) {
        frame(ctx, W, H, p.bg);
        const n = p.rings | 0;
        const half = (p.gap * Math.PI) / 360;
        const spacing = (p.outer - 0.04) / n;
        ctx.lineCap = "round";
        ctx.lineWidth = spacing * p.thick;
        for (let i = 0; i < n; i++) {
          const r = 0.04 + spacing * (i + 1);
          ctx.strokeStyle = ringColor(p, i, n, st.t);
          arcWithGap(ctx, r, st.t * p.spin * (1 + i * p.spread) * TAU * 0.25, half);
        }
      },
    },
  };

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
      } else if (x.type === "bool" && x.k !== "counter") o[x.k] = r() < 0.5;
      else if (x.type === "color" && x.k !== "bg") {
        const h = Math.floor(r() * 360);
        o[x.k] = hslToHex(h, 90, x.k === "colorOut" ? 52 : 62);
      } else if (x.type === "select" && x.k === "palette") o[x.k] = r() < 0.5 ? "gradient" : "rainbow";
    }
    if (mode === "rings") o.inner = Math.min(o.inner, o.outer - 0.2);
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
          if (this.pause > 0.6) { this.round++; this.st = M.create(this.p, this.rnd); this.pause = 0; }
          continue;
        }
        const ev = [];
        M.step(this.st, this.p, h, ev, this.rnd);
        for (const e of ev) this.events.push({ ...e, at: this.time + (i + 1) * (dt / SUB) });
      }
      this.time += dt;
    }
    draw(ctx, W, H) { MODES[this.mode].draw(ctx, this.st, this.p, W, H); }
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
