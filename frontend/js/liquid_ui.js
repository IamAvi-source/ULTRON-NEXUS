"use strict";

/* Liquid particle core: thousands of dots cluster into a fluid orb whose surface ripples like a voice wave. */
class LiquidCore {
  constructor(canvas) {
    this.canvas = canvas;
    this.ctx = canvas.getContext("2d");
    this.wake = "off";
    this.energy = 0;
    this.spin = 0;
    this.mouse = { x: 0, y: 0, active: false };
    this.hue = 350;
    this.count = window.innerWidth < 900 ? 1800 : 4200;
    this.pts = this._seed(this.count);
    this.rings = Array.from({ length: 3 }, (_, i) => ({ r: 0, life: -i * 40 }));
    this._resize();
    window.addEventListener("resize", () => this._resize());
    canvas.parentElement.addEventListener("pointermove", (e) => {
      const b = canvas.getBoundingClientRect();
      this.mouse = { x: e.clientX - b.left, y: e.clientY - b.top, active: true };
    });
    canvas.parentElement.addEventListener("pointerleave", () => { this.mouse.active = false; });
    this._frame = this._frame.bind(this);
    requestAnimationFrame(this._frame);
  }

  _seed(n) {
    const pts = [], golden = Math.PI * (3 - Math.sqrt(5));
    for (let i = 0; i < n; i++) {
      const y = 1 - (i / (n - 1)) * 2, r = Math.sqrt(1 - y * y), th = golden * i;
      pts.push({ x: Math.cos(th) * r, y, z: Math.sin(th) * r, ph: Math.random() * Math.PI * 2, sz: 0.9 + Math.random() * 1.4, jx: 0, jy: 0 });
    }
    return pts;
  }

  _resize() {
    const dpr = Math.min(window.devicePixelRatio || 1, 2), b = this.canvas.parentElement.getBoundingClientRect();
    this.w = Math.max(200, b.width); this.h = Math.max(200, b.height);
    this.canvas.width = this.w * dpr; this.canvas.height = this.h * dpr;
    this.ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  }

  _targetHue(state) {
    const fixed = { THINKING: 48, SPEAKING: 190, LISTENING: 140 }[state];
    if (fixed !== undefined) return fixed;
    if (document.body.dataset.provider === "nvidia") return 88;
    return document.body.classList.contains("theme-jarvis") ? 190 : 352;
  }

  _frame(ts) {
    requestAnimationFrame(this._frame);
    if (document.hidden) return;
    const t = ts * 0.001, ctx = this.ctx, w = this.w, h = this.h;
    const listening = this.wake === "conversation" || this.wake === "awaiting";
    const core = (window.hud3d && window.hud3d.state) || "IDLE";
    const state = core === "IDLE" && listening ? "LISTENING" : core;
    this.state = state === "LISTENING" && this.state === "IDLE" ? "IDLE" : this.state;
    const amp = window.audioEngine ? window.audioEngine.sampleAmplitude() : 0;
    const want = state === "SPEAKING" ? 0.35 + amp * 1.6 : state === "THINKING" ? 0.55 : state === "LISTENING" ? 0.3 + (Math.sin(t * 5) * 0.5 + 0.5) * 0.25 : 0.12;
    this.energy += (want - this.energy) * 0.08;
    this.spin += (state === "THINKING" ? 0.02 : 0.004) + this.energy * 0.004;

    const tH = this._targetHue(state);
    const dh = ((tH - this.hue + 540) % 360) - 180;
    this.hue = (this.hue + dh * 0.04 + 360) % 360;

    ctx.clearRect(0, 0, w, h);
    ctx.globalCompositeOperation = "lighter";
    const cx = w / 2, cy = h * 0.46, R = Math.min(w, h) * 0.34 * (1 + this.energy * 0.14);
    const cs = Math.cos(this.spin), sn = Math.sin(this.spin), tilt = 0.35, ct = Math.cos(tilt), st = Math.sin(tilt);

    // soft core glow
    const g = ctx.createRadialGradient(cx, cy, R * 0.1, cx, cy, R * 1.5);
    g.addColorStop(0, `hsla(${this.hue},100%,60%,${0.1 + this.energy * 0.18})`);
    g.addColorStop(1, `hsla(${this.hue},100%,50%,0)`);
    ctx.fillStyle = g; ctx.fillRect(0, 0, w, h);

    for (const p of this.pts) {
      // fluid displacement: travelling waves across the surface, louder with voice energy
      const wave = Math.sin(p.y * 7 - t * (2 + this.energy * 6) + p.ph * 0.2) * 0.5
        + Math.sin(p.x * 5 + t * 1.7 + p.z * 3) * 0.35
        + Math.sin((p.x + p.z) * 9 - t * 3.1) * 0.15;
      const k = 1 + wave * (0.05 + this.energy * 0.32);
      let x = p.x * k, y = p.y * k, z = p.z * k;
      const x1 = x * cs + z * sn, z1 = -x * sn + z * cs;
      const y1 = y * ct - z1 * st, z2 = y * st + z1 * ct;
      const persp = 1 / (1.9 - z2 * 0.75);
      let sx = cx + x1 * R * persp * 1.9, sy = cy + y1 * R * persp * 1.9;
      if (this.mouse.active) {
        const dx = sx - this.mouse.x, dy = sy - this.mouse.y, d2 = dx * dx + dy * dy;
        if (d2 < 14000) { const f = (1 - d2 / 14000) * 18, d = Math.sqrt(d2) + 0.01; p.jx += (dx / d) * f * 0.15; p.jy += (dy / d) * f * 0.15; }
      }
      p.jx *= 0.9; p.jy *= 0.9; sx += p.jx; sy += p.jy;
      const depth = (z2 + 1) / 2, a = 0.15 + depth * 0.75, s = p.sz * (0.5 + depth * 1.1) * (1 + this.energy * 0.6);
      ctx.fillStyle = `hsla(${this.hue + wave * 22},100%,${55 + depth * 25}%,${a})`;
      ctx.beginPath(); ctx.arc(sx, sy, s * 0.7, 0, 6.2832); ctx.fill();
    }

    // expanding voice ripples
    const speed = 1.2 + this.energy * 5;
    for (const r of this.rings) {
      r.life += speed;
      if (r.life > 150) r.life = 0;
      if (r.life < 0) continue;
      const k = r.life / 150;
      ctx.strokeStyle = `hsla(${this.hue},100%,65%,${(1 - k) * (0.1 + this.energy * 0.5)})`;
      ctx.lineWidth = 1.2;
      ctx.beginPath(); ctx.ellipse(cx, cy, R * (1.0 + k * 0.9), R * (1.0 + k * 0.9) * 0.34, 0, 0, Math.PI * 2); ctx.stroke();
    }

    // liquid waveform dots along the base
    const baseY = h * 0.9, n = Math.floor(w / 7);
    for (let i = 0; i < n; i++) {
      const u = i / n, env = Math.sin(u * Math.PI);
      const y = baseY - env * (6 + this.energy * 46) * (Math.sin(u * 22 - t * (3 + this.energy * 8)) * 0.5 + 0.5 + Math.sin(u * 9 + t * 2) * 0.3);
      ctx.fillStyle = `hsla(${this.hue + u * 40},100%,65%,${0.15 + env * 0.6})`;
      ctx.fillRect(u * w, y, 2, 2);
    }
    ctx.globalCompositeOperation = "source-over";
    this._hud(state);
  }

  _hud(state) {
    if (this._lastState === state && this._lastWake === this.wake) return;
    this._lastState = state; this._lastWake = this.wake;
    const set = (id, v) => { const el = document.getElementById(id); if (el) el.textContent = v; };
    set("lqState", { IDLE: "STANDBY", THINKING: "REASONING", SPEAKING: "TRANSMITTING", LISTENING: "LISTENING" }[state] || state);
    set("lqMode", this.wake === "conversation" ? "CONVERSATION: WAKE WORD NOT NEEDED" : this.wake === "listening" ? "SAY 'ULTRON' ONCE" : this.wake === "awaiting" ? "GO AHEAD..." : "VOICE: " + this.wake.toUpperCase());
  }

  setWake(w) { this.wake = w; }
}

window.addEventListener("DOMContentLoaded", () => {
  const c = document.getElementById("liquidCanvas");
  if (c) window.liquidCore = new LiquidCore(c);
});
