// songs --------------------------------------------------------------------------------
const level = (n) => `piano level ${n}`;  // the pianist's part: 1 easiest, 5 hardest
async function listSongs(songs) {  // the site's songs (GET /v1/songs), the first shown
  songs.sort((a, b) => a.difficulty - b.difficulty || a.title.localeCompare(b.title));  // easiest first
  $("song").innerHTML = songs.map((s) => `<option value="${s.id}">${esc(s.title)} · ${level(s.difficulty)}</option>`).join("");
  await showChosen();
}
async function showChosen() {  // the song chosen, and its score as a practice would plan it
  await showSong();
  previewScore();
}
// MIDI files tried for the rig on this page (POST /v1/songs/try), by their option's value:
// stored nowhere, so a practice is sent the song itself; gone on reload
const tried = new Map();
async function showSong(id = $("song").value) {
  if (!id) { $("song-note").textContent = "No songs on the site yet."; return; }
  const view = tried.get(id) || await api(`/v1/songs/${id}`), song = view.song;
  shown = song;
  $("save-plan").hidden = false;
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
function making(form) {  // how the file becomes the song, as the page asks it
  form.append("split", $("parts").value === "piano" ? "piano" : ARRANGER);
  form.append("difficulty", $("level").value);
}
function made(view) {  // how it was made, and what repair changed for the rig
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
function addTried(view, note) {  // a song tried for the rig, kept by this page
  const id = `tried-${tried.size + 1}`;
  tried.set(id, { ...view, adjusted: note });
  $("song").insertAdjacentHTML("beforeend", `<option value="${id}">${esc(view.title)} · ${level(view.difficulty)} · this session</option>`);
  $("song").value = id;
  tryNote("note", note);
  $("try-note").title = view.report.warnings.join("\n");
  return showChosen();
}
// A song added on the page: a MIDI file, or a recording.
const RECORDING = /\.(mp3|wav|m4a)$/i;
$("song-file").onchange = async () => {
  const file = $("song-file").files[0];
  if (!file) return;
  $("song-file").value = "";  // the same file may be chosen again
  if (!RECORDING.test(file.name)) return addMidi(file);
  return addRecording(file);
};
function adding(on) { $("song-file").disabled = on; }
async function addMidi(file) {
  const form = new FormData(); form.append("file", file); making(form);
  adding(true);
  tryNote("note", `Arranging “${file.name}” and checking it for the rig…`);
  try {
    const view = await api("/v1/songs/try", { method: "POST", body: form });
    await addTried(view, made(view));
  } catch (err) { tryNote("note bad", `“${file.name}”: ${err.message}`); }
  adding(false);
}

// A recording, transcribed by SheetSage2 on the server's transcriber, arranged and tried
// (POST /v1/transcriptions/try), answered as it goes (streamed).
const HEARING = {
  started: "Sending it", connecting: "Starting the transcriber", decoding: "Reading it",
  waiting: "Waiting for the recording before it", loading: "Loading SheetSage2",
  listening: "Listening", transcribing: "Writing down its melody", ready: "Transcribed",
  arranging: "Arranging the duet",
};
async function addRecording(file) {
  const form = new FormData(); form.append("file", file); making(form);
  adding(true);
  const since = Date.now();
  let stage = "started";
  const say = () => tryNote("note", `“${file.name}”: ${HEARING[stage] || stage}… ${Math.round((Date.now() - since) / 1000)} s. A song takes about a minute, more when the transcriber has to start.`);
  say();
  const ticking = setInterval(say, 1000);
  try {
    const view = await streamed("/v1/transcriptions/try", { method: "POST", body: form }, (s) => { stage = s; say(); });
    const heard = view.heard;
    await addTried(view, `${made(view)} SheetSage2 heard ${count(heard.notes, "note")} in ${heard.key}, ${Math.round(heard.tempo_bpm)} bpm.`);
  } catch (err) { tryNote("note bad", `“${file.name}”: ${err.message}`); }
  clearInterval(ticking);
  adding(false);
}
