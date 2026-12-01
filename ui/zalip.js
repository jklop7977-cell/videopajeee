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
