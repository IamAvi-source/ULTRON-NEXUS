"use strict";

const DEFAULT_MODELS = {
  groq: "llama-3.3-70b-versatile", gemini: "gemini-3.5-flash-lite",
  openai: "gpt-4o-mini", claude: "claude-sonnet-4-6", deepseek: "deepseek-chat", nvidia: "nvidia/llama-3.1-nemotron-ultra-253b-v1", ollama: "qwen2.5:latest",
};
const SPEAKING_WATCHDOG_MS = 45000;

const $ = (id) => document.getElementById(id);
const state = {
  ws: null, settings: null, introPlayed: false, retry: 0, reconnectTimer: null,
  busy: false, missionSteps: 0, approvalId: null, approvalTimer: null, speakingTimer: null, wake: "off",
};

/* ---------- connection ---------- */

function send(payload) {
  if (state.ws && state.ws.readyState === WebSocket.OPEN) {
    state.ws.send(JSON.stringify(payload));
    return true;
  }
  return false;
}

function connect() {
  clearTimeout(state.reconnectTimer);
  const proto = location.protocol === "https:" ? "wss" : "ws";
  const ws = new WebSocket(`${proto}://${location.host}/ws`);
  state.ws = ws;
  ws.onopen = () => {
    state.retry = 0;
    setConn("online");
    setStatus("NEURAL CORE ONLINE");
    if (!state.introPlayed) { state.introPlayed = true; send({ type: "intro" }); }
    refreshStatus();
  };
  ws.onclose = () => {
    if (state.ws !== ws) return;
    setConn("offline");
    setBusy(false);
    hideApproval();
    const delay = Math.min(10000, 800 * 2 ** state.retry++);
    setStatus(`CONNECTION LOST — RETRYING IN ${Math.ceil(delay / 1000)}s`);
    state.reconnectTimer = setTimeout(connect, delay);
  };
  ws.onerror = () => { try { ws.close(); } catch (_) { /* already closing */ } };
  ws.onmessage = (event) => {
    let msg;
    try { msg = JSON.parse(event.data); } catch (_) { return; }
    try { handleMessage(msg); } catch (err) { console.error("UI handler failed", msg.type, err); }
  };
}

function setConn(kind) {
  $("connDot").className = `status-dot ${kind}`;
}

function setStatus(text) { $("statusDetail").textContent = text; }

function setBusy(busy) {
  state.busy = busy;
  $("btnStop").disabled = !busy;
  if (state.ws && state.ws.readyState === WebSocket.OPEN) setConn(busy ? "busy" : "online");
  if (window.hud3d && !busy) window.hud3d.setState("IDLE");
}

/* ---------- message handling ---------- */

function handleMessage(msg) {
  switch (msg.type) {
    case "telemetry": return updateTelemetry(msg.data);
    case "gesture": setStatus(msg.label); return void ($("subtitleBar").textContent = msg.label);
    case "interrupt": return stopTalking();
    case "wake": return setWake(msg.status);
    case "user": return onUser(msg);
    case "status": return onStatus(msg);
    case "run_start": return onRunStart(msg);
    case "step": return onStep(msg);
    case "approval_request": return showApproval(msg);
    case "approval_closed": return void (msg.id === state.approvalId && hideApproval());
    case "run_end": return onRunEnd(msg);
    case "reply": return onReply(msg);
    case "error": return onError(msg);
    default: return undefined;
  }
}

function onUser(msg) {
  const who = msg.source === "voice" ? "VOICE" : (state.settings?.user_name || "OPERATOR").toUpperCase();
  appendMsg("user", who, msg.text);
  $("subtitleBar").textContent = `> ${msg.text}`;
  if (window.audioEngine) window.audioEngine.stop();
}

function onStatus(msg) {
  setStatus(msg.detail || msg.state);
  if (msg.state === "IDLE") setBusy(false);
  else if (msg.state === "THINKING") setBusy(true);
  if (window.hud3d) window.hud3d.setState(msg.state === "QUEUED" ? "THINKING" : msg.state);
}

function onRunStart(msg) {
  setBusy(true);
  state.missionSteps = 0;
  $("missionLog").textContent = "";
  const head = $("missionHead");
  head.className = "mission-head live";
  head.textContent = `MISSION: ${msg.goal}`;
  const pill = document.createElement("span");
  pill.className = "pill"; pill.id = "missionPill"; pill.textContent = "RUNNING";
  head.appendChild(pill);
  updateMissionCount(0);
}

function onRunEnd(msg) {
  const pill = $("missionPill");
  if (pill) { pill.className = `pill ${msg.status}`; pill.textContent = msg.status.replace("_", " ").toUpperCase(); }
  $("missionHead").classList.remove("live");
  hideApproval();
}

const STEP_LABEL = { running: "RUNNING", ok: "DONE", error: "FAILED", denied: "DENIED", awaiting_approval: "AWAITING YOU" };

function onStep(msg) {
  let card = $(`step-${msg.n}`);
  if (!card) {
    card = document.createElement("div");
    card.id = `step-${msg.n}`;
    card.innerHTML = '<div class="step-top"><span class="step-n"></span><span class="step-tool"></span><span class="step-state"></span></div>'
      + '<div class="step-thought"></div><div class="step-args"></div><div class="step-result"></div>';
    $("missionLog").appendChild(card);
    updateMissionCount(++state.missionSteps);
  }
  card.className = `step ${msg.status}`;
  card.querySelector(".step-n").textContent = `#${msg.n}`;
  card.querySelector(".step-tool").textContent = msg.tool;
  card.querySelector(".step-state").textContent = STEP_LABEL[msg.status] || msg.status;
  card.querySelector(".step-thought").textContent = msg.thought || "";
  card.querySelector(".step-args").textContent = msg.args || "";
  card.querySelector(".step-result").textContent = msg.result || "";
  if (msg.image && !card.querySelector(".step-shot")) {
    const img = document.createElement("img");
    img.className = "step-shot"; img.alt = "Agent view";
    img.src = `data:image/jpeg;base64,${msg.image}`;
    img.onclick = () => openImage(img.src);
    card.appendChild(img);
  }
  const log = $("missionLog");
  log.scrollTop = log.scrollHeight;
  setStatus(`STEP ${msg.n}: ${msg.tool.toUpperCase()} — ${STEP_LABEL[msg.status] || msg.status}`);
  if (msg.status === "running" || msg.status === "ok") $("subtitleBar").textContent = msg.thought || `${msg.tool}  ${msg.args || ""}`;
}

function updateMissionCount(n) {
  const badge = $("missionCount");
  badge.textContent = n;
  badge.classList.toggle("hidden", n === 0);
}

async function onReply(msg) {
  const persona = (msg.persona || "ultron").toUpperCase();
  const tag = msg.is_intro ? `${persona} // INITIALIZATION`
    : `${persona} // ${(msg.provider || "").toUpperCase()}${msg.steps ? ` // ${msg.steps} STEPS` : ""} (${msg.latency_ms}ms)`;
  appendMsg("ai", tag, msg.text);
  if (msg.actions_executed && msg.actions_executed.length) appendMsg("ai", "ACTIONS", msg.actions_executed.join("  >  "));
  $("subtitleBar").textContent = msg.text;
  if (!msg.is_intro) $("latencyInfo").textContent = `LATENCY: ${msg.latency_ms} ms`;
  if (window.hud3d) { window.hud3d.setMood(msg.mood); window.hud3d.setState("SPEAKING"); }
  setStatus("TRANSMITTING VOCAL RESPONSE");

  const finished = () => {
    setSpeaking(false);
    setStatus(state.busy ? "WORKING..." : "NEURAL CORE ONLINE — STANDBY");
    if (window.hud3d && !state.busy) window.hud3d.setState("IDLE");
    if (!msg.is_intro && $("continuousToggle").checked && !state.busy) setTimeout(triggerMic, 350);
  };
  if (!window.audioEngine || state.settings?.voice?.enabled === false || state.voiceMuted) { finished(); return; }
  setSpeaking(true);
  $("btnShush").disabled = false;
  try {
    await window.audioEngine.playResponse(msg.audio_b64, msg.text, msg.persona, () => { $("btnShush").disabled = true; finished(); });
  } catch (err) {
    console.error("audio failed", err);
    $("btnShush").disabled = true;
    finished();
  }
}

/* Cut Ultron off mid-sentence (button, Esc, or the user talking over him). */
function stopTalking() {
  if (window.audioEngine) window.audioEngine.stop();
  $("btnShush").disabled = true;
  setSpeaking(false);
  setStatus(state.busy ? "WORKING..." : "NEURAL CORE ONLINE — STANDBY");
  if (window.hud3d && !state.busy) window.hud3d.setState("IDLE");
}

function toggleMic(force) {
  state.micMuted = typeof force === "boolean" ? force : !state.micMuted;
  send({ type: "mute", value: state.micMuted });
  $("btnMic").textContent = `MIC: ${state.micMuted ? "MUTED" : "ON"}`;
  $("btnMic").classList.toggle("active", state.micMuted);
  if (state.micMuted && window.sttEngine && window.sttEngine.isListening) window.sttEngine.stop?.();
}

function toggleVoice(force) {
  state.voiceMuted = typeof force === "boolean" ? force : !state.voiceMuted;
  $("btnVoice").textContent = `VOICE: ${state.voiceMuted ? "MUTED" : "ON"}`;
  $("btnVoice").classList.toggle("active", state.voiceMuted);
  if (state.voiceMuted) stopTalking();
}

function onError(msg) {
  appendMsg("err", "SYSTEM ALERT", msg.message);
  $("subtitleBar").textContent = msg.message;
  setStatus("ERROR — SEE TRANSCRIPT");
  if (window.hud3d) { window.hud3d.setMood("ANGRY"); window.hud3d.setState("IDLE"); }
}

/* Tell the server when we are speaking so the always-on mic never hears the assistant. */
function setSpeaking(value) {
  clearTimeout(state.speakingTimer);
  send({ type: "speaking", value });
  if (value) state.speakingTimer = setTimeout(() => send({ type: "speaking", value: false }), SPEAKING_WATCHDOG_MS);
}

/* ---------- approvals ---------- */

function showApproval(msg) {
  state.approvalId = msg.id;
  $("approvalReason").textContent = msg.reason || "This action needs your permission.";
  $("approvalArgs").textContent = `${msg.tool}  ${msg.args || ""}`;
  $("approvalCard").classList.remove("hidden");
  $("btnApprove").focus();
  setStatus("WAITING FOR YOUR PERMISSION");
  let left = Math.round(msg.timeout || 120);
  clearInterval(state.approvalTimer);
  const tick = () => {
    $("approvalTimer").textContent = `Auto-deny in ${left}s`;
    if (left-- <= 0) clearInterval(state.approvalTimer);
  };
  tick();
  state.approvalTimer = setInterval(tick, 1000);
}

function hideApproval() {
  clearInterval(state.approvalTimer);
  state.approvalId = null;
  $("approvalCard").classList.add("hidden");
}

function answerApproval(approved) {
  if (!state.approvalId) return;
  send({ type: "approval", id: state.approvalId, approved });
  hideApproval();
}

/* ---------- transcript / telemetry ---------- */

function appendMsg(cls, meta, text) {
  const log = $("chatLog");
  const div = document.createElement("div");
  div.className = `msg ${cls}`;
  const m = document.createElement("div");
  m.className = "msg-meta"; m.textContent = meta;
  const body = document.createElement("div");
  body.textContent = text;
  div.append(m, body);
  log.appendChild(div);
  while (log.children.length > 200) log.removeChild(log.firstChild);
  log.scrollTop = log.scrollHeight;
}

function updateTelemetry(d) {
  if (!d) return;
  const gauge = (key, pct, title) => {
    const bar = $(`${key}Bar`); bar.style.width = `${pct}%`;
    const ring = bar.closest(".ring"); if (ring) { ring.style.setProperty("--p", pct); ring.title = title; }
    $(`${key}Val`).textContent = `${Math.round(pct)}%`;
  };
  gauge("cpu", d.cpu_percent, `CPU ${d.cpu_percent}%`);
  gauge("ram", d.ram_percent, `Memory ${d.ram_used_gb}/${d.ram_total_gb} GB`);
  gauge("disk", d.disk_percent, `Disk ${d.disk_percent}%`);
  $("clockBadge").textContent = d.time; $("osInfo").textContent = `OS: ${d.os}`;
}

function setWake(status) {
  state.wake = status;
  if (window.liquidCore) window.liquidCore.setWake(status);
  const badge = $("wakeBadge");
  const label = { listening: "LISTENING", muted: "MIC MUTED", conversation: "CONVERSATION — NO WAKE WORD", awaiting: "HEARD NAME — SPEAK", error: "MIC ERROR", unavailable: "NOT INSTALLED", off: "OFF" }[status] || status.toUpperCase();
  badge.textContent = `WAKE: ${label}`;
  badge.className = `badge ${status === "listening" || status === "conversation" ? "on" : status === "awaiting" ? "heard" : status === "error" ? "err" : ""}`;
}

async function refreshStatus() {
  try {
    const s = await (await fetch("/api/status")).json();
    $("toolInfo").textContent = `TOOLS: ${s.tools}${s.browser_available ? "" : " (browser unavailable)"}`;
    $("btnGestures").textContent = `GESTURES: ${s.gestures ? "ON" : "OFF"}`;
    $("btnGestures").classList.toggle("active", s.gestures);
    if (!s.llm_ready) appendMsg("err", "SETUP", "No API key for the selected provider. Open SETTINGS to add one. Simple commands (open apps, play music) work without it.");
  } catch (_) { /* server restarting */ }
}

/* ---------- user actions ---------- */

function sendPrompt(text, source = "text") {
  const clean = (text || "").trim();
  if (!clean) return;
  if (!send({ type: "chat", text: clean, source })) {
    appendMsg("err", "SYSTEM ALERT", "Not connected to the core yet. Retrying automatically.");
  }
}

function stopMission() {
  send({ type: "stop" });
  if (window.audioEngine) window.audioEngine.stop();
  setSpeaking(false);
  hideApproval();
}

function triggerMic() {
  const micBtn = $("micBtn");
  window.sttEngine.start(
    (t) => { micBtn.classList.remove("listening"); sendPrompt(t, "voice"); },
    (s) => { $("micStatus").textContent = s; micBtn.classList.toggle("listening", window.sttEngine.isListening); },
  );
}

function openImage(src) { $("imageFull").src = src; $("imageModal").classList.remove("hidden"); }

function selectTab(name) {
  for (const t of document.querySelectorAll(".tab")) t.classList.toggle("active", t.dataset.tab === name);
  $("paneChat").classList.toggle("hidden", name !== "chat");
  $("paneMission").classList.toggle("hidden", name !== "mission");
}

async function postJSON(url, body) {
  const res = await fetch(url, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body || {}) });
  if (!res.ok) throw new Error(`${url} failed (${res.status})`);
  return res.json();
}

/* ---------- settings ---------- */

async function loadSettings() {
  state.settings = await (await fetch("/api/settings")).json();
  applySettings(state.settings);
}

function applyPersona(persona) {
  document.body.className = persona === "jarvis" ? "theme-jarvis" : "theme-ultron";
  $("btnUltron").classList.toggle("active", persona === "ultron");
  $("btnJarvis").classList.toggle("active", persona === "jarvis");
  $("brandTitle").textContent = persona === "jarvis" ? "J.A.R.V.I.S. // MARK-X" : "ULTRON // NEXUS";
  if (window.hud3d) window.hud3d.setPersona(persona);
}

function applySettings(s) {
  applyPersona(s.persona || "ultron");
  const name = (s.user_name || "").trim();
  $("cfgUserName").value = name;
  $("operatorBadge").textContent = name ? `OPERATOR: ${name.toUpperCase()}` : "OPERATOR: UNREGISTERED";
  const prov = s.provider || "groq";
  $("providerBadge").textContent = `PROVIDER: ${prov === "nvidia" ? "NVIDIA NEMOTRON" : prov.toUpperCase()}`;
  document.body.dataset.provider = prov;
  const lqModel = $("lqModel"); if (lqModel) lqModel.textContent = (state.settings?.models?.[prov] || DEFAULT_MODELS[prov] || prov).toUpperCase();
  $("cfgProvider").value = prov;
  syncProviderFields(prov);

  const warp = Math.round((s.voice?.warp_intensity ?? 0.65) * 100);
  $("cfgWarp").value = warp; $("warpValLabel").textContent = `${warp}%`;
  if (window.audioEngine) window.audioEngine.warpIntensity = warp / 100;
  $("cfgVoiceEnabled").checked = s.voice?.enabled ?? true;
  $("cfgIntroEnabled").checked = s.voice?.intro_enabled ?? true;

  const a = s.autonomous || {};
  $("cfgAutoEnabled").checked = a.enabled ?? true;
  $("cfgFastPath").checked = a.fast_path ?? true;
  $("cfgSkipAds").checked = a.auto_skip_ads ?? true;
  $("cfgHeadless").checked = a.headless ?? false;
  $("cfgOverlay").checked = a.overlay ?? true;
  $("cfgApproval").value = a.approval || "risky";
  $("cfgMaxSteps").value = a.max_steps || 25; $("maxStepsLabel").textContent = a.max_steps || 25;
  $("cfgWakeEnabled").checked = s.wake_word?.enabled ?? true;

  const eng = s.stt?.engine || "browser", lang = s.stt?.language || "en-US";
  $("cfgSttEngine").value = eng; $("cfgSttLang").value = lang;
  window.sttEngine.configure(eng, lang);
}

function syncProviderFields(prov) {
  const isOllama = prov === "ollama";
  $("apiKeyRow").classList.toggle("hidden", isOllama);
  $("ollamaRow").classList.toggle("hidden", !isOllama);
  $("cfgModel").value = state.settings?.models?.[prov] || DEFAULT_MODELS[prov] || "";
  $("cfgOllamaUrl").value = state.settings?.ollama_url || "http://localhost:11434";
  $("apiKeyLabel").textContent = state.settings?.api_keys_configured?.[prov]
    ? `${prov.toUpperCase()} API key (saved — leave blank to keep)` : `${prov.toUpperCase()} API key (required)`;
  $("cfgApiKey").value = "";
}

async function saveSettings() {
  const prov = $("cfgProvider").value;
  const model = $("cfgModel").value.trim() || DEFAULT_MODELS[prov];
  const apiKey = $("cfgApiKey").value.trim();
  const name = $("cfgUserName").value.trim();
  const payload = {
    user_name: name, provider: prov, models: { [prov]: model },
    ollama_url: $("cfgOllamaUrl").value.trim() || "http://localhost:11434",
    voice: {
      enabled: $("cfgVoiceEnabled").checked, intro_enabled: $("cfgIntroEnabled").checked,
      warp_intensity: Number($("cfgWarp").value) / 100,
    },
    stt: { engine: $("cfgSttEngine").value, language: $("cfgSttLang").value },
    autonomous: {
      enabled: $("cfgAutoEnabled").checked, fast_path: $("cfgFastPath").checked, auto_skip_ads: $("cfgSkipAds").checked,
      headless: $("cfgHeadless").checked, overlay: $("cfgOverlay").checked, approval: $("cfgApproval").value, max_steps: Number($("cfgMaxSteps").value),
    },
    wake_word: { enabled: $("cfgWakeEnabled").checked },
  };
  if (apiKey) payload.api_keys = { [prov]: apiKey };
  try {
    const wantWake = payload.wake_word.enabled;
    const data = await postJSON("/api/settings", payload);
    state.settings = data.settings;
    applySettings(state.settings);
    const wakeIsOn = state.wake !== "off" && state.wake !== "unavailable";
    if (wantWake !== wakeIsOn) await postJSON("/api/wake/toggle").catch(() => {});
    $("settingsModal").classList.add("hidden");
    appendMsg("ai", "SYSTEM", `Saved. Engine: ${prov.toUpperCase()} (${model}). Approval: ${payload.autonomous.approval}.`);
    refreshStatus();
    if (name && state.settings.voice?.intro_enabled) send({ type: "intro" });
  } catch (err) {
    $("saveNote").textContent = `Save failed: ${err.message}`;
  }
}

/* ---------- boot ---------- */

document.addEventListener("DOMContentLoaded", () => {
  connect();
  loadSettings().catch((err) => appendMsg("err", "SYSTEM ALERT", `Could not load settings: ${err.message}`));
  setWake("off");

  const input = $("textInput");
  const submit = () => { sendPrompt(input.value); input.value = ""; };
  $("sendBtn").onclick = submit;
  input.addEventListener("keydown", (e) => { if (e.key === "Enter" && !e.isComposing) submit(); });
  $("micBtn").onclick = triggerMic;
  $("btnStop").onclick = stopMission;
  $("btnShush").onclick = stopTalking;
  $("btnMic").onclick = () => toggleMic();
  $("btnVoice").onclick = () => toggleVoice();
  $("btnApprove").onclick = () => answerApproval(true);
  $("btnDeny").onclick = () => answerApproval(false);
  $("audioUnlockBtn").onclick = () => window.audioEngine.unlockAndReplay();
  $("imageModal").onclick = () => $("imageModal").classList.add("hidden");

  document.addEventListener("keydown", (e) => {
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") { e.preventDefault(); input.focus(); return; }
    if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "m") { e.preventDefault(); e.shiftKey ? toggleVoice() : toggleMic(); return; }
    if (e.key !== "Escape") return;
    if (!$("btnShush").disabled) { stopTalking(); return; }
    if (!$("imageModal").classList.contains("hidden")) $("imageModal").classList.add("hidden");
    else if (!$("settingsModal").classList.contains("hidden")) $("settingsModal").classList.add("hidden");
    else if (state.approvalId) answerApproval(false);
    else if (state.busy) stopMission();
  });

  for (const t of document.querySelectorAll(".tab")) t.onclick = () => selectTab(t.dataset.tab);
  for (const b of document.querySelectorAll("[data-cmd]")) b.onclick = () => sendPrompt(b.dataset.cmd);
  for (const b of document.querySelectorAll(".persona-switch .pill-btn")) {
    b.onclick = async () => {
      applyPersona(b.dataset.persona);
      try { await postJSON("/api/settings", { persona: b.dataset.persona }); } catch (err) { console.error(err); }
    };
  }
  $("btnIntro").onclick = () => send({ type: "intro" });
  $("btnClear").onclick = async () => {
    await postJSON("/api/clear").catch(() => {});
    $("chatLog").textContent = "";
    appendMsg("ai", "SYSTEM", "Memory wiped.");
  };

  $("btnGestures").onclick = async () => {
    try {
      const d = await postJSON("/api/gestures/toggle");
      $("btnGestures").textContent = `GESTURES: ${d.active ? "ON" : "OFF"}`;
      $("btnGestures").classList.toggle("active", d.active);
      appendMsg("ai", "GESTURE ENGINE", d.message);
    } catch (err) { appendMsg("err", "GESTURE ENGINE", err.message); }
  };
  $("wakeBadge").onclick = async () => {
    try { const d = await postJSON("/api/wake/toggle"); appendMsg("ai", "WAKE WORD", d.message); } catch (err) { appendMsg("err", "WAKE WORD", err.message); }
  };

  const modal = $("settingsModal");
  $("btnSettings").onclick = async () => { $("saveNote").textContent = ""; await loadSettings(); modal.classList.remove("hidden"); };
  $("closeSettings").onclick = $("cancelSettings").onclick = () => modal.classList.add("hidden");
  $("cfgProvider").onchange = (e) => syncProviderFields(e.target.value);
  $("cfgWarp").oninput = (e) => { $("warpValLabel").textContent = `${e.target.value}%`; };
  $("cfgMaxSteps").oninput = (e) => { $("maxStepsLabel").textContent = e.target.value; };
  $("saveSettingsBtn").onclick = saveSettings;
});
