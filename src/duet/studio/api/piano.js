// the piano: the Salamander Grand Piano (Alexander Holm, CC BY 3.0), one recording every
// 3 semitones from A0, served by the Hub (/piano/<name>.mp3); a note plays the nearest,
// re-pitched, softer notes quieter and darker. Until they have loaded, the synthesized tone.
const piano = {
  samples: [], buffers: {}, loading: null,
  load() {
    if (this.loading || !sound.ctx) return;
    for (let p = 21; p <= 108; p += 3) this.samples.push(p);
    const name = (p) => ({ 0: "C", 3: "Ds", 6: "Fs", 9: "A" })[p % 12] + (Math.floor(p / 12) - 1);
    // Each on its own: one that does not load leaves its notes the synthesized tone, and says so.
    this.loading = Promise.all(this.samples.map(async (p) => {
      const file = `/piano/${name(p)}.mp3`;
      try {
        const reply = await fetch(file);
        if (!reply.ok) throw new Error(`${reply.status} ${reply.statusText}`);
        this.buffers[p] = await sound.ctx.decodeAudioData(await reply.arrayBuffer());
      } catch (error) {
        console.error(`piano: ${file} did not load, its notes play the synthesized tone`, error);
      }
    }));
  },
  press(pitch, vel = 90) {  // a key down; returns its release
    const base = this.samples.reduce((b, s) => (Math.abs(s - pitch) < Math.abs(b - pitch) ? s : b), 0);
    const buf = this.buffers[base];
    if (!sound.on || !sound.ctx || !buf) { sound.note(pitch, "piano", 0.9); return () => {}; }
    const ctx = sound.ctx, now = ctx.currentTime, v = Math.max(1, Math.min(127, vel)) / 127;
    const src = ctx.createBufferSource(), tone = ctx.createBiquadFilter(), gain = ctx.createGain();
    src.buffer = buf;
    src.playbackRate.value = 2 ** ((pitch - base) / 12);
    tone.type = "lowpass"; tone.frequency.value = 1500 + 12000 * v * v;
    gain.gain.value = 1.7 * v ** 1.5;  // measured: a piano note at velocity 90 as loud as a bottle
    src.connect(tone).connect(gain).connect(sound.out("piano"));  // in the room, to the right
    src.start(now);
    return () => {  // the damper falls on the string
      const t = ctx.currentTime;
      gain.gain.setTargetAtTime(0, t, 0.09);
      src.stop(t + 0.6);
    };
  },
};
const NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const black = (m) => [1, 3, 6, 8, 10].includes(m % 12);  // a black key's MIDI pitch
const nameOf = (m) => NAMES[m % 12] + (Math.floor(m / 12) - 1);  // a MIDI pitch's name: "C♯4"
// The piano's keys lo to hi across a width, as the site's key geometry has them (P: a
// stage's piano, GET /v1/live/rig; duet.rig_sim.view.stage): the white keys side by side,
// kw wide, each black key over them where it sits; and X, where along the width a place on
// the keyboard is (mm from the lowest key), at scale. Black keys first, as a press finds them.
function keysAcross(P, lo, hi, width) {
  const whites = [];
  for (let m = lo; m <= hi; m++) if (!black(m)) whites.push(m);
  const kw = width / whites.length, scale = kw / P.white_key_mm;
  let below = 0;  // the white keys under lo
  for (let m = P.low; m < lo; m++) if (!black(m)) below++;
  const X = (mm) => (mm - below * P.white_key_mm) * scale;
  const keys = whites.map((m, i) => ({ m, x: i * kw, w: kw, black: false }));
  for (let m = lo; m <= hi; m++) {
    if (!black(m)) continue;
    const [a, b] = P.keys[m - P.low].mm, w = P.black_key_mm * scale;
    keys.unshift({ m, x: X((a + b) / 2) - w / 2, w, black: true });
  }
  return { kw, scale, X, keys };
}
function midiOf(name) {  // a pitch's name as a MIDI number: "C4", "F#3", "Bb2"
  const m = /^([A-G])([#b♯♭]?)(-?\d)$/.exec(name);
  const base = { C: 0, D: 2, E: 4, F: 5, G: 7, A: 9, B: 11 }[m[1]];
  return 12 * (+m[3] + 1) + base + ({ "#": 1, "♯": 1, b: -1, "♭": -1 }[m[2]] || 0);
}
