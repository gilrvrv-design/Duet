// the system as a note goes through it ----------------------------------------------------
// Each part lights as it works, when the stage shows it: the piano when the Hub hears a
// key, the conductor as it sends the rig a command and while it waits for the pianist, the
// carriage while it moves, the solenoid as it strikes, the bottle as it rings. A part that
// did its work more than WAY.late_ms after its time stays marked late; one the rig reports
// a fault about (WAY.faults), failed. Each says what it did last, or what went wrong.
const WAY = /*DUET_WAY*/;
const LIT_MS = 200;  // a part that works for a moment is lit this long
// each part's state: lit (how many of its works are lit now), held (what it does until
// told otherwise), what it did last, its mark (late or failed), why it does nothing
const way = { parts: {}, due: {} };
const part = (key) => (way.parts[key] ||= { lit: 0, held: "", did: "", mark: null, idle: WAY.parts.find((p) => p.key === key).what });
function stateOf(p) {
  if (p.lit || p.held) return { state: "now", detail: p.held || p.did };
  return p.mark ?? (p.did ? { state: "passed", detail: p.did } : { state: "waiting", detail: p.idle });
}
function showWay() {
  drawBoxes($("way"), WAY.parts, Object.fromEntries(Object.entries(way.parts).map(([key, p]) => [key, stateOf(p)])));
}
function works(key, did, ms = LIT_MS, late = false) {  // late: ``did`` says how late
  const p = part(key);
  p.did = did; p.lit++;
  if (late && p.mark?.state !== "failed") p.mark = { state: "late", detail: did };
  setTimeout(() => { p.lit--; showWay(); }, Math.max(ms, LIT_MS));
  showWay();
}
function holds(key, held) { part(key).held = held; showWay(); }
function faulted(key, detail) { part(key).mark = { state: "failed", detail }; showWay(); }
function clearWay(started) {  // a new practice: what the last one left to do is not shown
  // when the carriage was to leave, and the striker to fire, for each note sent, in order,
  // until the rig does it
  Object.assign(way, { parts: {}, due: { ready_at: [], ring_at: [] } });
  if (started && !heardBy()) part("piano").idle = "nobody is listened to";
  if (started && alone()) for (const key of ["carriage", "solenoid", "bottle"]) part(key).idle = "off: the piano plays alone";
  showWay();
}
// The command a report of the rig's is of: the last of its kind sent, due by when it was
// done (the rig does a command at its time, or at once if it came after it). Those due
// before it were never done: refused, or skipped (a fault, or a strike with no pulse).
// None: the rig did it of its own accord.
function commandOf(kind, done_ms) {
  const sent = way.due[kind], i = sent.findLastIndex((d) => d.due <= done_ms + WAY.late_ms);
  return i < 0 ? null : sent.splice(0, i + 1).at(-1);
}
const inMs = (t) => `${Math.round(t)} ms`;
function wentThrough(data) {  // one entry of the practice's stream, when the stage shows it
  if (data.heard) works("piano", `${nameOf(data.heard.pitch)} heard`);
  else if (data.timing) {
    // as of now (a timing may come through after a later one), or of its own moment (a
    // timer may fire a hair before it)
    waitsForThePianist(waitsAt(Math.max(performance.now(), practice.zero + data.timing.at_ms)));
    if (practice.mode === "follow") works("conductor", `follows the pianist: tempo ${Math.round(100 * data.timing.rate)}%`);
  } else if (data.sent) {
    const { message: m, hub_us, at_ms } = data.sent;
    if (m.type === "heartbeat" || m.type === "time_ping") return;
    if (!("t_us" in m)) return works("conductor", `sends ${m.type}`);
    // A note's command sent after the rig's time to act on it is the conductor's lateness, but in wait mode,
    // where what answers the pianist's key is timed at the key: a moment ago. The rig is
    // late if it does one later than it was due, or than it was sent.
    const due = at_ms + (m.t_us - hub_us - (m.type === "ring_at" ? stage.rig.latency_us : 0)) / 1000, after = at_ms - due, judged = m.type in way.due;
    const late = judged && practice.mode !== "wait" && after > WAY.late_ms;
    if (judged) way.due[m.type].push({ due: Math.max(due, at_ms) });
    works("conductor", late ? `sent ${m.type} ${inMs(after)} after its time` : `sends ${m.type}, due in ${((due - at_ms) / 1000).toFixed(2)} s`, LIT_MS, late);
  } else if (data.reply) {
    const m = data.reply.message;
    if (m.type === "fault") faulted(WAY.faults[m.code], `${m.code}: ${m.detail}`);
    else if (m.type === "ack" && m.status !== "ok") faulted("conductor", `refused: ${m.status}`);
  } else if (data.rig) wentOnTheRig(data.rig);
}
function waitsForThePianist(waits) {  // as the practice's timing says, when it says it
  if (waits === !!part("conductor").held) return;
  holds("conductor", waits ? "waits for the pianist" : "");
  if (!waits && !practice.over) works("conductor", "heard the pianist: plays on");
}
function wentOnTheRig(r) {  // what the rig's hardware did, against when it was due
  if (r.kind === "move" && r.to < 0) holds("carriage", "homes: toward the sensor");  // the motor end
  else if (r.kind === "position") { holds("carriage", ""); works("carriage", "homed"); }
  else if (r.kind === "move") {
    const sent = commandOf("ready_at", r.done_ms), off = sent && r.done_ms - sent.due, late = off > WAY.late_ms;
    const where = r.to === 0 ? "home" : nameOf(bottleAt(r.to).midi);
    works("carriage", late ? `left for ${where} ${inMs(off)} late` : `to ${where}`, travel(r).total * 1000, late);
  } else if (r.kind === "strike") {
    const sent = commandOf("ring_at", r.done_ms), off = sent && r.done_ms - sent.due, late = off > WAY.late_ms;
    const name = nameOf(bottleAt(r.position).midi);
    works("solenoid", late ? `struck ${name} ${inMs(off)} late` : `strikes ${name}`, LIT_MS, late);
    practice.later(stage.rig.latency_us / 1000,
      () => works("bottle", late ? `${name} sounded ${inMs(off)} late` : `${name} rings`, stage.rig.decay_us / 1000, late));
  }
}
clearWay(false);
