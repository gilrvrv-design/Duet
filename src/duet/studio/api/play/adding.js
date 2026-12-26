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
// A song made on the page, kept in this browser if it can be, listed and chosen; the window
// then says it is ready. The song chosen till now, made again (or the file kept for the
// piano alone before 2026-12-25, whose duet this is), keeps its level; one made as the
// bottles were turned on for it (``from.chosen``) is played with them.
async function addTried(view, note, from) {
  const id = triedId(from.made), t = { ...view, adjusted: note, ...from };
  tried.set(id, t);  // before it is kept, with the others
  forgetViews(id);
  const piano = triedId(fileMade(from.fp));  // the file kept for the piano alone: the same song, one entry
  const file = from.fp && lasting(t) && piano !== id ? piano : null;
  const same = from.chosen || [id, file].includes($("song").value);
  if (file) { tried.delete(file); unlist(file); }
  const why = !lasting(t) ? "ChatGPT did not arrange it, so it is asked again when the file is added again"
    : !keepTried() ? "this browser's storage is full" : null;
  if (!why && !keepOriginals()) note += " Its original is kept for this visit only: this browser's storage is full.";
  listTried(t, why ? THIS_VISIT : KEPT);
  const where = why && `Kept for this visit only: ${why}.`;
  if (!same) toMelody();
  if (from.chosen && alone()) {
    chooseSong(id);  // first: the song chosen till now may have no duet, and turns them off
    await showMadeAs({ bottles: bottlesOn() });
  }
  await chooseTried(from.made, where ? `${note} ${where}` : note);
  showMade(t.title, where);
}
function forgetViews(id) {  // how the song ``id`` was adapted, now that it is made again
  for (const key of adapted.keys()) if (JSON.parse(key)[0] === id) adapted.delete(key);
}
function chooseTried(made, note) {
  chooseSong(triedId(made));
  tryNote("note", note);
  $("try-note").title = (tried.get(triedId(made)).report?.warnings || []).join("\n");
  return showChosen();
}
// A song added on the page: a MIDI file, or a recording. The song has the file's name.
const RECORDING = /\.(mp3|wav|m4a)$/i;
$("song-file").onchange = () => {
  const file = $("song-file").files[0];
  if (!file) return;
  $("song-file").value = "";  // the same file may be chosen again
  return make(file);
};
// The duet the file makes: made before, or made now. ``fp``: the added file's fingerprint,
// where ``file`` is its original. ``chosen``: made for the song chosen, the bottles turned
// on, so played with them as soon as it is made.
function make(file, fp = null, chosen = false) {
  const since = Date.now(), again = () => make(file, fp, chosen);
  return adding(stem(file.name), RECORDING.test(file.name) ? "recording" : "midi", since, again, async (signal) => {
    const from = { ...madeOf(fp || await fingerprint(file)), chosen };
    if (!RECORDING.test(file.name)) originals.set(from.fp, { name: midiName(file), midi: await base64(file) });
    const before = [...tried.values()].find((t) => lasting(t) && t.made === from.made);
    if (before) return () => { closePanel(); return chooseBefore(before, chosen); };
    if (originals.has(from.fp)) return added(await sent("midi", originalFile(from.fp), from, since, signal), signal);  // a recording heard before, too
    return added(await sent("recording", file, from, since, signal), signal);
  });
}
function chooseBefore(before, chosen) {
  keepOriginals();  // a song kept before originals were has its own from now on
  if (!chosen && $("song").value !== triedId(before.made)) toMelody();
  return chooseTried(before.made, `Made before on this computer: ${before.adjusted}`);
}
async function adding(name, kind, since, again, work) {
  await making({ name, kind, since, keptAs: KEPT_ADDING, work, again });
  showMaking();
}
// The controls that make a song or forget one, shut while a practice plays, or is asked for:
// another song's score would take its grades.
function menus() {
  for (const id of ["song-file", "description", "compose", "forget-song"]) $(id).disabled = underWay();
  choosable(!underWay());
}
// What a file makes is a job on the Hub (its try route, ``background``), followed until it
// ends (making), as a described song is: kept in this browser while it runs, so a page
// that lost the Hub (a phone locked) or was opened again follows it again, and it is made
// once. A recording is transcribed by SheetSage2 first, and the MIDI heard is its original.
const KEPT_ADDING = "play.adding";  // the file being made: {job, name, from, original (a MIDI file's), kind, since}
const TRY_ROUTE = { midi: "/v1/songs/try", recording: "/v1/transcriptions/try" };  // where each kind of file is made a song
async function sent(kind, file, from, since, signal) {  // the job asked for, and kept
  const { id } = await api(`${TRY_ROUTE[kind]}?background=true`, { method: "POST", body: formFor(file, from.asked), signal });
  const asked = { job: id, kind, name: file.name, from, original: originals.get(from.fp), since };
  kept.set(KEPT_ADDING, asked);
  return asked;
}
// The song the job ``asked`` for makes of its file, once it ends: what keeps it, lists it
// and chooses it.
async function added({ job, kind, name, from }, signal) {
  const { midi, ...view } = await jobResult(job, madeAt, signal);
  return () => {
    if (kind === "recording") originals.set(from.fp, { name: midiName({ name }), midi });
    return addTried(view, kind === "recording" ? heardAs(view, from.asked) : arranged(view, from.asked), from);
  };
}
const heardAs = (view, asked) => `${arranged(view, asked)} SheetSage2 heard ${count(view.heard.notes, "note")} in ${view.heard.key}, ${Math.round(view.heard.tempo_bpm)} bpm.`;
// The file being made when the page was last open, followed again (once the songs are
// listed: its song is added to them), and made again from its original if it fails. Read as
// the page opens: a file added while the songs are being listed is followed already.
const leftAdding = kept.get(KEPT_ADDING, null);
function addAgain() {
  const asked = leftAdding;
  if (!asked) return;
  if (asked.original) originals.set(asked.from.fp, asked.original);
  const again = asked.original ? () => make(originalFile(asked.from.fp), asked.from.fp, asked.from.chosen) : null;
  return adding(stem(asked.name), asked.kind, asked.since, again, (signal) => added(asked, signal));
}
