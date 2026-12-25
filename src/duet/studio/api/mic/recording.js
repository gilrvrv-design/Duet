// Recording the script --------------------------------------------------------------
// The page plays the script: it lights each step on its piano and tells the site (which
// lights it on the rig and stamps it on the sound's clock), and with bottles sounds each
// bottle through the computer's speaker and tells the site that too. The steps played
// are those whose keys are all on the board's piano, as it is set up.
let recorder = null;  // while recording: its practice, its stream, its timers
const stepsToRecord = () => SCRIPT.steps.map((s, index) => ({ ...s, index }))
  .filter((s) => s.pitches.every((p) => keyboard.keys.includes(p)));

function recordingOn(on) {
  busy(on);
  $("stop-recording").disabled = !on;
  for (const choice of document.querySelectorAll("[name=sounds]")) choice.disabled = on;
}

function says(text, bad = false) {
  $("recording-state").className = bad ? "note bad" : "note";
  $("recording-state").textContent = text;
}

function lightOnPiano(pitches) {
  for (const key of $("piano").querySelectorAll(".asked")) key.classList.remove("asked");
  for (const p of pitches) $("piano").querySelector(`[data-pitch="${p}"]`).classList.add("asked");
  if (pitches.length) inView(pitches[0]);
}

function mark(what) {
  if (recorder.ws.readyState === WebSocket.OPEN) recorder.ws.send(JSON.stringify(what));
}

function later(ms, then) { recorder.timers.push(setTimeout(then, ms)); }

const STEP_WORDS = (s, at, of) => s.pitches.length === 0 ? `Silence: play nothing (${at} of ${of}).`
  : `Play ${s.pitches.map(nameOf).join(" + ")} once, when it lights (${at} of ${of}).`;

// The step ``at`` of the steps to record, then the next after its time and the dark gap.
function playStep(at) {
  const { steps, bottles } = recorder;
  if (at >= steps.length) { lightOnPiano([]); mark({ done: true }); says("Saving the recording…"); return; }
  const step = steps[at];
  mark({ step: step.index });
  lightOnPiano(step.pitches);
  says(STEP_WORDS(step, at + 1, steps.length));
  if (bottles) {
    for (const b of step.bottles) later(b.at_ms, () => { sound.note(b.pitch, "bottle", SCRIPT.decay_s); mark({ bottle: b.pitch }); });
  }
  later(step.ms, () => { lightOnPiano([]); mark({ dark: true }); });
  later(step.ms + SCRIPT.gap_ms, () => playStep(at + 1));
}

function doneRecording(practice) {
  for (const t of recorder.timers) clearTimeout(t);
  lightOnPiano([]);
  recordingOn(false);
  if (practice.state === "done") {
    $("download").href = `/v1/live/${recorder.id}/recording`;
    $("downloaded").hidden = false;
    $("download").click();
    says("Done: the recording is downloaded.");
  } else says(practiceText(practice, LISTENING_WORDS), practice.state === "failed");
  recorder = null;
}

$("record").onclick = async () => {
  const bottles = $("with-bottles").checked;
  if (bottles) sound.start();  // a tap lets the page make sound
  $("downloaded").hidden = true;
  recordingOn(true);
  says("Starting…");
  let started;
  try {
    started = await api("/v1/live/record", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...board, with_bottles: bottles }) });
  } catch (err) {
    recordingOn(false);
    return says(problemText(err), true);
  }
  recorder = { id: started.id, steps: stepsToRecord(), bottles, timers: [], playing: false };
  const ws = recorder.ws = stream(`/v1/live/${started.id}/stream`);
  let over = null;
  ws.onmessage = (msg) => {
    const data = JSON.parse(msg.data);
    if (data.listening && !recorder.playing) { recorder.playing = true; playStep(0); }  // it hears: the script begins
    if (data.practice && ["done", "stopped", "failed"].includes(data.practice.state)) over = data.practice;
  };
  ws.onclose = () => doneRecording(over || { state: "failed", detail: "the Hub stopped following it" });
};
$("stop-recording").onclick = () => recorder && api(`/v1/live/${recorder.id}/stop`, { method: "POST" });
