class UltronAudioEngine {
  constructor() {
    this.ctx = null; this.analyser = null; this.dataArray = null;
    this.currentSource = null; this.isPlaying = false; this.warpIntensity = 0.65;
    this.amplitude = 0; this.pendingReplay = null;
  }
  async _ensureContext() {
    if (!this.ctx) {
      const AC = window.AudioContext || window.webkitAudioContext;
      this.ctx = new AC(); this.analyser = this.ctx.createAnalyser();
      this.analyser.fftSize = 256; this.dataArray = new Uint8Array(this.analyser.frequencyBinCount);
    }
    if (this.ctx.state === "suspended") { try { await this.ctx.resume(); } catch (_) {} }
    return this.ctx.state === "running";
  }
  _makeDistortionCurve(amount) {
    const k = amount * 18, samples = 44100, curve = new Float32Array(samples), deg = Math.PI / 180;
    for (let i = 0; i < samples; i++) { const x = (i * 2) / samples - 1; curve[i] = ((3 + k) * x * 20 * deg) / (Math.PI + k * Math.abs(x)); }
    return curve;
  }
  stop() {
    if (this.currentSource) { try { this.currentSource.stop(); } catch (_) {} this.currentSource = null; }
    if (window.speechSynthesis) { try { window.speechSynthesis.cancel(); } catch (_) {} }
    this.isPlaying = false; this.amplitude = 0;
  }
  speakBrowserFallback(text, persona = "ultron", onEnded = null) {
    if (!window.speechSynthesis || !text) { if (onEnded) onEnded(); return; }
    window.speechSynthesis.cancel();
    const utter = new SpeechSynthesisUtterance(text);
    utter.lang = persona === "jarvis" ? "en-GB" : "en-US";
    utter.pitch = persona === "jarvis" ? 0.95 : 0.72;
    utter.rate = persona === "jarvis" ? 1.02 : 0.94;
    this.isPlaying = true;
    const simTimer = setInterval(() => {
      if (!this.isPlaying) { clearInterval(simTimer); return; }
      this.amplitude = 0.25 + Math.random() * 0.55;
    }, 90);
    utter.onend = utter.onerror = () => { clearInterval(simTimer); this.isPlaying = false; this.amplitude = 0; if (onEnded) onEnded(); };
    window.speechSynthesis.speak(utter);
  }
  async playResponse(b64, fallbackText, persona = "ultron", onEnded = null) {
    this.stop();
    if (!b64) { this.speakBrowserFallback(fallbackText, persona, onEnded); return; }
    const running = await this._ensureContext();
    if (!running) {
      this.pendingReplay = { b64, fallbackText, persona, onEnded };
      const btn = document.getElementById("audioUnlockBtn");
      if (btn) btn.classList.remove("hidden");
      return;
    }
    try {
      const binary = atob(b64), bytes = new Uint8Array(binary.length);
      for (let i = 0; i < binary.length; i++) bytes[i] = binary.charCodeAt(i);
      const audioBuffer = await this.ctx.decodeAudioData(bytes.buffer.slice(0));
      const source = this.ctx.createBufferSource(); source.buffer = audioBuffer;
      const masterGain = this.ctx.createGain(); masterGain.gain.value = 1.05;
      if (persona === "ultron" && this.warpIntensity > 0.05) {
        const w = this.warpIntensity; source.playbackRate.value = 1.0 - (0.045 * w);
        const lowShelf = this.ctx.createBiquadFilter(); lowShelf.type = "lowshelf"; lowShelf.frequency.value = 180; lowShelf.gain.value = 6.5 * w;
        const midPeak = this.ctx.createBiquadFilter(); midPeak.type = "peaking"; midPeak.frequency.value = 1450; midPeak.Q.value = 2.8; midPeak.gain.value = 4.5 * w;
        const delay = this.ctx.createDelay(); delay.delayTime.value = 0.0072;
        const feedback = this.ctx.createGain(); feedback.gain.value = 0.36 * w;
        const wetGain = this.ctx.createGain(); wetGain.gain.value = 0.34 * w;
        const shaper = this.ctx.createWaveShaper(); shaper.curve = this._makeDistortionCurve(w); shaper.oversample = "2x";
        source.connect(lowShelf); lowShelf.connect(midPeak); midPeak.connect(shaper);
        shaper.connect(masterGain); shaper.connect(delay); delay.connect(feedback); feedback.connect(delay); delay.connect(wetGain); wetGain.connect(masterGain);
      } else {
        const presence = this.ctx.createBiquadFilter(); presence.type = "peaking"; presence.frequency.value = 2800; presence.gain.value = 2.5;
        source.connect(presence); presence.connect(masterGain);
      }
      masterGain.connect(this.analyser); this.analyser.connect(this.ctx.destination);
      this.currentSource = source; this.isPlaying = true;
      source.onended = () => { this.isPlaying = false; this.amplitude = 0; if (onEnded) onEnded(); };
      source.start(0);
    } catch (err) { this.speakBrowserFallback(fallbackText, persona, onEnded); }
  }
  async unlockAndReplay() {
    const btn = document.getElementById("audioUnlockBtn"); if (btn) btn.classList.add("hidden");
    await this._ensureContext();
    if (this.pendingReplay) { const p = this.pendingReplay; this.pendingReplay = null; await this.playResponse(p.b64, p.fallbackText, p.persona, p.onEnded); }
  }
  sampleAmplitude() {
    if (!this.isPlaying) { this.amplitude *= 0.82; return this.amplitude; }
    if (!this.analyser || !this.currentSource) return this.amplitude;
    this.analyser.getByteTimeDomainData(this.dataArray);
    let sum = 0; for (let i = 0; i < this.dataArray.length; i++) { const v = (this.dataArray[i] - 128) / 128; sum += v * v; }
    const boosted = Math.min(1.0, Math.sqrt(sum / this.dataArray.length) * 3.8);
    this.amplitude = this.amplitude * 0.45 + boosted * 0.55;
    return this.amplitude;
  }
  drawWaveform(canvas, color) {
    if (!canvas) return;
    const ctx2d = canvas.getContext("2d"), w = canvas.width, h = canvas.height;
    ctx2d.clearRect(0, 0, w, h); ctx2d.strokeStyle = color; ctx2d.lineWidth = 2; ctx2d.beginPath();
    if (this.isPlaying && this.analyser && this.currentSource) {
      this.analyser.getByteTimeDomainData(this.dataArray);
      const slice = w / this.dataArray.length; let x = 0;
      for (let i = 0; i < this.dataArray.length; i++) { const y = (this.dataArray[i] / 128.0) * (h / 2); i === 0 ? ctx2d.moveTo(x, y) : ctx2d.lineTo(x, y); x += slice; }
    } else {
      const t = performance.now() * 0.004, amp = this.isPlaying ? 18 : 3;
      for (let x = 0; x < w; x += 4) { const y = h / 2 + Math.sin(x * 0.06 + t) * amp; x === 0 ? ctx2d.moveTo(x, y) : ctx2d.lineTo(x, y); }
    }
    ctx2d.stroke();
  }
}
window.audioEngine = new UltronAudioEngine();
