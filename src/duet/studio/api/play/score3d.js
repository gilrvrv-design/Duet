// the score in 3D -------------------------------------------------------------------------
// The score as the flat one lays it out (score.js: scoreView, sectionsAcross, barsAcross,
// scoreWords, noteBox, noteLook), in solids: the count-in bar and each section's pill over
// its bars, two glass tracks, one for each lane, the line between them, its notes as bars on
// them in the same colours (the pianist's in their grades), the bar lines and their beats,
// the playhead with its pointer, and the same words in the same places, everything but the
// lanes' names cut off at the gutter. As in the design concept, a note swells and glows as
// it sounds, and the playhead pulses with light, throwing sparks, in the colour of a bottle
// struck or of the pianist's note graded hit, early or late (none for a miss). Its units are
// the flat score's pixels, so it scrolls as that one does; seen from a little below and to
// the left. Still for reduced motion: no sparks, no swelling, no pulse.
const SPARKS = 400;  // the sparks there can be at once
function scoreSolids() {
  const P = score.planned, scene = new THREE.Scene(), most = Math.max(1, score.notes.length), bars = P.bars + 1;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x202030, 0.9));
  const key = new THREE.DirectionalLight(0xffffff, 0.8);
  key.position.set(-200, 300, 600);
  const glow = new THREE.PointLight(0xffffff, 0, 260, 2);  // the playhead's pulse of light
  scene.add(key, glow);
  const box = () => new THREE.BoxGeometry(1, 1, 1);
  const glassy = (token) => new THREE.MeshPhysicalMaterial({ color: tone(token), roughness: 0.25, metalness: 0.2, clearcoat: 1, transparent: true, opacity: 0.85 });
  const tracks = ["soft", "line"].map((token) => new THREE.Mesh(box(), glassy(token)));
  const divide = new THREE.Mesh(box(), new THREE.MeshBasicMaterial({ color: tone("line") }));
  const notes = new THREE.InstancedMesh(box(), (new THREE.MeshStandardMaterial({ roughness: 0.35 })), most);
  notes.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  const lines = new THREE.InstancedMesh(box(), (new THREE.MeshBasicMaterial({ color: tone("line") })), bars);
  const beats = new THREE.InstancedMesh(box(), (new THREE.MeshBasicMaterial({ color: tone("line"), transparent: true, opacity: 0.4 })), Math.max(1, P.bars * (P.beats_per_bar - 1)));
  const head = new THREE.Mesh(box(), (new THREE.MeshBasicMaterial()));
  const tip = new THREE.Mesh(new THREE.ConeGeometry(PLAYHEAD_TIP - 1, PLAYHEAD_TIP, 3), head.material);  // pointing down at the band
  tip.rotation.z = Math.PI;
  const shade = (token, amount) => new THREE.Mesh(box(), (new THREE.MeshBasicMaterial({ color: tone(token), transparent: true, opacity: amount, depthWrite: false })));
  const { sections } = sectionsAcross({ X: (ms) => ms }, P);
  const counting = shade("line", 0.45), pills = sections.map(({ token, amount }) => shade(token, amount));
  const sparks = {
    at: new Float32Array(SPARKS * 3), colours: new Float32Array(SPARKS * 3), speed: new Float32Array(SPARKS * 3),
    life: new Float32Array(SPARKS), colour: new Float32Array(SPARKS * 3), next: 0, bursts: {},
  };
  const dots = new THREE.BufferGeometry();
  dots.setAttribute("position", new THREE.BufferAttribute(sparks.at, 3));
  dots.setAttribute("color", new THREE.BufferAttribute(sparks.colours, 3));
  const points = new THREE.Points(dots, (new THREE.PointsMaterial({ size: 3, vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending })));
  scene.add(...tracks, divide, counting, ...pills, notes, lines, beats, head, tip, points);
  return { scene, glow, tracks, divide, counting, pills, notes, lines, beats, head, tip, words: new Map(), sparks, dots, pulse: { amount: 0, token: "bot" }, pulses: {}, swelled: 0, at: null, rung: new WeakSet(), sparked: new WeakSet() };
}
// one solid box: its matrix, from its left, top (px from the score's top), width, height and
// depth, its part in the gutter cut off (none left: no width)
function boxAt(m, x, y, w, h, d, z = 0) {
  const left = Math.max(x, GUTTER), wide = Math.max(1e-3, x + w - left);
  return m.makeScale(wide, h, d).setPosition(left + wide / 2, -(y + h / 2), z + d / 2);
}
function burst(S, x, y, token) {  // sparks thrown off where a note meets the playhead
  const c = tone(token), k = S.sparks;
  for (let j = 0; j < 18; j++) {
    const i = k.next++ % SPARKS, a = Math.random() * Math.PI * 2, v = 40 + Math.random() * 90;
    k.at.set([x, -y, 4], i * 3);
    k.speed.set([Math.cos(a) * v * 0.7 + 20, Math.sin(a) * v, 0], i * 3);
    k.colour.set([c.r, c.g, c.b], i * 3);
    k.life[i] = 0.6 + Math.random() * 0.5;
  }
  k.bursts[token] = (k.bursts[token] ?? 0) + 1;
}
function sparksMove(S, dt) {  // each spark flies on, falls and fades
  const k = S.sparks;
  for (let i = 0; i < SPARKS; i++) {
    const life = k.life[i] = Math.max(0, k.life[i] - dt);
    k.speed[i * 3 + 1] -= 150 * dt;
    for (let a = 0; a < 3; a++) { k.at[i * 3 + a] += k.speed[i * 3 + a] * dt; k.colours[i * 3 + a] = k.colour[i * 3 + a] * Math.min(1, life * 1.6); }
  }
  S.dots.attributes.position.needsUpdate = S.dots.attributes.color.needsUpdate = true;
}
const SCORE_FROM = [-0.06, -0.1, 1];  // where the score is seen from: a little below and to the left
function drawScore3d(v, now, dt) {
  const P = score.planned;
  $("score").hidden = !!P; $("score3d").hidden = !P;  // no song: the flat score says so
  if (!P) return drawScore(now);
  if (v.built !== score.notes) rebuilt(v, score.notes, scoreSolids);
  const before = v.size;
  sized(v);
  const { width: W, height: H } = measured(v.canvas), at = score.practised ? scoreAt(now) : null, S = v.solids;
  if (v.size !== before) {  // as wide as the flat score, edge to edge, so it scrolls as that one does
    aim(v.camera, new THREE.Vector3(0, -H, 0), new THREE.Vector3(W, 0, 0), new THREE.Vector3(W / 2, -H / 2, 0), new THREE.Vector3(...SCORE_FROM).normalize(), 0.94);
  }
  showBar(at);
  const said = $("score").getAttribute("aria-label");  // the score, as showBar describes it
  if (v.canvas.getAttribute("aria-label") !== said) v.canvas.setAttribute("aria-label", said);
  const view = scoreView(now, at, W, H);
  placeTracks(S, view);
  placeSections(S, view, P);
  const drawn = placeNotes(S, view, P, at);
  placeBars(S, view, P);
  const words = placeWords(S, view, P);
  placePlayhead(S, view, now, at, dt);
  sparksMove(S, dt);
  painted(v);
  marked(v.canvas, "notes", Object.entries(drawn).map(([t, k]) => `${t}:${k}`).sort().join(" "));
  marked(v.canvas, "sparks", Object.entries(S.sparks.bursts).map(([t, k]) => `${t}:${k}`).sort().join(" "));
  // the notes that swelled and the pulses, each counted as it comes on the practice's
  // clock however seldom it is drawn
  if (!STILL && at !== null) S.swelled += score.notes.filter((n) => n.at_ms > (S.at ?? at) && n.at_ms <= at).length;
  S.at = at;
  marked(v.canvas, "swelled", `${S.swelled}`);
  marked(v.canvas, "pulses", Object.entries(S.pulses).map(([t, k]) => `${t}:${k}`).sort().join(" "));
  marked(v.canvas, "sections", words.filter((w) => w.kind === "section").map((w) => w.text).join(" | "));
  marked(v.canvas, "countIn", `${S.counting.visible}`);
  marked(v.canvas, "words", JSON.stringify(wordBoxes(view, words, at)));
}
// a solid placed at a box (px from the score's top left) and kept there
function placed(o, x, y, w, h, d, z = 0) {
  o.matrix = boxAt(new THREE.Matrix4(), x, y, w, h, d, z);
  o.matrixAutoUpdate = false;
}
function placeTracks(S, { W, band, bottom, split }) {  // the lanes' glass tracks, and the line between them, right of the gutter
  placed(S.tracks[0], GUTTER, band + 12, W - GUTTER, split - band - 14, 3, -3);
  placed(S.tracks[1], GUTTER, split + 4, W - GUTTER, bottom - split - 4, 3, -3);
  placed(S.divide, GUTTER, Math.round(split), W - GUTTER, 1, 1, 0.5);
}
function placeSections(S, view, P) {  // the count-in bar, shaded; each section's pill over its bars
  const { W, band, bottom } = view, { countIn, sections } = sectionsAcross(view, P);
  S.counting.visible = countIn.x1 > GUTTER && countIn.x0 < W;
  placed(S.counting, countIn.x0, band, countIn.x1 - countIn.x0, bottom - band, 1, -2);
  sections.forEach(({ x0, x1 }, i) => placed(S.pills[i], x0, SECTION.top, x1 - x0, SECTION.high, 1));
}
// each note in view as the flat score draws it, glowing as it sounds and, as in the design
// concept, swelling as it starts (1 + 1.2 e^(-6 beats) times as tall and deep), none for
// reduced motion; how many are drawn in each colour
function placeNotes(S, view, P, at) {
  const m = new THREE.Matrix4(), drawn = {}, beat = P.bar_ms / P.beats_per_bar;
  let shown = 0;
  for (const n of score.notes) {
    const box = noteBox(n, view);
    if (!box) continue;
    const { token, faint, sounding } = noteLook(n, at), c = tone(token).clone();
    if (faint) c.lerp(tone("soft"), 0.55);
    if (sounding) c.lerp(tone("glint"), 0.35).multiplyScalar(1.6);
    const swell = sounding && !STILL ? 1 + 1.2 * Math.exp(-6 * (at - n.at_ms) / beat) : 1;
    S.notes.setMatrixAt(shown, boxAt(m, box.x, box.y - box.h * (swell - 1) / 2, box.w, box.h * swell, 4 * swell));
    S.notes.setColorAt(shown++, c);
    drawn[token] = (drawn[token] ?? 0) + 1;
  }
  S.notes.count = shown;
  S.notes.instanceMatrix.needsUpdate = true;
  if (S.notes.instanceColor) S.notes.instanceColor.needsUpdate = true;
  return drawn;
}
function placeBars(S, view, P) {  // each bar's line, its beats faintly
  const { band, bottom } = view, { bars, beats } = barsAcross(view, P), m = new THREE.Matrix4();
  bars.forEach(({ x }, i) => S.lines.setMatrixAt(i, boxAt(m, x - 0.5, band, 1, bottom - band, 1, -1)));
  S.lines.count = bars.length;
  S.lines.instanceMatrix.needsUpdate = true;
  beats.forEach((x, i) => S.beats.setMatrixAt(i, boxAt(m, x, band + BEAT_FROM, 1, bottom - band - BEAT_FROM, 1, -1)));
  S.beats.count = beats.length;
  S.beats.instanceMatrix.needsUpdate = true;
}
function wordLabel(S, { key, kind, text, token }) {  // a word's label, made the first time it is shown
  if (!S.words.has(key)) {
    const lane = kind === "lane", sprite = label(text, { lane: 16, section: 14 }[kind] ?? 13, lane ? 600 : 500, { ink: token, pill: lane ? "panel" : undefined });
    S.words.set(key, sprite);
    S.scene.add(sprite);
  }
  return S.words.get(key);
}
function placeWords(S, view, P) {  // the flat score's words, each a label at its box; the words shown
  const words = scoreWords(view, P, (word) => wordLabel(S, word).scale.x);
  for (const sprite of S.words.values()) sprite.visible = false;
  for (const { key, x, y, w, h } of words) {
    const sprite = S.words.get(key);
    sprite.visible = true;
    sprite.position.set(x + w / 2, -(y + h / 2), 8);
  }
  return words;
}
// the playhead and its pointer, pulsing with light in the colour of a bottle struck or of
// the pianist's note graded hit, early or late as it was heard, sparks thrown off where the
// note meets it; none of it for reduced motion
function placePlayhead(S, view, now, at, dt) {
  const { X, band, bottom, split } = view;
  const pulse = (token, y) => {
    if (STILL || at === null) return;
    Object.assign(S.pulse, { amount: 1, token });
    S.pulses[token] = (S.pulses[token] ?? 0) + 1;
    burst(S, X(at), y, token);
  };
  for (const ring of rings) if (now >= ring.t0 && !S.rung.has(ring)) {
    S.rung.add(ring);
    pulse("bot", noteBox({ lane: "bottles", pitch: ring.midi, at_ms: at ?? 0, dur_ms: 0 }, view)?.y ?? band);
  }
  for (const n of score.piano) if (n.gradedAt && !S.sparked.has(n)) {
    S.sparked.add(n);
    const token = GRADE[n.grade];
    if (token === "hit" || token === "near") pulse(token, noteBox({ ...n, at_ms: at ?? n.at_ms }, view)?.y ?? split);
  }
  S.pulse.amount *= Math.exp(-7 * dt);
  const shine = S.pulse.amount, colour = tone(S.pulse.token);
  S.glow.color = colour;
  S.glow.intensity = 2.5 * shine;
  S.head.visible = S.tip.visible = at !== null && X(at) >= GUTTER;
  if (!S.head.visible) return;
  const wide = 2 * (1 + 3 * shine);
  placed(S.head, X(at) - wide / 2, band - 2, wide, bottom - band + 2, 6);
  S.tip.position.set(X(at), -(band - PLAYHEAD_TIP / 2), 9);
  S.glow.position.set(X(at), -(band + bottom) / 2, 40);
  S.head.material.color = tone(playheadToken()).clone().lerp(colour, shine);
}
