// the stage -----------------------------------------------------------------------------
// The rig (its bottles, its carriage on its rail) and the piano (its LED strip, its keys),
// drawn as the rig's hardware reports what it did, and the piano played on the page.
let stage = null;  // the rig and the piano, as the site describes them (GET /v1/live/rig)
const SHOWN_KEYS = [60, 84];  // the piano keys shown for a song with no piano part: C4 to C6
let [lo, hi] = SHOWN_KEYS;  // the piano keys shown
let leds = [], youDown = new Map(), botDown = new Map(), rings = [];  // pitch -> its release
const pianistDown = new Set();  // the release of each key the virtual pianist holds
let carriage = { at: 0, move: null, moves: 0 };  // move: {from, to, speed, accel, t0}; how many it has made
let shelf = [];  // the rig's bottles along its rail (shelved)
// The stage is drawn when something on it may have changed (wake), then each frame while
// it moves (play.html's frame and busy).
let drawing = 0;  // the frame asked for, if any
function wake() { drawing ||= requestAnimationFrame(frame); }

// a move of the carriage (from, to, speed, accel: in steps), a trapezoid as its stepper
// driver moves it: its distance, direction, top speed, the time to reach it, and in all (s)
function travel(m) {
  const d = Math.abs(m.to - m.from), dir = Math.sign(m.to - m.from);
  if (d === 0) return { d, dir, peak: 0, ramp: 0, total: 0 };
  const peak = Math.min(m.speed, Math.sqrt(d * m.accel)), ramp = peak / m.accel;
  return { d, dir, peak, ramp, total: 2 * ramp + Math.max(0, d - peak * ramp) / peak };
}
// the carriage, moving as the rig said
function carriageNow(now) {
  const m = carriage.move;
  if (!m) return carriage.at;
  const { d, dir, peak, ramp, total } = travel(m);
  if (!total) return m.to;
  const t = Math.min((now - m.t0) / 1000, total);
  const up = Math.min(t, ramp), down = Math.max(0, t - (total - ramp));
  const gone = 0.5 * m.accel * up * up + peak * Math.max(0, t - ramp - down) + peak * down - 0.5 * m.accel * down * down;
  return m.from + dir * Math.min(d, gone);
}
// how fast the carriage gathers speed now (steps/s², along the rail): its driver's
// acceleration while it speeds up, the same backward while it slows, none at its top speed
function carriageAccel(now) {
  const m = carriage.move;
  if (!m) return 0;
  const { dir, ramp, total } = travel(m), t = (now - m.t0) / 1000;
  return t < 0 || t >= total ? 0 : t < ramp ? dir * m.accel : t > total - ramp ? -dir * m.accel : 0;
}
const moving = (now) => carriage.move !== null && now < carriage.move.t0 + travel(carriage.move).total * 1000;
const ringing = (now) => rings.some((r) => now < r.t0 + stage.rig.decay_us / 1000);
// the bottles along the rail, by their steps, each with how full it is: the higher, the less water
function shelved(R) {
  const byPitch = [...R.bottles].sort((a, b) => a.midi - b.midi);
  return [...R.bottles].sort((a, b) => a.steps - b.steps)
    .map((b) => ({ ...b, fill: 0.82 - 0.55 * byPitch.indexOf(b) / Math.max(1, R.bottles.length - 1) }));
}
const bottleAt = (steps) => stage.rig.bottles.reduce((a, b) => Math.abs(b.steps - steps) < Math.abs(a.steps - steps) ? b : a);

function heard(event) {  // one thing the rig's hardware did
  const now = performance.now();
  if (event.kind === "move") Object.assign(carriage, { move: { ...event, t0: now }, moves: carriage.moves + 1 });
  else if (event.kind === "stop") Object.assign(carriage, { at: event.position, move: null });
  else if (event.kind === "position") Object.assign(carriage, { at: event.steps, move: null });  // homed
  else if (event.kind === "strike") {
    const bottle = bottleAt(event.position);
    rings = rings.filter((r) => now - r.t0 < stage.rig.decay_us / 1000);  // those still ringing
    rings.push({ midi: bottle.midi, t0: now + stage.rig.latency_us / 1000 });
    setTimeout(() => sound.note(bottle.midi, "bottle", stage.rig.decay_us / 1e6), stage.rig.latency_us / 1000);
  } else if (event.kind === "led") {
    for (let i = event.first; i < event.first + event.count; i++) leds[i] = event.rgb.some((v) => v) ? event.rgb : null;
    markStrip();
  } else if (event.kind === "clear") { leds = []; markStrip(); }
  else if (event.kind === "midi") {
    const [status, pitch, vel] = event.bytes, kind = status & 0xf0;
    if (kind === 0x90 && vel > 0) { botDown.get(pitch)?.(); botDown.set(pitch, piano.press(pitch, vel)); }
    else if (kind === 0x80 || kind === 0x90) { botDown.get(pitch)?.(); botDown.delete(pitch); }
    else if (kind === 0xb0) { for (const release of botDown.values()) release(); botDown.clear(); }
  }
  wake();
}

function sounded({ pitch, dur_ms }) {  // a key the virtual pianist played, held as long as the Hub says
  const lift = piano.press(pitch);
  pianistDown.add(lift);
  setTimeout(() => { if (pianistDown.delete(lift)) lift(); }, dur_ms);
}
function liftPianist() {  // the virtual pianist's keys still down, up
  for (const lift of pianistDown) lift();
  pianistDown.clear();
}
function resetStage() {  // a new practice: no lights, and no notes left sounding by the last
  leds = [];
  litToPlay = new Map();
  markStrip();
  for (const release of botDown.values()) release();
  botDown.clear();
  liftPianist();
  wake();
}

// drawing ----------------------------------------------------------------------------
const css = {};
const TOKENS = ["bot", "you", "next", "lacquer", "stage-ink", "stage-muted", "rail", "motor", "brass", "felt", "wood",
  "glass", "glass-edge", "water", "glint", "key", "key-edge", "key-black", "led-off", "strip",
  "panel", "fg", "muted", "line", "soft", "w-led", "hit", "near", "miss", "come", "played"];
function tokens() {  // each colour token, resolved: a canvas cannot read a CSS variable
  const probe = document.createElement("span");
  document.body.append(probe);
  for (const k of TOKENS) {
    probe.style.color = `var(--${k})`;
    css[k] = getComputedStyle(probe).color;
  }
  probe.remove();
}
// each canvas's size on the page: measured once, then kept by an observer, not read each frame
const sizes = new Map();
const resized = new ResizeObserver((seen) => {
  for (const e of seen) sizes.set(e.target, { width: e.borderBoxSize[0].inlineSize, height: e.borderBoxSize[0].blockSize });
  wake();
});
function marked(el, key, value) {  // a data- attribute, written only when it changes
  if (el.dataset[key] !== value) el.dataset[key] = value;
}
function measured(canvas) {
  if (!sizes.has(canvas)) { sizes.set(canvas, canvas.getBoundingClientRect()); resized.observe(canvas); }
  return sizes.get(canvas);
}
function fit(canvas) {
  const r = measured(canvas), dpr = window.devicePixelRatio || 1;
  if (canvas.width !== Math.round(r.width * dpr)) { canvas.width = Math.round(r.width * dpr); canvas.height = Math.round(r.height * dpr); }
  const ctx = canvas.getContext("2d");
  ctx.setTransform(dpr, 0, 0, dpr, 0, 0);
  return [ctx, r.width, r.height];
}

// the rig: its bottles in a row along the rail, as far along as their steps, the carriage over them
function drawRig(now) {
  const [ctx, W, H] = fit($("rig"));
  ctx.clearRect(0, 0, W, H);
  if (!stage) return;
  const R = stage.rig, bottles = shelf;
  const x0 = 70, x1 = W - 22, xOf = (s) => x0 + (x1 - x0) * Math.max(0, s) / R.travel_steps;
  const railY = 30, shelfY = H - 30;
  drawRail(ctx, x0, x1, railY, shelfY);
  const spacing = (xOf(bottles.at(-1).steps) - xOf(bottles[0].steps)) / Math.max(1, bottles.length - 1);
  const bw = Math.min(Math.max(16, spacing * 0.58), 48), bh = Math.min(shelfY - railY - 56, bw * 3.6);
  for (const b of bottles) drawBottle(ctx, b, { x: xOf(b.steps), bw, bh, shelfY, fill: b.fill, loud: loudness(b.midi, now) });
  const rest = railY + 26, reach = struck(now) ? Math.max(0, shelfY - bh - rest - 6) : 0;
  drawCarriage(ctx, xOf(carriageNow(now)), railY, rest + reach);
}
// how loud a bottle rings now, 0 to 1
const loudness = (midi, now) => Math.max(0, ...rings.filter((r) => r.midi === midi && now >= r.t0)
  .map((r) => 1 - (now - r.t0) / (stage.rig.decay_us / 1000)));
// whether the striker is down now: from its latency before the bottle sounds, a moment after
const struck = (now) => rings.some((r) => now >= r.t0 - stage.rig.latency_us / 1000 && now < r.t0 + 60);
function drawRail(ctx, x0, x1, railY, shelfY) {  // the stepper motor at the home end, the rail, the shelf
  ctx.fillStyle = css.motor; ctx.beginPath(); ctx.roundRect(14, railY - 16, 34, 32, 6); ctx.fill();
  ctx.fillStyle = css.brass; ctx.beginPath(); ctx.arc(31, railY, 4, 0, 7); ctx.fill();
  ctx.fillStyle = css.rail; ctx.beginPath(); ctx.roundRect(x0 - 14, railY - 2, x1 - x0 + 28, 4, 2); ctx.fill();
  ctx.fillStyle = css.wood; ctx.beginPath(); ctx.roundRect(x0 - 16, shelfY, x1 - x0 + 32, 6, 2); ctx.fill();
}
function bottlePath(x, bw, bh, shelfY) {  // a bottle's outline: its neck, shoulders and body
  const top = shelfY - bh, body = bh * 0.64, neck = bw * 0.34, path = new Path2D();
  path.moveTo(x - neck / 2, top); path.lineTo(x - neck / 2, shelfY - body - bh * 0.1);
  path.quadraticCurveTo(x - bw / 2, shelfY - body, x - bw / 2, shelfY - body + bh * 0.12);
  path.lineTo(x - bw / 2, shelfY - 3); path.quadraticCurveTo(x - bw / 2, shelfY, x - bw / 2 + 3, shelfY);
  path.lineTo(x + bw / 2 - 3, shelfY); path.quadraticCurveTo(x + bw / 2, shelfY, x + bw / 2, shelfY - 3);
  path.lineTo(x + bw / 2, shelfY - body + bh * 0.12);
  path.quadraticCurveTo(x + bw / 2, shelfY - body, x + neck / 2, shelfY - body - bh * 0.1); path.lineTo(x + neck / 2, top); path.closePath();
  return path;
}
function drawBottle(ctx, b, { x, bw, bh, shelfY, fill, loud }) {  // glass, its water, and its note's name
  const path = bottlePath(x, bw, bh, shelfY), body = bh * 0.64, ringing = loud > 0.02;
  if (ringing) {  // the glass rings: a halo of the rig's colour
    ctx.save(); ctx.shadowColor = css.bot; ctx.shadowBlur = 22 * loud; ctx.fillStyle = css.glass; ctx.fill(path); ctx.restore();
  }
  ctx.fillStyle = css.glass; ctx.fill(path);
  ctx.save(); ctx.clip(path);
  ctx.fillStyle = css.water; ctx.globalAlpha = 0.75 + 0.25 * loud;
  const surface = shelfY - body * fill;
  ctx.fillRect(x - bw, surface, bw * 2, shelfY - surface);
  ctx.globalAlpha = 0.35; ctx.fillStyle = css.glint;  // light on the water and down the glass
  ctx.fillRect(x - bw, surface, bw * 2, 1.2);
  ctx.globalAlpha = 0.22; ctx.fillRect(x - bw / 2 + bw * 0.16, shelfY - body + bh * 0.1, Math.max(2, bw * 0.12), body * 0.75);
  ctx.restore(); ctx.globalAlpha = 1;
  ctx.strokeStyle = ringing ? css.bot : css["glass-edge"]; ctx.lineWidth = 1.2 + 1.6 * loud; ctx.stroke(path);
  ctx.fillStyle = ringing ? css.bot : css["stage-muted"]; ctx.font = "600 11px system-ui, sans-serif"; ctx.textAlign = "center";
  ctx.fillText(nameOf(b.midi), x, shelfY + 21);
}
function drawCarriage(ctx, cx, railY, tipY) {  // the carriage on its rail, the solenoid's felt-tipped striker below it
  ctx.fillStyle = css.motor; ctx.beginPath(); ctx.roundRect(cx - 17, railY - 10, 34, 24, 5); ctx.fill();
  ctx.fillStyle = css.rail; ctx.fillRect(cx - 11, railY - 6, 22, 2);
  ctx.strokeStyle = css.brass; ctx.lineWidth = 2.5; ctx.lineCap = "round";
  ctx.beginPath(); ctx.moveTo(cx, railY + 14); ctx.lineTo(cx, tipY); ctx.stroke();
  ctx.fillStyle = css.felt; ctx.beginPath(); ctx.roundRect(cx - 6, tipY - 2, 12, 10, 5); ctx.fill();
}

const glow = (c) => `rgb(${c.map((v) => Math.round(70 + 185 * v / 255)).join(",")})`;  // a dim LED still shows
// a key whose LEDs are lit glows, as strongly as they are bright: that is the key to play
const strength = (c) => 0.3 + 0.5 * Math.max(...c) / 255;
const nextLit = (c) => c.every((v, i) => v === stage.piano.next_rgb[i]);  // lit as a next key
function litKey(m) {  // the colour of the first LED over piano key m lit to play, or null
  const [first, count] = stage.piano.keys[m - stage.piano.low].leds;
  for (let i = first; i < first + count; i++) if (leds[i] && !nextLit(leds[i])) return leds[i];
  return null;
}
// KeyGlow's "show next key": the pianist's notes after the ones to play now (the first
// still to come), in blue, so the hand can get there; a practice lights them on the strip
// too (show_next)
let showNext = false;
const toCome = () => score.piano.filter((n) => n.grade === "come");  // in time order
const keysAt = (notes, at) => new Set(notes.filter((n) => n.at_ms === at).map((n) => n.pitch));
function nextKeys() {
  const come = toCome(), later = come.find((n) => n.at_ms > come[0].at_ms);
  return showNext && later ? keysAt(come, later.at_ms) : new Set();
}
// Wait mode: the keys the rig waits for (MIDI pitches) while the practice's timing says it
// waits, the pianist's first notes still to come; named large over the piano, and pulsing
let awaited = new Set();
function awaitedKeys(now) {
  if (!score.practised || practice.mode !== "wait" || practice.until !== Infinity || !waitsAt(now)) return new Set();
  const come = toCome();
  return come.length ? keysAt(come, come[0].at_ms) : new Set();
}
function showAwaited(now, W) {  // named where it covers none of them; written only when they change
  const keys = awaitedKeys(now), shown = [...keys].sort((a, b) => a - b);
  if ($("piano").dataset.awaits === shown.join(" ")) return;
  awaited = keys;
  $("piano").dataset.awaits = shown.join(" ");
  $("awaits").hidden = !keys.size;
  if (!keys.size) return;
  $("awaits").innerHTML = `Waiting for <b>${shown.map(nameOf).join(" + ")}</b>`;
  const at = layout.keys.find((k) => k.m === shown[0]);  // none: a human part off the drawn piano
  $("awaits").classList.toggle("left", at !== undefined && at.x > W / 2);
}
const STILL = matchMedia("(prefers-reduced-motion: reduce)").matches;
const pulse = (now) => (STILL ? 1 : 0.55 + 0.45 * Math.sin(now / 160));  // an awaited key's glow, 0 to 1
const SHOW_NEXT = "duet.play.next-key";
function showNextKey(on) {
  showNext = on;
  $("next-toggle").setAttribute("aria-pressed", on);
  $("next-legend").hidden = !on;
  wake();
}
$("next-toggle").onclick = () => {
  showNextKey(!showNext);
  kept.set(SHOW_NEXT, showNext);
};
showNextKey(kept.get(SHOW_NEXT, false));

// The piano as drawn on a canvas W × H: where along it a place on the keyboard is (X, of
// mm from the lowest key), and each key shown with where it is, black keys first (as a
// press finds them). Laid out again only when the canvas or the keys shown change.
const STRIP_Y = 16;  // the LED strip's middle
let layout = { at: "", keys: [] };
function laidOut(W, H) {
  const at = `${W} ${H} ${lo} ${hi} ${stage.profile}`;
  if (layout.at !== at) layout = { at, ...layOut(W, H) };
  return layout;
}
function layOut(W, H) {
  const pad = 12, keyY = 32, keyH = H - keyY - 12;
  const { scale, X, keys } = keysAcross(stage.piano, lo, hi, W - pad * 2);
  return {
    pad, scale, keyY, X: (mm) => pad + X(mm),
    keys: keys.map((k) => (k.black ? { ...k, x: pad + k.x, y: keyY, h: keyH * 0.6 }
      : { ...k, x: pad + k.x + 1, y: keyY, w: k.w - 2, h: keyH })),
  };
}
function drawPiano(now) {
  const [ctx, W, H] = fit($("piano"));
  ctx.clearRect(0, 0, W, H);
  if (!stage) return;
  const next = markPiano(now, W, H), { pad, keyY, keys } = layout;
  drawStrip(ctx, W);
  for (const k of keys.filter((k) => !k.black)) fillKey(ctx, k, next, now);
  for (const k of keys.filter((k) => k.black)) fillKey(ctx, k, next, now);
  ctx.fillStyle = "rgba(0,0,0,.35)"; ctx.fillRect(pad, keyY, W - 2 * pad, 3);  // the fallboard's shadow
}
// The piano as it is now, however it is drawn: laid out on a W × H view, the keys awaited
// named, and on #piano's data- attributes the next keys, the pianist's keys held and the
// strip's lights; gives the next keys
function markPiano(now, W, H) {
  laidOut(W, H);
  const next = nextKeys();
  showAwaited(now, W);
  const nextShown = [...next].join(" ");  // the next keys, as drawn: MIDI pitches
  if ($("piano").dataset.next !== nextShown) $("piano").dataset.next = nextShown;
  const downShown = [...youDown.keys()].sort((a, b) => a - b).join(" ");  // the pianist's keys held
  if ($("piano").dataset.down !== downShown) $("piano").dataset.down = downShown;
  return next;
}
// The strip's lit LEDs as the board set them, each colour and how many show it, and how
// many times each key has been lit to play this practice: marked as each change comes,
// however long the page takes to draw it
let litToPlay = new Map(), litNow = new Set();  // MIDI pitch -> times lit; the keys lit now
function markStrip() {
  const lit = new Map();
  for (const c of leds) if (c) lit.set(`${c}`, (lit.get(`${c}`) ?? 0) + 1);
  marked($("piano"), "lit", [...lit].map(([c, n]) => `${n}x${c}`).sort().join(" "));
  if (!stage) return;
  const now = new Set(), P = stage.piano;
  for (let m = P.low; m < P.low + P.keys.length; m++) if (litKey(m)) now.add(m);
  for (const m of now) if (!litNow.has(m)) litToPlay.set(m, (litToPlay.get(m) ?? 0) + 1);
  litNow = now;
  marked($("piano"), "litToPlay", [...litToPlay].sort((a, b) => a[0] - b[0]).map(([m, k]) => `${m}:${k}`).join(" "));
}
function drawStrip(ctx, W) {  // the LED strip in its channel, over the keys
  const P = stage.piano, { pad, scale, X } = layout;
  ctx.fillStyle = css.strip; ctx.beginPath(); ctx.roundRect(pad - 4, STRIP_Y - 6, W - 2 * pad + 8, 12, 6); ctx.fill();
  const pitch = 1000 / P.leds_per_m, dot = Math.max(1.2, Math.min(2.6, pitch * scale * 0.3));
  for (let i = 0; i < P.leds; i++) {
    const x = X(P.first_led_mm + (i + 0.5) * pitch);  // the LED's centre
    if (x < pad - 2 || x > W - pad + 2) continue;
    const c = leds[i];
    if (c) { ctx.save(); ctx.shadowColor = glow(c); ctx.shadowBlur = 10; ctx.fillStyle = glow(c); ctx.beginPath(); ctx.arc(x, STRIP_Y, dot * 1.3, 0, 7); ctx.fill(); ctx.restore(); }
    else { ctx.fillStyle = css["led-off"]; ctx.beginPath(); ctx.arc(x, STRIP_Y, dot, 0, 7); ctx.fill(); }
  }
}
// How key m looks now: its colour token (held down by the pianist, played by the rig, or
// at rest; black: whether it is a black key) and what shows over it, if anything (awaited:
// pulsing, lit: as strongly as its LEDs, or the next), each a colour token and how much it
// shows, 0 to 1; and the colour token of its grade as the teacher grades it, or null
function keyLook(m, isBlack, next, now) {
  const down = youDown.has(m), bot = botDown.has(m), lit = litKey(m);
  const base = down ? "you" : bot ? "bot" : isBlack ? "key-black" : "key";
  const over = down ? null
    : awaited.has(m) ? { token: "you", amount: 0.35 + 0.65 * pulse(now), halo: true }
    : lit ? { token: "you", amount: strength(lit) }
    : next.has(m) ? { token: "next", amount: isBlack ? 0.8 : 0.6 }
    : null;
  return { down, bot, base, over, grade: keyGrade(m) };
}
function fillKey(ctx, k, next, now) {
  const { down, bot, base, over, grade } = keyLook(k.m, k.black, next, now);
  ctx.fillStyle = css[base];
  ctx.beginPath(); ctx.roundRect(k.x, k.y, k.w, k.h - (down || k.black ? 0 : 2), k.black ? [0, 0, 3, 3] : [0, 0, 5, 5]); ctx.fill();
  if (over) {
    ctx.save(); ctx.fillStyle = css[over.token]; ctx.globalAlpha = over.amount;
    if (over.halo) { ctx.shadowColor = css[over.token]; ctx.shadowBlur = 18 * pulse(now); }
    ctx.fill(); ctx.restore();
  }
  if (grade) { ctx.strokeStyle = css[grade]; ctx.lineWidth = 3; ctx.stroke(); }
  if (k.black) {
    if (!down && !bot) { ctx.fillStyle = "rgba(255,255,255,.10)"; ctx.fillRect(k.x + 2, k.y + k.h - 7, k.w - 4, 3); }  // ebony's sheen
    return;
  }
  ctx.fillStyle = css["key-edge"]; ctx.globalAlpha = down ? 0 : 0.9;  // the key's front edge
  ctx.fillRect(k.x, k.y + k.h - 4, k.w, 2); ctx.globalAlpha = 1;
  if (k.m % 12 === 0) { ctx.fillStyle = "rgba(60,50,40,.55)"; ctx.font = "500 10px system-ui, sans-serif"; ctx.textAlign = "center"; ctx.fillText(nameOf(k.m), k.x + k.w / 2, k.y + k.h - 10); }
}

// playing the piano -------------------------------------------------------------------
function press(m) {
  sound.start();
  piano.load();
  youDown.get(m)?.();
  youDown.set(m, piano.press(m));
  practice?.press(m);
  wake();
}
function release(m) { youDown.get(m)?.(); youDown.delete(m); wake(); }
// the key under a pointer, by the piano as drawn: in 3D (view3d.js), or on #piano's canvas
const keyAt = (e) => view3d.on ? view3d.keyAt(e) : keyOnCanvas(e);
const keyOnCanvas = (e) => { const r = $("piano").getBoundingClientRect(), x = e.clientX - r.left, y = e.clientY - r.top; return layout.keys.find((k) => x >= k.x && x <= k.x + k.w && y >= k.y && y <= k.y + k.h)?.m; };
const touching = new Map();
$("piano-fig").addEventListener("pointerdown", (e) => { const m = keyAt(e); if (m !== undefined) { touching.set(e.pointerId, m); press(m); } });
for (const type of ["pointerup", "pointercancel", "pointerleave"])
  $("piano-fig").addEventListener(type, (e) => { if (touching.has(e.pointerId)) { release(touching.get(e.pointerId)); touching.delete(e.pointerId); } });
