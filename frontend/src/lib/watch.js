// Screen watcher. Sahayak should notice when the person has done a step on their shared screen and move on by herself.
// A tiny colour copy of the screen is compared every half second; when the screen has changed AND has stopped changing,
// and nobody is talking, Sahayak is shown the new picture and asked to continue. Pure logic, no React, so it can be tested.

export class ChangeDetector {
  // stride 4 = RGBA pixels (all three colours are compared, so two colours of equal brightness still count as a change); 1 = one value per pixel
  constructor(minPixels = 12, delta = 28, stride = 4) { this.minPixels = minPixels; this.delta = delta; this.stride = stride; this.prev = null; }
  // px: the downscaled screen. Returns how many pixels differ clearly from the previous sample.
  diff(px) {
    if (!this.prev || this.prev.length !== px.length) { this.prev = px; return 0; }
    const ch = Math.min(3, this.stride);
    let n = 0;
    for (let i = 0; i < px.length; i += this.stride) {
      let m = 0;
      for (let k = 0; k < ch; k++) { const d = Math.abs(px[i + k] - this.prev[i + k]); if (d > m) m = d; }
      if (m > this.delta) n++;
    }
    this.prev = px;
    return n;
  }
  changed(px) { return this.diff(px) >= this.minPixels; }
}

export class WatchPolicy {
  constructor({ settleMs = 1200, minGapMs = 7000, maxPerMinute = 6 } = {}) {
    Object.assign(this, { settleMs, minGapMs, maxPerMinute }); this.dirty = false; this.changedAt = 0; this.last = -Infinity; this.times = [];
  }
  onChange(now) { this.dirty = true; this.changedAt = now; }
  // true when a screen update should be sent right now. While someone is talking the change is kept and sent afterwards.
  tick(now, { busy = false } = {}) {
    if (!this.dirty || busy) return false;
    if (now - this.changedAt < this.settleMs) return false;   // wait until the screen has stopped changing
    if (now - this.last < this.minGapMs) return false;        // never chatter
    this.times = this.times.filter((t) => now - t < 60000);
    if (this.times.length >= this.maxPerMinute) return false;
    this.dirty = false; this.last = now; this.times.push(now);
    return true;
  }
}
