// The Microphone page's test: it listens, with virtual bottles in the background if asked.
function showListening(l) {
  if (keyboard) Object.assign(keyboard, { device_id: l.device_id, link: l.link });  // the board whose microphone listens
  const heardBy = pianist === "virtual" ? "the virtual pianist" : pianist === "screen" ? "this device's microphone" : `${l.board} ${l.device_id} at ${l.link}`;
  $("board").textContent = `Listening: ${heardBy} (${HEARINGS[l.heard_on].label}).`;
}

// a practice that only listens, in words
const LISTENING_WORDS = { connecting: "Connecting…", playing: "Listening…", stopped: "Stopped.", done: "Stopped.", failed: "It could not listen." };
function showState(p) {
  $("state").className = p.state === "failed" ? "note bad" : "note";
  $("state").textContent = practiceText(p, LISTENING_WORDS);
}

function running(on) {
  $("start").disabled = on; $("stop").disabled = !on;
  busy(on);
}

$("start").onclick = async () => {
  sound.start();  // a tap lets the page make sound
  piano.load();
  $("state").className = "note"; $("state").textContent = "Starting…";
  busy(true);  // the browser may ask first
  try {
    if (pianist === "screen") closeMicrophone = await openMicrophone();
    listening = await api("/v1/live/listen", { method: "POST", headers: { "Content-Type": "application/json" }, body: JSON.stringify({ ...board, hearing }) });
  } catch (err) {
    closed();
    busy(false);
    $("state").className = "note bad";
    $("state").textContent = err.name === "NotAllowedError" ? "The browser was not allowed to use the microphone: allow it in the browser's settings for this page." : problemText(err);
    return;
  }
  running(true);
  judging();
  zero = Infinity;
  const ws = stream(`/v1/live/${listening.id}/stream`);  // Start stays off until it closes
  ws.onmessage = (msg) => {
    const data = JSON.parse(msg.data);
    const at = (data.sent || data.reply || data.rig || data.listening)?.at_ms;  // written as it happened
    if (at !== undefined) clockFrom(at);
    if (data.listening) {
      showListening(data.listening);
      tellHub = ws;
      if (pianist === "virtual") for (const k of KEYS.scripted) played(k.pitch, at + k.at_ms);
    }
    if (data.heard) heard(data.heard);
    if (data.practice) showState(data.practice);
  };
  ws.onclose = () => {
    tellHub = null;
    closed();
    running(false);
    notJudged();
    if (presses.length || wrong) showScore();
  };
};

// The page's clock on the practice's: its log's start, by the soonest entry to come.
let tellHub = null, zero = Infinity;  // the listening's stream, while it hears
const clockFrom = (at_ms) => { zero = Math.min(zero, performance.now() - at_ms); };
const latency = () => (sound.ctx.outputLatency || 0) * 1000;  // a sound's way to the speaker

// The xylophone in the background: while it listens with bottles chosen, a virtual bottle
// is struck every BOTTLE_MS, on a new note each time, as loud as on the Play page. The Hub
// is told of each, with when it sounds, as a practice tells the microphone of the rig's.
const BOTTLE_MS = 900, BOTTLE_STEP = 3;  // the next note, so many bottles on
let struck = 0;
setInterval(() => {
  if (!tellHub || !$("background-bottles").checked) return;
  const pitch = KEYS.bottles[struck++ * BOTTLE_STEP % KEYS.bottles.length];
  sound.note(pitch, "bottle", SCRIPT.decay_s);
  tellHub.send(JSON.stringify({ bottle: pitch, at_ms: performance.now() + latency() - zero }));
}, BOTTLE_MS);
$("background-bottles").onchange = () => sound.start();  // a tap lets the page make sound

$("stop").onclick = () => listening && api(`/v1/live/${listening.id}/stop`, { method: "POST" });
