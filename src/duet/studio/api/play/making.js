// a song being made --------------------------------------------------------------------
// While a file is made a song (adding.js) or words a duet (compose.js), a panel stands in
// the song card in place of its actions: what is made, the time so far, its three steps,
// the one it is at in words (with the try, while the composer writes) and Cancel. Then the
// song made, to use; or why none was, to try again. One at a time: the panel shows it.
const STEPS = { file: ["Read", "Arrange", "Fit to bottles"], words: ["Send", "Compose", "Fit to bottles"] };
// Each stage a job says it is at (calls.js jobResult), in words, and the step it is in:
// 0 reading the file (a recording: hearing it), or sending the words; 1 ChatGPT or the
// rules arranging it (the composer writing it), each try checked; 2 repair fitting it to
// the bottles. "ready" ends the step under way: the next one begins.
const STAGES = {
  queued: ["Sending it", 0], started: ["Sending it", 0],
  connecting: ["Starting the transcriber", 0], decoding: ["Reading it", 0],
  waiting: ["Waiting for the recording before it", 0], loading: ["Loading SheetSage2", 0],
  listening: ["Listening", 0], transcribing: ["Writing down its melody", 0],
  arranging: ["Arranging the duet", 1], drafting: ["Writing the duet", 1],
  revising: ["Writing it again: the last try did not pass the check", 1],
  checking: ["Checking it for the rig", 1], repairing: ["Fitting it to the bottles", 2],
};
let panel = null;  // what the panel shows: {steps, stage, step, words, tries, since, stop, ticking}
const clock = (ms) => { const s = Math.floor(ms / 1000); return `${Math.floor(s / 60)}:${String(s % 60).padStart(2, "0")}`; };
// The panel, as a song begins to be made of ``name`` (since ``since``, its ``kind`` of
// steps; ``usually``: how long it takes). It gives the signal Cancel stops.
function makingPanel(name, since, kind, usually) {
  clearInterval(panel?.ticking);
  panel = { steps: STEPS[kind], stage: "started", step: 0, words: STAGES.started[0], tries: 0, since, stop: new AbortController() };
  fold(false);  // the song card open: the panel is in it
  $("making").className = "making";
  $("making").hidden = false;
  $("making").innerHTML = `<p class="made-head"><b>${esc(name)}</b><span id="making-time"></span></p>
    <ol class="steps" id="making-steps">${panel.steps.map((s) => `<li>${s}</li>`).join("")}</ol>
    <p class="making-now" id="making-now"></p>
    <p class="making-foot"><span>${usually} The page can be closed.</span><button id="making-cancel">Cancel</button></p>`;
  $("making-cancel").onclick = () => panel.stop.abort();
  panel.ticking = setInterval(showTime, 1000);
  showTime();
  showStep();
  return panel.stop.signal;
}
function showTime() { $("making-time").textContent = clock(Date.now() - panel.since); }
function madeAt(stage) {  // the stage the job says it is at, each time it is asked
  if (stage === panel.stage) return;
  panel.stage = stage;
  const [name, round] = stage.split(":");
  if (name === "ready") {
    panel.words = `${panel.steps[panel.step]}: done`;
    panel.step = Math.min(panel.step + 1, panel.steps.length - 1);
  } else {
    [panel.words, panel.step] = STAGES[name];
    if (name === "drafting" || name === "revising") panel.tries = Number(round ?? 1);
  }
  showStep();
}
function showStep() {
  [...$("making-steps").children].forEach((li, i) => { li.className = i < panel.step ? "done" : i === panel.step ? "now" : ""; });
  $("making-now").innerHTML = `<b>${esc(panel.words)}</b>${panel.tries ? ` · try ${panel.tries}` : ""}`;
}
function endPanel() { clearInterval(panel.ticking); }
function closePanel() { endPanel(); $("making").hidden = true; }
// The song made: what it is (``lines``), and Use it, which chooses it (``use``).
function madePanel(title, lines, use) {
  endPanel();
  $("making").className = "making good";
  $("making").innerHTML = `<p class="made-head"><b>✓ ${esc(title)} is ready</b></p>
    <ul>${lines.map((l) => `<li>${esc(l)}</li>`).join("")}</ul>
    <div class="row"><button class="go" id="use-it">Use it</button></div>`;
  $("use-it").onclick = () => { closePanel(); return use(); };
}
// None made of ``name``, and why: Try again (``again``, if the page still has what it was
// made of) and Choose another (``another``).
function failedPanel(name, why, again, another) {
  endPanel();
  $("making").className = "making bad";
  $("making").innerHTML = `<p class="made-head"><b>✕ ${esc(name)} wasn't added</b></p>
    <p class="made-why">${esc(why)}</p>
    <div class="row">${again ? `<button id="try-again">Try again</button>` : ""}<button class="another" id="choose-another">Choose another</button></div>`;
  if (again) $("try-again").onclick = () => { closePanel(); return again(); };
  $("choose-another").onclick = () => { closePanel(); another(); };
}
