class EnglishLockedSTT {
  constructor() { this.engine = "browser"; this.language = "en-US"; this.isListening = false; this.recognition = null; this.mediaRecorder = null; this.audioChunks = []; }
  configure(engine, language) { this.engine = engine || "browser"; this.language = language || "en-US"; }
  start(onTranscript, onStatus) {
    if (this.isListening) { this.stop(); return; }
    this.engine === "groq" ? this._startGroqRecorder(onTranscript, onStatus) : this._startBrowserSTT(onTranscript, onStatus);
  }
  stop() {
    this.isListening = false;
    if (this.recognition) { try { this.recognition.stop(); } catch (_) {} }
    if (this.mediaRecorder && this.mediaRecorder.state !== "inactive") { try { this.mediaRecorder.stop(); } catch (_) {} }
  }
  _startBrowserSTT(onTranscript, onStatus) {
    const SR = window.SpeechRecognition || window.webkitSpeechRecognition;
    if (!SR) { onStatus("Browser Speech API unavailable — use Wake Word or type below."); return; }
    const rec = new SR(); rec.lang = this.language; rec.interimResults = false; rec.maxAlternatives = 1; rec.continuous = false;
    rec.onstart = () => { this.isListening = true; onStatus(`LISTENING (${this.language.toUpperCase()})...`); };
    rec.onresult = (e) => { const t = e.results[0][0].transcript.trim(); if (t) onTranscript(t); };
    rec.onerror = (e) => { this.isListening = false; onStatus(`MIC ERROR: ${e.error}`); };
    rec.onend = () => { this.isListening = false; onStatus(`WAKE WORD: ALWAYS ON (${this.language.toUpperCase()})`); };
    this.recognition = rec; rec.start();
  }
  async _startGroqRecorder(onTranscript, onStatus) {
    try {
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true });
      this.audioChunks = []; this.mediaRecorder = new MediaRecorder(stream);
      this.mediaRecorder.ondataavailable = (e) => this.audioChunks.push(e.data);
      this.mediaRecorder.onstop = async () => {
        stream.getTracks().forEach((t) => t.stop()); this.isListening = false;
        onStatus("TRANSCRIBING VIA GROQ WHISPER (EN)...");
        const form = new FormData(); form.append("audio", new Blob(this.audioChunks, { type: "audio/webm" }), "voice.webm");
        const res = await fetch("/api/stt/groq", { method: "POST", body: form });
        const data = await res.json();
        data.text ? (onStatus("WAKE WORD: ALWAYS ON"), onTranscript(data.text)) : onStatus(`WHISPER ERR: ${data.error || "Unknown"}`);
      };
      this.isListening = true; this.mediaRecorder.start(); onStatus("RECORDING (CLICK MIC AGAIN TO SEND)...");
    } catch (_) { this.isListening = false; onStatus("MICROPHONE BLOCKED"); }
  }
}
window.sttEngine = new EnglishLockedSTT();
