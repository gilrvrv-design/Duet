// The Duet web app, served by the device itself (docs/device-api.md). Plain JavaScript,
// no build step: what is here is what the board serves.
"use strict";

const POLL_MS = 1000;
const SERVER_CHECK_MS = 30000;  // how often the servers are checked again
const DEVICE_TIMEOUT_MS = 5000;  // the rig answers on its own network, quickly
const UPLOAD_TIMEOUT_MS = 60000;  // a long song or MIDI file over slow Wi-Fi
const SERVER_TIMEOUT_MS = 8000;  // a server that takes longer counts as not answering
const REPERTOIRE_SIZE = 20;  // duets shown from a server's repertoire

// What each feature and channel means to a person; a board reports which it has.
const FEATURES = {
  wifi: ["Wi-Fi link to the Hub", "No Wi-Fi: the Hub connects over USB serial"],
  flash: ["The setlist stays stored when the power is off", "The setlist is kept in memory and lost at power-off"],
  play_button: ["A play button on the rig", "No play button: play from this page"],
  estop_button: ["A hardware emergency stop", "No hardware emergency stop: use the button on this page"],
  "orchestrator-lite": [
    "MIDI files are planned on the rig, with no server",
    "No MIDI planning on this board: load plan files from the Hub, or use a server",
  ],
};
const CHANNELS = {
  carriage_striker: () => "A bot plays the bottles (carriage and striker)",
  led_strip: (c) => `Lights show the pianist's keys (${c.count} LEDs)`,
  midi_out: () => "A bot plays a digital piano over MIDI",
  microphone: () => "A microphone hears the pianist",
};
const NO_MICROPHONE = "No microphone to hear the pianist";
// A channel is there; a microphone with no samples a second is not wired.
const wired = (c) => c.kind !== "microphone" || c.count > 0;
const STATES = { idle: "Ready", homing: "Getting ready…", playing: "Playing" };
const PRACTICE_STATES = {
  connecting: "Connecting to the rig…",
  playing: "Playing",
  done: "Done",
  stopped: "Stopped",
  failed: "Could not play",
};

// What the page knows, as last heard.
const state = {
  info: null,  // the rig's /api/info
  songsKey: null,  // the song list as last shown, to redraw it only when it changes
  titles: {},  // slot -> title of each stored song
  slots: 0,  // how many slots the rig has
  settings: null,  // the rig's settings
  serverChecks: [],  // [{url, state: "up" | "down" | "failing", detail}]
  repertoireUrl: null,  // the server whose repertoire is shown
  practice: null,  // {url, duet, view}: the practice chosen, as its server last said
  calibrating: false,  // the calibration lights are on
  preview: null,  // the timer that lights them again after a change
};

// Talking to the rig and to servers -------------------------------------------------
// Every call goes through call(): a timeout, the answer checked, and a failure reported
// one way, as a Failure that says what went wrong in words for the person.

class Failure extends Error {
  constructor(message, answered) {
    super(message);
    this.answered = answered;  // false: nothing came back (off, unreachable, too slow)
  }
}

async function call(url, { method = "GET", body, type, timeoutMs, pin }) {
  const headers = {};
  if (type) headers["Content-Type"] = type;
  if (pin) headers["X-Duet-PIN"] = pin;
  let reply;
  try {
    reply = await fetch(url, { method, body, headers, signal: AbortSignal.timeout(timeoutMs) });
  } catch {
    throw new Failure("did not answer", false);
  }
  const json = (reply.headers.get("Content-Type") || "").includes("json");
  const answer = json ? await reply.json() : await reply.text();
  if (!reply.ok) {
    if (reply.status === 403) askForPin();  // the rig has a PIN, and this was not it
    // The rig says {"error": ..}; a server, a problem with its "detail".
    throw new Failure(answer.error || answer.detail || `error ${reply.status}`, true);
  }
  return answer;
}

function device(method, path, options = {}) {
  return call(path, { method, timeoutMs: DEVICE_TIMEOUT_MS, pin: storedPin(), ...options });
}

// The rig's PIN, as entered on this visit: changes need it once one is set. Kept for the
// tab only (sessionStorage), and only in this browser.
const PIN_KEY = "duet-pin";

function storedPin() {
  try {
    return sessionStorage.getItem(PIN_KEY) || "";
  } catch {
    return "";
  }
}

function rememberPin(pin) {
  try {
    if (pin) sessionStorage.setItem(PIN_KEY, pin);
    else sessionStorage.removeItem(PIN_KEY);
  } catch {
    // storage blocked: the PIN is asked again when needed
  }
}

function askForPin() {
  rememberPin("");
  $("unlock").hidden = false;
}

function unlock(event) {
  event.preventDefault();
  rememberPin($("pin").value);
  $("pin").value = "";
  $("unlock").hidden = true;
  say("Unlocked for this visit. Try again.", "ok");
}

function server(url, path, options = {}) {
  return call(`${url}${path}`, { timeoutMs: SERVER_TIMEOUT_MS, ...options });
}

function asJson(data) {
  return { body: JSON.stringify(data), type: "application/json" };
}

// Showing things --------------------------------------------------------------------

const $ = (id) => document.getElementById(id);

// An element with its properties and children: el("span", {className: "name"}, "Rain").
function el(tag, props = {}, ...children) {
  const node = Object.assign(document.createElement(tag), props);
  node.append(...children);
  return node;
}

function button(text, label, onClick) {
  const b = el("button", { type: "button", className: "secondary", textContent: text });
  b.setAttribute("aria-label", label);
  b.addEventListener("click", onClick);
  return b;
}

function options(select, items) {  // items: [value, text]
  select.replaceChildren(...items.map(([value, text]) => el("option", { value, textContent: text })));
}

function say(text, kind = "error") {
  const message = $("message");
  message.textContent = text;
  message.dataset.kind = kind;
  message.setAttribute("role", kind === "error" ? "alert" : "status");
  message.hidden = !text;
}

function songLabel(slot) {
  return state.titles[slot] || `the plan in slot ${slot}`;
}

// The rig --------------------------------------------------------------------------

// A command from a button; says why if the rig refuses it.
async function command(path) {
  try {
    await device("POST", path);
    say("");
  } catch (failure) {
    say(`The rig refused: ${failure.message}.`);
  }
  await refresh();
}

function showState(info) {
  const pill = $("state");
  const busy = info.state !== "idle";
  pill.dataset.state = info.estopped ? "estop" : info.state;
  pill.textContent = info.estopped
    ? "Emergency stop"
    : info.state === "playing"
      ? `Playing ${songLabel(info.slot)}`
      : STATES[info.state];
  $("stop").hidden = !busy;
  for (const li of $("songs").children) {
    li.toggleAttribute("data-playing", busy && Number(li.dataset.slot) === info.slot);
    li.querySelector("button").disabled = busy || info.estopped;
  }
}

function showSongs(songs) {
  state.titles = Object.fromEntries(songs.map((s) => [s.slot, s.title]));
  showSlots();
  $("songs").replaceChildren(
    ...songs.map(({ slot }) => {
      const play = button("Play", `Play ${songLabel(slot)}`, () =>
        command(`/api/setlist/${slot}/play`),
      );
      const li = el("li", {}, el("span", { className: "name", textContent: songLabel(slot) }), play);
      li.dataset.slot = slot;
      return li;
    }),
  );
  $("no-songs").hidden = songs.length > 0;
}

function showBoard(info) {
  const { hello, channels } = info;
  offerMidi(hello.features.includes("orchestrator-lite"));
  offerPiano(channels);
  $("device").textContent = `${hello.device_id} · ${hello.board}`;
  const items = [
    ...channels.map((c) => (wired(c) ? [true, CHANNELS[c.kind](c)] : [false, NO_MICROPHONE])),
    ...Object.entries(FEATURES).map(([name, [has, lacks]]) => {
      const present = hello.features.includes(name);
      return [present, present ? has : lacks];
    }),
  ];
  $("abilities").replaceChildren(
    ...items.map(([present, text]) => {
      const mark = el("span", { className: "mark", textContent: present ? "✓" : "–" });
      mark.setAttribute("aria-hidden", "true");
      const li = el("li", {}, mark, text);
      li.toggleAttribute("data-missing", !present);
      return li;
    }),
  );
}

async function refresh() {
  let info, setlist;
  try {
    [info, setlist] = await Promise.all([device("GET", "/api/info"), device("GET", "/api/setlist")]);
  } catch {
    $("state").dataset.state = "offline";
    $("state").textContent = "Not answering";
    return;
  }
  state.slots = setlist.slots;
  const songsKey = JSON.stringify(setlist.plans);
  if (state.songsKey !== songsKey) {
    showSongs(setlist.plans);
    state.songsKey = songsKey;
  }
  if (state.info === null) showBoard(info);
  if (state.info?.network !== info.network) placeSettings(info.network === "setup");
  state.info = info;
  showState(info);
  showDial(info.dial);
}

// The server the rig dials (docs/device-api.md, "Dialing a server").
function showDial(dial) {
  $("dial-note").hidden = dial.state === "off";
  $("dial-note").textContent =
    dial.state === "connected"
      ? `Linked to ${dial.server}: it reaches the rig from anywhere.`
      : `Dialing ${dial.server}…`;
}

// How the server at ``url`` reaches this board for a practice: over the link the board
// dialed to it, if it is that server and the page may see the board's key (no PIN, or it
// was given), else at its address on this network. A board without a carriage (a piano's
// own, with its LED strip) shows the pianist's lights while the server's own rig plays.
function practiceLink(url) {
  const { dial, link } = state.info;
  const through = dial.state === "connected" && dial.server === url && dial.key !== undefined;
  const board = through ? { link: dial.link, key: dial.key } : { link };
  return hasCarriage()
    ? { link: board.link, rig_key: board.key }
    : { lights: board.link, lights_key: board.key };
}

function hasCarriage() {
  return state.info.channels.some((c) => c.kind === "carriage_striker");
}

// Songs: the slot to put one in, and loading one -----------------------------------

// The slots to put a song into; with none chosen, the first free one.
function showSlots() {
  const select = $("slot");
  const chosen = select.value;
  const all = Array.from({ length: state.slots }, (_, slot) => slot);
  options(
    select,
    all.map((slot) => [
      slot,
      state.titles[slot] ? `slot ${slot}: ${state.titles[slot]}` : `slot ${slot} (free)`,
    ]),
  );
  const free = all.find((slot) => !(slot in state.titles));
  select.value = chosen !== "" && Number(chosen) < state.slots ? chosen : String(free ?? 0);
}

// After a song is stored: the songs as the rig has them, and the next free slot chosen.
// (Re-chosen here every time: a store that leaves the song list unchanged, the same
// title into the same slot, would otherwise leave no slot chosen.)
async function afterStore() {
  await refresh();
  $("slot").value = "";
  showSlots();
}

// Stores a plan file in the chosen slot.
async function storeSong(file, title) {
  const slot = Number($("slot").value);
  try {
    await device("PUT", `/api/setlist/${slot}`, {
      body: file,
      type: "text/plain",
      timeoutMs: UPLOAD_TIMEOUT_MS,
    });
    say(`“${title}” is on the rig, in slot ${slot}.`, "ok");
  } catch (failure) {
    say(`The rig refused “${title}”: ${failure.message}.`);
  }
  await afterStore();
}

// The optional Orchestrator Lite (docs/device-api.md): MIDI files only where it is.
function offerMidi(lite) {
  $("song-file").accept = lite ? ".plan,.txt,.mid,.midi" : ".plan,.txt";
  $("load-label").textContent = lite ? "Load a plan or MIDI file" : "Load a plan file";
  $("midi-hint").hidden = !lite;
}

// A MIDI file, planned by the rig itself; its title is the file's name.
async function loadMidiFile(file) {
  const title = file.name.replace(/\.midi?$/i, "");
  const slot = Number($("slot").value);
  try {
    const { warnings } = await device(
      "PUT",
      `/api/setlist/${slot}/midi?title=${encodeURIComponent(title)}`,
      { body: file, type: "audio/midi", timeoutMs: UPLOAD_TIMEOUT_MS },
    );
    const notes = warnings.length ? ` (${warnings.join("; ")})` : "";
    say(`“${title}” is on the rig, in slot ${slot}${notes}.`, "ok");
  } catch (failure) {
    say(`The rig could not plan “${title}”: ${failure.message}.`);
  }
  await afterStore();
}

// A plan file made by the Hub (duet plan): its first line is its title.
async function loadFile(input) {
  const [file] = input.files;
  input.value = "";  // the same file can be chosen again
  if (/\.midi?$/i.test(file.name)) return loadMidiFile(file);
  const text = await file.text();
  let title = file.name;
  try {
    title = JSON.parse(text.slice(0, text.indexOf("\n"))).title || file.name;
  } catch {
    // not a plan file: the rig says why when it refuses it
  }
  await storeSong(text, title);
}

// Settings ------------------------------------------------------------------------

async function loadSettings() {
  state.settings = await device("GET", "/api/settings");
  $("wifi-ssid").value = state.settings.wifi_ssid;
  $("wifi-password").value = "";
  $("servers").value = state.settings.servers.join("\n");
  $("dial").value = state.settings.dial;
  $("dial-key").value = "";
  $("dial-key-hint").textContent = state.settings.dial_key_set
    ? "Leave empty to keep the saved key."
    : "As the server knows this rig (its DUET_RIG_KEYS): 8-64 characters.";
  $("new-pin").value = "";
  $("no-pin").checked = false;
  $("no-pin-label").hidden = !state.settings.pin_set;
  $("pin-hint").textContent = state.settings.pin_set
    ? "Leave empty to keep the PIN as it is."
    : "4-8 digits, asked before songs or settings change. Leave empty for none.";
  if (state.settings.pin_set && !storedPin()) $("unlock").hidden = false;
  showPasswordHint();
}

function showPasswordHint() {
  const { wifi_password_set, wifi_ssid } = state.settings;
  $("password-hint").textContent =
    wifi_password_set && $("wifi-ssid").value === wifi_ssid
      ? "Leave empty to keep the saved password."
      : "Leave empty for an open network.";
}

// On the setup network the form comes first; once on Wi-Fi it is at the end.
function placeSettings(setup) {
  $("settings-title").textContent = setup ? "Connect to Wi-Fi" : "Settings";
  $("setup-intro").hidden = !setup;
  if (setup) $("estop").after($("settings"));
  else document.querySelector("main").append($("settings"));
}

async function saveSettings(event) {
  event.preventDefault();
  const ssid = $("wifi-ssid").value;
  const password = $("wifi-password").value;
  const wanted = {
    wifi_ssid: ssid,
    servers: $("servers").value.split("\n").map((s) => s.trim()).filter(Boolean),
  };
  const keeps = password === "" && state.settings.wifi_password_set && ssid === state.settings.wifi_ssid;
  if (!keeps) wanted.wifi_password = password;
  wanted.dial = $("dial").value.trim().replace(/\/+$/, "");
  if ($("dial-key").value) wanted.dial_key = $("dial-key").value;
  if ($("new-pin").value) wanted.pin = $("new-pin").value;
  else if ($("no-pin").checked) wanted.pin = "";
  let answer;
  try {
    answer = await device("POST", "/api/settings", asJson(wanted));
  } catch (failure) {
    say(`Not saved: ${failure.message}.`);
    return;
  }
  if (wanted.pin !== undefined) rememberPin(wanted.pin);  // this page may go on changing
  const rejoins = ssid !== state.settings.wifi_ssid || wanted.wifi_password !== undefined;
  say(
    !answer.restart
      ? "Saved."
      : rejoins
        ? `Saved. The rig is restarting to join “${ssid}”. Connect this device to “${ssid}” ` +
          `too, then open http://${state.info.hello.device_id}.local`
        : "Saved. The rig is restarting to link to the server.",
    "ok",
  );
  try {
    await loadSettings();
    await checkServers();
  } catch (failure) {
    // Restarting to join a network, the rig may not answer for a while; refresh shows
    // "Not answering" until it does. Any other failure is the person's to see.
    if (!answer.restart) say(`Saved, but the rig did not answer after: ${failure.message}.`);
  }
}

// Servers and the repertoire---------------------------------------------------------
// Servers add the repertoire and practice when they can be reached; without one the rig
// still plays what is stored on it (docs/device-api.md).

async function checkServer(url) {
  try {
    const health = await server(url, "/v1/health");
    return health.status === "ok"
      ? { url, state: "up", detail: `up, version ${health.version}` }
      : { url, state: "failing", detail: "not ready" };
  } catch (failure) {
    return failure.answered
      ? { url, state: "failing", detail: failure.message }
      : { url, state: "down", detail: "not reachable" };
  }
}

async function checkServers() {
  const urls = state.settings.servers.map((u) => u.replace(/\/+$/, ""));
  state.serverChecks = await Promise.all(urls.map(checkServer));
  $("server-list").replaceChildren(
    ...state.serverChecks.map(({ url, state: up, detail }) => {
      const dot = el("span", { className: "dot" });
      dot.setAttribute("aria-hidden", "true");
      const li = el(
        "li",
        {},
        dot,
        el("span", { className: "url", textContent: url }),
        el("span", { className: "detail", textContent: detail }),
      );
      li.dataset.state = up;
      return li;
    }),
  );
  const up = state.serverChecks.find((s) => s.state === "up");
  if (up?.url !== state.repertoireUrl) await showRepertoire(up?.url ?? null);
}

async function showRepertoire(url) {
  state.repertoireUrl = url;
  $("duets").replaceChildren();
  if (url === null) {
    $("repertoire-note").textContent = state.settings.servers.length
      ? "No server can be reached. The rig still plays the plans in its setlist."
      : "Add a server in Settings for its repertoire. Without one, the rig plays the plans in its setlist.";
    return;
  }
  let duets;
  try {
    duets = await server(url, `/v1/songs?limit=${REPERTOIRE_SIZE}`);
  } catch (failure) {
    $("repertoire-note").textContent = `The repertoire on ${url} did not answer (${failure.message}).`;
    return;
  }
  $("repertoire-note").textContent = duets.length ? `From ${url}` : `The repertoire on ${url} is empty.`;
  $("duets").replaceChildren(...duets.map((duet) => duetRow(url, duet)));
}

function duetRow(url, duet) {
  const name = el(
    "span",
    { className: "name", textContent: duet.title },
    el("span", { className: "meta", textContent: `${duet.bars} bars · level ${duet.difficulty}` }),
  );
  const buttons = el(
    "div",
    { className: "buttons" },
    button("Practise", `Practise ${duet.title}`, () => choosePractice(url, duet)),
    button("Put on the rig", `Put ${duet.title} on the rig`, () => putOnRig(url, duet)),
  );
  return el("li", {}, name, buttons);
}

// The server makes a plan file of the song for this rig; the rig stores it.
async function putOnRig(url, duet) {
  const { hello, channels } = state.info;
  const rig = {
    profile: hello.profile,
    channels: Object.fromEntries(channels.map((c) => [c.kind, c.ch])),
  };
  let file;
  try {
    file = await server(url, `/v1/songs/${duet.id}/plan`, { method: "POST", ...asJson(rig) });
  } catch (failure) {
    if (!failure.answered) {
      say(`${url} stopped answering.`);
      await checkServers();
    } else {
      say(`The server could not make a plan of “${duet.title}”: ${failure.message}`);
    }
    return;
  }
  await storeSong(file, duet.title);
}

// Practice ------------------------------------------------------------------------
// The server plays the duet on this rig, live, while it listens to the pianist through
// an input on its own machine (docs/device-api.md, "Practice").

function practising() {
  return state.practice?.view && !over(state.practice.view);
}

function over(view) {
  return ["done", "stopped", "failed"].includes(view.state);
}

async function choosePractice(url, duet) {
  if (practising()) {
    say("A practice is playing: stop it first.");
    return;
  }
  let inputs;
  try {
    const offered = await server(url, "/v1/live/inputs");
    const heard = state.info.channels.some((c) => c.kind === "microphone" && wired(c));
    inputs = offered.inputs.filter((name) => heard || name !== offered.rig_microphone);
  } catch (failure) {
    say(`The server cannot practise now: ${failure.message}.`);
    return;
  }
  state.practice = { url, duet, view: null };
  $("practice").hidden = false;
  $("practice-title").textContent = duet.title;
  $("practice-status").textContent = "";
  $("practice-result").hidden = true;
  options($("practice-input"), inputs.map((name) => [name, name]));
  const listens = inputs.length > 0;
  $("practice-input").disabled = !listens;
  for (const mode of ["wait", "follow"])
    $("practice-mode").querySelector(`[value=${mode}]`).disabled = !listens;
  if (!listens) $("practice-mode").value = "play";
  $("practice-note").hidden = listens;
  $("practice").scrollIntoView({ block: "nearest" });
}

function showPractice(view) {
  state.practice.view = view;
  const mode = $("practice-mode").querySelector(`[value=${view.mode}]`).textContent;
  $("practice-status").textContent =
    view.state === "playing" ? `${PRACTICE_STATES.playing}: ${mode}` : PRACTICE_STATES[view.state];
  $("practice-result").textContent = view.detail;
  $("practice-result").hidden = !view.detail;
  // The server's Play page draws a practice it did not start, given its id (?watch=).
  const { url, duet } = state.practice;
  $("practice-watch").href = `${url}/?watch=${view.id}&song=${duet.id}`;
  $("practice-watch").hidden = over(view);
  $("practice-start").hidden = !over(view);
  $("practice-stop").hidden = over(view);
}

async function startPractice() {
  const { url, duet } = state.practice;
  const mode = $("practice-mode").value;
  const wanted = {
    song_id: duet.id,
    ...practiceLink(url),
    ...(hasCarriage() ? { profile: state.info.hello.profile } : {}),
    mode,
    input: mode === "play" ? null : $("practice-input").value,
  };
  try {
    showPractice(await server(url, "/v1/live", { method: "POST", ...asJson(wanted) }));
  } catch (failure) {
    say(`The server could not start it: ${failure.message}`);
    return;
  }
  say("");
  setTimeout(followPractice, POLL_MS);
}

async function stopPractice() {
  const { url, view } = state.practice;
  try {
    showPractice(await server(url, `/v1/live/${view.id}/stop`, { method: "POST" }));
  } catch (failure) {
    say(`The server could not stop it: ${failure.message}.`);
  }
}

// While a practice plays, the page follows it, on its own poll.
async function followPractice() {
  if (!practising()) return;
  const { url, view } = state.practice;
  try {
    showPractice(await server(url, `/v1/live/${view.id}`));
  } catch (failure) {
    $("practice-status").textContent = failure.answered
      ? `The practice is gone: ${failure.message}.`
      : `${url} stopped answering.`;
    if (failure.answered) return;  // nothing more to follow
  }
  setTimeout(followPractice, POLL_MS);
}

// The piano and its lights (docs/device-api.md, "The piano and its lights"): the keys
// under the LED strip and where it lies over them, set up as KeyGlow has it. Calibrate
// lights every C; while it is lit, each change lights them again where they now fall.

const NOTE_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const keyName = (midi) => `${NOTE_NAMES[midi % 12]}${Math.floor(midi / 12) - 1}`;
const isWhite = (midi) => !NOTE_NAMES[midi % 12].includes("♯");
const WHITE_KEYS = Array.from({ length: 88 }, (_, i) => 21 + i).filter(isWhite);  // A0-C8
const DENSITIES = [30, 60, 96, 144, 332];  // LEDs a metre: the strips sold
const PREVIEW_MS = 200;  // a change while calibrating lights the Cs again after this pause

function offerPiano(channels) {
  if (!channels.some((c) => c.kind === "led_strip")) return;
  const keys = WHITE_KEYS.map((m) => [m, keyName(m)]);
  for (const id of ["piano-low", "piano-high", "piano-strip-key"]) options($(id), keys);
  $("piano").hidden = false;
  loadPiano();
}

async function loadPiano() {
  const piano = await device("GET", "/api/piano");
  const densities = [...new Set([...DENSITIES, piano.leds_per_m])].sort((a, b) => a - b);
  options($("piano-density"), densities.map((d) => [d, `${d}`]));
  $("piano-low").value = piano.low;
  $("piano-high").value = piano.high;
  $("piano-strip-key").value = piano.strip_key;
  $("piano-leds").value = piano.leds;
  $("piano-density").value = piano.leds_per_m;
  $("piano-nudge").value = piano.nudge_mm;
  $("piano-reversed").checked = piano.reversed;
  $("piano-brightness").value = piano.brightness;
  showPianoHints();
  await showKeys();
}

function pianoFields() {
  const number = (id) => Number($(id).value);
  return {
    low: number("piano-low"),
    high: number("piano-high"),
    strip_key: number("piano-strip-key"),
    leds: number("piano-leds"),
    leds_per_m: number("piano-density"),
    nudge_mm: number("piano-nudge"),
    reversed: $("piano-reversed").checked,
    brightness: number("piano-brightness"),
  };
}

const ledPitchMm = () => 1000 / Number($("piano-density").value);

function showPianoHints() {
  const pitch = ledPitchMm();
  $("density-hint").textContent = `The LEDs are ${pitch.toFixed(1)} mm apart.`;
  const leds = Number($("piano-nudge").value) / pitch;
  $("nudge-hint").textContent = `${leds.toFixed(1)} LEDs. ◀ ▶ move the strip one LED.`;
}

// The keys under the strip, as the board lights them (POST /api/piano/keys): each key's
// LEDs, [first, count], from the piano's lowest key up.
async function showKeys() {
  let answer;
  try {
    answer = await device("POST", "/api/piano/keys", asJson(pianoFields()));
  } catch (failure) {
    $("coverage").textContent = `Not set up: ${failure.message}.`;
    return;
  }
  const keys = answer.keys.map(([first, count], i) => ({ midi: answer.low + i, first, count }));
  $("keyboard").replaceChildren(keyboardFigure(keys));
  $("coverage").textContent = coverage(keys);
  const shared = sharedLeds(keys);
  $("shared").textContent = shared.map(([a, b]) => `${keyName(a)} and ${keyName(b)} share an LED`)
    .join("; ") + (shared.length ? ": nudge to part them." : "");
  $("shared").hidden = shared.length === 0;
}

// "The strip lights C2 to C8: 1 LED a white key, 1 a black key. A0 to B1 stay dark."
function coverage(keys) {
  const lit = keys.filter((k) => k.count > 0);
  if (lit.length === 0) return "The strip reaches none of the keys.";
  const counts = (white) => {
    const n = lit.filter((k) => isWhite(k.midi) === white).map((k) => k.count);
    const [lo, hi] = [Math.min(...n), Math.max(...n)];
    return lo === hi ? `${lo}` : `${lo}-${hi}`;
  };
  const leds = `${counts(true)} LED a white key, ${counts(false)} a black key`;
  const dark = [keys.filter((k) => k.midi < lit[0].midi), keys.filter((k) => k.midi > lit.at(-1).midi)]
    .filter((run) => run.length)
    .map((run) => `${keyName(run[0].midi)} to ${keyName(run.at(-1).midi)}`);
  const stay = dark.length ? ` ${dark.join(" and ")} stay dark.` : "";
  return `The strip lights ${keyName(lit[0].midi)} to ${keyName(lit.at(-1).midi)}: ${leds}.${stay}`;
}

// Neighbouring keys that light the same LED, as [lower, higher] MIDI pitches.
function sharedLeds(keys) {
  const lit = keys.filter((k) => k.count > 0);
  const pairs = [];
  for (let i = 1; i < lit.length; ++i) {
    const below = lit[i - 1];
    if (lit[i].first < below.first + below.count) pairs.push([below.midi, lit[i].midi]);
  }
  return pairs;
}

// The keyboard, drawn by its white keys, the lit ones pink, the LEDs above each lit key.
const SVG = "http://www.w3.org/2000/svg";
function svg(tag, attrs) {
  const node = document.createElementNS(SVG, tag);
  for (const [k, v] of Object.entries(attrs)) node.setAttribute(k, v);
  return node;
}

function keyboardFigure(keys) {
  const W = 10, H = 44, BH = 27, TOP = 8;  // a white key's width and height, in the figure
  const whites = keys.filter((k) => isWhite(k.midi));
  const x = new Map(whites.map((k, i) => [k.midi, i * W]));
  const shared = new Set(sharedLeds(keys).flat());
  const figure = svg("svg", { viewBox: `0 0 ${whites.length * W} ${TOP + H}` });
  figure.append(svg("rect", { class: "strip", x: 0, y: 0, width: whites.length * W, height: 5 }));
  const key = (k, cls, kx, w, h) => {
    const lit = k.count > 0 ? " lit" : "";
    const part = shared.has(k.midi) ? " shared" : "";
    figure.append(svg("rect", { class: cls + lit + part, x: kx, y: TOP, width: w, height: h }));
    if (k.count > 0) figure.append(svg("circle", { class: "led", cx: kx + w / 2, cy: 2.5, r: 1.6 }));
  };
  for (const k of whites) key(k, "w", x.get(k.midi), W, H);
  for (const k of keys.filter((k) => !isWhite(k.midi))) key(k, "b", x.get(k.midi + 1) - 3, 6, BH);
  for (const k of whites.filter((k) => k.midi % 12 === 0)) {
    const label = svg("text", { x: x.get(k.midi) + W / 2, y: TOP + H - 3 });
    label.textContent = keyName(k.midi);
    figure.append(label);
  }
  return figure;
}

function nudge(sign) {
  const mm = Number($("piano-nudge").value) + sign * ledPitchMm();
  $("piano-nudge").value = Math.round(mm * 10) / 10;
  $("piano-form").dispatchEvent(new Event("input"));
}

async function calibrate() {
  try {
    await device("POST", "/api/piano/calibrate", asJson(pianoFields()));
  } catch (failure) {
    state.calibrating = false;
    say(`Not lit: ${failure.message}.`);
    return;
  }
  state.calibrating = true;
  say("");
}

// After a pause in the changes, the keys drawn again and, while calibrating, lit again.
function pianoChanged() {
  showPianoHints();
  clearTimeout(state.preview);
  state.preview = setTimeout(() => {
    showKeys();
    if (state.calibrating) calibrate();
  }, PREVIEW_MS);
}

async function lightsOff() {
  state.calibrating = false;
  clearTimeout(state.preview);
  await command("/api/piano/lights-off");
}

async function savePiano(event) {
  event.preventDefault();
  try {
    await device("POST", "/api/piano", asJson(pianoFields()));
  } catch (failure) {
    say(`Not saved: ${failure.message}.`);
    return;
  }
  state.calibrating = false;
  say("Saved. The board is restarting with the new strip.", "ok");
}

// The page ------------------------------------------------------------------------

// Runs ``task`` now and again ``ms`` after each run ends, so runs never pile up.
async function every(ms, task) {
  await task();
  setTimeout(() => every(ms, task), ms);
}

$("estop").addEventListener("click", () => command("/api/estop"));
$("stop").addEventListener("click", () => command("/api/stop"));
$("settings-form").addEventListener("submit", saveSettings);
$("unlock").addEventListener("submit", unlock);
$("practice-start").addEventListener("click", startPractice);
$("practice-stop").addEventListener("click", stopPractice);
$("song-file").addEventListener("change", (event) => loadFile(event.target));
$("wifi-ssid").addEventListener("input", showPasswordHint);
$("piano-form").addEventListener("input", pianoChanged);
$("piano-form").addEventListener("submit", savePiano);
$("calibrate").addEventListener("click", calibrate);
$("lights-off").addEventListener("click", lightsOff);
$("nudge-left").addEventListener("click", () => nudge(-1));
$("nudge-right").addEventListener("click", () => nudge(1));
every(POLL_MS, refresh);
loadSettings().then(() => every(SERVER_CHECK_MS, checkServers));
