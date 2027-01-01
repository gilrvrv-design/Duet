// songs --------------------------------------------------------------------------------
// The site's songs (GET /v1/songs), easiest first, and those this browser keeps: the one
// last chosen shown, else the first. Each is named by its title alone: "Difficulty" is the
// level its piano part is played at.
async function listSongs(songs) {
  songs.sort((a, b) => a.difficulty - b.difficulty || a.title.localeCompare(b.title));
  $("song").innerHTML = songs.map((s) => `<option value="${s.id}">${esc(s.title)}</option>`).join("");
  listKept();
  const last = kept.get(KEPT_CHOSEN, null);
  const again = [...$("song").options].some((o) => o.value === last);
  if (again) $("song").value = last;
  fold(again || folded("song-card"));  // its line names the song, also folded before the songs came
  showMaking();
  await showChosen();
}
// The song card, folded to one line once a song is chosen (Song · its title), so the next
// choice is on the screen. The song chosen is kept: a later visit opens on it, folded.
const KEPT_CHOSEN = "play.song";
const songTitle = () => tried.get($("song").value)?.title ?? $("song").selectedOptions[0]?.text;
function fold(on) {
  foldCard("song-card", on);
  $("song-sum").textContent = songTitle();
}
function chooseSong(id) {  // a song the person chose: kept, and the card folded
  $("song").value = id;
  kept.set(KEPT_CHOSEN, id);
  fold(true);
}
// The menu is not focused for the viewer: a phone may not open a menu that is focused already.
$("change").onclick = () => fold(!folded("song-card"));
async function showChosen() {  // the song chosen, and its score as a practice would plan it
  await showSong();
  previewScore();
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
// Why the rig cannot play the song shown, as it is now played (its ``report.stopped``, then
// as a practice at the tempo chosen would be planned: previewScore), or null: said beside
// the song, with nothing to start until it is played another way.
let unplayable = null;
function sayPlayable(why) {
  if (why === unplayable) return;
  unplayable = why;
  $("start").disabled = underWay() || why !== null;
  if (why) tryNote("note bad", cannotPlay(why));
  else tryNote("note", noteFor(tried.get($("song").value), played()));
}
const cannotPlay = (why) => `This rig cannot play it: ${why}.`;
let wanted = null;  // the song last asked to be shown, and the way
async function showSong(id = $("song").value, way = played()) {
  const ask = wanted = adaptedKey(id, way);
  if (!id) { $("song-note").textContent = "No songs on the site yet."; return; }
  const view = await adaptedFor(id, way, () => ask === wanted);
  if (ask !== wanted || !view) return;  // another was asked for while this one was on its way
  const song = view.song;
  shown = song;
  unplayable = view.report?.stopped ?? null;  // a stored song as written has no report
  $("save-plan").hidden = unplayable !== null;
  $("forget-song").hidden = !tried.has(id);
  const yours = pianists(song);
  // at a level it has; a watcher chooses none
  if (way !== AS_WRITTEN && !offerLevels(song)) return playedThisWay(tried.get(id));
  octave = octaveOf(yours);  // as written, until the part as planned is known (planScore)
  showKeys();
  showTempo();
  $("start").disabled = unplayable !== null;  // a song to practise: until now, Start had none to send
  if (unplayable) tryNote("note bad", cannotPlay(unplayable));
  $("song-note").textContent = facts(view);
  $("song-note").title = ignored(way.bottles ? tried.get(id) : view);
}
const ignored = (view) => (view?.report?.warnings ?? []).join("\n");  // what reading its file had to ignore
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
  if (!bottles && way !== AS_WRITTEN) tryNote("note", "Adapting it for the piano…");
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
const pianoNote = (t, way) => PIANO[way.split] + (t && originals.has(t.fp) ? " Made from the original MIDI." : "");
const noteFor = (t, way) => way.bottles ? t ? duetNote(t) : "" : pianoNote(t, way);  // what the song played is
// The song a practice is sent, as chosen (none while it is being adapted).
const songToPlay = () => ({ song: adapted.get(adaptedKey($("song").value, played()))?.song });
// The song shown, saved as a plan file for a board (planFor), as `duet plan` writes it
// (POST /v1/songs/plan): the board's own page loads it and plays it with no Hub.
let shown = null;
$("save-plan-file").onclick = async () => {
  try {
    const plan = await fetch("/v1/songs/plan", { method: "POST", headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ song: shown, profile: stage.profile, board: await planFor() }) });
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
// at a level. Every song opens at Melody. Its first bottles are practice.js's (firstBottles).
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
// chosen was offered.
function offerLevels(song) {
  const offered = Object.values(song.parts).find((p) => p.performer === "human").levels.map(String);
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
// The Difficulty card, folded until its line opens it, and again once a level is chosen.
function foldLevels(on) { foldCard("level-card", on); }
$("change-level").onclick = () => {
  foldLevels(!folded("level-card"));
  if (!folded("level-card")) levelChosen().focus();
};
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
const bottlesOn = () => kept.get(KEPT_BOTTLES, null) === "virtual" ? "virtual" : firstBottles;
async function chooseBottles(bottles) {
  const was = alone();
  // Those on screen kept at once, the rig once it answers: a page left meanwhile, on screen.
  // Chosen already, too: now it is the person's choice, which a rig that answers later leaves.
  if (bottles === "virtual") kept.set(KEPT_BOTTLES, bottles);
  if (bottles === choice.bottles) return;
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
  if (originals.has(t.fp)) return make(originalFile(t.fp), t.fp, true);
  if (t.asked?.prompt) tryNote("note", `To make “${t.title}” another way, describe it again.`);
  else tryNote("note", `To make “${t.title}” this way, choose its file again: this browser does not have its original.`);
  showMaking();
}
function tryNote(kind, text) { $("try-note").className = kind; $("try-note").textContent = text; }
const PIANO = {
  tune: "Piano: the tune alone, in the right hand.",
  piano: "Piano, both hands: the tune in the right hand, its accompaniment in the left.",
};
// The piano part chosen, the song played as chosen.
function pianoPart() { return choice.hand === "none" ? { split: "tune" } : { split: "piano", difficulty: choice.hand }; }
function played() { return { ...pianoPart(), bottles: !alone() }; }
