// a song being made --------------------------------------------------------------------
// While a file is made a song (adding.js) or words a duet (compose.js), a window stands over
// the page and holds it: what is made, what it is at in words, and how far it should be by
// the time it usually takes. Its X asks before the song is canceled. Then the song made, to
// start, or why none was, to try again; the X there goes back to the page.
// How long each kind takes, in words and at the most: a job says what it is at, not how far.
const USUALLY = {
  midi: ["Usually 2–3 min.", 3 * 60_000],
  recording: ["Usually 3–4 min.", 4 * 60_000],
  words: ["Usually under a minute.", 60_000],
};
// Each stage a job says it is at (calls.js jobResult), in words. "ready" has none: it ends
// a stage, and the next begins.
const STAGES = {
  queued: "Sending it", started: "Sending it",
  connecting: "Starting the transcriber", decoding: "Reading it",
  waiting: "Waiting for the recording before it", loading: "Loading SheetSage2",
  listening: "Listening", transcribing: "Writing down its melody",
  arranging: "Arranging the duet", drafting: "Writing the duet",
  revising: "Writing it again", checking: "Checking it for the rig",
  repairing: "Fitting it to the bottles",
};
let panel = null;  // the song in the window: {name, since, kind, words, stop, ticking, leave, closed}
let free = Promise.resolve();  // once the window is closed: one song in it at a time
// One song made, held in the window from the start: ``work(signal)`` makes it (followed as
// a job kept as ``keptAs`` while it runs) and gives what puts it on the page; or why it was
// not made, to be made ``again``, if the page still has what it is made of.
async function making({ name, kind, since, keptAs, work, again }) {
  const before = free;
  let closed;
  free = new Promise((resolve) => { closed = resolve; });
  await before;
  panel = { name, since, kind, words: STAGES.started, stop: new AbortController(), closed };
  showProgress();
  const { signal } = panel.stop;
  const canceled = new Promise((_, no) => signal.addEventListener("abort", () => no(signal.reason)));
  try {
    const finish = await Promise.race([work(signal), canceled]);
    kept.set(keptAs, null);  // before its song is kept, at once: a page opened again never adds it twice
    showFinishing();
    await finish();
  } catch (err) {
    kept.set(keptAs, null);
    if (signal.aborted) { closePanel(); tryNote("note", "Song canceled."); }
    else showFailed(name, notMade(err), again);
  }
}
function notMade(err) {  // why no song was made, in words (a draft's problems: the first)
  if (err.code === "NOT_FOUND") return "The Hub restarted while it was being made. Nothing was lost.";
  return err instanceof TypeError ? "The Hub could not be reached." : err.message.split("\n")[0];
}
function madeAt(stage) { panel.words = STAGES[stage.split(":")[0]] ?? panel.words; }  // each time the job is asked
// What the window shows: ``html``, what its buttons do (``acts``, by id) and what leaving it
// does (``leave``: the X, Escape, a phone's Back).
function show(html, leave, acts = {}) {
  clearInterval(panel.ticking);
  panel.leave = leave;
  $("making-body").innerHTML = html;
  for (const [id, act] of Object.entries(acts)) $(id).onclick = act;
  $("making-close").hidden = false;
  if (!$("making").open) $("making").showModal();
  ($("making-body").querySelector(".go") ?? $("making")).focus();
}
function closePanel() { clearInterval(panel.ticking); panel.closed(); panel = null; $("making").close(); }
$("making-close").onclick = () => panel.leave();
// Escape or Back asks to close it. A browser may close it without asking (cancelable no more,
// as with nothing pressed since the page opened): it is opened again, and then left.
$("making").oncancel = (event) => { if (event.cancelable) { event.preventDefault(); panel.leave(); } };
$("making").onclose = () => { if (panel && !$("making").open) { $("making").showModal(); panel.leave(); } };
const named = (name) => `<p class="made-name" id="making-name">${esc(name)}</p>`;
function showProgress() {
  show(`${named(panel.name)}<p id="making-now"></p>
    <div class="bar" aria-hidden="true"><i id="making-bar"></i></div><p class="small" id="making-usually"></p>`, askToCancel);
  panel.ticking = setInterval(tick, 1000);
  tick();
}
function showFinishing() {  // made, and being put on the page: too late to cancel
  panel.words = "Getting it ready";
  showProgress();
  panel.leave = () => {};
  $("making-close").hidden = true;
}
function tick() {
  const [usually, ms] = USUALLY[panel.kind], spent = (Date.now() - panel.since) / ms;
  say("making-now", panel.words);
  say("making-usually", spent < 1 ? usually : "Taking longer than usual.");
  $("making-bar").style.width = `${100 * (spent < 1 ? 0.9 * spent : 1 - 0.1 / spent)}%`;  // never full: ready says so
}
function say(id, words) { if ($(id).textContent !== words) $(id).textContent = words; }  // read out only as it changes
function askToCancel() {
  show(`${named("Cancel this song?")}<p>What has been made so far will be lost.</p>
    <button id="keep-making">Keep loading</button><button class="quiet" id="cancel-song">Cancel song</button>`,
  showProgress, { "keep-making": showProgress, "cancel-song": () => panel.stop.abort() });
  $("making-close").hidden = true;  // the question has its own two answers
}
// The song made and chosen on the page: Start, unless the page has why it cannot be
// played; ``note``: what to know of it, if anything.
function showMade(title, note) {
  const plays = !$("start").disabled;
  show(`<div class="mark good" aria-hidden="true">✓</div>${named(title)}
    <p>${esc(plays ? "Ready to play" : $("try-note").textContent)}</p>${note ? `<p class="small">${esc(note)}</p>` : ""}
    ${plays ? `<button class="go" id="start-made">Start</button>` : ""}`,
  closePanel, plays ? { "start-made": () => { closePanel(); $("start").click(); } } : {});
}
function showFailed(name, why, again) {
  show(`<div class="mark bad" aria-hidden="true">✕</div>${named(name)}<p class="made-why">Not loaded: ${esc(why)}</p>
    ${again ? `<button class="go" id="try-again">Try again</button>` : ""}`,
  closePanel, again ? { "try-again": () => { closePanel(); return again(); } } : {});
}
