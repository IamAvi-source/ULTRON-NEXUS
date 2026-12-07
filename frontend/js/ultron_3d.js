class Ultron3DHUD {
  constructor(containerId) {
    this.container = document.getElementById(containerId);
    this.persona = "ultron"; this.mood = "NEUTRAL"; this.state = "IDLE"; this.clock = new THREE.Clock();
    this.scene = new THREE.Scene();
    this.camera = new THREE.PerspectiveCamera(42, this.container.clientWidth / this.container.clientHeight, 0.1, 100);
    this.camera.position.set(0, 0.1, 6.2);
    this.renderer = new THREE.WebGLRenderer({ antialias: true, alpha: true });
    this.renderer.setPixelRatio(Math.min(window.devicePixelRatio, 2));
    this.renderer.setSize(this.container.clientWidth, this.container.clientHeight);
    this.container.appendChild(this.renderer.domElement);
    this.scene.add(new THREE.AmbientLight(0xffffff, 0.35));
    this.keyLight = new THREE.PointLight(0xff2233, 4.5, 20); this.keyLight.position.set(3, 3, 5); this.scene.add(this.keyLight);
    const rim = new THREE.PointLight(0x88ccff, 2.2, 20); rim.position.set(-4, 2, -2); this.scene.add(rim);
    this.ultronGroup = new THREE.Group(); this.jarvisGroup = new THREE.Group(); this.ringsGroup = new THREE.Group();
    this._buildUltronHead(); this._buildJarvisCore(); this._buildHologramRings();
    this.scene.add(this.ultronGroup, this.jarvisGroup, this.ringsGroup); this.jarvisGroup.visible = false;
    window.addEventListener("resize", () => this._onResize());
    this._animate();
  }
  _buildUltronHead() {
    const titanium = new THREE.MeshStandardMaterial({ color: 0x3a3f4a, metalness: 0.88, roughness: 0.28 });
    const darkArmor = new THREE.MeshStandardMaterial({ color: 0x161920, metalness: 0.8, roughness: 0.4 });
    this.eyeMat = new THREE.MeshStandardMaterial({ color: 0xff1e2d, emissive: 0xff1122, emissiveIntensity: 3.2 });
    this.mouthCoreMat = new THREE.MeshStandardMaterial({ color: 0xff2233, emissive: 0xff1828, emissiveIntensity: 1.8 });
    const cranium = new THREE.Mesh(new THREE.IcosahedronGeometry(1.18, 2), titanium); cranium.scale.set(0.92, 1.12, 1.05); cranium.position.set(0, 0.35, 0); this.ultronGroup.add(cranium);
    const crest = new THREE.Mesh(new THREE.BoxGeometry(0.32, 1.05, 0.45), darkArmor); crest.position.set(0, 0.92, 0.82); crest.rotation.x = -0.25; this.ultronGroup.add(crest);
    const leftCheek = new THREE.Mesh(new THREE.BoxGeometry(0.62, 0.52, 0.55), titanium); leftCheek.position.set(-0.58, -0.08, 0.78); leftCheek.rotation.set(0.1, 0.35, -0.18); this.ultronGroup.add(leftCheek);
    const rightCheek = leftCheek.clone(); rightCheek.position.x = 0.58; rightCheek.rotation.set(0.1, -0.35, 0.18); this.ultronGroup.add(rightCheek);
    const leftFin = new THREE.Mesh(new THREE.BoxGeometry(0.14, 0.85, 0.42), titanium); leftFin.position.set(-1.12, 0.35, 0.1); leftFin.rotation.z = 0.22; this.ultronGroup.add(leftFin);
    const rightFin = leftFin.clone(); rightFin.position.x = 1.12; rightFin.rotation.z = -0.22; this.ultronGroup.add(rightFin);
    const browGeo = new THREE.BoxGeometry(0.62, 0.14, 0.32);
    this.leftBrow = new THREE.Mesh(browGeo, darkArmor); this.leftBrow.position.set(-0.44, 0.46, 0.98); this.ultronGroup.add(this.leftBrow);
    this.rightBrow = new THREE.Mesh(browGeo, darkArmor); this.rightBrow.position.set(0.44, 0.46, 0.98); this.ultronGroup.add(this.rightBrow);
    const eyeGeo = new THREE.BoxGeometry(0.44, 0.13, 0.12);
    this.leftEye = new THREE.Mesh(eyeGeo, this.eyeMat); this.leftEye.position.set(-0.42, 0.26, 1.02); this.leftEye.rotation.z = -0.14; this.ultronGroup.add(this.leftEye);
    this.rightEye = new THREE.Mesh(eyeGeo, this.eyeMat); this.rightEye.position.set(0.42, 0.26, 1.02); this.rightEye.rotation.z = 0.14; this.ultronGroup.add(this.rightEye);
    this.mouthCore = new THREE.Mesh(new THREE.BoxGeometry(0.76, 0.32, 0.35), this.mouthCoreMat); this.mouthCore.position.set(0, -0.45, 0.78); this.ultronGroup.add(this.mouthCore);
    this.jawPivot = new THREE.Group(); this.jawPivot.position.set(0, -0.35, 0.25);
    const jawMain = new THREE.Mesh(new THREE.BoxGeometry(0.88, 0.42, 0.85), titanium); jawMain.position.set(0, -0.32, 0.56); this.jawPivot.add(jawMain);
    const chinPlate = new THREE.Mesh(new THREE.BoxGeometry(0.46, 0.26, 0.35), darkArmor); chinPlate.position.set(0, -0.44, 0.92); this.jawPivot.add(chinPlate);
    for (let i = -2; i <= 2; i++) { const bar = new THREE.Mesh(new THREE.BoxGeometry(0.06, 0.22, 0.08), darkArmor); bar.position.set(i * 0.15, -0.12, 0.96); this.jawPivot.add(bar); }
    this.ultronGroup.add(this.jawPivot);
    this.ultronWire = new THREE.Mesh(new THREE.IcosahedronGeometry(1.58, 1), new THREE.MeshBasicMaterial({ color: 0xff2233, wireframe: true, transparent: true, opacity: 0.12 }));
    this.ultronGroup.add(this.ultronWire);
  }
  _buildJarvisCore() {
    this.jarvisCoreMat = new THREE.MeshStandardMaterial({ color: 0x00d8ff, emissive: 0x00b8ff, emissiveIntensity: 2.2, wireframe: true });
    this.jarvisInner = new THREE.Mesh(new THREE.IcosahedronGeometry(0.95, 3), this.jarvisCoreMat);
    this.jarvisShell = new THREE.Mesh(new THREE.IcosahedronGeometry(1.42, 1), new THREE.MeshBasicMaterial({ color: 0x00d8ff, wireframe: true, transparent: true, opacity: 0.32 }));
    this.jarvisGroup.add(this.jarvisInner, this.jarvisShell);
  }
  _buildHologramRings() {
    this.ringMat = new THREE.MeshBasicMaterial({ color: 0xff2233, transparent: true, opacity: 0.35, side: THREE.DoubleSide });
    this.ring1 = new THREE.Mesh(new THREE.RingGeometry(2.05, 2.1, 64), this.ringMat);
    this.ring2 = new THREE.Mesh(new THREE.RingGeometry(2.38, 2.41, 64), this.ringMat); this.ring2.rotation.x = Math.PI / 3;
    this.ring3 = new THREE.Mesh(new THREE.RingGeometry(2.65, 2.67, 48), this.ringMat); this.ring3.rotation.y = Math.PI / 4;
    this.ringsGroup.add(this.ring1, this.ring2, this.ring3);
  }
  setPersona(persona) {
    this.persona = persona; const isJarvis = persona === "jarvis";
    this.ultronGroup.visible = !isJarvis; this.jarvisGroup.visible = isJarvis;
    const hex = isJarvis ? 0x00d8ff : 0xff2233; this.ringMat.color.setHex(hex); this.keyLight.color.setHex(hex);
  }
  setMood(mood) { this.mood = (mood || "NEUTRAL").toUpperCase(); }
  setState(state) { this.state = state; }
  _onResize() {
    if (!this.container) return;
    this.camera.aspect = this.container.clientWidth / this.container.clientHeight;
    this.camera.updateProjectionMatrix(); this.renderer.setSize(this.container.clientWidth, this.container.clientHeight);
  }
  _animate() {
    requestAnimationFrame(() => this._animate());
    const t = this.clock.getElapsedTime();
    const amp = window.audioEngine ? window.audioEngine.sampleAmplitude() : 0;
    const spinBoost = this.state === "THINKING" ? 3.2 : (1.0 + amp * 2.5);
    this.ring1.rotation.z += 0.004 * spinBoost; this.ring2.rotation.z -= 0.006 * spinBoost; this.ring3.rotation.x += 0.005 * spinBoost;
    if (this.persona === "ultron") {
      let targetRotY = Math.sin(t * 0.7) * 0.16, targetRotX = Math.sin(t * 0.45) * 0.06, targetRotZ = 0;
      let lBrowZ = -0.14, rBrowZ = 0.14, lBrowY = 0.46, rBrowY = 0.46, eyeIntensity = 2.8 + amp * 3.5;
      if (this.mood === "ANGRY") { lBrowZ = -0.38; rBrowZ = 0.38; lBrowY = 0.38; rBrowY = 0.38; targetRotX = 0.12; eyeIntensity = 5.5 + Math.sin(t * 18) * 1.2; }
      else if (this.mood === "SARCASTIC") { lBrowZ = -0.05; rBrowZ = 0.25; lBrowY = 0.55; rBrowY = 0.42; targetRotZ = 0.11; }
      else if (this.mood === "AMUSED") { lBrowZ = 0.08; rBrowZ = -0.08; lBrowY = 0.54; rBrowY = 0.54; targetRotX = -0.06; }
      else if (this.mood === "THINKING" || this.state === "THINKING") { lBrowZ = -0.22; rBrowZ = 0.06; targetRotY = Math.sin(t * 1.6) * 0.26; targetRotX = -0.1; eyeIntensity = 1.6 + Math.abs(Math.sin(t * 6)) * 2.5; }
      this.leftBrow.rotation.z += (lBrowZ - this.leftBrow.rotation.z) * 0.12; this.rightBrow.rotation.z += (rBrowZ - this.rightBrow.rotation.z) * 0.12;
      this.leftBrow.position.y += (lBrowY - this.leftBrow.position.y) * 0.12; this.rightBrow.position.y += (rBrowY - this.rightBrow.position.y) * 0.12;
      this.jawPivot.rotation.x += (Math.min(0.42, amp * 0.48) - this.jawPivot.rotation.x) * 0.35;
      this.mouthCoreMat.emissiveIntensity = 1.2 + amp * 6.5; this.eyeMat.emissiveIntensity = eyeIntensity;
      if (amp > 0.05) targetRotX += Math.sin(t * 9) * amp * 0.08;
      this.ultronGroup.rotation.y += (targetRotY - this.ultronGroup.rotation.y) * 0.08;
      this.ultronGroup.rotation.x += (targetRotX - this.ultronGroup.rotation.x) * 0.08;
      this.ultronGroup.rotation.z += (targetRotZ - this.ultronGroup.rotation.z) * 0.08;
      this.ultronGroup.position.y = Math.sin(t * 1.3) * 0.08; this.ultronWire.rotation.y -= 0.003;
    } else {
      const s = 1.0 + amp * 0.32 + Math.sin(t * 2.5) * 0.03;
      this.jarvisInner.scale.set(s, s, s); this.jarvisInner.rotation.y += 0.008 * spinBoost; this.jarvisInner.rotation.x += 0.005;
      this.jarvisShell.rotation.y -= 0.005 * spinBoost; this.jarvisCoreMat.emissiveIntensity = 1.8 + amp * 4.5;
    }
    this.renderer.render(this.scene, this.camera);
    if (window.audioEngine) window.audioEngine.drawWaveform(document.getElementById("waveCanvas"), this.persona === "jarvis" ? "#00d8ff" : "#ff2233");
  }
}
window.addEventListener("DOMContentLoaded", () => { if (typeof THREE !== "undefined") window.hud3d = new Ultron3DHUD("threeContainer"); });
