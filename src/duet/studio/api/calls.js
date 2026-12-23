// The Hub's API from its pages: an answer's JSON, or its problem thrown as an Error with
// the problem's code; long work answered as it goes (duet.studio.api.streams), a JSON
// line a stage, the last its result or what stopped it; a practice's or a job's stream;
// and a count, a problem and a practice's state in words. Shared by the pages that call
// it (duet.studio.api.routes.play.calls_js).
async function api(path, options = {}) { return answered(await fetch(path, options)); }
async function answered(reply) {  // a reply's JSON body, or its problem thrown
  const body = reply.status === 204 ? null : await reply.json();
  if (!reply.ok) {
    const detail = Array.isArray(body?.detail) ? body.detail.map((d) => d.msg).join("; ") : body?.detail;
    throw Object.assign(new Error(detail || reply.statusText), { code: body?.code });
  }
  return body;
}
async function streamed(path, options, stage) {  // the result; stage(name, fraction) as it goes
  const reply = await fetch(path, options);
  if (!reply.ok) return answered(reply);  // refused before it began
  const reader = reply.body.pipeThrough(new TextDecoderStream()).getReader();
  let text = "";
  for (;;) {
    const { value, done } = await reader.read();
    if (done) throw new Error("the site stopped before it answered");
    text += value;
    const lines = text.split("\n");
    text = lines.pop();
    for (const line of lines.map((l) => JSON.parse(l))) {
      if (line.result) return line.result;
      if (line.problem) throw Object.assign(new Error(line.problem.detail), { code: line.problem.code });
      stage(line.stage, line.progress);
    }
  }
}
function stream(path) {  // the site's WebSocket at ``path``: a practice's or a job's stream
  return new WebSocket(`${location.protocol === "https:" ? "wss" : "ws"}://${location.host}${path}`);
}
const count = (n, one, many = one + "s") => `${n} ${n === 1 ? one : many}`;  // "1 note", "3 notes"
function problemText(err) {  // a problem in words: the rig busy is one person at a time, by design
  return err.code === "PRACTICE_BUSY" ? `Rig busy: ${err.message}` : err.message;
}
// where the site says how to update a board's firmware, as a link: for a board that
// answered with another protocol (POST /v1/live/board's ``update``)
function updateLink(answer) {
  const link = document.createElement("a");
  link.href = answer.update; link.textContent = "Update its firmware";
  return link;
}
const PLAYOUT_MS = 150;  // what a rig struck, a page sounds this much after it could first arrive
// a practice's state in words (GET /v1/live/{id}); one that failed says why
const PRACTICE_WORDS = { connecting: "Connecting to the rig…", playing: "Playing…", done: "Done.", stopped: "Stopped.", failed: "It could not play." };
function practiceText(practice, words = PRACTICE_WORDS) {
  return words[practice.state] + (practice.state === "failed" ? ` ${practice.detail}` : "");
}

// The board that opened a page (its own page's "Open the piano on the server"), as the
// address's fragment says: how the server reaches it (link, rig_key and profile for a rig
// with a carriage; lights and lights_key for a piano's own board), and mic when its
// microphone hears the pianist. An address without a fragment gives no board.
function boardGiven() {
  const given = new URLSearchParams(location.hash.slice(1));
  const fields = ["link", "rig_key", "profile", "lights", "lights_key"].filter((k) => given.has(k));
  return { board: Object.fromEntries(fields.map((k) => [k, given.get(k)])), mic: given.has("mic") };
}
// What POST /v1/live/board asks about the board ``which`` of those given: the piano's own
// board ("lights") or the rig's ("link").
function boardAsk(board, which) {
  return which === "lights" ? { link: board.lights, key: board.lights_key }
    : { link: board.link, key: board.rig_key, profile: board.profile };
}
