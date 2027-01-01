// The Microphone page's piano: drawn, played by touch, and moved so that a key is seen.
let shown = KEYS.piano;  // the keys drawn: the lowest and the highest
// the piano from its lowest key to its highest, laid out as the Play page lays it out
function drawPiano({ low, high }) {
  shown = { low, high };
  const across = keysAcross(KEYS.piano, low, high, 100).keys, at = new Map(across.map((k) => [k.m, k]));
  $("piano").style.setProperty("--whites", across.filter((k) => !k.black).length);
  $("piano").replaceChildren();
  for (let m = low; m <= high; m++) {
    const key = document.createElement("div");
    key.className = `key${black(m) ? " black" : ""}`;
    key.dataset.pitch = m;
    key.title = nameOf(m);
    if (black(m)) {  // over the white keys, as a percentage of the piano's width
      key.style.width = `${at.get(m).w}%`;
      key.style.left = `${at.get(m).x}%`;
    }
    pressable(key, m);
    $("piano").append(key);
  }
}

// The piano on the page, played by touch as on the Play page, through this device's
// speaker: what is heard of it is heard by a microphone, not told to the Hub.
function playable(on) {
  $("piano").classList.toggle("playable", on);
  $("octaves").hidden = !on;
  $("background-bottles").disabled = !on;
  if (!on) $("background-keys").checked = true;
}
function pressable(key, pitch) {
  let release = null;
  const press = () => { piano.load(); release = piano.press(pitch); key.classList.add("down");
    if (tellHub && pianist === "screen") played(pitch, performance.now() + latency() - zero);
  };
  const let_go = () => { release?.(); release = null; key.classList.remove("down"); };
  key.onpointerdown = (e) => {
    if (!$("piano").classList.contains("playable")) return;
    e.preventDefault();
    if (sound.ctx?.state === "running") return press();
    key.onpointerup = async () => {  // the first touch: only its end lets a page sound
      key.onpointerup = let_go;
      sound.start();
      await sound.ctx.resume();
      press();
      setTimeout(let_go, TAP_MS);
    };
  };
  key.onpointerup = key.onpointerleave = key.onpointercancel = let_go;
}
const TAP_MS = 400;
// the piano moved so that a key is seen: an octave of keys at a time, or this one first
function inView(pitch, first = false) {
  const view = $("keys"), key = $("piano").querySelector(`[data-pitch="${pitch}"]`);
  const from = key.offsetLeft, to = from + key.offsetWidth;
  if (first || from < view.scrollLeft || to > view.scrollLeft + view.clientWidth) view.scrollLeft = from;
}
// the middle of the piano first: C4, or the key drawn nearest to it
const middleInView = () => inView(Math.max(shown.low, Math.min(60, shown.high)), true);
const octave = (by) => { $("keys").scrollLeft += by * 7 * $("piano").firstChild.offsetWidth; };
$("lower").onclick = () => octave(-1);
$("higher").onclick = () => octave(1);
