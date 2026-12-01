// The rig's sound, synthesised like a MIDI player: a struck bottle rings at its pitch
// (voice "bottle"), and the piano plays its notes (voice "piano"). Both play in one small
// room: a short reverb and a gentle compressor, the bottles to the left, the piano to the
// right (out(voice) is that place, for a page's own piano recordings). The browser lets a
// page make sound only after a tap, so a button calls start() first. Shared by the pages
// that show the rig (duet.rig_sim.view.sound_js).
const sound = {
  on: true, ctx: null, voices: null,
  start() {
    if (!this.ctx) {
      this.ctx = new (window.AudioContext || window.webkitAudioContext)();
      this.voices = this.room(this.ctx);
    }
    if (this.ctx.state === "suspended") this.ctx.resume();
  },
  room(ctx) {  // -> {bottle, piano}: where each voice plays
    const comp = ctx.createDynamicsCompressor();
    comp.threshold.value = -16;
    comp.ratio.value = 3;
    comp.connect(ctx.destination);
    const dry = ctx.createGain(), wet = ctx.createGain(), verb = ctx.createConvolver();
    dry.gain.value = 0.85;
    wet.gain.value = 0.3;
    const len = Math.round(ctx.sampleRate * 2.4), tail = ctx.createBuffer(2, len, ctx.sampleRate);
    for (let c = 0; c < 2; c++) {  // decaying noise: a small room's reflections
      const d = tail.getChannelData(c);
      for (let i = 0; i < len; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / len) ** 3;
    }
    verb.buffer = tail;
    dry.connect(comp);
    verb.connect(wet).connect(comp);
    const at = (pan) => {
      const g = ctx.createGain(), p = ctx.createStereoPanner();
      p.pan.value = pan;
      g.connect(p);
      p.connect(dry);
      p.connect(verb);
      return g;
    };
    return { bottle: at(-0.35), piano: at(0.3) };
  },
  out(voice) {
    return this.voices[voice];
  },
  note(midi, voice, decay_s) {
    if (!this.on || !this.ctx || this.ctx.state !== "running") return;
    const hz = 440 * 2 ** ((midi - 69) / 12);
    if (voice === "bottle") this.glass(hz, decay_s);
    else this.strings(hz, decay_s);
  },
  // Glass: a clear fundamental that rings on, two faint inharmonic partials, and the
  // tick of the striker.
  glass(hz, decay_s) {
    const ctx = this.ctx, now = ctx.currentTime, out = this.out("bottle");
    for (const [ratio, level, len] of [[1, 0.34, decay_s], [2.76, 0.06, 0.7], [5.4, 0.02, 0.3]]) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      osc.frequency.value = hz * ratio;
      g.gain.setValueAtTime(0.0001, now);
      g.gain.exponentialRampToValueAtTime(level, now + 0.003);
      g.gain.exponentialRampToValueAtTime(0.0001, now + len);
      osc.connect(g).connect(out);
      osc.start(now);
      osc.stop(now + len + 0.05);
    }
    this.noise(out, now, 0.025, 4000, 0.05, "bandpass");
  },
  // Piano, until its recordings have loaded: slightly stretched harmonics that fade at
  // different rates, and a soft hammer thump.
  strings(hz, decay_s) {
    const ctx = this.ctx, now = ctx.currentTime, out = this.out("piano");
    [1, 0.5, 0.28, 0.16, 0.09, 0.05].forEach((level, i) => {
      const n = i + 1, osc = ctx.createOscillator(), g = ctx.createGain(), peak = level * 0.2;
      osc.frequency.value = hz * n * (1 + 0.0003 * n * n);
      g.gain.setValueAtTime(0, now);
      g.gain.linearRampToValueAtTime(peak, now + 0.005);
      g.gain.setTargetAtTime(peak * 0.25, now + 0.005, 0.7 / Math.sqrt(n));
      g.gain.setTargetAtTime(0.0001, now + decay_s, 0.12);
      osc.connect(g).connect(out);
      osc.start(now);
      osc.stop(now + decay_s + 1);
    });
    this.noise(out, now, 0.04, 900, 0.06, "lowpass");
  },
  noise(out, t, len, hz, level, type) {  // a short filtered burst: a tick or a thump
    const ctx = this.ctx, buf = ctx.createBuffer(1, Math.round(ctx.sampleRate * len), ctx.sampleRate);
    const d = buf.getChannelData(0);
    for (let i = 0; i < d.length; i++) d[i] = (Math.random() * 2 - 1) * (1 - i / d.length);
    const src = ctx.createBufferSource(), f = ctx.createBiquadFilter(), g = ctx.createGain();
    src.buffer = buf;
    f.type = type;
    f.frequency.value = hz;
    g.gain.value = level;
    src.connect(f).connect(g).connect(out);
    src.start(t);
  },
};
