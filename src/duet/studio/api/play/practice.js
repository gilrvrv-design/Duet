// the practice -------------------------------------------------------------------------
// What is chosen (the song, who plays, the mode, the tempo), and the practice it starts.
const MODES = {  // how to practise: each mode's button, and what it does
  play: { label: "Play along", line: "steady tempo" },
  wait: { label: "Wait", line: "for each note" },
  follow: { label: "Follow", line: "my tempo" },
};
$("modes").innerHTML = Object.entries(MODES).map(([key, m]) => `<button data-mode="${key}">${m.label}<small>${m.line}</small></button>`).join("");
let mode = "wait";  // as chosen
let inputs = null;  // how the site names what hears the pianist (GET /v1/live/inputs)
// a board that opened this page to practise with it. The address says it: with the
// fragment the page practises with the board, reload or not; without it, it is the plain
// Play page.
// It may be linked to both the piano rig and the bottle rig (boards.js): ``opened`` is the
// one in the address.
const { board, mic: boardMic, opened, micAt } = linkedBoards();
$("mic-test").hidden = !boardMic;  // the microphone test, with the board that has one
$("mic-test-link").href = `/v1/mic${micAt}`;
// Who plays each instrument. The piano: a person at the real piano (its light strip, a
// board linked to this page, lights the keys; a board's microphone hears them), a person on the
// screen's keys, or the virtual pianist (the site plays the part as a person's keys).
// Each is heard, and graded, in every mode; a real piano only by a board's microphone, or
// by its own MIDI (midi.js), which the site hears as the page's keys. The bottles
// (choice.bottles, songs.js): the robot linked to this page, the bottles on screen (the site's
// own rig), or off: the piano plays alone, a song with no bottles.
const BOARD_PIANO = board.lights !== undefined, ROBOT = board.link !== undefined;
const REAL_PIANO = BOARD_PIANO || boardMic;  // a real piano is lit or heard by a board
// What a practice starts with: the board in the address; the other joins once it answers
// (joinOther), so one that is off holds nothing up.
let firstBottles = opened.board.link ? "robot" : "virtual";
let pianist = opened.board.lights || opened.mic ? "real" : "screen";
let pianistChosen = false;  // whether by the person, here
// The size of the site's piano, on screen or the virtual pianist's (a real piano has its
// own keys), chosen on a switch over its keys: Fit (null), the keys around the pianist's
// notes, the part as written; or one of the site's pianos (PIANOS: by keyboard profile,
// its lowest and highest keys), drawn whole, the orchestrator fitting the part onto its
// keys (POST /v1/live, ``piano``). Kept; held while a practice plays.
const PIANOS = /*DUET_PIANOS*/;
const KEPT_SIZE = "play.piano-size";
let size = kept.get(KEPT_SIZE, null);
const sitePiano = () => (pianist === "real" ? null : size);
const keyCount = (id) => PIANOS[id].high - PIANOS[id].low + 1;  // 25
const keysOf = (id) => `${keyCount(id)} keys`;  // "25 keys"
$("piano-size").innerHTML = [["", "Fit", "Fit"], ...Object.keys(PIANOS).map((id) => [id, keyCount(id), keysOf(id)])]
  .map(([id, word, name]) => `<button role="radio" data-size="${id}" aria-label="${name}">${word}</button>`).join("");
function chooseSize(id) {
  size = id;
  kept.set(KEPT_SIZE, id);
  showChoices(); showKeys(); previewScore();
}
for (const b of document.querySelectorAll("[data-size]")) b.onclick = () => chooseSize(b.dataset.size || null);
$("piano-size").onkeydown = (e) => {  // a radio group's arrows: the size before or after, chosen
  const step = { ArrowRight: 1, ArrowDown: 1, ArrowLeft: -1, ArrowUp: -1 }[e.key];
  if (!step) return;
  e.preventDefault();
  const radios = [...$("piano-size").children], next = radios[(radios.indexOf(e.target) + step + radios.length) % radios.length];
  next.click();
  next.focus();
};
choice.bottles = firstBottles;
const found = { lights: null, link: null };  // what each board said when asked (POST /v1/live/board)
let ear = null;  // the MIDI keyboard that hears a real piano (its input's id; null: the board's microphone)
const byMidi = () => pianist === "real" && keyboards.has(ear);
const listened = () => pianist !== "real" || boardMic || byMidi();
// The board a plan file is for: the one linked to this page, else (none, or both) the one
// chosen (the bottle rig or the piano's own board). Sent as it describes itself once it has answered, else
// by name: as the firmware builds it.
$("plan-for").value = opened.board.lights ? "piano" : "rig";
$("plan-for").hidden = BOARD_PIANO !== ROBOT;
async function planFor() {
  const name = $("plan-for").value, which = name === "piano" ? "lights" : "link";
  if (which in board) await askBoard(board, which);  // its bottles or strip may have been set up since
  const described = found[which]?.board;
  // its carriage's speed is its own: by the instrument's file, the bottles could come late
  if (name === "rig" && ROBOT && !described) throw new Error("The bottle rig has not answered yet. A plan file needs to know how fast its carriage is.");
  return described ?? name;
}

function practisedWith() {  // the boards a practice plays on, besides the site's own rig
  const bottles = realBottles() ? { link: board.link, rig_key: board.rig_key, profile: board.profile } : {};
  const keys = pianist === "real" ? { lights: board.lights, lights_key: board.lights_key } : {};
  return { ...bottles, ...keys };
}
function heardBy() {  // the input the site hears the pianist with (null: unheard)
  if (pianist === "virtual") return inputs.virtual;
  if (pianist === "screen") return inputs.browser;
  if (byMidi()) return inputs.browser;
  return boardMic ? inputs.rig_microphone : null;
}
// The keyboards connected, as the browser lists them again: offered beside the board's
// microphone; one chosen that was unplugged gives way to the microphone, else the first.
function keyboardsChanged() {
  if (!keyboards.has(ear)) ear = boardMic ? null : keyboards.keys().next().value ?? null;
  $("ears").innerHTML = [...(boardMic ? [["", "Microphone"]] : []), ...keyboards]
    .map(([id, name]) => `<button data-ear="${esc(id)}">${esc(name)}</button>`).join("");
  for (const b of document.querySelectorAll("[data-ear]")) b.onclick = () => chooseEar(b.dataset.ear || null);
  if (!listened()) mode = "play";
  choosable(!underWay());
  showChoices();
}

// whether a board's microphone hears the pianist: heard the way chosen on the
// Microphone page (hearing.js)
const byMicrophone = () => pianist === "real" && boardMic && !byMidi();

function chooseMode(m) { mode = m; showChoices(); previewScore(); }  // a microphone hears more keys in some
function choosePianist(p) {  // the modes heard follow the pianist
  pianist = p;
  if (p === "real") askMidi();
  if (!listened()) mode = "play";
  choosable(true); showChoices(); showKeys(); previewScore();
}
function chooseEar(id) { ear = id; showChoices(); previewScore(); }
for (const b of document.querySelectorAll("[data-mode]")) b.onclick = () => chooseMode(b.dataset.mode);
for (const b of document.querySelectorAll("[data-pianist]")) b.onclick = () => { pianistChosen = true; choosePianist(b.dataset.pianist); };

function pressed(selector, on) { for (const b of document.querySelectorAll(selector)) b.setAttribute("aria-pressed", on(b)); }
function checked(selector, on) {  // a radio group's choice: the one checked is the one tabbed to
  for (const b of document.querySelectorAll(selector)) { b.setAttribute("aria-checked", on(b)); b.tabIndex = on(b) ? 0 : -1; }
}
function showChoices() {
  pressed("[data-pianist]", (b) => b.dataset.pianist === pianist);
  checked("[data-size]", (b) => (b.dataset.size || null) === size);
  $("piano-size").hidden = $("keys-range").hidden = pianist === "real";
  pressed("[data-bottles]", (b) => b.dataset.bottles === choice.bottles);
  showBottles(pressedWord("[data-bottles]"));
  showHand();
  pressed("[data-mode]", (b) => b.dataset.mode === mode);
  pressed("[data-ear]", (b) => (b.dataset.ear || null) === (byMidi() ? ear : null));
  $("ears").hidden = pianist !== "real" || keyboards.size === 0;  // nothing new without a keyboard
  $("keys-toggle").hidden = pianist !== "screen";  // the computer keys play for a pianist on screen only
  showKeymap(keysWanted);
  $("heard-by").textContent = heardWords();
  $("detection").hidden = pianist !== "real";
  if (stage) showRigLine();
  $("detection").replaceChildren("Pitch detection: ", Object.assign(document.createElement("b"), { textContent: detectionWords() }));
  showStatus();
  showSummary();
}
// Why a choice cannot be made (calls.js unavailable). A practice holds every choice, so its
// tag would say the same on each: it has none.
const WHY = {
  playing: { tag: "", title: "Chosen before Start: held while the practice plays." },
  noRig: { tag: "not linked", title: "No bottle rig linked to this page." },
  unheard: { tag: "not heard", title: "The real piano is heard only by a rig's microphone or a MIDI keyboard, and neither is here." },
};
// What may be chosen: a real instrument only with its board linked to this page.
function choosable(on) {
  const held = on ? null : WHY.playing;
  for (const b of document.querySelectorAll("[data-pianist]")) {
    unavailable(b, held || (b.dataset.pianist === "real" && !REAL_PIANO ? NO_PIANO_RIG : null));
  }
  for (const b of document.querySelectorAll("[data-bottles]")) {
    unavailable(b, held || (b.dataset.bottles === "robot" && !ROBOT ? WHY.noRig : null));
  }
  for (const b of document.querySelectorAll("[data-hand]")) unavailable(b, held);
  for (const b of document.querySelectorAll("[data-mode]")) {
    unavailable(b, held || (b.dataset.mode !== "play" && !listened() ? WHY.unheard : null));
  }
  for (const b of document.querySelectorAll("[data-ear]")) unavailable(b, held);
  for (const b of document.querySelectorAll("[data-size]")) unavailable(b, held);
}

// Whether each board linked to this page answers, as the status bar asks: a light on its
// button, and a line under it only where the board chosen cannot play, saying why.
function showLight(button, linked, answer) {
  const word = document.querySelector(`${button} .word`);
  if (!linked) return;
  word.dataset.light = lit(answer);
  word.title = answer?.detail ?? "checking…";
}
function statusLine(id, text, answer) {
  const line = $(id);
  line.className = `note ${answer ? "bad" : ""}`;
  line.textContent = text;
  if (answer?.update) line.append(" ", updateLink(answer));
}
function boardLine(id, name, answer) {
  if (answer?.answers !== false) return statusLine(id, "");
  statusLine(id, `${name}: ${answer.off ? "not found" : "not ready"} (${answer.detail}).`, answer);
}
function showStatus() {
  showLight("[data-pianist=real]", BOARD_PIANO, found.lights);
  showLight("[data-bottles=robot]", ROBOT, found.link);
  if (pianist === "real" && !BOARD_PIANO) statusLine("piano-status", "No piano rig connected.");
  else boardLine("piano-status", "Piano rig", pianist === "real" ? found.lights : null);
  boardLine("bottles-status", "Bottle rig", realBottles() ? found.link : null);
}
document.addEventListener(BOARD_ASKED, async ({ detail: { which, answer } }) => {
  const before = found[which]?.board;  // as it described itself: it holds while it plays, or is off
  found[which] = { board: before, ...answer };
  showStatus();
  const joined = !(which in opened.board) && await joinOther();
  // for the boards as they are now; else the score stays, with how a practice went
  const described = JSON.stringify(found[which].board) !== JSON.stringify(before);
  if ((joined || described) && $("song").value && !underWay()) previewScore();
});
// The board not in the address, once it answers, plays too: unless the person chose
// otherwise (the bottles on screen or off, another pianist), or a practice plays. Gives
// whether the song is now played on other bottles.
async function joinOther() {
  if (underWay()) return false;
  if (opened.board.link) {
    if (found.lights?.answers && !pianistChosen && pianist !== "real") choosePianist("real");
  } else if (found.link?.answers) {
    firstBottles = "robot";
    if (choice.bottles === "virtual" && bottlesOn() === "robot") return showMadeAs({ bottles: "robot" });
  }
  return false;
}

function heardWords() {  // what hears a pianist at the real piano, in words
  if (byMidi()) return `Heard by ${keyboards.get(ear)}, through this browser.`;
  if (!byMicrophone()) return "";
  return `Heard by the ${BOARD_PIANO ? "piano rig" : "bottle rig"}’s microphone.`;
}
function detectionWords() {  // what finds the notes in the microphone's sound, if one hears
  if (byMicrophone()) return inputs ? HEARINGS[defaultHearing(inputs)].label : "asking the Hub…";
  return byMidi() ? "not needed, the Hub is told each key" : "none, no microphone";
}
// saved meanwhile on the Microphone page: in another tab, or before coming back to this one
addEventListener("storage", showChoices);
addEventListener("pageshow", (e) => e.persisted && showChoices());
const BOTTLES = { robot: "bottle rig", virtual: "bottles on screen", off: "piano solo" };
const pressedWord = (which) => document.querySelector(`${which}[aria-pressed=true]`).firstChild.textContent;
// The choices, on the folded cards' lines and as chips over Start: the song, the level (its button's word), the size of
// the site's piano (none for Fit), the mode, the tempo and the bottles; none until there
// is a song.
function showSummary() {
  $("who-sum").textContent = `${pressedWord("[data-pianist]")} · ${BOTTLES[choice.bottles]}`;
  $("how-sum").textContent = `${MODES[mode].label} · ${$("tempo-out").textContent}`;
  const level = levelChosen().firstChild.textContent;
  const keys = sitePiano() && keysOf(sitePiano());
  const chips = [songTitle(), level, keys, MODES[mode].label, $("tempo-out").textContent, BOTTLES[choice.bottles]];
  $("summary").innerHTML = songTitle() ? chips.filter(Boolean).map((c) => `<span>${esc(c)}</span>`).join("") : "";
}
// How tall the Start bar is (its chips wrap): a phone pins it over the page's foot, which
// leaves room for it.
new ResizeObserver(([bar]) => document.documentElement.style.setProperty("--dock", `${bar.borderBoxSize[0].blockSize}px`)).observe($("dock"));
if (pianist === "real") askMidi();
if (!listened()) mode = "play";
choosable(true);
showChoices();

// The tempo chosen, as a share of the song's (100%: as written), not in beats a minute,
// which mean nothing to many.
function showTempo() { $("tempo-out").textContent = `${$("tempo").value}%`; showSummary(); }
$("tempo").oninput = showTempo;
$("tempo").onchange = () => previewScore();  // once let go: the score at that tempo
showTempo();
let practising = false;  // whether a practice this page started plays
let starting = false;  // whether one is asked for, and the site has not answered yet
const underWay = () => practising || starting;
// What a practice plays, held as chosen from Start until it ends: another choice would
// show what is not played.
function hold(on) { $("add").inert = $("tempo").disabled = $("song").disabled = on; $("start").disabled = on || unplayable !== null; menus(); }
function playing(on) {
  practising = on;
  hold(on); $("stop").disabled = !on;
  $("song-held").hidden = !on;
  foldPanels();
}

// More, and in it the engineering panels (the system as a note goes through it, the wire
// to the rig), folded to their headings while a practice plays, so the song keeps the
// screen; each open or folded as this viewer last had it, playing or not (kept): by
// default More folded, and in it the system open and the wire open on a wide screen.
const PANELS = {
  more: ["duet.play.more", false],
  "way-card": ["duet.play.way", true],
  "log-card": ["duet.play.wire", matchMedia("(min-width: 900px)").matches],
};
const panelKey = (id) => PANELS[id][0] + (practising ? ".playing" : "");
function foldPanels() {
  for (const [id, [, open]] of Object.entries(PANELS)) $(id).open = kept.get(panelKey(id), open && !practising);
}
for (const id of Object.keys(PANELS))  // a tap on the heading: clicked before it toggles
  $(id).querySelector("summary").addEventListener("click", () => kept.set(panelKey(id), !$(id).open));
foldPanels();

// The chosen song's score before Start, as a practice of it would plan it (POST
// /v1/live/planned), asked again as the choices change and once the boards have answered;
// the latest asked is shown, and none over a practice's own. A practice fits the pianist's
// part onto the keys of the piano under the board that lights them: that board, as it
// describes itself (the piano's own with a pianist at it, else the bottle rig), goes too.
function lighting() {
  const by = pianist === "real" && BOARD_PIANO ? found.lights : realBottles() ? found.link : null;
  return by?.board ? { board: by.board } : {};
}
let previews = 0;
async function previewScore() {
  const ask = ++previews;
  if (!songToPlay().song) return;  // being adapted: its score is asked for once it is (showChosen)
  try {
    const planned = await api("/v1/live/planned", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...asked(), mode, ...lighting() }) });
    if (ask !== previews || practising) return;
    planScore(planned, false);
    sayPlayable(null);
  } catch (err) {
    if (ask !== previews || practising) return;
    clearScore();
    sayPlayable(err.code === "SONG_UNPLAYABLE" ? err.message : null);  // else Start says why
  }
}

// A practice this page runs (POST /v1/live), shown from when it is started until another
// is: its id on the site, its stream, its mode and its clock. The clock: the practice's
// time 0 on the page's (performance.now()), from the message that arrived soonest after it
// was written, plus the playout; its timings, from the site; and when it ended. The rig's
// hardware is heard on that clock, and each key is sent with its time on it: one map both
// ways, so its error cancels, and the network's delay up to the playout is no one's. Wait
// mode has none: there the rig answers a key, and sooner is better.
const PLAYOUT_MS = 150;  // what the rig did is heard this much after it could first arrive
const FOLLOW_AGAIN_MS = 1000;
let practice = null;  // the practice shown
// The last practice this tab started: a page opened again no longer shows it, and it plays
// on where nobody hears it, on a rig someone else could have, until this tab starts another.
// A tab duplicated copies its id: the page that shows a practice holds a lock in its name
// while it is open, and what is shown is not left. (A browser that keeps nothing leaves
// one to its end.)
const LEFT = "play.practice";
const lockOf = (id) => `${LEFT}.${id}`;
function tabHas() { try { return sessionStorage.getItem(LEFT); } catch { return null; } }
function shows(id) {
  try { sessionStorage.setItem(LEFT, id); } catch { /* it keeps nothing */ }
  navigator.locks?.request(lockOf(id), () => new Promise(() => {}));  // until the page goes
}
let left = tabHas();
async function stopLeft() {
  if (!left) return;
  const { held } = await navigator.locks?.query() ?? { held: [] };  // none over plain http
  if (!held.some((lock) => lock.name === lockOf(left)))
    await fetch(`/v1/live/${left}/stop`, { method: "POST" });  // over, or forgotten by a Hub that restarted: nothing to stop
  left = null;  // once answered: else the next Start asks again
}
class Practice {
  constructor(mode) {
    this.mode = mode;
    this.id = null;
    this.socket = null;
    this.heard = 0;  // the entries of its stream heard, over every time it was opened
    this.over = false;  // whether its stream said it ended
    this.cut = false;  // whether it ended before the song did
    this.failed = false;  // whether that was a fault, a board's say
    this.boards = [];  // those it plays on, of the ones linked to this page
    this.zero = Infinity;
    this.playout = mode === "wait" ? 0 : PLAYOUT_MS;
    this.timings = [];  // {at_ms, score_ms, rate}: from a moment on its clock, a score time and a rate
    this.until = Infinity;
  }
  get shown() { return this === practice; }
  async start(asked) {  // the site plays it, or a problem is thrown
    await stopLeft();
    this.boards = Object.keys(KEPT_BOARD).filter((which) => which in asked);
    const body = JSON.stringify({ ...asked, mode: this.mode });
    this.id = (await api("/v1/live", { method: "POST", headers: { "Content-Type": "application/json" }, body })).id;
    shows(this.id);
    this.boards.forEach(practisesWith);
  }
  askBoards() { for (const which of this.boards) askBoard(board, which); }  // one of them may be off
  stop() { return api(`/v1/live/${this.id}/stop`, { method: "POST" }); }
  now() { return performance.now() - this.zero; }  // its clock
  msTo(at_ms) { return this.zero + at_ms - performance.now(); }  // how long until a moment on it
  later(ms, then) { setTimeout(() => this.shown && then(), ms); }  // if still shown
  timed(data) {  // one entry of its stream, on its clock
    const at = (data.sent || data.reply || data.rig)?.at_ms;  // written as it happened
    if (at !== undefined) this.zero = Math.min(this.zero, performance.now() - at + this.playout);
    if (data.timing) this.timings.push(data.timing);
  }
  // A key the pianist pressed, with when on its clock once that is known; in wait mode
  // without (heard as it arrives): the rig answers the key, and the clock's error (the
  // soonest message's delay, long on a busy machine) would make it early, not the note's.
  press(m) {
    if (this.socket?.readyState !== WebSocket.OPEN) return;
    const at = this.now();
    this.socket.send(JSON.stringify(at >= 0 && this.mode !== "wait" ? { press: m, at_ms: at } : { press: m }));
  }
  // Its stream, from the first entry not heard yet. The practice plays on when the stream
  // drops (a phone's network, a page put away a while): the page opens it again from
  // there and plays on. A site that restarted no longer has the practice.
  follow() {
    const ws = this.socket = stream(`/v1/live/${this.id}/stream?from=${this.heard}`);
    ws.onmessage = (msg) => {
      if (!this.shown) return;
      const data = JSON.parse(msg.data);
      if (data.error) { this.over = true; lost(); return; }
      if (data.practice) this.over = ["done", "stopped", "failed"].includes(data.practice.state);
      else this.heard++;
      told(this, data);
    };
    ws.onclose = () => {
      if (!this.shown) return;
      if (!this.over) {
        $("play-note").textContent = "Reconnecting…";
        this.later(FOLLOW_AGAIN_MS, () => this.follow());
        return;
      }
      this.until = performance.now();
      waitsForThePianist(false);  // a practice over waits for no one
      wake();
      playing(false);
      $("log-card").classList.remove("live");
      if (this.failed) this.askBoards();
    };
  }
}
function told(p, data) {  // one entry of a practice's stream, to each view, at its time on the stage
  wake();
  p.timed(data);
  heardScore(data);
  const at = (data.sent || data.reply || data.rig || data.heard || data.timing)?.at_ms;
  if (at !== undefined) p.later(p.msTo(at), () => wentThrough(data));
  if (data.rig) setTimeout(() => heard(data.rig), p.msTo(data.rig.at_ms));
  if (data.heard && pianist === "virtual") p.later(p.msTo(data.heard.at_ms), () => { if (!p.cut) sounded(data.heard); });
  if (data.sent || data.reply || data.rig) logWire(data);
  if (!data.practice) return;
  showPractice(data.practice);
  p.failed = data.practice.state === "failed";
  p.cut = p.failed || data.practice.state === "stopped";
  if (p.cut) liftPianist();
}
function lost() {
  $("play-note").className = "note bad";
  $("play-note").textContent = "This practice was lost: the Hub restarted. Press Start to play again.";
}

function reset() {  // a new practice, shown: each view shows nothing of the last
  sound.start();
  piano.load();
  practice = new Practice(mode);
  $("result-card").hidden = true; $("play-note").className = "note"; $("play-note").textContent = "Starting…";
  resetStage();
  clearWire();
  freshScore();
  clearWay(true);
  return practice;
}
function asked() {  // what a practice is asked to play, as chosen: the song, on which boards, how fast, heard how
  const piano = sitePiano() ? { piano: sitePiano() } : {};
  const hearing = byMicrophone() && inputs ? { hearing: defaultHearing(inputs) } : {};  // a way hears its own keys
  return { ...songToPlay(), ...practisedWith(), ...piano, ...hearing, tempo: $("tempo").value / 100, input: heardBy() };
}
async function request(p) {  // whether the site plays it, saying why not
  try {  // Start always plays: one rig, so it stops what plays
    await p.start({ ...asked(), take_over: true, show_next: showNext });
    return true;
  } catch (err) {
    $("play-note").className = "note bad";
    $("play-note").textContent = problemText(err);
    p.askBoards();
    return false;
  }
}
function begin(p) { playing(true); p.follow(); }
// The song in view as it plays: the stage scrolled to the top of the screen, where on a
// wide screen it stays (sticky) while the controls beside it scroll
const toTheStage = () => scrollTo({ top: scrollY + document.querySelector(".grid").getBoundingClientRect().top - 8 });
$("start").onclick = async () => {
  toTheStage();
  const p = reset();
  starting = true;
  hold(true);
  const plays = await request(p);
  starting = false;
  if (plays) begin(p); else hold(false);
};
$("stop").onclick = () => practice.stop();
function showPractice(p) {
  $("log-card").classList.toggle("live", p.state === "playing");
  $("play-note").className = p.state === "failed" ? "note bad" : "note";
  $("play-note").textContent = practiceText(p);
  if (p.state === "done" && p.detail) { $("result").textContent = p.detail; $("result-card").hidden = false; }
}

// watching a practice another page runs: its rig, drawn as it plays; no keys heard
function watch(id, song) {
  size = null;  // at Fit, as the song is written: a watcher has no switch, and keeps the size it had
  showSong(song, AS_WRITTEN);
  stream(`/v1/live/${id}/stream?watch=true`).onmessage = (msg) => { const data = JSON.parse(msg.data); if (data.rig) heard(data.rig); };
  $("hear").onclick = () => { sound.start(); $("hear").hidden = true; };
  $("hear").hidden = false;  // offered once a tap on it is heard
}

