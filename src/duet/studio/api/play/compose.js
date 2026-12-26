// A song described in a few words, composed by the site's composer, the pianist playing its
// tune over a light left hand and the bottles a second voice, tried for the rig (POST
// /v1/compositions/try): a job on the site, followed in the window until it ends
// (making.js); then kept in this browser and listed, as an added file is. The
// job is kept in this browser while it runs, so a page that lost the site (a phone locked)
// or was opened again follows it again, and the song is composed once. Each one is a new
// song: the same words again are composed again.
const KEPT_COMPOSING = "play.composing";  // the song being composed: {job, prompt, since}
$("describe-form").onsubmit = (event) => {
  event.preventDefault();
  const prompt = $("description").value.trim();
  if (prompt) return compose(prompt);
};
function compose(prompt) {
  const since = Date.now();
  return composed(async (signal) => {
    const job = await api("/v1/compositions/try", { method: "POST", signal,
      headers: { "Content-Type": "application/json" }, body: JSON.stringify({ prompt }) });
    const asked = { job: job.id, prompt, since };
    kept.set(KEPT_COMPOSING, asked);
    return asked;
  }, prompt, since);
}
// The song a composition asked for (``asking(signal)``, since ``since``) makes of the words
// ``prompt``, followed until it is composed: kept, listed and chosen, or why not said.
async function composed(asking, prompt, since) {
  const work = async (signal) => {
    const { job } = await asking(signal);
    const view = await jobResult(job, madeAt, signal);
    return () => {
      $("describe").open = false;
      const by = `Composed (${count(view.composed.rounds, "round")}).`;
      return addTried(view, `${by} ${adjusted(view.report)}`, { made: `composed-${since}`, asked: { prompt } });
    };
  };
  await making({ name: `“${prompt}”`, kind: "words", since, keptAs: KEPT_COMPOSING, work, again: () => compose(prompt) });
  showMaking();
}
// The song being composed when the page was last open (read as the page opens, as
// leftAdding is), followed again (once the songs are listed: it is added to them).
const leftComposing = kept.get(KEPT_COMPOSING, null);
function composeAgain() {
  const asked = leftComposing;
  if (!asked) return;
  $("describe").open = true;
  $("description").value = asked.prompt;
  return composed(async () => asked, asked.prompt, asked.since);
}
