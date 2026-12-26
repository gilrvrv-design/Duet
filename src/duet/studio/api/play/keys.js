// the computer keys --------------------------------------------------------------------
// A computer keyboard plays the piano on screen: a row of letters an octave of keys, Z and
// X an octave down and up; drawn under the piano, where they can be tapped too.
const KEYS = "awsedftgyhujk";  // C C# D D# E F F# G G# A A# B C
const ROWS = ["qwertyuiop", "asdfghjkl", "zxcvbnm"];  // the letters, as a QWERTY keyboard lays them out
const held = new Map();  // computer key -> the pitch it pressed (Z, X: none), whatever the octave since
const MIDDLE_C = 60;  // where the computer keys start for a song with no part for the pianist
let octave = MIDDLE_C;  // where the computer keys start
// the octave they start in for the pianist's ``pitches``: that of the lowest, middle C's for none
const octaveOf = (pitches) => 12 * Math.floor((pitches.length ? Math.min(...pitches) : MIDDLE_C) / 12);
function keyDown(k) {
  if (!stage) return;  // no piano until the rig answers
  if (k === "z" || k === "x") {
    held.set(k, null);
    octave = k === "z" ? Math.max(stage.piano.low, octave - 12) : Math.min(stage.piano.high - 12, octave + 12);
    nameKeys();
  } else if (KEYS.includes(k)) { held.set(k, octave + KEYS.indexOf(k)); press(held.get(k)); }
}
function keyUp(k) {
  if (held.get(k) != null) release(held.get(k));
  held.delete(k);
}
document.addEventListener("keydown", (e) => {
  if (!e.repeat && !e.target.matches("select, input") && !$("keys-toggle").hidden) keyDown(e.key.toLowerCase());
});
document.addEventListener("keyup", (e) => keyUp(e.key.toLowerCase()));
$("kb").innerHTML = ROWS.map((row, r) => `<div class="kb-row">${[...row].map((k) => {
  const kind = k === "z" || k === "x" ? "oct" : KEYS.includes(k) ? (black(KEYS.indexOf(k)) ? "pitch sharp" : "pitch") : "";
  return `<span class="kk ${kind}" data-key="${k}">${k.toUpperCase()}<small>${{ z: "oct −", x: "oct +" }[k] ?? ""}</small></span>`;
}).join("")}${r === 2 ? '<span class="kb-range" id="kb-range"></span>' : ""}</div>`).join("");
function nameKeys() {  // each note key's note in the current octave
  for (const el of $("kb").querySelectorAll(".pitch")) el.lastChild.textContent = nameOf(octave + KEYS.indexOf(el.dataset.key));
  $("kb-range").innerHTML = `keys <b>${nameOf(octave)}–${nameOf(octave + 12)}</b>`;
  wake();
}
const tapping = new Map();  // pointer -> the computer key it holds down on the map
$("kb").addEventListener("pointerdown", (e) => {
  const k = e.target.closest(".pitch, .oct")?.dataset.key;
  if (k) { tapping.set(e.pointerId, k); keyDown(k); }
});
for (const type of ["pointerup", "pointercancel", "pointerleave"])
  $("kb").addEventListener(type, (e) => { if (tapping.has(e.pointerId)) { keyUp(tapping.get(e.pointerId)); tapping.delete(e.pointerId); } });
// wanted where a computer keyboard is likely, or as last chosen; there only for a pianist
// on screen (showChoices)
const SHOW_KEYS = "duet.play.computer-keys";
let keysWanted = false;
function showKeymap(on) {
  keysWanted = on;
  $("keymap").hidden = !on || $("keys-toggle").hidden;
  $("keys-toggle").setAttribute("aria-pressed", on);
  wake();
}
$("keys-toggle").onclick = () => {
  showKeymap(!keysWanted);
  kept.set(SHOW_KEYS, keysWanted);
};
showKeymap(kept.get(SHOW_KEYS, matchMedia("(hover: hover) and (pointer: fine)").matches));
nameKeys();

// the computer keyboard: the keys that play the lit piano keys light with them; a lit
// piano key outside the computer keys' octave lights Z or X, the way to reach it. A key
// whose note was just graded shows its grade (data-grade: its colour token); one whose
// note the rig waits for pulses
function drawKeymap() {
  if (!stage || $("keymap").hidden) return;
  const P = stage.piano, light = new Map();  // computer key -> the brightest LED lighting it
  for (let m = P.low; m <= P.high; m++) {
    const c = litKey(m);
    if (!c) continue;
    const k = m < octave ? "z" : m > octave + 12 ? "x" : KEYS[m - octave];
    if (!light.has(k) || Math.max(...c) > Math.max(...light.get(k))) light.set(k, c);
  }
  for (const el of $("kb").querySelectorAll(".kk")) {  // written only where it changed
    const k = el.dataset.key, c = light.get(k), lit = c ? strength(c) : 0, down = held.has(k);
    const grade = KEYS.includes(k) ? keyGrade(octave + KEYS.indexOf(k)) : null;
    const waits = KEYS.includes(k) && awaited.has(octave + KEYS.indexOf(k));
    if (el.lit === lit && el.down === down && el.grade === grade && el.waits === waits) continue;
    Object.assign(el, { lit, down, grade, waits });
    el.classList.toggle("awaited", waits);
    el.classList.toggle("lit", lit > 0);
    el.style.setProperty("--lit", lit);
    el.classList.toggle("down", down);
    if (grade) el.dataset.grade = grade;
    else delete el.dataset.grade;
  }
}
