/* ULTRON floating mini-HUD. Injected by the backend into every page of the automation browser.
   Placeholders __UX_BINDING__, __UX_SETTER__ and __UX_TOKEN__ are replaced per session by backend/overlay.py. */
(() => {
  "use strict";
  const BINDING = "__UX_BINDING__", SETTER = "__UX_SETTER__", TOKEN = "__UX_TOKEN__";
  if (window.top !== window) return;
  if (location.protocol !== "http:" && location.protocol !== "https:") return;
  if ((location.hostname === "127.0.0.1" || location.hostname === "localhost") && location.port === "8765") return;

  // Keep a private reference to the bridge, then remove it so page scripts cannot call it.
  const bridge = window[BINDING];
  try { delete window[BINDING]; } catch (_) { /* non-configurable: the token still protects it */ }
  if (typeof bridge !== "function") return;

  const call = (payload) => { try { return bridge({ t: TOKEN, ...payload }); } catch (_) { return Promise.resolve(null); } };
  const POS_KEY = "__ultron_overlay_pos";
  const CSS = `
:host{all:initial}
*{box-sizing:border-box;font-family:"Segoe UI Variable Text","Segoe UI",system-ui,sans-serif}
.wrap{position:fixed;right:22px;bottom:22px;display:flex;flex-direction:column;align-items:flex-end;gap:12px;z-index:2147483647;pointer-events:none;
  --a1:#22d3ee;--a2:#8b5cf6;--glow:rgba(34,211,238,.45)}
.wrap.flip{flex-direction:column-reverse}
.wrap[data-state=busy]{--a1:#fb7185;--a2:#f59e0b;--glow:rgba(251,113,133,.5)}
.wrap[data-state=approval]{--a1:#fbbf24;--a2:#f97316;--glow:rgba(251,191,36,.6)}
.wrap[data-state=off]{--a1:#64748b;--a2:#475569;--glow:rgba(100,116,139,.3)}
.orb{pointer-events:auto;position:relative;width:54px;height:54px;border-radius:50%;border:0;padding:0;cursor:grab;background:transparent;outline:none;
  filter:drop-shadow(0 6px 18px var(--glow));touch-action:none;transition:transform .2s}
.orb:hover{transform:scale(1.07)}
.orb:active{cursor:grabbing}
.orb:focus-visible{outline:2px solid #fff;outline-offset:3px}
.ring{position:absolute;inset:0;border-radius:50%;background:conic-gradient(from 0deg,var(--a1),var(--a2),var(--a1));animation:spin 6s linear infinite}
.wrap[data-state=busy] .ring{animation-duration:1.4s}
.wrap[data-state=approval] .ring{animation-duration:2.4s}
.core{position:absolute;inset:4px;border-radius:50%;background:radial-gradient(circle at 32% 28%,#1e293b 0%,#0b1020 62%,#05070f 100%);display:grid;place-items:center}
.eye{width:16px;height:16px;border-radius:50%;background:radial-gradient(circle,#fff 0%,var(--a1) 45%,transparent 72%);animation:breathe 2.8s ease-in-out infinite}
.wrap[data-state=busy] .eye{animation-duration:.8s}
.badge{position:absolute;top:-2px;right:-2px;min-width:18px;height:18px;border-radius:9px;background:#f59e0b;color:#111;font:700 11px/18px system-ui;text-align:center;padding:0 5px;display:none}
.wrap[data-state=approval] .badge{display:block}
.peek{pointer-events:auto;max-width:300px;padding:10px 14px;border-radius:14px;background:rgba(9,12,24,.9);color:#e6ebff;font-size:13px;line-height:1.4;
  border:1px solid rgba(255,255,255,.12);backdrop-filter:blur(14px);box-shadow:0 10px 30px rgba(0,0,0,.45);display:none;cursor:pointer}
.peek.on{display:block;animation:rise .25s ease-out}
.wrap.open .peek{display:none}
.panel{pointer-events:auto;width:332px;max-width:calc(100vw - 28px);border-radius:20px;overflow:hidden;display:none;color:#e6ebff;font-size:13px;
  background:linear-gradient(160deg,rgba(18,22,44,.86),rgba(7,9,20,.9));border:1px solid rgba(255,255,255,.13);
  backdrop-filter:blur(22px) saturate(150%);box-shadow:0 18px 50px rgba(0,0,0,.55),0 0 0 1px rgba(255,255,255,.03) inset,0 0 36px -10px var(--glow)}
.wrap.open .panel{display:block;animation:rise .22s ease-out}
.head{display:flex;align-items:center;gap:9px;padding:11px 12px 9px 14px;cursor:grab;user-select:none;touch-action:none}
.dot{width:8px;height:8px;border-radius:50%;background:var(--a1);box-shadow:0 0 10px var(--a1)}
.wrap[data-state=busy] .dot{animation:blink .8s infinite}
.title{font-weight:700;letter-spacing:.22em;font-size:12px;background:linear-gradient(90deg,var(--a1),var(--a2));-webkit-background-clip:text;background-clip:text;color:transparent}
.sub{margin-left:auto;font-size:11px;color:#8d98bd;letter-spacing:.06em;text-transform:uppercase}
.x{background:transparent;border:0;color:#9aa6cf;font-size:16px;line-height:1;cursor:pointer;padding:2px 6px;border-radius:8px}
.x:hover{background:rgba(255,255,255,.08);color:#fff}
.body{padding:0 14px 12px;display:grid;gap:9px}
.line{color:#cfd7f5;line-height:1.45;max-height:58px;overflow:hidden;display:-webkit-box;-webkit-line-clamp:3;-webkit-box-orient:vertical}
.steps{display:grid;gap:4px}
.step{display:flex;align-items:center;gap:8px;padding:5px 8px;border-radius:9px;background:rgba(255,255,255,.045);font-size:12px;color:#aab4d8}
.step b{color:#e9edff;font-weight:600}
.st{margin-left:auto;font-size:10px;letter-spacing:.08em;text-transform:uppercase;color:#7f8bb3}
.step.ok .st{color:#34d399}.step.error .st,.step.denied .st{color:#fb7185}.step.running .st{color:var(--a1)}
.reply{max-height:96px;overflow:auto;padding:9px 11px;border-radius:12px;background:rgba(34,211,238,.07);border:1px solid rgba(34,211,238,.18);color:#e6faff;line-height:1.45}
.ask{padding:11px;border-radius:14px;background:rgba(251,191,36,.09);border:1px solid rgba(251,191,36,.4);display:grid;gap:8px}
.ask b{color:#fcd34d;font-size:11px;letter-spacing:.14em}
.ask code{display:block;font:11px/1.4 ui-monospace,Consolas,monospace;color:#f1e7c6;max-height:54px;overflow:auto;word-break:break-all}
.row{display:flex;gap:8px}
.btn{flex:1;border:0;border-radius:11px;padding:8px 10px;font:600 12px system-ui;cursor:pointer;color:#fff;background:rgba(255,255,255,.1)}
.btn:hover{background:rgba(255,255,255,.18)}
.btn.go{background:linear-gradient(135deg,var(--a1),var(--a2));color:#06101c}
.btn.stop{background:rgba(251,113,133,.18);color:#ffb4c0;flex:0 0 auto}
.dock{display:flex;gap:8px;padding:0 12px 12px}
.dock input{flex:1;min-width:0;border-radius:12px;border:1px solid rgba(255,255,255,.14);background:rgba(255,255,255,.06);color:#fff;padding:9px 12px;font-size:13px;outline:none}
.dock input:focus{border-color:var(--a1)}
.dock input::placeholder{color:#76809f}
.hide{display:none!important}
@keyframes spin{to{transform:rotate(360deg)}}
@keyframes breathe{50%{transform:scale(.7);opacity:.7}}
@keyframes blink{50%{opacity:.25}}
@keyframes rise{from{opacity:0;transform:translateY(8px) scale(.98)}to{opacity:1;transform:none}}
@media (prefers-reduced-motion:reduce){*{animation:none!important}}`;

  const h = (tag, cls, text) => {
    const el = document.createElement(tag);
    if (cls) el.className = cls;
    if (text !== undefined) el.textContent = text;
    return el;
  };

  let host, root, wrap, ui = {}, state = {}, peekTimer = 0, lastReply = "";

  function build() {
    host = document.createElement("div");
    host.setAttribute("data-ultron-overlay", "");
    host.style.cssText = "all:initial;position:fixed;left:0;top:0;width:0;height:0;z-index:2147483647";
    root = host.attachShadow({ mode: "closed" });
    try {
      const sheet = new CSSStyleSheet();
      sheet.replaceSync(CSS);
      root.adoptedStyleSheets = [sheet];
    } catch (_) {
      const st = document.createElement("style");
      st.textContent = CSS;
      root.appendChild(st);
    }

    wrap = h("div", "wrap");
    wrap.dataset.state = "idle";
    ui.peek = h("div", "peek");
    ui.panel = h("div", "panel");

    const head = h("div", "head");
    ui.sub = h("span", "sub", "standing by");
    const min = h("button", "x", "\u2013");
    min.title = "Minimize (Alt+U)";
    head.append(h("span", "dot"), h("span", "title", "ULTRON"), ui.sub, min);

    const body = h("div", "body");
    ui.line = h("div", "line", "Standing by. Tell me what to do.");
    ui.steps = h("div", "steps");
    ui.reply = h("div", "reply hide");
    ui.ask = h("div", "ask hide");
    ui.askReason = h("div");
    ui.askArgs = h("code");
    const askRow = h("div", "row");
    const deny = h("button", "btn", "Deny");
    const allow = h("button", "btn go", "Approve");
    askRow.append(deny, allow);
    ui.ask.append(h("b", "", "PERMISSION NEEDED"), ui.askReason, ui.askArgs, askRow);
    body.append(ui.line, ui.steps, ui.reply, ui.ask);

    const dock = h("div", "dock");
    ui.input = h("input");
    ui.input.placeholder = "Tell Ultron\u2026";
    ui.input.maxLength = 1000;
    ui.input.setAttribute("autocomplete", "off");
    const sendBtn = h("button", "btn go", "\u27A4");
    sendBtn.style.flex = "0 0 auto";
    ui.stop = h("button", "btn stop hide", "\u25A0 Stop");
    dock.append(ui.input, sendBtn, ui.stop);
    ui.panel.append(head, body, dock);

    ui.orb = h("button", "orb");
    ui.orb.title = "ULTRON (Alt+U)";
    ui.orb.setAttribute("aria-label", "Open Ultron");
    ui.badge = h("span", "badge", "!");
    const core = h("span", "core");
    core.append(h("span", "eye"));
    ui.orb.append(h("span", "ring"), core, ui.badge);

    wrap.append(ui.peek, ui.panel, ui.orb);
    root.appendChild(wrap);

    const trusted = (fn) => (e) => { if (e.isTrusted) fn(e); };
    const submit = () => {
      const text = ui.input.value.trim();
      if (!text) return;
      ui.input.value = "";
      call({ k: "chat", text: text.slice(0, 1000) });
    };
    sendBtn.addEventListener("click", trusted(submit));
    ui.input.addEventListener("keydown", trusted((e) => {
      e.stopPropagation();
      if (e.key === "Enter" && !e.isComposing) submit();
      if (e.key === "Escape") setOpen(false);
    }));
    for (const type of ["keyup", "keypress"]) ui.input.addEventListener(type, (e) => e.stopPropagation());
    ui.stop.addEventListener("click", trusted(() => call({ k: "stop" })));
    min.addEventListener("click", trusted(() => setOpen(false)));
    ui.peek.addEventListener("click", trusted(() => setOpen(true)));
    allow.addEventListener("click", trusted(() => answer(true)));
    deny.addEventListener("click", trusted(() => answer(false)));
    drag(ui.orb, true);
    drag(head, false);
    restorePos();
  }

  function answer(approved) {
    if (state.approval) call({ k: "approval", id: state.approval.id, approved });
  }

  function setOpen(open) {
    wrap.classList.toggle("open", open);
    if (open) {
      placeSide();
      ui.peek.classList.remove("on");
      setTimeout(() => ui.input.focus({ preventScroll: true }), 30);
    }
    try { sessionStorage.setItem("__ultron_open", open ? "1" : "0"); } catch (_) { /* storage blocked */ }
  }

  function placeSide() {
    const r = ui.orb.getBoundingClientRect();
    wrap.classList.toggle("flip", r.top < innerHeight * 0.5);
  }

  function clampPos() {
    let right = parseFloat(wrap.style.right) || 22, bottom = parseFloat(wrap.style.bottom) || 22;
    right = Math.min(Math.max(8, right), Math.max(8, innerWidth - 62));
    bottom = Math.min(Math.max(8, bottom), Math.max(8, innerHeight - 62));
    wrap.style.right = `${right}px`;
    wrap.style.bottom = `${bottom}px`;
  }

  function restorePos() {
    try {
      const p = JSON.parse(localStorage.getItem(POS_KEY) || "null");
      if (p && Number.isFinite(p.r) && Number.isFinite(p.b)) { wrap.style.right = `${p.r}px`; wrap.style.bottom = `${p.b}px`; }
    } catch (_) { /* default position */ }
    clampPos();
  }

  function drag(handle, isOrb) {
    let sx = 0, sy = 0, r0 = 0, b0 = 0, moved = false, active = false;
    handle.addEventListener("pointerdown", (e) => {
      if (!e.isTrusted || e.button !== 0 || e.target.closest(".x")) return;
      active = true; moved = false; sx = e.clientX; sy = e.clientY;
      r0 = parseFloat(wrap.style.right) || 22; b0 = parseFloat(wrap.style.bottom) || 22;
      handle.setPointerCapture(e.pointerId);
    });
    handle.addEventListener("pointermove", (e) => {
      if (!active) return;
      const dx = e.clientX - sx, dy = e.clientY - sy;
      if (!moved && Math.hypot(dx, dy) < 5) return;
      moved = true;
      wrap.style.right = `${r0 - dx}px`;
      wrap.style.bottom = `${b0 - dy}px`;
      clampPos();
      placeSide();
    });
    const end = (e) => {
      if (!active) return;
      active = false;
      try { handle.releasePointerCapture(e.pointerId); } catch (_) { /* already released */ }
      if (moved) {
        try { localStorage.setItem(POS_KEY, JSON.stringify({ r: parseFloat(wrap.style.right), b: parseFloat(wrap.style.bottom) })); } catch (_) { /* ignore */ }
      } else if (isOrb && e.isTrusted) {
        setOpen(!wrap.classList.contains("open"));
      }
    };
    handle.addEventListener("pointerup", end);
    handle.addEventListener("pointercancel", end);
  }

  const STATUS = { running: "running", ok: "done", error: "failed", denied: "denied", awaiting_approval: "waiting" };

  function render(s) {
    state = s || {};
    const mode = state.enabled === false ? "off" : state.approval ? "approval" : state.busy ? "busy" : "idle";
    host.style.display = state.enabled === false ? "none" : "";
    wrap.dataset.state = mode;
    ui.sub.textContent = state.approval ? "needs you" : state.busy ? "working" : "standing by";
    ui.line.textContent = state.line || "Standing by. Tell me what to do.";
    ui.stop.classList.toggle("hide", !state.busy && !state.approval);

    ui.steps.textContent = "";
    for (const st of (state.steps || []).slice(-4)) {
      const row = h("div", `step ${st.status}`);
      row.append(h("b", "", st.tool), h("span", "st", STATUS[st.status] || st.status));
      ui.steps.appendChild(row);
    }

    ui.reply.classList.toggle("hide", !state.reply);
    ui.reply.textContent = state.reply || "";
    if (state.reply && state.reply !== lastReply) {
      lastReply = state.reply;
      if (!wrap.classList.contains("open")) peek(state.reply);
    }

    ui.ask.classList.toggle("hide", !state.approval);
    if (state.approval) {
      ui.askReason.textContent = state.approval.reason || "This action needs your permission.";
      ui.askArgs.textContent = `${state.approval.tool} ${state.approval.args || ""}`;
      if (!wrap.classList.contains("open")) setOpen(true);
    }
  }

  function peek(text) {
    ui.peek.textContent = text.length > 160 ? text.slice(0, 157) + "\u2026" : text;
    ui.peek.classList.add("on");
    clearTimeout(peekTimer);
    peekTimer = setTimeout(() => ui.peek.classList.remove("on"), 7000);
  }

  function mount() {
    if (host && host.isConnected) return;
    (document.documentElement || document).appendChild(host);
  }

  function start() {
    build();
    mount();
    // Frameworks sometimes rebuild <html>; re-attach if the overlay gets detached.
    new MutationObserver(mount).observe(document, { childList: true, subtree: false });
    window.addEventListener("resize", () => { clampPos(); placeSide(); });
    window.addEventListener("keydown", (e) => {
      if (e.isTrusted && e.altKey && !e.ctrlKey && !e.metaKey && e.key.toLowerCase() === "u") {
        e.preventDefault();
        setOpen(!wrap.classList.contains("open"));
      }
    }, true);

    Object.defineProperty(window, SETTER, {
      value: (token, s) => { if (token === TOKEN) render(s); },
      enumerable: false, configurable: true,
    });

    let open = false;
    try { open = sessionStorage.getItem("__ultron_open") === "1"; } catch (_) { /* ignore */ }
    call({ k: "hello" }).then((s) => { render(s || {}); if (open) setOpen(true); });
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start, { once: true });
  else start();
})();
