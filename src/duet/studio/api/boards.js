// The boards a page is linked to: the piano rig ("lights") and the bottle rig ("link"), each
// with its key, and how the server is asked about one. Needs kept.js. Put in the status bar,
// which asks each board whether it answers, and in the pages that practise with them.

// The board that opened a page (its own page's "Open the piano on the server"), as the
// address's fragment says: how the server reaches it (link, rig_key and profile for a rig
// with a carriage; lights and lights_key for a piano's own board), and mic when its
// microphone hears the pianist. An address without a fragment gives no board.
function boardGiven(fragment = location.hash) {
  const given = new URLSearchParams(fragment.slice(1));
  const fields = ["link", "rig_key", "profile", "lights", "lights_key"].filter((k) => given.has(k));
  return { board: Object.fromEntries(fields.map((k) => [k, given.get(k)])), mic: given.has("mic") };
}

// Each board opens the site from a page of its own. The fragment each opened it with is
// kept, and the other one's goes with the address's: a practice may play on both. It holds
// the board's key, so one not opened from or practised with (practisesWith) for two days is
// forgotten, by any page.
const KEPT_BOARD = { link: "duet.bottle-rig", lights: "duet.piano-rig" };
const KEEP_BOARD_MS = 2 * 24 * 60 * 60 * 1000;
const keepBoard = (which, fragment) => kept.set(KEPT_BOARD[which], { fragment, used: Date.now() });
function keptBoard(which) {  // its fragment ("": none)
  const { fragment = "", used = 0 } = kept.get(KEPT_BOARD[which], {});
  if (Date.now() - used < KEEP_BOARD_MS) return fragment;
  kept.forget(KEPT_BOARD[which]);
  return "";
}
function otherBoard(opened) {  // the fragment kept of the board the address does not name ("": none)
  const fragments = Object.fromEntries(Object.keys(KEPT_BOARD).map((which) => [which, keptBoard(which)]));
  const given = Object.keys(KEPT_BOARD).filter((which) => which in opened.board);
  if (given.length !== 1) return "";
  const other = given[0] === "link" ? "lights" : "link";
  keepBoard(given[0], location.hash);
  return fragments[other];
}
function practisesWith(which) {  // a practice on the board ``which`` started: kept on, if it is kept
  const fragment = keptBoard(which);
  if (fragment) keepBoard(which, fragment);
}
// The boards linked to this page, as boardGiven gives one: the address's (``opened``) and
// the other one kept. ``micAt``: the fragment of the one whose microphone hears the pianist.
function linkedBoards() {
  const opened = boardGiven(), other = otherBoard(opened);
  return { ...boardGiven(`${location.hash}&${other.slice(1)}`), opened, micAt: opened.mic ? location.hash : other };
}

// What POST /v1/live/board asks about the board ``which`` of those given: the piano's own
// board ("lights") or the rig's ("link").
function boardAsk(board, which) {
  return which === "lights" ? { link: board.lights, key: board.lights_key }
    : { link: board.link, key: board.rig_key, profile: board.profile };
}
// What whoever asks a board (askBoard: the status bar, by itself; a page, when it needs to
// know) tells the bar and its page, an event on the document:
// ``{which, answer}``, the answer as POST /v1/live/board gives it.
const BOARD_ASKED = "duet-board-asked";
const ASK_MS = 8000;  // how long an answer is waited for
async function boardAnswer(board, which) {
  try {
    const r = await fetch("/v1/live/board", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(boardAsk(board, which)), signal: AbortSignal.timeout(ASK_MS) });
    const said = await r.json();
    return r.ok ? said : { answers: false, detail: said.detail };  // refused: its key, say
  } catch {
    return { answers: false, off: true, detail: "this site could not ask it" };
  }
}
async function askBoard(board, which) {
  const answer = await boardAnswer(board, which);
  document.dispatchEvent(new CustomEvent(BOARD_ASKED, { detail: { which, answer } }));
}
// A board that dialed in is asked over the link this site has with it. One at an address of
// its own (ws://, tcp://) is given up by whoever plays on it to the last that connects: asked
// by itself only by a page that practises with it (<body data-practises>), until it is
// ready; then when a plan file is saved for it, and when a practice on it fails.
const dialedIn = (link) => link.startsWith("rig://");
const askedHere = (link) => dialedIn(link) || "practises" in document.body.dataset;
const askedAgain = (link, answer) => dialedIn(link) || answer?.answers !== true;
// Its light: on for a board that answers, or plays (``answers`` null: not asked then).
const lit = (answer) => (answer && answer.answers !== false ? "on" : "off");
