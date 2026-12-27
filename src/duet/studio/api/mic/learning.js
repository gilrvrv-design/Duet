// Learning the keyboard ---------------------------------------------------------------
// The keys to learn: the board's piano, as it is set up (else the site's 88 keys), within
// what a microphone names, lowest first.
function keysToLearn(answer) {
  const strip = answer.board.strip, P = KEYS.piano;
  const low = Math.max(strip ? strip.low : P.low, KEYS.heard.hub[0]);
  const high = Math.min(strip ? strip.high : P.high, KEYS.heard.hub[1]);
  return Array.from({ length: Math.max(0, high - low + 1) }, (_, i) => low + i);
}

async function offerLearning(answer) {
  keyboard = { device_id: answer.device_id, link: board.lights ?? board.link, keys: keysToLearn(answer) };
  busy(held);
  showKept(await api(`/v1/mic/keyboards/${encodeURIComponent(keyboard.device_id)}`));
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
  offerWay();  // a learned key is heard, wherever it is
}

const RESULT_WORDS = { learned: "learned", unusual: "learned: unusual sound, now heard", unheard: "not heard", skipped: "skipped" };
function showResult(pitch, result) {
  const item = document.createElement("li");
  item.className = result === "unusual" ? "learned" : result;
  item.textContent = `${nameOf(pitch)} ${RESULT_WORDS[result] || result}`;
  $("learned").append(item);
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
  $("asking").textContent = `Play ${nameOf(pitch)} once, when it lights (${at + 1} of ${keys.length}).`;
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
    if (!(learning.stopping && result === "skipped")) showResult(pitch, result);  // not one stopped
    Object.assign(learning, { at: at + 1, practice: null, skipping: false });
    learnNext();
  };
}

// learning over: what is kept now, and the test to try it with
async function doneLearning(said = true) {
  learning = null;
  learningOn(false);
  for (const key of $("piano").querySelectorAll(".asked")) key.classList.remove("asked");
  showKept(await api(`/v1/mic/keyboards/${encodeURIComponent(keyboard.device_id)}`));
  if (said) $("asking").textContent = "Done. Start listening above to try it.";
}

$("learn").onclick = () => {
  learning = { keys: keyboard.keys, at: 0, practice: null, skipping: false, stopping: false };
  $("learned").replaceChildren();
  learningOn(true);
  learnNext();
};
function stopLearningKey() {
  if (learning.practice) api(`/v1/live/${learning.practice}/stop`, { method: "POST" });
}
$("skip").onclick = () => { learning.skipping = true; stopLearningKey(); };
$("stop-learning").onclick = () => { learning.stopping = true; stopLearningKey(); };
$("forget").onclick = async () => {
  const key = keyboard.link === board.lights ? board.lights_key : board.rig_key;  // that board's
  try {
    showKept(await api(`/v1/mic/keyboards/${encodeURIComponent(keyboard.device_id)}/forget`, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ key }) }));
    $("asking").className = "note";
    $("asking").textContent = "Forgotten: each key is heard as a typical piano's again.";
  } catch (err) {
    $("asking").className = "note bad";
    $("asking").textContent = problemText(err);
  }
};
