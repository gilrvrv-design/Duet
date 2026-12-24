// A song described in a few words, composed by the site's composer with its piano part as
// chosen in the form (the "Left hand" choices: those under the songs are hidden while a
// site's duet is chosen, as the duet keeps its own part), tried for the rig (POST
// /v1/compositions/try): a job on the site, followed until it ends (jobResult); then kept
// in this browser and chosen, as an added file is. The job is kept in this browser while
// it runs, so a page that lost the site (a phone locked) or was opened again follows it
// again, and the song is composed once. Each one is a new song: the same words again are
// composed again.
const COMPOSING = {
  started: "Sending it", queued: "Sending it", drafting: "Writing the duet",
  checking: "Checking it for the rig", repairing: "Fitting it to the rig", ready: "Written",
};
const KEPT_COMPOSING = "play.composing";  // the song being composed: {job, prompt, difficulty, since}
const composingWords = (stage) => {  // "revising:2": the composer's second try
  const [name, round] = stage.split(":");
  return name === "revising" ? `Writing it again, as the last try did not pass the check (try ${round})` : COMPOSING[stage] || stage;
};
$("describe-level").innerHTML = $("level").innerHTML;
let describedLevel = madeAs.level;  // the left hand the song described is composed with
function showDescribedLevel(level) {
  describedLevel = String(level);
  pressed("#describe-level [data-level]", (b) => b.dataset.level === describedLevel);
}
for (const b of document.querySelectorAll("#describe-level [data-level]")) b.onclick = () => showDescribedLevel(b.dataset.level);
$("describe").ontoggle = () => { if ($("describe").open && !beingMade) showDescribedLevel(madeAs.level); };
let composing = null;  // how to stop waiting for the song being composed
function waiting(on) {  // Cancel in Compose's place while a song is composed
  $("compose").hidden = on;
  $("cancel-compose").hidden = !on;
  adding(on);
}
$("describe-form").onsubmit = (event) => {
  event.preventDefault();
  const prompt = $("description").value.trim(), difficulty = Number(describedLevel);
  if (!prompt) return;
  const since = Date.now();
  return composed(async () => {
    const job = await api("/v1/compositions/try", { method: "POST",
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt, difficulty }) });
    const asked = { job: job.id, prompt, difficulty, since };
    kept.set(KEPT_COMPOSING, asked);
    return asked;
  }, since);
};
// The song a composition asked for (``asking()``, since ``since``) makes, followed until
// it is composed: kept and chosen, or why not said.
async function composed(asking, since) {
  composing = new AbortController();
  waiting(true);
  let stage = "started";
  const say = () => tryNote("note", `${composingWords(stage)}… ${Math.round((Date.now() - since) / 1000)} s. A song takes 20 to 60 s.`);
  say();
  const ticking = setInterval(say, 1000);
  try {
    const { job, prompt, difficulty } = await asking();
    const view = await jobResult(job, (s) => { stage = s; say(); }, composing.signal);
    const by = `Composed (${count(view.composed.rounds, "round")}).`;
    await addTried(view, `${by} ${adjusted(view.report)}`, { made: `composed-${since}`, asked: { prompt, difficulty } });
    $("describe").open = false;
  } catch (err) {
    // in one line: a draft the composer never made playable lists each of its problems
    if (composing.signal.aborted) tryNote("note", "Stopped waiting for the song.");
    else if (err.code === "NOT_FOUND") tryNote("note bad", "Not composed: the site no longer has the song it was composing.");
    else tryNote("note bad", `Not composed: ${err.message.split("\n")[0]}`);
  } finally {
    kept.set(KEPT_COMPOSING, null);
    clearInterval(ticking);
    composing = null;
    waiting(false);
    showMaking();
  }
}
// The song being composed when the page was last open, followed again (once the songs
// are listed: it is added to them).
function composeAgain() {
  const asked = kept.get(KEPT_COMPOSING, null);
  if (!asked) return;
  $("describe").open = true;
  $("description").value = asked.prompt;
  showDescribedLevel(asked.difficulty);
  return composed(async () => asked, asked.since);
}
$("cancel-compose").onclick = () => composing.abort();
