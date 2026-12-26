// the score in 3D -------------------------------------------------------------------------
// The score as the flat one lays it out (score.js: scoreView, sectionsAcross, barsAcross,
// noteBox, noteLook), in solids: the count-in bar and each section named over its bars,
// two glass tracks, one for each lane, the line between them, its notes as bars on them in
// the same colours (the pianist's in their grades), a note standing out while it sounds,
// the bar lines, their numbers and their beats, the lanes' names, and the playhead with its
// pointer, which flares, throwing sparks, as the rig strikes a bottle. Its units are the flat score's pixels, so it scrolls as that one does;
// seen from a little below and to the left. Still for reduced motion: no sparks.
const SPARKS = 400;  // the sparks there can be at once
function scoreSolids() {
  const P = score.planned, scene = new THREE.Scene(), most = Math.max(1, score.notes.length), bars = P.bars + 1;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x202030, 0.9));
  const key = new THREE.DirectionalLight(0xffffff, 0.8);
  key.position.set(-200, 300, 600);
  scene.add(key);
  const glassy = (token) => new THREE.MeshPhysicalMaterial({ color: tone(token), roughness: 0.25, metalness: 0.2, clearcoat: 1, transparent: true, opacity: 0.85 });
  const tracks = ["soft", "line"].map((token) => new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), glassy(token)));
  const notes = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshStandardMaterial({ roughness: 0.35 }), most);
  notes.instanceMatrix.setUsage(THREE.DynamicDrawUsage);
  const lines = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial({ color: tone("line") }), bars);
  const beats = new THREE.InstancedMesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial({ color: tone("line"), transparent: true, opacity: 0.4 }), Math.max(1, P.bars * (P.beats_per_bar - 1)));
  const divide = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial({ color: tone("line") }));
  const head = new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial());
  const tip = new THREE.Mesh(new THREE.ConeGeometry(PLAYHEAD_TIP - 1, PLAYHEAD_TIP, 3), head.material);  // pointing down at the band
  tip.rotation.z = Math.PI;
  const { countIn, sections } = sectionsAcross({ X: (ms) => ms }, P);
  const bandOf = (token, amount) => new THREE.Mesh(new THREE.BoxGeometry(1, 1, 1), new THREE.MeshBasicMaterial({ color: tone(token), transparent: true, opacity: amount, depthWrite: false }));
  const counting = { band: bandOf("line", 0.45), name: label(countIn.name, 13, 500, { ink: "muted" }) };
  const named = sections.map(({ name, token, amount }) => ({ pill: bandOf(token, amount), name: label(name, 14, 500, { ink: "fg" }) }));
  const numbers = Array.from({ length: bars - 1 }, (_, b) => label(`${b + 1}`, 13, 500));
  for (const n of numbers) n.material.color = tone("muted");
  const lanes = laneNames({ band: 0, split: 0 }).map(([name, , token]) => label(name, 16, 600, { ink: token, pill: "panel" }));
  const sparks = {
    at: new Float32Array(SPARKS * 3), colours: new Float32Array(SPARKS * 3), speed: new Float32Array(SPARKS * 3),
    life: new Float32Array(SPARKS), colour: new Float32Array(SPARKS * 3), next: 0, bursts: 0,
  };
  const dots = new THREE.BufferGeometry();
  dots.setAttribute("position", new THREE.BufferAttribute(sparks.at, 3));
  dots.setAttribute("color", new THREE.BufferAttribute(sparks.colours, 3));
  const points = new THREE.Points(dots, new THREE.PointsMaterial({ size: 3, vertexColors: true, transparent: true, depthWrite: false, blending: THREE.AdditiveBlending }));
  scene.add(...tracks, divide, counting.band, counting.name, ...named.flatMap((s) => [s.pill, s.name]), notes, lines, beats, head, tip, ...numbers, ...lanes, points);
  return { scene, tracks, divide, counting, named, notes, lines, beats, head, tip, numbers, lanes, sparks, dots, flare: 0, rung: new WeakSet() };
}
// one solid box: its matrix, from its left, top (px from the score's top), width, height and depth
const boxAt = (m, x, y, w, h, d, z = 0) => m.makeScale(w, h, d).setPosition(x + w / 2, -(y + h / 2), z + d / 2);
function burst(S, x, y, token) {  // sparks thrown off where a note meets the playhead
  const c = tone(token), k = S.sparks;
  for (let j = 0; j < 18; j++) {
    const i = k.next++ % SPARKS, a = Math.random() * Math.PI * 2, v = 40 + Math.random() * 90;
    k.at.set([x, -y, 4], i * 3);
    k.speed.set([Math.cos(a) * v * 0.7 + 20, Math.sin(a) * v, 0], i * 3);
    k.colour.set([c.r, c.g, c.b], i * 3);
    k.life[i] = 0.6 + Math.random() * 0.5;
  }
  k.bursts++;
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
  const drawn = placeNotes(S, view, at);
  placeBars(S, view, P);
  placePlayhead(S, view, now, at, dt);
  sparksMove(S, dt);
  v.renderer.render(S.scene, v.camera);
  marked(v.canvas, "notes", Object.entries(drawn).map(([t, k]) => `${t}:${k}`).sort().join(" "));
  marked(v.canvas, "sparks", `${S.sparks.bursts}`);
  marked(v.canvas, "sections", sectionsAcross(view, P).sections.filter((_, i) => S.named[i].name.visible).map((s) => s.name).join(" | "));
  marked(v.canvas, "countIn", `${S.counting.band.visible}`);
}
// a solid placed at a box (px from the score's top left) and kept there
function placed(o, x, y, w, h, d, z = 0) {
  o.matrix = boxAt(new THREE.Matrix4(), x, y, w, h, d, z);
  o.matrixAutoUpdate = false;
}
function placeTracks(S, { W, band, bottom, split }) {  // the lanes' glass tracks, and the line between them
  placed(S.tracks[0], 0, band + 12, W, split - band - 14, 3, -3);
  placed(S.tracks[1], 0, split + 4, W, bottom - split - 4, 3, -3);
  placed(S.divide, 0, Math.round(split), W, 1, 1, 0.5);
}
// the count-in bar, shaded, named at its end; each section's pill over its bars, named in
// it where its name fits (the flat score cuts it at the pill's end)
function placeSections(S, view, P) {
  const { W, band, bottom } = view, { countIn, sections } = sectionsAcross(view, P);
  const inView = (x0, x1) => x1 > 0 && x0 < W;
  S.counting.band.visible = S.counting.name.visible = inView(countIn.x0, countIn.x1);
  placed(S.counting.band, countIn.x0, band, countIn.x1 - countIn.x0, bottom - band, 1, -2);
  S.counting.name.position.set(countIn.x1 - 5 - S.counting.name.scale.x / 2, -(band + 7), 6);
  sections.forEach(({ x0, x1 }, i) => {
    const { pill, name } = S.named[i];
    pill.visible = inView(x0, x1);
    name.visible = pill.visible && name.scale.x <= x1 - x0 - 6;
    placed(pill, x0, SECTION.top, x1 - x0, SECTION.high, 1);
    name.position.set(x0 + 4 + name.scale.x / 2, -(SECTION.top + SECTION.high / 2), 6);
  });
}
function placeNotes(S, view, at) {  // each note in view as the flat score draws it; how many are drawn in each colour
  const m = new THREE.Matrix4(), drawn = {};
  let shown = 0;
  for (const n of score.notes) {
    const box = noteBox(n, view);
    if (!box) continue;
    const { token, faint, sounding } = noteLook(n, at), c = tone(token).clone();
    if (faint) c.lerp(tone("soft"), 0.55);
    if (sounding) c.lerp(tone("glint"), 0.35);
    const lift = sounding ? 1.6 : 1;
    S.notes.setMatrixAt(shown, boxAt(m, box.x, box.y - box.h * (lift - 1) / 2, box.w, box.h * lift, 4 * lift));
    S.notes.setColorAt(shown++, c);
    drawn[token] = (drawn[token] ?? 0) + 1;
  }
  S.notes.count = shown;
  S.notes.instanceMatrix.needsUpdate = true;
  if (S.notes.instanceColor) S.notes.instanceColor.needsUpdate = true;
  return drawn;
}
function placeBars(S, view, P) {  // each bar's line and number, its beats faintly
  const { band, bottom } = view, { bars, beats } = barsAcross(view, P), m = new THREE.Matrix4();
  S.numbers.forEach((n) => { n.visible = false; });
  bars.forEach(({ x, number }, i) => {
    S.lines.setMatrixAt(i, boxAt(m, x - 0.5, band, 1, bottom - band, 1, -1));
    if (!number) return;
    const n = S.numbers[number - 1];
    n.visible = true;
    n.position.set(x + 4 + n.scale.x / 2, -(band + 7), 6);
  });
  S.lines.count = bars.length;
  S.lines.instanceMatrix.needsUpdate = true;
  beats.forEach((x, i) => S.beats.setMatrixAt(i, boxAt(m, x, band + BEAT_FROM, 1, bottom - band - BEAT_FROM, 1, -1)));
  S.beats.count = beats.length;
  S.beats.instanceMatrix.needsUpdate = true;
  laneNames(view).forEach(([, y], i) => { const s = S.lanes[i]; s.position.set(6 + s.scale.x / 2, -(y + 8), 8); });
}
// the playhead and its pointer, flaring as the rig strikes a bottle, sparks thrown off
// where the bottle's note meets it (none for reduced motion)
function placePlayhead(S, view, now, at, dt) {
  const { X, band, bottom } = view;
  for (const ring of rings) if (now >= ring.t0 && !S.rung.has(ring)) {
    S.rung.add(ring);
    S.flare = 1;
    if (!STILL && at !== null) burst(S, X(at), noteBox({ lane: "bottles", pitch: ring.midi, at_ms: at, dur_ms: 0 }, view)?.y ?? band, "bot");
  }
  S.flare *= Math.exp(-7 * dt);
  S.head.visible = S.tip.visible = at !== null;
  if (at === null) return;
  const wide = 2 * (1 + (STILL ? 0 : 3 * S.flare));
  placed(S.head, X(at) - wide / 2, band - 2, wide, bottom - band + 2, 6);
  S.tip.position.set(X(at), -(band - PLAYHEAD_TIP / 2), 9);
  S.head.material.color = tone(playheadToken()).clone().lerp(tone("bot"), S.flare);
}
