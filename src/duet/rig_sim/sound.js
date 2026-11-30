// The rig's sound, synthesised like a MIDI player: a struck bottle rings at its pitch
// (voice "bottle"), and the piano plays its notes (voice "piano"). The browser lets a
// page make sound only after a tap, so a button calls start() first. Shared by the
// pages that show the rig (duet.rig_sim.view.sound_js).
const sound = {
  on: true, ctx: null,
  start() {
    if (!this.ctx) this.ctx = new (window.AudioContext || window.webkitAudioContext)();
    if (this.ctx.state === "suspended") this.ctx.resume();
  },
  note(midi, voice, decay_s) {
    if (!this.on || !this.ctx || this.ctx.state !== "running") return;
    const ctx = this.ctx, now = ctx.currentTime, hz = 440 * 2 ** ((midi - 69) / 12);
    const out = ctx.createGain();
    out.gain.setValueAtTime(0.0001, now);
    out.gain.exponentialRampToValueAtTime(voice === "bottle" ? 0.25 : 0.18, now + 0.005);
    out.gain.exponentialRampToValueAtTime(0.0001, now + decay_s);
    out.connect(ctx.destination);
    const partials = voice === "bottle" ? [[1, 1], [2.76, 0.25]] : [[1, 1], [2, 0.35], [3, 0.12]];
    for (const [ratio, level] of partials) {
      const osc = ctx.createOscillator(), g = ctx.createGain();
      osc.type = voice === "bottle" ? "sine" : "triangle";
      osc.frequency.value = hz * ratio;
      g.gain.value = level;
      osc.connect(g).connect(out);
      osc.start(now);
      osc.stop(now + decay_s + 0.05);
    }
  },
};
