// Who plays on the Microphone page, and what each needs: the way in, so it comes last.
// One at a time: it listens, learns or records, the way it hears held meanwhile. Learning and
// recording need a real piano whose board answered (``keyboard``), and say so without one.
let held = false;
function busy(on) {
  held = on;
  for (const id of ["start", "ways"]) $(id).disabled = on;
  for (const id of ["learn", "record", "forget"]) $(id).disabled = on || !keyboard;
  for (const note of document.querySelectorAll(".needs-rig")) note.hidden = keyboard !== null;
  offerPianist();
}
// Why the real piano cannot be listened to: no piano rig in the address, or one with no microphone.
const NOT_HEARD = given.lights === undefined ? NO_PIANO_RIG : { tag: "not heard", title: "The piano rig linked to this page has no microphone." };
function offerPianist() {
  for (const b of document.querySelectorAll("[data-pianist]")) {
    const off = held || !pianists[b.dataset.pianist];
    unavailable(b, !off ? null : b.dataset.pianist === "real" && !mic ? NOT_HEARD : { title: "" });
  }
}

// the board in the address, as the Play page has it: the one whose microphone listens
async function showBoard() {
  const asked = board, ask = boardAsk(board, board.lights !== undefined ? "lights" : "link");
  $("board").textContent = `Rig: ${ask.link}`;
  try {
    const answer = await api("/v1/live/board", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify(ask) });
    if (board !== asked) return;  // the virtual pianist was chosen meanwhile
    $("board").textContent = `Rig: ${ask.link} (${answer.detail}).`;
    if (answer.update) $("board").append(" ", updateLink(answer));
    if (answer.answers) offerLearning(answer);
  } catch (err) {
    if (board === asked) $("board").textContent = `Rig: ${ask.link} (${err.message}).`;
  }
}

// Who plays, as the Play page names them: a person at the real piano, heard by the board in
// the address; a person at the piano on the page, heard by this device's microphone; or
// the virtual pianist, heard by the site's own simulated rig.
const NO_PIANO = "Needs a real piano: choose Real, with the rig connected.";
const PIANISTS = {
  real: { board: given, try: "Start, then play some keys, on the piano or on the one below: each note heard lights its key." },
  screen: { board: { link: KEYS.page }, without: { hub: NO_PIANO, rig: NO_PIANO },
    says: "The piano on this page, through this device's speaker, heard by its own microphone: no rig is needed. Turn the volume up, and use no headphones.",
    try: "Start, allow the microphone, then tap keys below. Each is marked: green, heard; red, missed or not played. A shaded key is not counted." },
  virtual: { board: {}, says: "A simulated piano on the Hub: no rig is needed.",
    try: "Start: the virtual pianist plays C4, E4 and G4. Each is marked: green, heard; red, missed or not played." },
};
async function listenTo(chosen) {
  pianist = chosen;
  board = PIANISTS[pianist].board;
  for (const b of document.querySelectorAll("[data-pianist]")) b.setAttribute("aria-pressed", b.dataset.pianist === pianist);
  $("try").textContent = PIANISTS[pianist].try;
  playable(pianist !== "virtual");
  $("background-note").textContent = pianist === "virtual" ? "Bottles need a piano that sounds in the room: the virtual pianist's microphone does not hear this device's speaker."
    : "With bottles, this device's speaker plays the xylophone. The Hub should leave it out: a key that lights but was not played is a mistake.";
  // nothing of the one before
  keyboard = null;
  busy(held);
  for (const id of ["kept", "learned-count", "asking", "recording-state"]) $(id).textContent = "";
  $("learned").replaceChildren();
  $("forget").hidden = $("downloaded").hidden = true;
  $("state").textContent = "";
  judging();
  for (const key of $("piano").children) key.classList.remove("learned");
  const named = await micInputs(board);
  if (pianist !== chosen) return;
  inputs = named;
  hearing = defaultHearing(inputs);
  drawWays();
  offerWay();
  offerSaving();
  $("choosing").hidden = $("test").hidden = false;
  inView(60, true);  // the middle of the piano first
  if (pianist === "real") return showBoard();
  $("board").textContent = PIANISTS[pianist].says;
}
for (const b of document.querySelectorAll("[data-pianist]")) b.onclick = () => listenTo(b.dataset.pianist);

// who there is to listen to: with a microphone in the address, the real piano, at once; and
// the virtual pianist, once the site has said whether its own rig is one (it asks that rig)
async function offerPianists() {
  $("no-rig").hidden = mic;
  $("no-microphone").hidden = canHear;
  pianists.screen = canHear;
  if (mic) listenTo("real");
  const own = (await api("/v1/deployed")).rig;
  pianists.virtual = own !== null && own.simulated !== false;
  offerPianist();
  if (!mic && (pianists.virtual || canHear)) listenTo(pianists.virtual ? "virtual" : "screen");
}
