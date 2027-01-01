// Learning the keyboard ---------------------------------------------------------------
// The keys to learn: the board's piano, as it is set up (the site's 88 keys, if it does not
// say how), lowest first.
function keysToLearn(answer) {
  const strip = answer.board.strip, P = KEYS.piano;
  const { low, high } = strip?.leds_per_m ? strip : P;  // 0: it does not say
  return Array.from({ length: high - low + 1 }, (_, i) => low + i);
}

// The board answered: its own piano's keys are drawn, and can be learned.
async function offerLearning(answer) {
  const asked = board, keys = keysToLearn(answer);
  keyboard = { device_id: answer.device_id, link: board.lights ?? board.link, keys };
  drawPiano({ low: keys[0], high: keys.at(-1) });
  middleInView();
  drawWays();
  offerWay();
  busy(held);
  const learned = await api(`/v1/mic/keyboards/${encodeURIComponent(keyboard.device_id)}`);
  if (board === asked) showKept(learned);  // else another was chosen meanwhile
}

// what is kept for this rig, in words, and on the piano
function showKept(kept) {
  const learned = Object.keys(kept.keys).map(Number);
  $("kept").textContent = learned.length
    ? `Learned for this rig: ${count(learned.length, "key")}, ${nameOf(Math.min(...learned))} to ${nameOf(Math.max(...learned))}. Each is heard by its own sound.`
    : "Nothing learned for this rig yet: each key is heard as a typical piano's.";
  $("forget").hidden = !learned.length;
  const saved = learned.length ? `${count(learned.length, "key")} saved` : "no keys saved yet";
  $("learned-count").textContent = saved;
  $("what-hub").textContent = `${HEARINGS.hub.what} ${learned.length ? `${saved}.` : "No keys saved yet: teach it below."}`;
  for (const key of $("piano").children) key.classList.toggle("learned", learned.includes(Number(key.dataset.pitch)));
  learnedKeys = learned;
  if (learned.length) for (const p of keyboard.keys) if (!learned.includes(p) && !listed(p)) listKey(p, "missing");
  offerWay();  // a learned key is heard, wherever it is
}

const RESULT_WORDS = { learned: "learned", unusual: "learned: unusual sound, now heard", unheard: "not heard", skipped: "skipped", missing: "not learned yet" };
const RESULT_MARKS = { learned: "✓ ", unusual: "✓ ", unheard: "✗ " };  // before the key's name; its words are its label
const listed = (pitch) => $("learned").querySelector(`[data-pitch="${pitch}"]`);
// A key in the list, in the piano's order, with how its learning went: a button that
// learns it on its own.
function listKey(pitch, result) {
  const item = el("li"), again = el("button", result === "unusual" ? "learned" : result, `${RESULT_MARKS[result] ?? ""}${nameOf(pitch)}`);
  item.dataset.pitch = pitch;
  again.type = "button";
  again.title = `${nameOf(pitch)} ${RESULT_WORDS[result]}`;
  again.setAttribute("aria-label", again.title);
  again.onclick = () => { learnKeys([pitch]); $("asking").scrollIntoView({ block: "nearest" }); };
  item.append(again);
  listed(pitch)?.remove();
  $("learned").insertBefore(item, [...$("learned").children].find((other) => Number(other.dataset.pitch) > pitch) ?? null);
  $("again").hidden = false;
}
function unlist() {
  $("learned").replaceChildren();
  $("again").hidden = true;
}

function learningOn(on) {
  busy(on);
  $("skip").disabled = !on;
  $("stop-learning").disabled = !on;
}

// Light the next key and learn it; once its practice ends (learned, not heard, skipped
// or stopped), the one after, until the last or Stop.
async function learnNext() {
  const { keys, at } = learning;
  for (const key of $("piano").querySelectorAll(".asked")) key.classList.remove("asked");
  if (learning.stopping || at >= keys.length) return doneLearning();
  const pitch = keys[at];
  $("piano").querySelector(`[data-pitch="${pitch}"]`).classList.add("asked");
  inView(pitch);
  $("asking").className = "note";
  $("asking").textContent = `Play ${nameOf(pitch)} once, when it lights${keys.length > 1 ? ` (${at + 1} of ${keys.length})` : ""}.`;
  let started;
  try {
    started = await api("/v1/live/learn", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...board, pitch }) });
  } catch (err) {
    $("asking").className = "note bad";
    $("asking").textContent = problemText(err);
    return doneLearning(false);
  }
  learning.practice = started.id;
  if (learning.skipping || learning.stopping) stopLearningKey();
  let result = "skipped", failed = null;
  const ws = stream(`/v1/live/${started.id}/stream`);
  ws.onmessage = (msg) => {
    const data = JSON.parse(msg.data);
    if (data.listening) Object.assign(keyboard, { device_id: data.listening.device_id, link: data.listening.link });  // the board that hears it
    if (data.learned) result = !data.learned.key ? "unheard" : data.learned.key.typical ? "learned" : "unusual";
    if (data.practice && data.practice.state === "failed") failed = data.practice;
  };
  ws.onclose = () => {
    if (failed) {
      $("asking").className = "note bad";
      $("asking").textContent = practiceText(failed, LISTENING_WORDS);
      return doneLearning(false);
    }
    if (!(learning.stopping && result === "skipped")) listKey(pitch, result);  // not one stopped
    if (result === "unheard") learning.unheard++;
    Object.assign(learning, { at: at + 1, practice: null, skipping: false });
    learnNext();
  };
}

// learning over, once what is kept now is shown: and the test to try it with
async function doneLearning(said = true) {
  const { unheard } = learning;
  for (const key of $("piano").querySelectorAll(".asked")) key.classList.remove("asked");
  try {
    showKept(await api(`/v1/mic/keyboards/${encodeURIComponent(keyboard.device_id)}`));
  } finally {
    learning = null;
    learningOn(false);
  }
  if (said) $("asking").textContent = unheard ? `Done: ${count(unheard, "key")} not heard.` : "Done. Start listening above to try it.";
}

function learnKeys(keys) {
  learning = { keys, at: 0, unheard: 0, practice: null, skipping: false, stopping: false };
  learningOn(true);
  learnNext();
}
$("learn").onclick = () => { unlist(); learnKeys(keyboard.keys); };
function stopLearningKey() {
  if (learning.practice) api(`/v1/live/${learning.practice}/stop`, { method: "POST" });
}
$("skip").onclick = () => { learning.skipping = true; stopLearningKey(); };
$("stop-learning").onclick = () => { learning.stopping = true; stopLearningKey(); };
$("forget").onclick = async () => {
  const key = keyboard.link === board.lights ? board.lights_key : board.rig_key;  // that board's
  try {
    const none = await api(`/v1/mic/keyboards/${encodeURIComponent(keyboard.device_id)}/forget`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key }) });
    unlist();
    showKept(none);
    $("asking").className = "note";
    $("asking").textContent = "Forgotten: each key is heard as a typical piano's again.";
  } catch (err) {
    $("asking").className = "note bad";
    $("asking").textContent = problemText(err);
  }
};
