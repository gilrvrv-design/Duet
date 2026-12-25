// This device's own microphone, for the Microphone page.
// This device's microphone, as the browser gives it untouched (what cleans up speech would
// take the speaker's sound out, and cut a piano's long notes), sent to the Hub in frames
// (duet.studio.api.routes.live, _hear_sound): when the first sample was heard, then 16-bit
// samples at the Hub's rate, once the Hub listens.
const FRAME = 512;
const TAKE_SOUND = `registerProcessor("take", class extends AudioWorkletProcessor {
  constructor() { super(); this.at = 0; this.last = 0; this.frame = []; }
  process([[heard]]) {
    if (!heard) return true;
    const step = sampleRate / ${KEYS.rate};
    for (; this.at < heard.length; this.at += step) {  // between two samples, on the line
      const i = Math.floor(this.at), before = i ? heard[i - 1] : this.last;
      const x = before + (heard[i] - before) * (this.at - i);
      this.frame.push(Math.round(Math.max(-1, Math.min(1, x)) * 32767));
      if (this.frame.length === ${FRAME}) { this.port.postMessage(Int16Array.from(this.frame)); this.frame = []; }
    }
    this.at -= heard.length;
    this.last = heard[heard.length - 1];
    return true;
  }
});`;
const takeAdded = new WeakMap();  // per sound: "take" can be registered only once in each
async function addTake(ctx) {
  const module = URL.createObjectURL(new Blob([TAKE_SOUND], { type: "text/javascript" }));
  await ctx.audioWorklet.addModule(module);
  URL.revokeObjectURL(module);
}
async function openMicrophone() {  // -> its end
  const mic = await navigator.mediaDevices.getUserMedia({ audio: { echoCancellation: false, noiseSuppression: false, autoGainControl: false } });
  const ctx = sound.ctx;
  if (!takeAdded.has(ctx)) takeAdded.set(ctx, addTake(ctx));
  await takeAdded.get(ctx);
  const heard = ctx.createMediaStreamSource(mic), take = new AudioWorkletNode(ctx, "take", { numberOfOutputs: 0, channelCount: 1, channelCountMode: "explicit" });
  const low = Array.from({ length: 2 }, () => Object.assign(ctx.createBiquadFilter(), { type: "lowpass" }));
  for (const f of low) f.frequency.value = KEYS.rate * 0.4;  // what the Hub's rate cannot hold
  heard.connect(low[0]).connect(low[1]).connect(take);
  let begun = Infinity, taken = 0;  // when the first sample was heard, by the soonest frame
  take.port.onmessage = ({ data }) => {
    begun = Math.min(begun, performance.now() - (taken + data.length) / KEYS.rate * 1000);
    const at_ms = begun + taken / KEYS.rate * 1000 - zero;
    taken += data.length;
    if (!tellHub || at_ms < 0) return;
    const frame = new Uint8Array(8 + data.byteLength);
    new DataView(frame.buffer).setFloat64(0, at_ms, true);
    frame.set(new Uint8Array(data.buffer), 8);
    tellHub.send(frame);
  };
  return () => { heard.disconnect(); take.port.close(); for (const t of mic.getTracks()) t.stop(); };
}
const canHear = Boolean(navigator.mediaDevices?.getUserMedia);  // over https, or on the Hub's own machine
let closeMicrophone = null;
function closed() { closeMicrophone?.(); closeMicrophone = null; }
