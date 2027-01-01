// What was heard on the Microphone page, listed, and judged where what was played is known.
// A note on the piano and in the list: heard, or judged where what was played is known.
const MARKS = { right: (name) => `✓ ${name}`, wrong: (name) => `✗ ${name} not played`, missed: (name) => `${name} missed`, outside: (name) => `${name} outside this method's keys` };
function show(item, pitch, result) {
  if (pitch >= shown.low && pitch <= shown.high) light(pitch, result);  // a microphone may name a key the piano does not have
  item.className = result ?? "";
  item.textContent = result ? MARKS[result](nameOf(pitch)) : nameOf(pitch);
  if (!item.isConnected) $("heard").prepend(item);
  while ($("heard").children.length > LAST) $("heard").lastChild.remove();
}
function light(pitch, result) {
  const key = $("piano").querySelector(`[data-pitch="${pitch}"]`);
  key.classList.remove(...Object.keys(MARKS));
  key.classList.add("lit");
  if (result) key.classList.add(result);
  clearTimeout(key.dim);
  key.dim = setTimeout(() => key.classList.remove("lit"), LIT_MS);
  if (pianist !== "screen") inView(pitch);  // not moved from under a finger
}
function heard({ pitch, at_ms }) {
  if (pianist === "real") return show(el("li"), pitch);  // what was played is not known
  const press = presses.filter((p) => p.pitch === pitch && p.result !== "right" && at_ms > p.at_ms - EARLY_MS && at_ms < p.at_ms + LATE_MS)
    .sort((a, b) => Math.abs(a.at_ms - at_ms) - Math.abs(b.at_ms - at_ms))[0];
  if (press) settle(press, "right");
  else { wrong++; show(el("li"), pitch, "wrong"); }
  showScore();
}

// Judging the detection: each key the page knows was played (tapped here, or the virtual
// pianist's), when on the log's clock, and whether the Hub named it. One not named within
// MISSED_MS is missed, unless its name comes later still.
const EARLY_MS = 400, LATE_MS = 1200;  // how far from the press its note may be heard
const MISSED_MS = 3000;
let presses = [], wrong = 0;
function played(pitch, at_ms) {
  // a key it does not listen for: said, not counted
  if (!listenedFor(pitch)) return show(el("li"), pitch, "outside");
  const press = { pitch, at_ms, result: null, item: el("li") };
  press.wait = setTimeout(() => { settle(press, "missed"); showScore(); }, at_ms + zero - performance.now() + MISSED_MS);
  presses.push(press);
  showScore();
}
function settle(press, result) {
  clearTimeout(press.wait);
  press.result = result;
  show(press.item, press.pitch, result);
}
function judging() {  // from nothing
  notJudged();
  presses = [];
  wrong = 0;
  $("score").textContent = "";
  $("heard").replaceChildren();
}
function notJudged() {  // stopped: the keys still waited for are not counted
  for (const p of presses) clearTimeout(p.wait);
  presses = presses.filter((p) => p.result);
}
function showScore() {
  const of = (result) => presses.filter((p) => p.result === result).length, waited = of(null);
  $("score").textContent = `Played ${presses.length}: ${of("right")} heard, ${of("missed")} missed${waited ? `, ${waited} waited for` : ""}. Wrong notes: ${wrong}.`;
}
