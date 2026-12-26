// the stage in 3D -------------------------------------------------------------------------
// The rig and the piano as solids, drawn by three.js (served by the Hub: vendor/) from what
// the flat drawing reads (stage.js): the bottles along the rail as far along as their steps
// and as full as their pitch, ringing as the rig strikes them, the carriage where the rig
// moved it; the piano's keys as the site's key geometry lays them (keysAcross), lit as the
// strip over them is, and pressed, awaited, next and graded as the flat piano shows them
// (keyLook). The rig's camera glides around it over the song, as far as the practice is in
// it, and leans toward the carriage; the piano's is the pianist's, from the bench. Both are
// still for reduced motion. Shown in the flat drawing's place once three.js has loaded,
// where the browser has WebGL and 3D is chosen; until then, and otherwise, the flat drawing.
const view3d = {
  on: false,  // shown in the flat drawing's place
  rig: null, piano: null, score: null,  // each view: its renderer, camera, and what it was built for
  then: 0,  // the last frame drawn, for the bottles' and the striker's motion
  painting: true, restUntil: 0,  // whether this frame's pictures are rendered; when they next may be
  // Each frame moves everything on, and renders each view on screen unless the last
  // renders took long: after a frame of c ms, none for c ms more, so on a slow
  // (software-drawn) browser the views take at most half the page's time and its timers,
  // messages and flat drawings keep theirs; a picture held back is rendered once it may be
  draw(now) {
    const dt = Math.min(0.05, (now - this.then) / 1000), since = this.then;
    this.then = now;
    this.painting = now >= this.restUntil;
    if (stage) { drawRig3d(this.rig, now, dt, since); drawPiano3d(this.piano, now); }
    drawScore3d(this.score, now, dt);
    if (this.painting) this.restUntil = 2 * performance.now() - now;
    else setTimeout(wake, this.restUntil - now);
  },
  keyAt(e) {  // the key under a pointer: black keys stand above the white, so are met first
    const v = this.piano;
    if (!v.solids) return undefined;  // no piano until the rig answers
    const r = v.canvas.getBoundingClientRect();
    caster.setFromCamera({ x: 2 * (e.clientX - r.left) / r.width - 1, y: 1 - 2 * (e.clientY - r.top) / r.height }, v.camera);
    return caster.intersectObjects(v.solids.keys.map((k) => k.mesh))[0]?.object.userData.m;
  },
};
let caster = null;  // finds what a pointer is over (a THREE.Raycaster, once three.js is here)
const THREE_JS = /*DUET_THREE*/;

// The view chosen (2D or 3D, kept in the browser), where the browser has WebGL; else none
// is offered, and the stage is drawn flat. three.js is fetched the first time 3D is shown.
const VIEW = "duet.play.view";
let viewWanted = "2d", three = null;  // the view chosen; three.js's script, once asked for
function chooseView(which) {
  viewWanted = which;
  for (const b of $("views").querySelectorAll("button")) b.setAttribute("aria-pressed", b.dataset.view === which);
  if (which === "3d" && !three) loadThree();
  else showView(which === "3d" && window.THREE !== undefined);
}
function loadThree() {
  three = document.createElement("script");
  three.src = THREE_JS;
  three.onload = () => showView(viewWanted === "3d");  // chosen while it came
  document.head.append(three);
}
function showView(solid) {  // the stage in 3D, or flat: drawn each frame only as it is shown
  if (solid && !view3d.rig) {
    caster = new THREE.Raycaster();
    view3d.rig = solidView($("rig3d"), 26);
    filmic(view3d.rig.renderer);
    view3d.piano = solidView($("piano3d"), 8);  // narrow, from far: keys as wide at the back as at the front
    view3d.score = solidView($("score3d"), 14);
  }
  for (const [flat, solidOne] of [["rig", "rig3d"], ["piano", "piano3d"], ["score", "score3d"]]) {
    $(flat).hidden = solid;
    $(solidOne).hidden = !solid;
    $(solidOne).parentElement.dataset.view = solid ? "3d" : "2d";
  }
  if (solid) view3d.piano.drawn = "";  // drawn afresh: it may have changed while hidden
  view3d.on = solid;
  wake();
}
$("views").onclick = (e) => {
  const which = e.target.closest("button")?.dataset.view;
  if (!which) return;
  chooseView(which);
  kept.set(VIEW, which);
};
if (document.createElement("canvas").getContext("webgl")) {
  $("views").hidden = false;
  chooseView(kept.get(VIEW, "3d"));
}
function filmic(renderer) {  // a film's look: its tones (ACES), a little under, soft shadows
  renderer.toneMapping = THREE.ACESFilmicToneMapping;
  renderer.toneMappingExposure = 0.9;
  renderer.shadowMap.enabled = true;
  renderer.shadowMap.type = THREE.PCFSoftShadowMap;
}
function solidView(canvas, fov) {  // a renderer drawing into canvas, and its camera, fov degrees high
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  onScreen.observe(canvas);
  return { canvas, renderer, camera: new THREE.PerspectiveCamera(fov, 1, 1, 20000), size: "", built: null, solids: null, drawn: "" };
}
const inView = new WeakMap();  // each view's canvas: whether any of it is on screen
const onScreen = new IntersectionObserver((seen) => {
  for (const e of seen) inView.set(e.target, e.isIntersecting);
  wake();
});
function painted(v) {  // the view's picture rendered, if it is on screen and may be this frame
  if (!view3d.painting || inView.get(v.canvas) === false) return false;
  v.renderer.render(v.solids.scene, v.camera);
  return true;
}
function sized(v) {  // the view as large as its canvas on the page
  const { width, height } = measured(v.canvas), size = `${width} ${height}`;
  if (v.size === size) return;
  v.size = size;
  v.renderer.setSize(width, height, false);
  v.camera.aspect = width / Math.max(1, height);
  v.camera.updateProjectionMatrix();
  v.drawn = "";
}
function rebuilt(v, built, solids) {  // the view's scene, built again for what it now shows
  v.solids?.scene.traverse((o) => { o.geometry?.dispose(); o.material?.map?.dispose(); o.material?.dispose(); });
  v.built = built;
  v.solids = solids();
  v.drawn = "";
}
const tones = {};
const tone = (token) => (tones[token] ??= new THREE.Color(css[token]).convertSRGBToLinear());  // a colour token, as three.js lights it

// How far from target, along dir, a camera must be to see every corner of the box from
// low to high: in its frame, each corner's distance across over how far it is ahead
// must be within the view's half-width (across), and up within its half-height (up).
function fitted(camera, low, high, target, dir) {
  const tanV = Math.tan(THREE.MathUtils.degToRad(camera.fov / 2)) * 0.94, tanH = tanV * camera.aspect;
  const right = new THREE.Vector3(0, 1, 0).cross(dir).normalize(), up = dir.clone().cross(right);
  const far = { across: 0, up: 0 };
  for (const x of [low.x, high.x]) for (const y of [low.y, high.y]) for (const z of [low.z, high.z]) {
    const q = new THREE.Vector3(x, y, z).sub(target), ahead = q.dot(dir);
    far.across = Math.max(far.across, ahead + Math.abs(q.dot(right)) / tanH);
    far.up = Math.max(far.up, ahead + Math.abs(q.dot(up)) / tanV);
  }
  return far;
}
function aim(camera, low, high, target, dir, near = 1) {  // the camera, along dir from target, seeing the box
  const far = fitted(camera, low, high, target, dir);
  camera.position.copy(dir).multiplyScalar(Math.max(far.across, far.up) * near).add(target);
  camera.lookAt(target);
}
// one step of a damped spring (stiffness k, damping c) toward target, in small steps so it holds
function spring(s, target, k, c, dt) {
  for (let t = 0; t < dt; t += 0.004) { s.v += (k * (target - s.x) - c * s.v) * 0.004; s.x += s.v * 0.004; }
}

// the rig ---------------------------------------------------------------------------------
// Its sizes follow from the profile: the rail as long as the carriage travels (mm), the
// bottles as far apart as their steps, as wide as that leaves room for, their shape a
// bottle's; the rail over them in front, the striker hanging from the carriage to their
// middle, struck in toward them.
const BOTTLE = [[0, 0], [0.875, 0], [0.97, 0.022], [1, 0.47], [0.875, 0.62], [0.44, 0.73], [0.31, 0.78], [0.31, 0.955], [0.36, 0.98], [0.36, 1], [0, 1]];  // its outline: radius, height
function rigSolids(R) {
  const scene = new THREE.Scene(), mm = (steps) => steps / R.steps_per_mm, L = mm(R.travel_steps);
  const x = (steps) => mm(steps) - L / 2;
  const spacing = (mm(shelf.at(-1).steps) - mm(shelf[0].steps)) / Math.max(1, shelf.length - 1);
  const r = spacing * 0.36, h = r * 5.6, railY = h * 1.45, railZ = r * 1.9;
  const solid = (geometry, token, more = {}) => {
    const mesh = new THREE.Mesh(geometry, new THREE.MeshStandardMaterial({ color: tone(token), roughness: 0.5, ...more }));
    mesh.castShadow = mesh.receiveShadow = true;
    return mesh;
  };
  // lit as on a stage: a soft blue sky and dark floor, a warm spotlight from high on the
  // left that casts soft shadows, a blue rim from behind on the right, a faint haze
  scene.fog = new THREE.FogExp2(tone("lacquer"), 0.2 / L);
  scene.add(new THREE.HemisphereLight(0x8aa0ff, 0x120a08, 0.5));
  const key = new THREE.SpotLight(0xffe2c4, 2.2, 0, 0.6, 0.6);
  key.position.set(-L * 1.2, L * 2.1, L * 1.75);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  key.shadow.bias = -0.0004;
  scene.add(key, key.target);
  const rim = new THREE.DirectionalLight(0x5fa8ff, 1);
  rim.position.set(L * 1.5, L * 0.9, -L * 1.2);
  scene.add(rim);
  const floor = new THREE.Mesh(new THREE.PlaneGeometry(L * 6, L * 6), new THREE.ShadowMaterial({ opacity: 0.35 }));
  floor.rotation.x = -Math.PI / 2; floor.position.y = -r * 0.5; floor.receiveShadow = true;
  scene.add(floor);
  const board = solid(new THREE.BoxGeometry(L + 2 * r, r * 0.5, r * 3.4), "wood", { roughness: 0.7 });  // the shelf
  board.position.set(0, -r * 0.25, r * 0.5);
  scene.add(board);
  for (const end of [-1, 1]) {  // the posts that hold the rail
    const post = solid(new THREE.BoxGeometry(r * 0.4, railY, r * 0.4), "rail", { metalness: 0.6 });
    post.position.set(end * (L / 2 + r * 0.8), railY / 2, railZ);
    scene.add(post);
  }
  const rail = solid(new THREE.CylinderGeometry(r * 0.13, r * 0.13, L + 2 * r, 16), "rail", { metalness: 0.85, roughness: 0.25 });
  rail.rotation.z = Math.PI / 2; rail.position.set(0, railY, railZ);
  const motor = solid(new THREE.BoxGeometry(r * 1.6, r * 1.6, r * 1.6), "motor", { metalness: 0.4 });  // at the home end
  motor.position.set(-L / 2 - r * 1.9, railY, railZ);
  const shaft = solid(new THREE.CylinderGeometry(r * 0.35, r * 0.35, r * 0.2, 20), "brass", { metalness: 0.8, roughness: 0.3 });
  shaft.rotation.x = Math.PI / 2; shaft.position.set(motor.position.x, railY, railZ + r * 0.9);
  scene.add(rail, motor, shaft);

  const outline = new THREE.LatheGeometry(BOTTLE.map(([a, b]) => new THREE.Vector2(a * r, b * h)), 40);
  const bottles = shelf.map((b) => {
    const at = new THREE.Group();
    at.position.set(x(b.steps), 0, 0);
    const glass = new THREE.Mesh(outline, new THREE.MeshPhysicalMaterial({
      color: tone("glass-edge"), transparent: true, opacity: 0.3, roughness: 0.08, clearcoat: 1, depthWrite: false,
      emissive: tone("bot"), emissiveIntensity: 0,
    }));
    glass.castShadow = true;
    const level = h * 0.47 * b.fill;
    const water = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.9, r * 0.86, level, 32), new THREE.MeshPhysicalMaterial({
      color: tone("water"), transparent: true, opacity: 0.78, roughness: 0.02, clearcoat: 1, clearcoatRoughness: 0.02,
      depthWrite: false, emissive: tone("bot"), emissiveIntensity: 0,
    }));
    water.position.y = level / 2 + h * 0.022;
    // its top, a disc that the water's slosh tilts and a strike's ripples run across
    const surface = new THREE.Mesh(new THREE.RingGeometry(r * 0.001, r * 0.9, 32, 8), new THREE.MeshPhysicalMaterial({
      color: tone("water").clone().lerp(tone("glint"), 0.2), roughness: 0, metalness: 0.2, clearcoat: 1,
      transparent: true, opacity: 0.85, side: THREE.DoubleSide,
    }));
    surface.rotation.x = -Math.PI / 2; surface.position.y = level + h * 0.023;
    const name = label(nameOf(b.midi), r * 1.5);
    name.position.set(x(b.steps), -r * 0.3, r * 2.6);
    at.add(water, surface, glass);
    scene.add(at, name);
    return {
      midi: b.midi, at, glass, water, name, surface, flat: surface.geometry.attributes.position.array.slice(),
      rock: { x: 0, v: 0 }, slosh: { x: 0, v: 0 }, ripples: [],  // its tilt, its water's, the ripples' ages (s)
    };
  });

  const carriage = new THREE.Group();
  carriage.position.set(x(0), railY, railZ);
  const block = solid(new THREE.BoxGeometry(r * 1.7, r * 1.1, r * 1.1), "motor", { metalness: 0.5, roughness: 0.35 });
  const arm = new THREE.Group();  // pivots under the block
  arm.position.y = -r * 0.55;
  const reach = railY - r * 0.55 - h * 0.5;  // down to the bottles' middle
  const rod = solid(new THREE.CylinderGeometry(r * 0.08, r * 0.08, reach, 10), "brass", { metalness: 0.7, roughness: 0.3 });
  rod.position.y = -reach / 2;
  const felt = solid(new THREE.SphereGeometry(r * 0.3, 20, 16), "felt", { roughness: 0.9 });
  felt.position.y = -reach;
  arm.add(rod, felt);
  carriage.add(block, arm);
  scene.add(carriage);
  const ring = new THREE.PointLight(tone("bot"), 0, r * 10, 2);  // the light of a bottle ringing
  scene.add(ring);
  const hit = Math.asin((railZ - r * 1.3) / reach);  // the striker's angle as its felt meets the glass
  return {
    scene, L, r, x, spacing, bottles, carriage, arm, ring, hit, sway: { x: 0, v: 0 },
    mm: (steps) => steps / R.steps_per_mm,
    rung: new WeakSet(),  // the rings already seen to start
    struck: {}, wound: 0, moves: 0, at: null,  // what it has done since built (each bottle's strikes, wind-ups), the carriage's moves till then, and the song's clock last drawn
    centre: new THREE.Vector3(0, railY * 0.45, r * 0.5),
    low: new THREE.Vector3(-L / 2 - r * 3, -r * 0.8, -r), high: new THREE.Vector3(L / 2 + r * 1.5, railY + r * 0.8, railZ + r),
  };
}
// text on a sprite that faces the camera, high tall, as wide as the text: white (for a
// colour the sprite's), or in the colour token ink on a pill of the token pill
function label(text, high, weight = 600, { ink, pill } = {}) {
  const c = document.createElement("canvas"), g = c.getContext("2d"), font = `${weight} 48px system-ui, sans-serif`;
  g.font = font;
  c.width = Math.ceil(g.measureText(text).width) + (pill ? 40 : 12); c.height = 64;
  if (pill) { g.fillStyle = css[pill]; g.globalAlpha = 0.9; g.beginPath(); g.roundRect(0, 2, c.width, 60, 30); g.fill(); g.globalAlpha = 1; }
  g.font = font; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = ink ? css[ink] : "#fff";
  g.fillText(text, c.width / 2, 34);
  const map = new THREE.CanvasTexture(c);
  map.encoding = THREE.sRGBEncoding;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map, transparent: true, depthWrite: false, depthTest: false }));
  sprite.scale.set(high * c.width / c.height, high, 1);
  return sprite;
}
// how far the practice is in its song, 0 to 1 (0 before one plays): where the rig's camera is
function songDone(now) {
  const P = score.planned, at = score.practised ? scoreAt(now) : null;
  return at === null ? 0 : Math.max(0, Math.min(1, at / (P.bars * P.bar_ms)));
}
function drawRig3d(v, now, dt, since) {
  if (v.built !== stage) { rebuilt(v, stage, () => rigSolids(stage.rig)); v.solids.moves = carriage.moves; }
  sized(v);
  const S = v.solids;
  S.carriage.position.x = S.x(carriageNow(now));
  const { angle, phase } = STILL ? { angle: struck(now) ? S.hit : 0, phase: struck(now) ? "hit" : "rest" } : striker(S, now);
  S.arm.rotation.x = angle;
  // the arm sways sideways on its pivot, lagging the carriage as it speeds up and slows:
  // followed through the carriage's moves since the last frame, however long ago
  if (!STILL) for (let t = Math.max(since, now - 500); t < now; t += 8) spring(S.sway, -0.12 * 0.42 / 160 * S.mm(carriageAccel(t)) / S.spacing, 160, 5, Math.min(8, now - t) / 1000);
  S.arm.rotation.z = S.sway.x;
  for (const ring of rings) if (now >= ring.t0 && !S.rung.has(ring)) {  // struck: the bottle rocks
    S.rung.add(ring);
    S.struck[ring.midi] = (S.struck[ring.midi] ?? 0) + 1;
    if (!STILL) { const b = S.bottles.find((b) => b.midi === ring.midi); b.rock.v -= 0.9; b.ripples.push(0); }
  }
  const at = score.practised ? scoreAt(now) : null;
  if (!STILL && at !== null) S.wound += windUps(S.at ?? at, at);
  S.at = at;
  let loudest = null;
  for (const b of S.bottles) {  // each glows as loud as it rings
    const loud = loudness(b.midi, now);
    b.glass.material.emissiveIntensity = 0.9 * loud;
    b.water.material.emissiveIntensity = 0.6 * loud;
    b.name.material.color = tone(loud > 0.02 ? "bot" : "stage-muted");
    if (!STILL) water(b, dt, S.r);
    if (loud > (loudest?.loud ?? 0.02)) loudest = { b, loud };
  }
  S.ring.intensity = loudest ? 1.6 * loudest.loud : 0;
  if (loudest) S.ring.position.set(loudest.b.at.position.x, S.centre.y, S.centre.z + S.L * 0.05);
  aimRig(v, now);
  painted(v);
  marked(v.canvas, "carriage", `${Math.round(S.carriage.position.x + S.L / 2)}`);  // mm from home, as drawn
  marked(v.canvas, "striker", phase);
  marked(v.canvas, "swaying", `${Math.abs(S.sway.x) > 0.002}`);
  // what it has done since built, each counted as it comes on the practice's clock however
  // seldom it is drawn: each bottle struck, the striker wound up for a bottle note, bouncing
  // back after a strike and the arm swaying as the carriage moved (none for reduced motion)
  marked(v.canvas, "struck", Object.entries(S.struck).map(([m, k]) => `${m}:${k}`).join(" "));
  const strikes = Object.values(S.struck).reduce((a, k) => a + k, 0);
  marked(v.canvas, "moves", `wound:${S.wound} bounced:${STILL ? 0 : strikes} swayed:${STILL ? 0 : carriage.moves - S.moves}`);
  marked(v.canvas, "ringing", S.bottles.filter((b) => b.glass.material.emissiveIntensity > 0.05).map((b) => b.midi).join(" "));
  marked(v.canvas, "sloshing", S.bottles.filter((b) => Math.abs(b.slosh.x) > 0.01).map((b) => b.midi).join(" "));
  marked(v.canvas, "rippling", S.bottles.filter((b) => b.ripples.length).map((b) => b.midi).join(" "));
  const from = v.camera.position;
  marked(v.canvas, "camera", `${Math.round(from.x)} ${Math.round(from.y)} ${Math.round(from.z)}`);
}
// how many of the song's bottle notes the striker began to wind up for from at ``from`` to
// ``to`` on the song's clock (ms)
function windUps(from, to) {
  return score.notes.filter((n) => n.lane === "bottles" && n.at_ms - WIND_MS > from && n.at_ms - WIND_MS <= to).length;
}
// The striker's angle toward the bottles (S.hit: its felt on the glass) and what it is
// doing: wound back as the next bottle note of the song comes near on the practice's
// clock, swung in to meet it, held there until the rig's strike sounds, then bouncing back
// and settling (as the concept has it, its times for a beat of 0.6 s)
const WIND_MS = 150, SWING_MS = 30, BOUNCE_MS = 700, BEAT_S = 0.6;
let bottleNotes = { of: null, at: [] };  // the song's bottle notes' times (ms), for the notes they are of
function striker(S, now) {
  if (bottleNotes.of !== score.notes) bottleNotes = { of: score.notes, at: score.notes.filter((n) => n.lane === "bottles").map((n) => n.at_ms).sort((a, b) => a - b) };
  const at = score.practised ? scoreAt(now) : null, last = rings.findLast((r) => now >= r.t0);
  const coming = at === null ? undefined : bottleNotes.at.find((t) => t >= at - SWING_MS * 2 && (!last || t > at - (now - last.t0)));
  const toGo = coming === undefined ? Infinity : coming - at;  // ms on the song's clock
  if (toGo <= WIND_MS) {
    const back = -1.8 * S.hit;
    if (toGo > SWING_MS) return { angle: back * (WIND_MS - toGo) / (WIND_MS - SWING_MS), phase: "back" };
    return { angle: back + (S.hit - back) * Math.min(1, (SWING_MS - toGo) / SWING_MS), phase: "hit" };
  }
  const since = last ? (now - last.t0) / 1000 : Infinity;
  if (since * 1000 < BOUNCE_MS) return { angle: S.hit * Math.exp(-7 * since / BEAT_S) * Math.cos(22 * since / BEAT_S), phase: "bounce" };
  return { angle: 0, phase: "rest" };
}
// A bottle struck: it rocks on its base, the water lags the glass (it sloshes toward where
// the glass leant), and ripples run out across its top and die away; the top rises a
// little at the glass (its meniscus)
function water(b, dt, r) {
  spring(b.rock, 0, 420, 7, dt);
  b.at.rotation.x = b.rock.x;
  spring(b.slosh, -3 * b.rock.x, 150, 2.2, dt);
  b.ripples = b.ripples.map((age) => age + dt).filter((age) => age < 2.5);
  if (!b.ripples.length && Math.abs(b.slosh.x) < 1e-4 && Math.abs(b.slosh.v) < 1e-3) return;  // still: as last drawn
  const p = b.surface.geometry.attributes.position.array, edge = r * 0.9;
  for (let i = 0; i < p.length; i += 3) {
    const x = b.flat[i], y = b.flat[i + 1], out = Math.hypot(x, y) / edge;
    let rise = b.slosh.x * y * 0.9 + 0.04 * r * out ** 10;
    for (const age of b.ripples) rise += 0.048 * r * Math.exp(-2.4 * age) * Math.sin(48 * age - 16 * out) * Math.min(1, age * 6);
    p[i + 2] = rise;
  }
  b.surface.geometry.attributes.position.needsUpdate = true;
  b.surface.geometry.computeVertexNormals();
}
// The rig's camera, along the concept's planned shots: wide from the left, in close on the
// striker, over to the right, out wide and high to end. Each shot is the way the camera
// looks from (a direction) and how near it comes (1: the whole rig in view), and when in
// the song it is reached (0 to 1); between them it glides on one smooth path, as far
// along as the practice is in the song, looking a third of the way toward the carriage.
// For reduced motion, still, at the first.
const SHOTS = [
  { at: 0, from: [-3.2, 1.3, 3.6] }, { at: 0.19, from: [-1.2, 0.2, 1.9] }, { at: 0.44, from: [1.4, 0.8, 1.6] },
  { at: 0.62, from: [2.8, 0.25, 2.4] }, { at: 0.87, from: [0.4, 1.8, 3.4] }, { at: 1, from: [-2.6, 2.2, 4.2] },
];
const NEAREST = 0.65;  // as near as a shot comes
let shots = null;  // the path through them (a THREE.CatmullRomCurve3), its scale the first's
function shotPath() {
  const first = new THREE.Vector3(...SHOTS[0].from).length();
  return new THREE.CatmullRomCurve3(SHOTS.map((s) => new THREE.Vector3(...s.from).divideScalar(first)), false, "centripetal");
}
function alongShots(u) {  // how far along the path the camera is, u through the song: the shots spaced as they are timed
  let i = 0;
  while (i + 2 < SHOTS.length && SHOTS[i + 1].at <= u) i++;
  const part = Math.min(1, Math.max(0, (u - SHOTS[i].at) / (SHOTS[i + 1].at - SHOTS[i].at)));
  return (i + part) / (SHOTS.length - 1);
}
function aimRig(v, now) {
  shots ??= shotPath();
  const S = v.solids, place = shots.getPoint(STILL ? 0 : alongShots(songDone(now)));
  const target = S.centre.clone();
  if (!STILL) target.x += (S.carriage.position.x - target.x) * 0.3;
  aim(v.camera, S.low, S.high, target, place.clone().normalize(), Math.max(NEAREST, place.length()) * 0.9);
}

// the piano -------------------------------------------------------------------------------
// The keys shown (lo to hi) at the site's key sizes (mm), as long and as deep as a piano's
// are for their width; behind them the case, and on it the LED strip, each LED where the
// strip puts it.
function pianoSolids(P) {
  const scene = new THREE.Scene(), white = P.white_key_mm;
  let whites = 0;
  for (let m = lo; m <= hi; m++) if (!black(m)) whites++;
  const width = whites * white, x0 = -width / 2, { X, keys } = keysAcross(P, lo, hi, width);
  const long = white * 4.6, thick = white * 0.8, gap = white * 0.05;
  scene.add(new THREE.HemisphereLight(0xffffff, 0x202028, 0.75));
  const key = new THREE.DirectionalLight(0xfff2e6, 0.9);
  key.position.set(-width * 0.3, long * 3, long * 2);
  scene.add(key);
  const solids = keys.map((k) => {  // black keys first, as keysAcross gives them
    const len = k.black ? long * 0.62 : long, high = k.black ? thick * 0.8 : thick;
    const mesh = new THREE.Mesh(new THREE.BoxGeometry(k.w - gap, high, len - gap), new THREE.MeshStandardMaterial({ roughness: k.black ? 0.3 : 0.45 }));
    const y = k.black ? thick + high / 2 : high / 2;
    mesh.position.set(x0 + k.x + k.w / 2, y, len / 2);
    mesh.userData.m = k.m;
    const grade = new THREE.Mesh(new THREE.BoxGeometry(k.w - gap, white * 0.04, white * 0.7), new THREE.MeshBasicMaterial());  // its grade, on its front
    grade.position.set(0, high / 2 + white * 0.02, len / 2 - white * 0.45);
    mesh.add(grade);
    scene.add(mesh);
    return { ...k, mesh, grade, y, dip: high * 0.3 };
  });
  const body = new THREE.Mesh(new THREE.BoxGeometry(width + white, thick * 2, white * 2.6), new THREE.MeshStandardMaterial({ color: tone("motor"), roughness: 0.35, metalness: 0.3 }));
  body.position.set(0, thick, -white * 1.3);
  const strip = new THREE.Mesh(new THREE.BoxGeometry(width + white * 0.6, white * 0.12, white * 0.6), new THREE.MeshBasicMaterial({ color: tone("strip") }));
  strip.position.set(0, thick * 2 + white * 0.06, -white * 0.7);
  scene.add(body, strip);
  const pitch = 1000 / P.leds_per_m, along = [];  // each LED in view: its index, where it is
  for (let i = 0; i < P.leds; i++) {
    const x = X(P.first_led_mm + (i + 0.5) * pitch);
    if (x >= -white * 0.1 && x <= width + white * 0.1) along.push([i, x0 + x]);
  }
  const lights = new THREE.InstancedMesh(new THREE.BoxGeometry(pitch * 0.55, white * 0.1, white * 0.28), new THREE.MeshBasicMaterial(), along.length);
  along.forEach(([, x], j) => {
    lights.setMatrixAt(j, new THREE.Matrix4().makeTranslation(x, thick * 2 + white * 0.14, -white * 0.7));
    lights.setColorAt(j, tone("led-off"));
  });
  scene.add(lights);
  return {
    scene, keys: solids, lights, along,
    target: new THREE.Vector3(0, thick, long * 0.4),
    low: new THREE.Vector3(x0 - white * 0.5, 0, -white * 1.2), high: new THREE.Vector3(-x0 + white * 0.5, thick * 2, long),
  };
}
// The pianist's eyes over the keys, from the front: as high as lets the keys fill the
// view's width (a wide view sees them lower), as an angle (radians) between these
const SEAT = { high: 1.05, low: 0.45 };
function seat(v) {
  const S = v.solids, along = (a) => new THREE.Vector3(0, Math.sin(a), Math.cos(a));
  let a = SEAT.high;
  for (; a > SEAT.low; a -= 0.05) { const far = fitted(v.camera, S.low, S.high, S.target, along(a)); if (far.up <= far.across) break; }
  aim(v.camera, S.low, S.high, S.target, along(a));
}
function drawPiano3d(v, now) {
  const shows = `${stage.profile} ${lo} ${hi}`;
  if (v.built !== shows) rebuilt(v, shows, () => pianoSolids(stage.piano));
  sized(v);
  const S = v.solids, { width, height } = measured(v.canvas), next = markPiano(now, width, height);
  const looks = S.keys.map((k) => keyLook(k.m, k.black, next, now));
  const drawn = `${v.size} ${JSON.stringify(looks)} ${Array.from(leds, (c) => c ?? "").join(";")}`;
  const keysWhere = (is) => S.keys.filter((k, i) => is(looks[i])).map((k) => k.m).sort((a, b) => a - b).join(" ");
  marked(v.canvas, "glow", keysWhere((l) => l.over?.token === "you"));  // lit to play, or awaited
  marked(v.canvas, "pressed", keysWhere((l) => l.down));
  if (drawn === v.drawn) return;  // nothing on it changed: the same picture
  seat(v);
  S.keys.forEach((k, i) => {
    const { down, base, over, grade } = looks[i], m = k.mesh.material;
    m.color.copy(tone(base));
    if (over) m.color.lerp(tone(over.token), over.amount);
    m.emissive.copy(over ? tone(over.token) : tone("strip")).multiplyScalar(over ? 0.45 * over.amount : 0);
    k.mesh.position.y = k.y - (down ? k.dip : 0);
    k.grade.visible = grade !== null;
    if (grade) k.grade.material.color = tone(grade);
  });
  S.along.forEach(([i], j) => S.lights.setColorAt(j, leds[i] ? new THREE.Color(glow(leds[i])).convertSRGBToLinear() : tone("led-off")));
  S.lights.instanceColor.needsUpdate = true;
  if (painted(v)) v.drawn = drawn;  // else drawn again next frame
}
