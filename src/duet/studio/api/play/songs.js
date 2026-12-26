// songs --------------------------------------------------------------------------------
// The site's songs (GET /v1/songs), easiest first, and those this browser keeps: the one
// last chosen shown, else the first. Each is named by its title alone: "Difficulty" is the
// level its piano part is played at.
async function listSongs(songs) {
  songs.sort((a, b) => a.difficulty - b.difficulty || a.title.localeCompare(b.title));
  $("song").innerHTML = songs.map((s) => `<option value="${s.id}">${esc(s.title)}</option>`).join("");
  listKept();
  const last = kept.get(KEPT_CHOSEN, null);
  if ([...$("song").options].some((o) => o.value === last)) { $("song").value = last; fold(true); }
  showMaking();
  await showChosen();
}
// The song card, folded to one line once a song is chosen (✓ Song · its title · Change), so
// the next choice is on the screen; Change opens it again. The song chosen is kept: a later
// visit opens on it, folded.
const KEPT_CHOSEN = "play.song";
const songTitle = () => tried.get($("song").value)?.title ?? $("song").selectedOptions[0]?.text;
function fold(on) {
  $("song-card").classList.toggle("folded", on);
  $("song-sum").textContent = songTitle();
}
function chooseSong(id) {  // a song the person chose: kept, and the card folded
  $("song").value = id;
  kept.set(KEPT_CHOSEN, id);
  fold(true);
}
$("change").onclick = () => { fold(false); $("song").focus(); };
async function showChosen() {  // the song chosen, and its score as a practice would plan it
  await showSong();
  previewScore();
}
// Songs added on this page (POST /v1/songs/try, /v1/transcriptions/try, and described ones,
// compose.js), by their option's value: stored by no site, so a practice is sent the song
// itself. Kept in this browser with what made them (``made``: the file's fingerprint ``fp``
// and how it was asked to be made, ``asked``, a described song's with its words), so the
// same file asked for the same way is not arranged again. Every file added is made into its
// duet; one kept for the piano alone before 2026-12-25 is its original, and its duet is
// made when the bottles are chosen for it. A duet
// the rules made because ChatGPT could not is for this visit only: added again, ChatGPT is
// asked again.
const KEPT_SONGS = "play.songs";
const KEPT = "kept on this computer", THIS_VISIT = "this visit";
const tried = new Map();  // option value -> { ...the view, adjusted: its note, made, fp, asked }
// The MIDI each added file is, as it came, before any arranging (a recording: what the
// transcriber heard), by the file's fingerprint: {name, midi}, the bytes as base64. It is
// what a duet is made from again another way, and what the piano alone plays: the whole
// tune, not the duet's. Kept in this browser as long as a song made of it is.
const KEPT_ORIGINALS = "play.originals";
const originals = new Map(Object.entries(kept.get(KEPT_ORIGINALS, {})));
function originalFile(fp) {  // as a file, to send again
  const { name, midi } = originals.get(fp);
  return new File([Uint8Array.from(atob(midi), (c) => c.charCodeAt(0))], name, { type: "audio/midi" });
}
async function base64(file) {
  const bytes = new Uint8Array(await file.arrayBuffer());
  return btoa(Array.from(bytes, (b) => String.fromCharCode(b)).join(""));
}
const midiName = (file) => `${file.name.replace(/\.[^.]*$/, "")}.mid`;  // its stem is the song's title
const triedId = (made) => `tried-${made}`;
const lasting = (t) => !/^the rules/.test(t.report?.arranger || "");  // made as it was asked
function listTried(t, where) {  // an added song in the list, where one made before was
  const id = triedId(t.made);
  tried.set(id, t);
  const option = optionOf(id) ?? $("song").appendChild(new Option("", id));
  option.text = [t.title, where].join(" · ");
}
const optionOf = (id) => [...$("song").options].find((o) => o.value === id);
function unlist(id) { optionOf(id)?.remove(); }
// The songs this browser keeps, listed. Until 2026-12-24 each way a song was played on the
// piano alone was kept as a song of its own: a site song's go, and an added file's become
// the file, once, unless its duet is listed (one whose original was not kept stays as it is).
function listKept() {
  const songs = kept.get(KEPT_SONGS, []), duets = new Set(songs.filter(isDuet).map((t) => t.fp));
  for (const t of songs) {
    if (isDuet(t)) listTried(t, KEPT);
    else if (originals.has(t.fp)) {
      if (!duets.has(t.fp)) listTried({ title: t.title, made: fileMade(t.fp), fp: t.fp, asked: t.asked, melody: t.melody }, KEPT);
    } else if (t.song && !t.site) listTried(t, KEPT);
  }
  keepTried();
  keepOriginals();
}
// Whether the songs made as asked are kept, and then whether their originals are: a
// browser with its storage full keeps none.
function keepTried() { return kept.set(KEPT_SONGS, [...tried.values()].filter(lasting)); }
function keepOriginals() {
  const made = new Set([...tried.values()].filter(lasting).map((t) => t.fp));
  return kept.set(KEPT_ORIGINALS, Object.fromEntries([...originals].filter(([fp]) => made.has(fp))));
}
$("forget-song").onclick = () => {  // the kept song chosen, out of the list and this browser
  tried.delete($("song").value);  // its melody with it
  forgetViews($("song").value);
  keepTried();
  keepOriginals();
  unlist($("song").value);
  toMelody();  // the song the menu falls to
  chosen();
};
let wanted = null;  // the song last asked to be shown, and the way
async function showSong(id = $("song").value, way = played()) {
  const ask = wanted = adaptedKey(id, way);
  if (!id) { $("song-note").textContent = "No songs on the site yet."; return; }
  const view = await adaptedFor(id, way, () => ask === wanted);
  if (ask !== wanted || !view) return;  // another was asked for while this one was on its way
  const song = view.song;
  shown = song;
  $("save-plan").hidden = false;
  $("forget-song").hidden = !tried.has(id);
  const yours = pianists(song);
  // at a level it has; a watcher chooses none
  if (way !== AS_WRITTEN && !offerLevels(song)) return playedThisWay(tried.get(id));
  octave = octaveOf(yours);  // as written, until the part as planned is known (planScore)
  showKeys();
  showTempo();
  $("start").disabled = false;  // a song to practise: until now, Start had none to send
  $("song-note").textContent = facts(view);
}
// The piano keys shown: those of the piano chosen in "Who plays". A real piano's are its
// board's, as the board describes itself (its strip's lowest and highest keys, as set up on
// it), whatever the song and level: the orchestrator fits the part onto them
// (POST /v1/live/planned). The site's piano, on screen or the virtual pianist's, is the
// size chosen (all its keys, the part fitted onto them as onto a board's), or at Fit the
// keyboard profile's 88: of them, those around the pianist's notes of the song shown.
function showKeys() {
  const keys = pianist === "real" ? found.lights?.board?.strip : sitePiano() && PIANOS[sitePiano()];
  if (keys) [lo, hi] = [keys.low, keys.high];
  else {
    const pitches = shown ? pianists(shown) : [];
    [lo, hi] = pitches.length ? [Math.min(...pitches) - 2, Math.max(...pitches) + 2] : SHOWN_KEYS;
    while (hi - lo < 19) { lo -= 1; hi += 1; }
    if (black(lo)) lo -= 1; if (black(hi)) hi += 1;
  }
  $("piano").dataset.keys = `${lo} ${hi}`;
  // on a size chosen, the computer keys' octave on its keys (until the part fitted onto them is known)
  if (sitePiano()) octave = Math.max(Math.min(octave, 12 * Math.floor((hi - 12) / 12)), 12 * Math.ceil(lo / 12));
  $("keys-range").textContent = rangeWords();
  nameKeys();
  wake();
}
const rangeOf = (pitches) => `${nameOf(Math.min(...pitches))}–${nameOf(Math.max(...pitches))}`;  // "C4–G5"
function rangeWords() {  // the keys the site's piano shows: "25 keys · C3–C5", "Fit: the keys the song uses · C4–G5"
  if (sitePiano()) return `${keysOf(sitePiano())} · ${rangeOf([PIANOS[sitePiano()].low, PIANOS[sitePiano()].high])}`;
  const pitches = shown ? pianists(shown) : [];
  return ["Fit: the keys the song uses", ...(pitches.length ? [rangeOf(pitches)] : [])].join(" · ");
}
const pianists = (song) => song.events.filter((e) => song.parts[e.part].performer === "human").flatMap((e) => (e.pitches || [e.pitch])).map(midiOf);
function facts(view) {  // "16 bars · 80 bpm · pianist's notes G4–C6"
  const yours = pianists(view.song);
  const range = yours.length ? rangeOf(yours) : "none";
  return `${view.bars} bars · ${Math.round(view.song.meta.tempo_bpm)} bpm · pianist's notes ${range}`;
}
// The piano part chosen is a way to play the song, as the tempo is, with the bottles or on
// the piano alone: the song stays the one chosen, and the Hub adapts it
// (duet.orchestrator.for_piano): a site's (POST /v1/songs/{id}/piano), or one added, from
// its original on the piano alone (POST /v1/songs/try), else from the song (POST
// /v1/songs/piano), a duet's left hand from its original too. What it gives is remembered
// while the page is open, and kept nowhere.
const AS_WRITTEN = { written: true };  // a site's song as it is stored (GET /v1/songs/{id}): what a watched practice plays
const adapted = new Map();  // adaptedKey -> the view
const adaptedKey = (id, way) => JSON.stringify([id, way]);
async function adaptedFor(id, way, still) {  // the view, or none: why is said, if it is ``still`` asked for
  const key = adaptedKey(id, way);
  if (adapted.has(key)) return adapted.get(key);
  const t = tried.get(id), sent = (path, body) => api(path, { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(body) });
  $("start").disabled = true;  // nothing to play until it comes
  const { bottles, ...part } = way;
  if (!bottles && way !== AS_WRITTEN) tryNote("note", "Adapting it for the piano…");  // a duet's note says how it was made
  try {
    const view = way === AS_WRITTEN ? await api(`/v1/songs/${id}`)
      : !t ? await sent(`/v1/songs/${id}/piano`, way)
      : !bottles && originals.has(t.fp) ? await api("/v1/songs/try", { method: "POST", body: formFor(originalFile(t.fp), { ...part, melody: JSON.stringify(t.melody ?? {}) }) })
      : await sent("/v1/songs/piano", { song: t.song, original: originals.get(t.fp)?.midi, melody: t.melody ?? {}, ...way });
    if (tried.get(id) !== t) return;  // made again meanwhile: the new one is asked for
    if (t) keepMelody(t, view.melody);
    adapted.set(key, view);
    if (still() && !bottles && way !== AS_WRITTEN) tryNote("note", pianoNote(t, way));
    return view;
  } catch (err) { if (still()) tryNote("note bad", err.message); }
}
// The tunes found in an added song (``melody``, by the notes each was found in: the Hub's,
// duet.songwriter.melody.kept), kept in this browser as part of the song, so they are looked for once
// and go when it is forgotten. One kept before 2026-12-26 is given its own as it is played.
function keepMelody(t, melody) {
  if (Object.keys(melody).every((notes) => t.melody?.[notes])) return;
  t.melody = { ...t.melody, ...melody };
  keepTried();
}
const pianoNote = (t, way) => PIANO[way.split] + (t && originals.has(t.fp) ? " Made from the original MIDI." : "");
const noteFor = (t, way) => way.bottles ? t?.adjusted || "" : pianoNote(t, way);  // what the song played is
// The song a practice is sent, as chosen (none while it is being adapted).
const songToPlay = () => ({ song: adapted.get(adaptedKey($("song").value, played()))?.song });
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
function chosen() {  // another song, or another way to play it
  showMaking();
  tryNote("note", noteFor(tried.get($("song").value), played()));
  clearScore();
  return showChosen();
}
$("song").onchange = () => { chooseSong($("song").value); toMelody(); return chosen(); };
// How the song chosen is played, as "Bottles" (Who plays) and "Difficulty" have it: with
// the bottles (the bottle rig's or those on screen) a duet, with the bottles off the piano
// alone; either way the pianist plays a tune (a duet's: its piano part's), by itself (hand
// "none": Melody) or over a left hand from its accompaniment, where it has one,
// at a level. Every song opens at Melody. Its first bottles are the address's (practice.js).
const choice = { bottles: null, hand: "none" };
const alone = () => choice.bottles === "off";  // the piano plays alone
const realBottles = () => choice.bottles === "robot";
// The choice changed, and shown; the rig shown again when the bottle rig is chosen or left
// (the robot's, else the site's own). A rig that cannot be had leaves the bottles as they
// were chosen, and says why; the piano alone needs no rig, and stays chosen. Whether the
// change was made. The hand is as chosen last, also while the rig was asked for.
async function showMadeAs(change) {
  const was = choice.bottles;
  Object.assign(choice, change);
  showChoices();
  if (realBottles() === (was === "robot")) return true;
  try {
    await askRig(realBottles());
    return true;
  } catch (err) {
    const stays = alone();  // the piano alone needs no rig; other bottles are put back, also to Off
    if (!stays) choice.bottles = was;
    showChoices();
    $("play-note").className = "note bad"; $("play-note").textContent = err.message;
    return stays;
  }
}
// The levels the song's own music has (its pianist's part's ``levels``,
// duet.orchestrator.for_piano.levels) offered, beside Melody; the others hidden. A level
// chosen that the song has not falls to the highest it has below it: whether the level
// chosen was offered. A server may offer Melody only (DUET_MELODY_ONLY).
const MELODY_ONLY = /*DUET_MELODY_ONLY*/;
function offerLevels(song) {
  const offered = MELODY_ONLY ? [] : Object.values(song.parts).find((p) => p.performer === "human").levels.map(String);
  const shown = (hand) => hand === "none" || offered.includes(hand);
  for (const b of document.querySelectorAll("[data-hand]")) b.hidden = !shown(b.dataset.hand);
  $("piano-part").dataset.levels = offered.length + 1;
  $("change-level").hidden = offered.length === 0;  // Melody alone: nothing to change it to
  if (shown(choice.hand)) return true;
  showMadeAs({ hand: offered.filter((l) => Number(l) < Number(choice.hand)).pop() ?? "none" });
  return false;
}
// The level chosen, pressed, and named on the card's one line: "Melody · right hand".
const levelChosen = () => document.querySelector("[data-hand][aria-pressed=true]");
function showHand() {
  pressed("[data-hand]", (b) => b.dataset.hand === choice.hand);
  const [word, adds] = levelChosen().childNodes;
  $("level-sum").textContent = `${word.textContent} · ${adds.textContent}`;
}
// Another song opens at Melody, the card folded; the same one made again keeps its level.
function toMelody() { showMadeAs({ hand: "none" }); foldLevels(true); }
// The Difficulty card, folded to one line until Change opens it, and again once a level is
// chosen.
function foldLevels(on) { $("level-card").classList.toggle("folded", on); }
$("change-level").onclick = () => { foldLevels(false); levelChosen().focus(); };
// The choices for the song chosen: the way to play it stays as it was chosen, but a file
// with no duet is played on the piano.
function showMaking() {
  const t = tried.get($("song").value);
  if (t && !isDuet(t) && !alone()) showMadeAs({ bottles: "off" });
  menus();
}
// The bottles chosen: the song played with them, alone on the piano, or as the duet again.
const KEPT_BOTTLES = "play.bottles";  // those last turned on: a duet asked for so is played with them
// Never the bottle rig where those on screen were chosen, nor where this page has no rig.
const bottlesOn = () => kept.get(KEPT_BOTTLES, null) === "virtual" ? "virtual" : ADDRESS_BOTTLES;
async function chooseBottles(bottles) {
  const was = alone();
  if (bottles === choice.bottles) return;
  // Those on screen kept at once, the rig once it answers: a page left meanwhile, on screen
  if (bottles === "virtual") kept.set(KEPT_BOTTLES, bottles);
  if (!await showMadeAs({ bottles })) return;
  if (bottles === "robot") kept.set(KEPT_BOTTLES, bottles);
  if (alone() !== was) {
    const t = tried.get($("song").value);
    return !alone() && t && !isDuet(t) ? makeAgain(t) : playedThisWay(t);
  }
  previewScore();  // the same duet, on another rig
}
for (const b of document.querySelectorAll("[data-bottles]")) b.onclick = () => chooseBottles(b.dataset.bottles);
for (const b of document.querySelectorAll("[data-hand]")) b.onclick = () => {
  foldLevels(true);
  $("change-level").focus();
  if (b.dataset.hand === choice.hand && songToPlay().song) return;  // one that failed is asked for again
  showMadeAs({ hand: b.dataset.hand });
  return playedThisWay(tried.get($("song").value));
};
function playedThisWay(t) {
  if (t && !isDuet(t)) { t.asked = pianoPart(); keepTried(); }  // how it is played next time
  return chosen();
}
// An added song's duet, made as now asked from its original; a described song is described
// again.
function makeAgain(t) {
  if (originals.has(t.fp)) return make(() => originalFile(t.fp), t.fp, true);
  if (t.asked?.prompt) tryNote("note", `To make “${t.title}” another way, describe it again.`);
  else tryNote("note", `To make “${t.title}” this way, choose its file again: this browser does not have its original.`);
  showMaking();
}
function tryNote(kind, text) { $("try-note").className = kind; $("try-note").textContent = text; }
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
const PIANO = {
  tune: "Piano: the tune alone, in the right hand.",
  piano: "Piano, both hands: the tune in the right hand, its accompaniment in the left.",
};
const isDuet = (t) => !(t.asked?.split in PIANO);
// The piano part chosen, the song played as chosen, and how a file is made: its duet.
function pianoPart() { return choice.hand === "none" ? { split: "tune" } : { split: "piano", difficulty: choice.hand }; }
function played() { return { ...pianoPart(), bottles: !alone() }; }
const AS_A_DUET = { split: ARRANGER };
function formFor(file, asked = AS_A_DUET) {  // the form that makes ``file`` into a song, as ``asked``
  const form = new FormData();
  form.append("file", file);
  for (const [k, v] of Object.entries(asked)) form.append(k, v);
  return form;
}
// A file's fingerprint: its bytes' SHA-256 (where the page is not served securely, which
// has no hashing, its name, size and date).
async function fingerprint(file) {
  if (!crypto.subtle) return `${file.name}-${file.size}-${file.lastModified}`;
  const digest = new Uint8Array(await crypto.subtle.digest("SHA-256", await file.arrayBuffer()));
  return [...digest].map((b) => b.toString(16).padStart(2, "0")).join("");
}
// What makes a song: the file (``fp``: the fingerprint of the one added), made into its duet.
// One kept before 2026-12-25 for the piano alone is the file itself, whichever way it is played.
const fileMade = (fp) => `${fp}-piano`;
const madeOf = (fp) => ({ made: `${fp}-${ARRANGER}`, fp, asked: AS_A_DUET });
function arranged(view, asked) {  // how it was made, and what repair changed for the rig
  return PIANO[asked.split] || `${arrangedBy(view.report)} ${adjusted(view.report)}`;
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
