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
  rig: null, piano: null,  // each view: its renderer, camera, and what it was built for
  then: 0,  // the last frame drawn, for the bottles' and the striker's motion
  draw(now) {
    const dt = Math.min(0.05, (now - this.then) / 1000);
    this.then = now;
    if (!stage) return;
    drawRig3d(this.rig, now, dt);
    drawPiano3d(this.piano, now);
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
    view3d.rig.renderer.shadowMap.enabled = true;
    view3d.piano = solidView($("piano3d"), 8);  // narrow, from far: keys as wide at the back as at the front
  }
  for (const [flat, solidOne] of [["rig", "rig3d"], ["piano", "piano3d"]]) {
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
function solidView(canvas, fov) {  // a renderer drawing into canvas, and its camera, fov degrees high
  const renderer = new THREE.WebGLRenderer({ canvas, antialias: true, alpha: true });
  renderer.outputEncoding = THREE.sRGBEncoding;
  renderer.setPixelRatio(Math.min(window.devicePixelRatio || 1, 2));
  return { canvas, renderer, camera: new THREE.PerspectiveCamera(fov, 1, 1, 20000), size: "", built: null, solids: null, drawn: "" };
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
function marked(el, key, value) {  // a data- attribute, written only when it changes
  if (el.dataset[key] !== value) el.dataset[key] = value;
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
  scene.add(new THREE.HemisphereLight(0xc4d4ff, 0x1a1210, 0.8));
  const key = new THREE.DirectionalLight(0xffe6cc, 1.5);
  key.position.set(-L * 0.4, L, L * 0.8);
  key.castShadow = true;
  key.shadow.mapSize.set(1024, 1024);
  Object.assign(key.shadow.camera, { left: -L, right: L, top: L, bottom: -L, near: 1, far: L * 4 });
  const rim = new THREE.DirectionalLight(0x6fb0ff, 0.7);
  rim.position.set(L * 0.5, L * 0.4, -L);
  scene.add(key, rim);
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
    const water = new THREE.Mesh(new THREE.CylinderGeometry(r * 0.9, r * 0.86, level, 32), new THREE.MeshStandardMaterial({
      color: tone("water"), transparent: true, opacity: 0.85, roughness: 0.1, emissive: tone("bot"), emissiveIntensity: 0,
    }));
    water.position.y = level / 2 + h * 0.022;
    const name = label(nameOf(b.midi), r);
    name.position.set(x(b.steps), -r * 0.3, r * 2.6);
    at.add(water, glass);
    scene.add(at, name);
    return { midi: b.midi, at, glass, water, name, rock: { x: 0, v: 0 } };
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
    scene, L, x, bottles, carriage, arm, ring, hit, rest: -hit * 0.5, swing: { x: -hit * 0.5, v: 0 },
    rung: new WeakSet(),  // the rings already seen to start
    centre: new THREE.Vector3(0, railY * 0.45, r * 0.5),
    low: new THREE.Vector3(-L / 2 - r * 3, -r * 0.8, -r), high: new THREE.Vector3(L / 2 + r * 1.5, railY + r * 0.8, railZ + r),
  };
}
function label(text, r) {  // a note's name, on a sprite that faces the camera, r high
  const c = document.createElement("canvas");
  c.width = 128; c.height = 64;
  const g = c.getContext("2d");
  g.font = "600 40px system-ui, sans-serif"; g.textAlign = "center"; g.textBaseline = "middle"; g.fillStyle = "#fff";
  g.fillText(text, 64, 34);
  const map = new THREE.CanvasTexture(c);
  map.encoding = THREE.sRGBEncoding;
  const sprite = new THREE.Sprite(new THREE.SpriteMaterial({ map, transparent: true, depthWrite: false, depthTest: false }));
  sprite.scale.set(r * 3, r * 1.5, 1);
  return sprite;
}
// how far the practice is in its song, 0 to 1 (0 before one plays): where the rig's camera is
function songDone(now) {
  const P = score.planned, at = score.practised ? scoreAt(now) : null;
  return at === null ? 0 : Math.max(0, Math.min(1, at / (P.bars * P.bar_ms)));
}
function drawRig3d(v, now, dt) {
  if (v.built !== stage) rebuilt(v, stage, () => rigSolids(stage.rig));
  sized(v);
  const S = v.solids;
  S.carriage.position.x = S.x(carriageNow(now));
  // the striker: in toward the bottle from just before it sounds, then back, on a spring
  // that lets it bounce (still: at once)
  const toward = struck(now) ? S.hit : S.rest;
  if (STILL) S.swing.x = toward; else spring(S.swing, toward, 900, 21, dt);
  S.arm.rotation.x = S.swing.x;
  for (const ring of rings) if (now >= ring.t0 && !S.rung.has(ring)) {  // struck: the bottle rocks
    S.rung.add(ring);
    if (!STILL) S.bottles.find((b) => b.midi === ring.midi).rock.v -= 0.9;
  }
  let loudest = null;
  for (const b of S.bottles) {  // each glows as loud as it rings
    const loud = loudness(b.midi, now);
    b.glass.material.emissiveIntensity = 0.9 * loud;
    b.water.material.emissiveIntensity = 0.6 * loud;
    b.name.material.color = tone(loud > 0.02 ? "bot" : "stage-muted");
    if (!STILL) { spring(b.rock, 0, 420, 7, dt); b.at.rotation.x = b.rock.x; }
    if (loud > (loudest?.loud ?? 0.02)) loudest = { b, loud };
  }
  S.ring.intensity = loudest ? 1.6 * loudest.loud : 0;
  if (loudest) S.ring.position.set(loudest.b.at.position.x, S.centre.y, S.centre.z + S.L * 0.05);
  aimRig(v, now);
  v.renderer.render(S.scene, v.camera);
  marked(v.canvas, "carriage", `${Math.round(S.carriage.position.x + S.L / 2)}`);  // mm from home, as drawn
  marked(v.canvas, "ringing", S.bottles.filter((b) => b.glass.material.emissiveIntensity > 0.05).map((b) => b.midi).join(" "));
}
// The rig's camera: from the left at the song's start, round to the right by its end, a
// little higher and nearer in its middle, looking a third of the way toward the carriage;
// for reduced motion, still, from the left
function aimRig(v, now) {
  const S = v.solids, u = STILL ? 0 : songDone(now), eased = u * u * (3 - 2 * u);
  const turn = STILL ? -0.3 : -0.42 + 0.84 * eased, rise = 0.3 + 0.12 * Math.sin(2 * Math.PI * u);
  const dir = new THREE.Vector3(Math.sin(turn) * Math.cos(rise), Math.sin(rise), Math.cos(turn) * Math.cos(rise));
  const target = S.centre.clone();
  if (!STILL) target.x += (S.carriage.position.x - target.x) * 0.3;
  aim(v.camera, S.low, S.high, target, dir, 0.9 - 0.12 * Math.sin(Math.PI * u));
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
  if (drawn === v.drawn) return;  // nothing on it changed: the same picture
  v.drawn = drawn;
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
  v.renderer.render(S.scene, v.camera);
  const keysWhere = (is) => S.keys.filter((k, i) => is(looks[i])).map((k) => k.m).sort((a, b) => a - b).join(" ");
  marked(v.canvas, "glow", keysWhere((l) => l.over?.token === "you"));  // lit to play, or awaited
  marked(v.canvas, "pressed", keysWhere((l) => l.down));
}
