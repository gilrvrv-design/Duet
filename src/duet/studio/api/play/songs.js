// songs --------------------------------------------------------------------------------
const level = (n) => `piano level ${n}`;  // the pianist's part: 1 easiest, 5 hardest
async function listSongs(songs) {  // the site's songs (GET /v1/songs), the first shown
  songs.sort((a, b) => a.difficulty - b.difficulty || a.title.localeCompare(b.title));  // easiest first
  $("song").innerHTML = songs.map((s) => `<option value="${s.id}">${esc(s.title)} · ${level(s.difficulty)}</option>`).join("");
  for (const t of kept.get(KEPT_SONGS, [])) listTried(t, KEPT);
  await showChosen();
}
async function showChosen() {  // the song chosen, and its score as a practice would plan it
  await showSong();
  previewScore();
}
// Songs added on this page (POST /v1/songs/try, /v1/transcriptions/try), by their option's
// value: stored by no site, so a practice is sent the song itself. Kept in this browser
// with what made them (``made``: the file's fingerprint, and how it was to be arranged),
// so the same file asked for the same way is not arranged again. A duet the rules made
// because ChatGPT could not is for this visit only: added again, ChatGPT is asked again.
const KEPT_SONGS = "play.songs";
const KEPT = "kept on this computer", THIS_VISIT = "this visit";
const tried = new Map();  // option value -> { ...the view, adjusted: its note, made }
const triedId = (made) => `tried-${made}`;
const lasting = (t) => !/^the rules/.test(t.report.arranger || "");  // made as it was asked
function listTried(t, where) {  // an added song in the list, in place of one made before
  const id = triedId(t.made);
  tried.set(id, t);
  [...$("song").options].find((o) => o.value === id)?.remove();
  $("song").insertAdjacentHTML("beforeend", `<option value="${esc(id)}">${esc(t.title)} · ${level(t.difficulty)} · ${where}</option>`);
}
// Whether the songs made as asked are kept: a browser with its storage full keeps none.
function keepTried() { return kept.set(KEPT_SONGS, [...tried.values()].filter(lasting)); }
$("forget-song").onclick = () => {  // the kept song chosen, out of the list and this browser
  tried.delete($("song").value);
  keepTried();
  $("song").selectedOptions[0].remove();
  tryNote("note", "");
  clearScore();
  showChosen();
};
async function showSong(id = $("song").value) {
  if (!id) { $("song-note").textContent = "No songs on the site yet."; return; }
  const view = tried.get(id) || await api(`/v1/songs/${id}`), song = view.song;
  shown = song;
  $("save-plan").hidden = false;
  $("forget-song").hidden = !tried.has(id);
  const piano = Object.entries(song.parts).filter(([, p]) => p.instrument.startsWith("piano")).map(([name]) => name);
  const pitches = song.events.filter((e) => piano.includes(e.part)).flatMap((e) => (e.pitches || [e.pitch])).map(midiOf);
  const yours = song.events.filter((e) => song.parts[e.part].performer === "human").flatMap((e) => (e.pitches || [e.pitch])).map(midiOf);
  [lo, hi] = pitches.length ? [Math.min(...pitches) - 2, Math.max(...pitches) + 2] : SHOWN_KEYS;
  while (hi - lo < 19) { lo -= 1; hi += 1; }
  if (black(lo)) lo -= 1; if (black(hi)) hi += 1;
  wake();  // the keys shown
  octave = 12 * Math.floor((yours.length ? Math.min(...yours) : MIDDLE_C) / 12);
  nameKeys();
  showSummary();
  $("start").disabled = false;  // a song to practise: until now, Start had none to send
  $("song-note").textContent = `${level(view.difficulty)} · ${view.bars} bars · ${Math.round(song.meta.tempo_bpm)} bpm · pianist's notes ${yours.length ? nameOf(Math.min(...yours)) + "–" + nameOf(Math.max(...yours)) : "none"}`;
}
// The song shown, saved as a plan file for a board (planFor), as `duet plan` writes it
// (POST /v1/songs/plan): the board's own page loads it and plays it with no Hub.
let shown = null;
$("save-plan-file").onclick = async () => {
  try {
    const plan = await fetch("/v1/songs/plan", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ song: shown, profile: stage.profile, board: planFor() }) });
    if (!plan.ok) await answered(plan);
    const a = document.createElement("a");
    a.href = URL.createObjectURL(await plan.blob());
    a.download = `${shown.meta.title}.plan`;
    a.click();
    URL.revokeObjectURL(a.href);
  } catch (err) { tryNote("note bad", err.message); }
};
$("song").onchange = () => { tryNote("note", tried.get($("song").value)?.adjusted || ""); clearScore(); showChosen(); };
function tryNote(kind, text) { $("try-note").className = kind; $("try-note").textContent = text; }
// Every duet loaded is arranged by ChatGPT; the server falls back to its rules when
// ChatGPT cannot (not set up, past its budget, or no playable duet), and says so. "Piano
// only": the tune and its chords on the piano, by the rules, and no bottles; the level
// is the left hand's.
const ARRANGER = "chatgpt";
const PIANO_ONLY = "Piano only: the tune in the right hand, its chords in the left.";
const making = () => ({ split: $("parts").value === "piano" ? "piano" : ARRANGER, difficulty: $("level").value });
function formFor(file) {  // the form that makes ``file`` into a song, as the page asks it
  const form = new FormData();
  form.append("file", file);
  for (const [k, v] of Object.entries(making())) form.append(k, v);
  return form;
}
// What makes a song: the file's bytes (SHA-256; where the page is not served securely,
// which has no hashing, its name, size and date) and how it is to be arranged.
async function madeOf(file) {
  const how = Object.values(making()).join("-");
  if (!crypto.subtle) return `${file.name}-${file.size}-${file.lastModified}-${how}`;
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
  return `${[...digest].map((b) => b.toString(16).padStart(2, "0")).join("")}-${how}`;
}
function arranged(view) {  // how it was made, and what repair changed for the rig
  const bottles = Object.values(view.song.parts).some((p) => p.performer === "bot");
  return bottles ? `${arrangedBy(view.report)} ${adjusted(view.report)}` : PIANO_ONLY;
}
function arrangedBy(report) {  // "Arranged by ChatGPT (1 round)." or "Arranged by the rules: why."
  return report.arranger ? `Arranged by ${report.arranger}.` : "";
}
function adjusted(report) {  // what repair changed for the rig, in one line
  const changes = [
    report.shifted && count(report.shifted, "note moved", "notes moved"),
    report.dropped && `${report.dropped} dropped`,
    report.folded && `${report.folded} folded into the bottles' octave`,
    report.tempo && `slowed from ${report.tempo.from} to ${report.tempo.to} bpm`,
  ].filter(Boolean);
  return changes.length ? `Adjusted for the rig: ${changes.join(", ")}.` : "Plays on the rig as written.";
}
function addTried(view, note, made) {  // a song tried for the rig, kept in this browser if it can be
  const t = { ...view, adjusted: note, made };
  tried.set(triedId(made), t);  // before it is kept, with the others
  const why = !lasting(t) ? "ChatGPT did not arrange it, so it is asked again when the file is added again"
    : !keepTried() ? "this browser's storage is full" : null;
  listTried(t, why ? THIS_VISIT : KEPT);
  return chooseTried(made, why ? `${note} Kept for this visit only: ${why}.` : note);
}
function chooseTried(made, note) {
  $("song").value = triedId(made);
  tryNote("note", note);
  $("try-note").title = tried.get(triedId(made)).report.warnings.join("\n");
  return showChosen();
}
// A song added on the page: a MIDI file, or a recording.
const RECORDING = /\.(mp3|wav|m4a)$/i;
$("song-file").onchange = async () => {
  const file = $("song-file").files[0];
  if (!file) return;
  $("song-file").value = "";  // the same file may be chosen again
  adding(true);  // one file at a time, from reading it to its song
  try { await add(file); } finally { adding(false); }
};
async function add(file) {  // the song ``file`` makes: made before as asked, or made now
  tryNote("note", `Reading “${file.name}”…`);
  const made = await madeOf(file);
  const before = tried.get(triedId(made));
  if (before && lasting(before)) return chooseTried(made, `Made before on this computer: ${before.adjusted}`);
  if (!RECORDING.test(file.name)) return addMidi(file, made);
  return addRecording(file, made);
}
function adding(on) { $("song-file").disabled = on; }
async function addMidi(file, made) {
  const form = formFor(file);
  tryNote("note", `Arranging “${file.name}” and checking it for the rig…`);
  try {
    const view = await api("/v1/songs/try", { method: "POST", body: form });
    await addTried(view, arranged(view), made);
  } catch (err) { tryNote("note bad", `“${file.name}”: ${err.message}`); }
}

// A recording, transcribed by SheetSage2 on the server's transcriber, arranged and tried
// (POST /v1/transcriptions/try), answered as it goes (streamed).
const HEARING = {
  started: "Sending it", connecting: "Starting the transcriber", decoding: "Reading it",
  waiting: "Waiting for the recording before it", loading: "Loading SheetSage2",
  listening: "Listening", transcribing: "Writing down its melody", ready: "Transcribed",
  arranging: "Arranging the duet",
};
async function addRecording(file, made) {
  const form = formFor(file);
  const since = Date.now();
  let stage = "started";
  const say = () => tryNote("note", `“${file.name}”: ${HEARING[stage] || stage}… ${Math.round((Date.now() - since) / 1000)} s. A song takes about a minute, more when the transcriber has to start.`);
  say();
  const ticking = setInterval(say, 1000);
  try {
    const view = await streamed("/v1/transcriptions/try", { method: "POST", body: form }, (s) => { stage = s; say(); });
    const heard = view.heard;
    await addTried(view, `${arranged(view)} SheetSage2 heard ${count(heard.notes, "note")} in ${heard.key}, ${Math.round(heard.tempo_bpm)} bpm.`, made);
  } catch (err) { tryNote("note bad", `“${file.name}”: ${err.message}`); }
  clearInterval(ticking);
}
