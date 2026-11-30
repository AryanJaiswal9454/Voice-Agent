// Voice gate. Looks at the loudness of each 40 ms of microphone sound and decides whether it is the person speaking or just
// background noise. Noise is sent as silence, so Gemini can tell quickly when the person has finished; this removes most waiting
// caused by fans, traffic and room noise. No React here, so it can be tested on its own.
export class VoiceGate {
  constructor() { this.floor = 0.01; this.hang = 0; this.run = 0; this.speaking = false; this.voiced = 0; }
  // rms: loudness of one chunk (0..1), dt: its length in seconds. Returns { open, loud, speechStart, speechEnd }.
  update(rms, dt = 0.04) {
    this.floor = rms < this.floor ? rms : this.floor + (rms - this.floor) * 0.002;   // quietest level seen lately = the room's noise
    const thr = Math.max(0.006, Math.min(this.floor * 3, 0.06));
    const loud = rms > thr;
    if (loud) { this.hang = 0.5; this.run += dt; this.voiced += dt; } else { this.hang -= dt; this.run = 0; if (!this.speaking) this.voiced = 0; }   // keep passing sound for 0.5 s so pauses and word endings survive
    let speechStart = false;
    if (!this.speaking && this.run >= 0.12) { this.speaking = true; speechStart = true; }
    let speechEnd = false;
    if (this.speaking && this.hang <= 0) { this.speaking = false; speechEnd = this.voiced >= 0.4; this.voiced = 0; }   // a real sentence (0.4 s or more of voice) just ended, not a click
    return { open: this.hang > 0, loud, speechStart, speechEnd };
  }
}
