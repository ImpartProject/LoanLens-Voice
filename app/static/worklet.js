// Captures mic audio, downsamples to 16 kHz mono PCM16 and posts ~40 ms chunks (+ RMS level) to the main thread.
class PcmCapture extends AudioWorkletProcessor {
  constructor() { super(); this.ratio = sampleRate / 16000; this.pos = 0; this.buf = []; this.sumSq = 0; this.n = 0; }
  process(inputs) {
    const ch = inputs[0] && inputs[0][0];
    if (!ch) return true;
    for (let i = 0; i < ch.length; i++) { this.sumSq += ch[i] * ch[i]; this.n++; }
    while (this.pos < ch.length) {
      const i0 = Math.floor(this.pos), i1 = Math.min(i0 + 1, ch.length - 1), f = this.pos - i0;
      this.buf.push(ch[i0] * (1 - f) + ch[i1] * f);
      this.pos += this.ratio;
    }
    this.pos -= ch.length;
    if (this.buf.length >= 640) {
      const out = new Int16Array(this.buf.length);
      for (let i = 0; i < out.length; i++) { const s = Math.max(-1, Math.min(1, this.buf[i])); out[i] = s < 0 ? s * 0x8000 : s * 0x7fff; }
      this.port.postMessage({ pcm: out.buffer, rms: Math.sqrt(this.sumSq / Math.max(1, this.n)) }, [out.buffer]);
      this.buf = []; this.sumSq = 0; this.n = 0;
    }
    return true;
  }
}
registerProcessor("pcm-capture", PcmCapture);
