"use strict";

/*
 * Morph core: the shape-shifting centre piece.
 * ~3400 particles morph between 3D forms. Idle = breathing sphere, listening = ripple torus, thinking = fast knot,
 * speaking = form changes with the (real) voice level. It also keeps the small compatibility API (window.hud3d,
 * window.liquidCore) that app.js drives: setState / setMood / setPersona / setWake.
 */
(() => {
  const TAU = Math.PI * 2;
  const COUNT = window.innerWidth < 900 ? 2200 : 3400;
  const reduced = window.matchMedia && window.matchMedia("(prefers-reduced-motion: reduce)").matches;

  const hud = {
    state: "IDLE", mood: "NEUTRAL", persona: "ultron",
    setState(s) { this.state = s || "IDLE"; },
    setMood(m) { this.mood = (m || "NEUTRAL").toUpperCase(); },
    setPersona(p) { this.persona = p; },
  };
  window.hud3d = hud;
  window.liquidCore = { wake: "off", setWake(w) { this.wake = w; } };

  const cv = document.getElementById("morphCanvas");
  if (!cv) return;

  // ---- geometry -----------------------------------------------------------------------------------
  let seed = 7;
  const rnd = () => { seed |= 0; seed = (seed + 0x6D2B79F5) | 0; let t = Math.imul(seed ^ (seed >>> 15), 1 | seed); t = (t + Math.imul(t ^ (t >>> 7), 61 | t)) ^ t; return ((t ^ (t >>> 14)) >>> 0) / 4294967296; };
  const build = (f) => { const a = new Float32Array(COUNT * 3); for (let i = 0; i < COUNT; i++) { const p = f(i, i / COUNT); a[i * 3] = p[0]; a[i * 3 + 1] = p[1]; a[i * 3 + 2] = p[2]; } return a; };
  const GRID = Math.floor(Math.sqrt(COUNT));
  const SHAPES = {
    SPHERE: build((i, t) => { const y = 1 - 2 * t, r = Math.sqrt(1 - y * y), a = i * 2.399963; return [Math.cos(a) * r, y, Math.sin(a) * r]; }),
    TORUS: build(() => {
      const u = rnd() * TAU, v = rnd() * TAU, R = 0.72, r = 0.26, c = Math.cos(1.05), s = Math.sin(1.05);
      const x = (R + r * Math.cos(v)) * Math.cos(u), y = r * Math.sin(v), z = (R + r * Math.cos(v)) * Math.sin(u);
      return [x, y * c - z * s, y * s + z * c];
    }),
    HELIX: build((i, t) => {
      if (i % 9 === 0) { const k = rnd() * 2 - 1, a = k * 3 * Math.PI, w = rnd(); return [Math.cos(a) * 0.5 * (1 - 2 * w), k * 0.95, Math.sin(a) * 0.5 * (1 - 2 * w)]; }
      const k = t * 2 - 1, a = k * 3 * Math.PI + (i % 2) * Math.PI;
      return [Math.cos(a) * 0.5 + (rnd() - 0.5) * 0.05, k * 0.95, Math.sin(a) * 0.5 + (rnd() - 0.5) * 0.05];
    }),
    KNOT: build((i, t) => {
      const a = t * TAU, x = Math.sin(a) + 2 * Math.sin(2 * a), y = Math.cos(a) - 2 * Math.cos(2 * a), z = -Math.sin(3 * a), j = 0.07;
      return [x / 3.1 + (rnd() - 0.5) * j * 2, y / 3.1 + (rnd() - 0.5) * j * 2, z / 2.2 + (rnd() - 0.5) * j * 2];
    }),
    GALAXY: build((i) => { const arm = i % 3, rr = Math.pow(rnd(), 0.6), a = rr * 5.2 + arm * TAU / 3 + (rnd() - 0.5) * 0.35; return [Math.cos(a) * rr, (rnd() - 0.5) * 0.09 * (1.2 - rr), Math.sin(a) * rr]; }),
    CRYSTAL: build((i, t) => {
      const y = 1 - 2 * t, r = Math.sqrt(1 - y * y), a = i * 2.399963, th = Math.atan2(y, r);
      const k = 1 + 0.55 * Math.pow(Math.abs(Math.cos(th * 4) * Math.cos(a * 3)), 1.5);
      return [Math.cos(a) * r * k, y * k, Math.sin(a) * r * k];
    }),
    CUBE: build(() => {
      const f = (rnd() * 6) | 0, u = rnd() * 2 - 1, v = rnd() * 2 - 1, s = 0.8;
      const c = [[1, u, v], [-1, u, v], [u, 1, v], [u, -1, v], [u, v, 1], [u, v, -1]][f];
      return [c[0] * s, c[1] * s, c[2] * s];
    }),
    OCEAN: build((i) => { const x = ((i % GRID) / GRID) * 2 - 1, z = (((i / GRID) | 0) / GRID) * 2 - 1; return [x * 1.05, Math.sin(x * 5) * Math.cos(z * 5) * 0.22, z * 1.05]; }),
  };
  const SEQ = {
    NEUTRAL: ["SPHERE", "TORUS", "CRYSTAL", "HELIX", "GALAXY", "KNOT", "OCEAN", "CUBE"],
    ANGRY: ["CRYSTAL", "CUBE", "KNOT", "CRYSTAL", "HELIX"],
    SARCASTIC: ["KNOT", "HELIX", "TORUS", "CRYSTAL", "GALAXY"],
    AMUSED: ["TORUS", "OCEAN", "SPHERE", "GALAXY", "HELIX"],
    THINKING: ["KNOT", "GALAXY", "HELIX"],
  };

  // ---- canvas ---------------------------------------------------------------------------------------
  const ctx = cv.getContext("2d");
  const wrap = cv.parentElement;
  const bloom = document.createElement("canvas"), bx = bloom.getContext("2d");
  let W = 10, H = 10, dpr = 1;
  function resize() {
    const r = wrap.getBoundingClientRect();
    dpr = Math.min(2, window.devicePixelRatio || 1);
    W = cv.width = Math.max(10, Math.round(r.width * dpr));
    H = cv.height = Math.max(10, Math.round(r.height * dpr));
    bloom.width = Math.max(4, (W / 5) | 0); bloom.height = Math.max(4, (H / 5) | 0);
  }
  if (window.ResizeObserver) new ResizeObserver(resize).observe(wrap); else window.addEventListener("resize", resize);
  resize();

  const cur = new Float32Array(COUNT * 3), tgt = new Float32Array(COUNT * 3), ease = new Float32Array(COUNT), ph = new Float32Array(COUNT);
  for (let i = 0; i < COUNT; i++) { ease[i] = 0.06 + rnd() * 0.08; ph[i] = rnd() * TAU; cur[i * 3] = (rnd() - 0.5) * 3; cur[i * 3 + 1] = (rnd() - 0.5) * 3; cur[i * 3 + 2] = (rnd() - 0.5) * 3; }

  // ---- colours: cached palette so the hot loop never builds strings -------------------------------
  const parse = (h) => { h = (h || "").trim(); return h[0] === "#" && h.length >= 7 ? [parseInt(h.slice(1, 3), 16), parseInt(h.slice(3, 5), 16), parseInt(h.slice(5, 7), 16)] : [255, 255, 255]; };
  const mix = (a, b, t) => [a[0] + (b[0] - a[0]) * t, a[1] + (b[1] - a[1]) * t, a[2] + (b[2] - a[2]) * t];
  let want = [[255, 45, 85], [180, 60, 255], [255, 122, 89]], have = want.map((c) => c.slice());
  const PAL_C = 16, PAL_A = 8;
  let palette = [];
  function buildPalette() {
    palette = [];
    for (let ci = 0; ci < PAL_C; ci++) {
      const tt = ci / (PAL_C - 1), c = tt < 0.5 ? mix(have[0], have[1], tt * 2) : mix(have[1], have[2], (tt - 0.5) * 2);
      const row = [];
      for (let ai = 0; ai < PAL_A; ai++) row.push(`rgba(${c[0] | 0},${c[1] | 0},${c[2] | 0},${(0.25 + (ai / (PAL_A - 1)) * 0.65).toFixed(2)})`);
      palette.push(row);
    }
  }
  function readColors() {
    const cs = getComputedStyle(document.body);
    want = ["--a1", "--a2", "--a3"].map((v) => parse(cs.getPropertyValue(v)));
  }
  readColors(); have = want.map((c) => c.slice()); buildPalette();

  // ---- runtime ----------------------------------------------------------------------------------------
  let shape = "SPHERE", mode = "IDLE", amp = 0, ry = 0, rx = 0.25, drag = false, lx = 0, ly = 0;
  let nextShape = 0, seq = 0, stride = 1, slow = 0, frames = 0, tick = 0, last = performance.now(), lastLabel = "";
  const el = (id) => document.getElementById(id);
  const form = el("formName");

  function go(name) { if (!SHAPES[name]) return; shape = name; tgt.set(SHAPES[name]); if (form) form.textContent = name; }
  go("SPHERE"); cur.set(tgt);

  wrap.addEventListener("pointerdown", (e) => { drag = true; lx = e.clientX; ly = e.clientY; try { wrap.setPointerCapture(e.pointerId); } catch (_) { /* ignore */ } });
  wrap.addEventListener("pointermove", (e) => { if (drag) { ry += (e.clientX - lx) * 0.008; rx = Math.max(-1.2, Math.min(1.2, rx + (e.clientY - ly) * 0.006)); lx = e.clientX; ly = e.clientY; } });
  const endDrag = () => { drag = false; };
  wrap.addEventListener("pointerup", endDrag); wrap.addEventListener("pointercancel", endDrag);

  function currentMode() {
    const s = hud.state;
    if (s === "SPEAKING") return "SPEAKING";
    if (s === "THINKING" || s === "QUEUED") return "THINKING";
    const mic = el("micBtn"), w = window.liquidCore.wake;
    if ((mic && mic.classList.contains("listening")) || w === "conversation" || w === "awaiting") return "LISTENING";
    return "IDLE";
  }

  const LABEL = { IDLE: "STANDBY", THINKING: "REASONING", SPEAKING: "TRANSMITTING", LISTENING: "LISTENING" };
  function paintHud(m) {
    const w = window.liquidCore.wake, key = m + "|" + w;
    if (key === lastLabel) return; lastLabel = key;
    const set = (id, v) => { const n = el(id); if (n) n.textContent = v; };
    set("lqState", LABEL[m] || m);
    set("lqMode", w === "conversation" ? "CONVERSATION \u2014 NO WAKE WORD" : w === "listening" ? "SAY THE NAME ONCE" : w === "awaiting" ? "GO AHEAD\u2026" : "VOICE: " + String(w).toUpperCase());
    document.body.dataset.core = m.toLowerCase();
  }

  function setMode(m) {
    if (m === mode) return;
    mode = m; nextShape = 0;
    if (m === "IDLE") go("SPHERE");
    else if (m === "LISTENING") go("TORUS");
    else if (m === "THINKING") go("KNOT");
    else { seq = 0; const list = SEQ[hud.mood] || SEQ.NEUTRAL; go(list[0]); nextShape = performance.now() + 1200; }
  }

  function frame(now) {
    requestAnimationFrame(frame);
    if (document.hidden) { last = now; return; }
    const dt = Math.min(0.05, (now - last) / 1000); last = now;
    const T = now / 1000;
    tick++;

    // adaptive quality: draw every other particle if the machine cannot keep up
    if (++frames > 90) { if (slow > 60 && stride === 1) stride = 2; frames = 0; slow = 0; } else if (dt > 0.03) slow++;

    setMode(currentMode()); paintHud(mode);

    if (tick % 20 === 0) readColors();
    for (let k = 0; k < 3; k++) for (let c = 0; c < 3; c++) have[k][c] += (want[k][c] - have[k][c]) * Math.min(1, dt * 4);
    if (tick % 3 === 0) buildPalette();

    // voice level: real audio while it plays, a synthetic syllable envelope when speech has no audio (muted TTS)
    const ae = window.audioEngine;
    let target;
    if (mode === "SPEAKING") {
      if (ae && ae.isPlaying) target = Math.min(1, ae.sampleAmplitude() * 1.15 + 0.08);
      else target = Math.min(1, 0.15 + Math.max(0, Math.sin(T * 9.5) * Math.sin(T * 3.1 + 1)) * 0.7);
    } else if (mode === "LISTENING") target = 0.22 + 0.22 * Math.max(0, Math.sin(T * 6) * Math.sin(T * 2.3));
    else if (mode === "THINKING") target = 0.35;
    else target = 0.06;
    amp += (target - amp) * Math.min(1, dt * 14);

    if (mode === "SPEAKING" && now > nextShape) {
      const list = SEQ[hud.mood] || SEQ.NEUTRAL;
      seq = (seq + 1) % list.length; go(list[seq]); nextShape = now + 1100 + Math.random() * 500;
    }

    const speed = reduced ? 0.05 : mode === "THINKING" ? 1.5 : mode === "SPEAKING" ? 0.55 + amp * 0.8 : mode === "LISTENING" ? 0.25 : 0.18;
    if (!drag) ry += dt * speed;
    const cy = Math.cos(ry), sy = Math.sin(ry), cx = Math.cos(rx), sx = Math.sin(rx);
    const spike = (mode === "SPEAKING" ? 1 : mode === "LISTENING" ? 0.6 : 0.25) * (hud.mood === "ANGRY" ? 1.5 : 1) * (reduced ? 0.3 : 1);

    ctx.globalCompositeOperation = "source-over"; ctx.clearRect(0, 0, W, H);
    ctx.globalCompositeOperation = "lighter";
    const S = Math.min(W, H) * 0.29, cxp = W / 2, cyp = H / 2, fastEase = mode === "THINKING" ? 1.6 : 1;

    for (let i = 0; i < COUNT; i += stride) {
      const j = i * 3;
      let k = ease[i] * fastEase * 60 * dt; if (k > 1) k = 1;
      cur[j] += (tgt[j] - cur[j]) * k; cur[j + 1] += (tgt[j + 1] - cur[j + 1]) * k; cur[j + 2] += (tgt[j + 2] - cur[j + 2]) * k;
      let x = cur[j], y = cur[j + 1], z = cur[j + 2];
      const len = Math.hypot(x, y, z) || 1;
      const n = Math.sin(ph[i] * 7 + T * (mode === "SPEAKING" ? 11 : 3)) * Math.sin(ph[i] * 3 - T * 4.3);
      let d = 1 + amp * spike * (0.03 + 0.14 * Math.max(0, n)) + Math.sin(T * 1.3 + len * 3) * 0.012;
      if (mode === "LISTENING") d += Math.sin(len * 9 - T * 5) * 0.05 * amp * 4;
      if (mode === "THINKING") { const a = T * 2.4 + i * 0.0013; x += Math.cos(a) * 0.03; z += Math.sin(a) * 0.03; }
      x *= d; y *= d; z *= d;
      const X = x * cy + z * sy; let Z = -x * sy + z * cy; const Y = y * cx - Z * sx; Z = y * sx + Z * cx;
      const persp = 1 / (1 - Z * 0.32), px = cxp + X * S * persp, py = cyp + Y * S * persp;
      const depth = Math.max(0, Math.min(1, (Z + 1.3) / 2.6)), tt = ((i % 97) / 97) * 0.5 + depth * 0.5;
      const ci = Math.max(0, Math.min(PAL_C - 1, (tt * (PAL_C - 1)) | 0)), ai = Math.max(0, Math.min(PAL_A - 1, (depth * (PAL_A - 1)) | 0));
      const sz = (0.8 + depth * 1.3 + amp * 0.7) * dpr * persp * (stride > 1 ? 1.35 : 1);
      ctx.fillStyle = palette[ci][ai];
      ctx.fillRect(px - sz / 2, py - sz / 2, sz, sz);
    }

    const g = ctx.createRadialGradient(cxp, cyp, 0, cxp, cyp, S * (0.9 + amp * 0.5));
    g.addColorStop(0, `rgba(${have[2][0] | 0},${have[2][1] | 0},${have[2][2] | 0},${0.18 + amp * 0.25})`);
    g.addColorStop(0.5, `rgba(${have[0][0] | 0},${have[0][1] | 0},${have[0][2] | 0},${0.06 + amp * 0.1})`);
    g.addColorStop(1, "rgba(0,0,0,0)");
    ctx.fillStyle = g; ctx.fillRect(0, 0, W, H);

    bx.clearRect(0, 0, bloom.width, bloom.height); bx.drawImage(cv, 0, 0, bloom.width, bloom.height);
    ctx.globalAlpha = 0.9; ctx.drawImage(bloom, 0, 0, W, H); ctx.globalAlpha = 1;

    if (ae && ae.drawWaveform) {
      const wc = el("waveCanvas");
      if (wc) ae.drawWaveform(wc, "rgb(" + (have[0][0] | 0) + "," + (have[0][1] | 0) + "," + (have[0][2] | 0) + ")");
    }
  }

  requestAnimationFrame((t) => { last = t; frame(t); });
})();
