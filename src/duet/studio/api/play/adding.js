// adding a song -------------------------------------------------------------------------
// Every file added is made into its duet, arranged by ChatGPT, the pianist playing its tune,
// whatever is chosen to play it: the server falls back to its rules when ChatGPT cannot (not
// set up, past its budget, or no playable duet), and says so. "Who plays" and "Difficulty"
// choose only how it is played: on the piano alone, by the rules from its original and no
// bottles, the tune, or the tune and its accompaniment, the level the left hand's. A duet is
// made at no level: its piano part is played at the one chosen (played), so songs kept
// before 2026-12-24 asked for a duet at a level are the same duet. Songs kept before
// 2026-12-25 made for the piano alone stay so, and are made into a duet when the bottles
// are chosen for them (makeAgain).
const ARRANGER = "chatgpt";
const AS_A_DUET = { split: ARRANGER };
function formFor(file, asked = AS_A_DUET) {  // the form that makes ``file`` into a song, as ``asked``
  const form = new FormData();
  form.append("file", file);
  for (const [k, v] of Object.entries(asked)) form.append(k, v);
  return form;
}
function arranged(view, asked) {  // how it was made, and what repair changed for the rig
  return PIANO[asked.split] || `${arrangedBy(view.report)} ${adjusted(view.report)}`;
}
function arrangedBy(report) {  // "Arranged by ChatGPT (1 round)." or "Arranged by the rules: why."
  return report.arranger ? `Arranged by ${report.arranger}.` : "";
}
// What repair changed for the rig, in one line; nothing for a duet the rig cannot play as
// arranged: whether it can as it is played (its piano part made again) is said then (showSong).
function adjusted(report) {
  if (report.stopped) return "";
  const changes = [
    report.shifted && count(report.shifted, "note moved", "notes moved"),
    report.dropped && `${report.dropped} dropped`,
    report.folded && `${report.folded} folded into the bottles' octave`,
    report.tempo && `slowed from ${report.tempo.from} to ${report.tempo.to} bpm`,
  ].filter(Boolean);
  return changes.length ? `Adjusted for the rig: ${changes.join(", ")}.` : "Plays on the rig as written.";
}
// A song made on the page, kept in this browser if it can be, and listed; the panel says
// what it is, and its Use it chooses it. One made for the song chosen (``from.chosen``) is
// chosen at once, if that song still is and none plays: else the song still chosen, with
// no duet, would turn the bottles off.
// Where the song chosen is the same one, made before (or the file kept for the piano alone
// before 2026-12-25, whose duet this is), the new one takes its place at once.
function addTried(view, note, from) {
  const id = triedId(from.made), t = { ...view, adjusted: note, ...from };
  tried.set(id, t);  // before it is kept, with the others
  forgetViews(id);
  const piano = triedId(fileMade(from.fp));  // the file kept for the piano alone: the same song, one entry
  const file = from.fp && lasting(t) && piano !== id ? piano : null;
  const replaced = [id, file].includes($("song").value), stillChosen = [id, piano].includes($("song").value);
  if (file) { tried.delete(file); unlist(file); }
  const why = !lasting(t) ? "ChatGPT did not arrange it, so it is asked again when the file is added again"
    : !keepTried() ? "this browser's storage is full" : null;
  if (!why && !keepOriginals()) note += " Its original is kept for this visit only: this browser's storage is full.";
  listTried(t, why ? THIS_VISIT : KEPT);
  const where = why ? `Kept for this visit only: ${why}.` : "Kept in this browser.";
  // played as now chosen, the same song at its level; one asked for by turning the bottles on, with them
  const used = async (same = $("song").value === id) => {
    if (!same) toMelody();
    if (from.chosen && alone()) {
      chooseSong(id);  // first: the song chosen till now may have no duet, and turns them off
      $("start").disabled = true;  // until it is shown
      await showMadeAs({ bottles: bottlesOn() });
    }
    return chooseTried(from.made, why ? `${note} ${where}` : note);
  };
  if (from.chosen && stillChosen && !underWay()) { closePanel(); return used(true); }  // the way the song chosen is now played
  madePanel(t.title, [facts(view), note, where], used);
  fold(false);  // the panel is in the song card, folded if another song was chosen meanwhile
  if (replaced) return replaceChosen(id);
}
function forgetViews(id) {  // how the song ``id`` was adapted, now that it is made again
  for (const key of adapted.keys()) if (JSON.parse(key)[0] === id) adapted.delete(key);
}
// The song chosen, made again as ``id``: chosen and shown; while a practice plays, or is
// asked for, once that ends (showWaiting).
let toShow = false;
function replaceChosen(id) {
  $("song").value = id;
  kept.set(KEPT_CHOSEN, id);
  toShow = true;
  if (!underWay()) return showWaiting();
}
function showWaiting(show = showChosen) {
  if (!toShow) return;
  toShow = false;
  return show();
}
function chooseTried(made, note) {
  chooseSong(triedId(made));
  tryNote("note", note);
  $("try-note").title = (tried.get(triedId(made)).report?.warnings || []).join("\n");
  return showChosen();
}
// A song added on the page: a MIDI file, or a recording.
const RECORDING = /\.(mp3|wav|m4a)$/i;
$("song-file").onchange = async () => {
  const file = $("song-file").files[0];
  if (!file) return;
  $("song-file").value = "";  // the same file may be chosen again
  return make(() => file);
};
// One song made at a time, from getting its file (``source``) to the song; the menus then
// say how the song chosen was made. ``fp``: the added file's fingerprint, where the source
// is its original.
// ``chosen``: made for the song chosen, the bottles turned on, so played with them as soon as
// it is made.
async function make(source, fp = null, chosen = false) {
  adding(true);
  try { await add(source, fp, chosen); } catch (err) { tryNote("note bad", err.message); } finally { adding(false); showMaking(); }
}
async function add(source, fp, chosen) {  // the duet the file makes: made before, or made now
  const file = await source();
  const from = { ...madeOf(fp || await fingerprint(file)), chosen };
  if (!RECORDING.test(file.name)) originals.set(from.fp, { name: midiName(file), midi: await base64(file) });
  const before = [...tried.values()].find((t) => lasting(t) && t.made === from.made);
  if (before) {
    keepOriginals();  // a song kept before originals were has its own from now on
    if (!chosen && $("song").value !== triedId(before.made)) toMelody();
    return chooseTried(before.made, `Made before on this computer: ${before.adjusted}`);
  }
  if (originals.has(from.fp)) return addFile("midi", originalFile(from.fp), from, source);  // a recording heard before, too
  return addFile("recording", file, from, source);
}
let beingMade = false;  // whether a song is being made
// The controls that make a song: shut while one is made or a practice plays, or is asked
// for (the choices of the bottles and the piano's part: choosable). So is, while one plays,
// the one that forgets it: another song's score would take its grades.
function menus() {
  const shut = beingMade || underWay();
  $("forget-song").disabled = underWay();
  for (const id of ["song-file", "description", "compose"]) $(id).disabled = shut;
  choosable(!underWay());
}
function adding(on) { beingMade = on; menus(); }
// What a file makes is a job on the Hub (its try route, ``background``), followed until it
// ends (jobResult), as a described song is: kept in this browser while it runs, so a page
// that lost the Hub (a phone locked) or was opened again follows it again, and it is made
// once. A recording is transcribed by SheetSage2 first, and the MIDI heard is its original.
const KEPT_ADDING = "play.adding";  // the file being made: {job, name, from, original (a MIDI file's), kind, since}
const TRY_ROUTE = { midi: "/v1/songs/try", recording: "/v1/transcriptions/try" };  // where each kind of file is made a song
function addFile(kind, file, from, source) {
  const since = Date.now();
  return added(async (signal) => {
    const { id } = await api(`${TRY_ROUTE[kind]}?background=true`, { method: "POST", body: formFor(file, from.asked), signal });
    const asked = { job: id, kind, name: file.name, from, original: originals.get(from.fp), since };
    kept.set(KEPT_ADDING, asked);
    return asked;
  }, kind, file.name, since, () => make(source, from.fp, from.chosen));
}
// The song the job asked for (``asking(signal)``, since ``since``) makes of the file
// ``name``, followed in the panel until it is made: kept and listed, or why not said.
// ``again``: the file made again, if the page has it.
async function added(asking, kind, name, since, again) {
  const signal = makingPanel(name, since, "file", "Usually 2–3 min.");
  try {
    const { job, from } = await asking(signal);
    const { midi, ...view } = await jobResult(job, madeAt, signal);
    if (kind === "recording") originals.set(from.fp, { name: midiName({ name }), midi });
    kept.set(KEPT_ADDING, null);  // before its song is kept, at once: a page opened again never adds it twice
    addTried(view, kind === "recording" ? heardAs(view, from.asked) : arranged(view, from.asked), from);
  } catch (err) {
    kept.set(KEPT_ADDING, null);
    if (signal.aborted) stopped();
    else failedPanel(name, notMade(err), again, () => $("song-file").click());
  }
}
function stopped() { closePanel(); tryNote("note", "Stopped waiting for the song."); }
const heardAs = (view, asked) => `${arranged(view, asked)} SheetSage2 heard ${count(view.heard.notes, "note")} in ${view.heard.key}, ${Math.round(view.heard.tempo_bpm)} bpm.`;
function notMade(err) {  // why no song was made, in words (a draft's problems: the first)
  if (err.code === "NOT_FOUND") return "The Hub restarted while it was being made. Nothing was lost.";
  return err instanceof TypeError ? "The Hub could not be reached." : err.message.split("\n")[0];
}
// The file being made when the page was last open, followed again (once the songs are
// listed: its song is added to them), and made again from its original if it fails. Read as
// the page opens: a file added while the songs are being listed is followed already.
const leftAdding = kept.get(KEPT_ADDING, null);
async function addAgain() {
  const asked = leftAdding;
  if (!asked) return;
  if (asked.original) originals.set(asked.from.fp, asked.original);
  adding(true);
  const again = asked.original ? () => make(() => originalFile(asked.from.fp), asked.from.fp, asked.from.chosen) : null;
  await added(async () => asked, asked.kind, asked.name, asked.since, again);
  adding(false);
  showMaking();
}
