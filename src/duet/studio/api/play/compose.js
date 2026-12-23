// A song described in a few words, composed by the site's composer with its piano part as
// chosen in the form (the Level menu's choices: that menu is shut while a site's duet is
// chosen, as the duet keeps its own part), tried for the rig (POST
// /v1/compositions/try) and answered as it goes (streamed); then kept in this browser and
// chosen, as an added file is. Each one is a new song: the same words again are composed
// again.
const COMPOSING = {
  started: "Sending it", drafting: "Writing the duet", checking: "Checking it for the rig",
  repairing: "Fitting it to the rig", ready: "Written",
};
const composingWords = (stage) => {  // "revising:2": the composer's second try
  const [name, round] = stage.split(":");
  return name === "revising" ? `Writing it again (try ${round})` : COMPOSING[stage] || stage;
};
$("describe-level").innerHTML = $("level").innerHTML;
$("describe").ontoggle = () => { if ($("describe").open && !beingMade) $("describe-level").value = $("level").value; };
let composing = null;  // how to stop waiting for the song being composed
function waiting(on) {  // Cancel in Compose's place while a song is composed
  $("compose").hidden = on;
  $("cancel-compose").hidden = !on;
  adding(on);
}
$("describe-form").onsubmit = async (event) => {
  event.preventDefault();
  const prompt = $("description").value.trim(), difficulty = Number($("describe-level").value);
  if (!prompt) return;
  composing = new AbortController();
  waiting(true);
  const since = Date.now();
  let stage = "started";
  const say = () => tryNote("note", `${composingWords(stage)}… ${Math.round((Date.now() - since) / 1000)} s. A song takes 20 to 60 s.`);
  say();
  const ticking = setInterval(say, 1000);
  try {
    const view = await streamed("/v1/compositions/try", { method: "POST", signal: composing.signal,
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt, difficulty }) },
      (s) => { stage = s; say(); });
    const by = `Composed (${count(view.composed.rounds, "round")}).`;
    await addTried(view, `${by} ${adjusted(view.report)}`, { made: `composed-${since}`, asked: { prompt, difficulty } });
    $("describe").open = false;
  } catch (err) {
    // in one line: a draft the composer never made playable lists each of its problems
    if (composing.signal.aborted) tryNote("note", "Stopped waiting for the song.");
    else tryNote("note bad", `Not composed: ${err.message.split("\n")[0]}`);
  } finally {
    clearInterval(ticking);
    composing = null;
    waiting(false);
    showMaking();
  }
};
$("cancel-compose").onclick = () => composing.abort();
