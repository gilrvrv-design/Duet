// The Duet web app, served by the device itself (docs/device-api.md). Plain JavaScript,
// no build step: what is here is what the board serves.
"use strict";

const POLL_MS = 1000;
const SERVER_CHECK_MS = 30000;  // how often the servers are checked again
const DEVICE_TIMEOUT_MS = 5000;  // the rig answers on its own network, quickly
const UPLOAD_TIMEOUT_MS = 60000;  // a long song or MIDI file over slow Wi-Fi
const SERVER_TIMEOUT_MS = 8000;  // a server that takes longer counts as not answering

// What each feature and channel means to a person; a board reports which it has.
const FEATURES = {
  wifi: ["Wi-Fi link to the Hub", "No Wi-Fi: the Hub connects over USB serial"],
  flash: ["The setlist stays stored when the power is off", "The setlist is kept in memory and lost at power-off"],
  play_button: ["A play button on the rig", "No play button: play from this page"],
  estop_button: ["A hardware emergency stop", "No hardware emergency stop: use the button on this page"],
  "orchestrator-lite": [
    "MIDI files are planned on the rig, offline",
    "No MIDI planning on this rig: load plan files from the Hub, or practise online",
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
const STATES = { idle: "Ready", homing: "Getting ready…", finding: "Finding the bottles…", playing: "Playing" };

// What the page knows, as last heard.
const state = {
  info: null,  // the rig's /api/info
  songsKey: null,  // the song list as last shown, to redraw it only when it changes
  titles: {},  // slot -> title of each stored song
  slots: 0,  // how many slots the rig has
  settings: null,  // the rig's settings
  serverChecks: [],  // [{url, state: "up" | "down" | "failing", detail}]
  calibrating: false,  // the calibration lights are on
  litKey: undefined,  // the key tapped in the drawing, lit alone; undefined for none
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
  say("unlock-message", "Unlocked for this visit. Try again.", "ok");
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

function button(text, label, onClick, className = "") {
  const b = el("button", { type: "button", className, textContent: text });
  b.setAttribute("aria-label", label);
  b.addEventListener("click", onClick);
  return b;
}

function options(select, items) {  // items: [value, text]
  select.replaceChildren(...items.map(([value, text]) => el("option", { value, textContent: text })));
}

// A message under the control that caused it: ``where`` is its element's id.
function say(where, text, kind = "error") {
  const message = $(where);
  message.textContent = text;
  message.dataset.kind = kind;
  message.setAttribute("role", kind === "error" ? "alert" : "status");
  message.hidden = !text;
}

function songLabel(slot) {
  return state.titles[slot] || `the plan in slot ${slot}`;
}

// The rig --------------------------------------------------------------------------

// A command from a button; says why if the rig refuses it, at ``where``.
async function command(path, where, body) {
  try {
    await device("POST", path, body);
    say(where, "");
  } catch (failure) {
    say(where, `The rig refused: ${failure.message}.`);
  }
  await refresh();
}

function showState(info) {
  const busy = info.state !== "idle";
  $("status").dataset.state = info.estopped ? "estop" : info.state;
  $("estop").classList.toggle("live", busy);  // the carriage may move: the stop stands out
  $("state").textContent = info.estopped
    ? "Emergency stop"
    : info.state === "playing"
      ? `Playing ${songLabel(info.slot)}`
      : STATES[info.state];
  $("stop").hidden = !busy;
  for (const li of $("songs").children) {
    li.toggleAttribute("data-playing", info.state !== "idle" && info.state !== "finding" && Number(li.dataset.slot) === info.slot);
    li.querySelector("button").disabled = busy || info.estopped;
  }
}

function showSongs(songs) {
  state.titles = Object.fromEntries(songs.map((s) => [s.slot, s.title]));
  showSlots();
  $("songs").replaceChildren(
    ...songs.map(({ slot }) => {
      const play = button(
        "Play",
        `Play ${songLabel(slot)}`,
        () => command(`/api/setlist/${slot}/play`, "setlist-message"),
        "play",
      );
      const li = el(
        "li",
        {},
        el("span", { className: "slot", textContent: slot }),
        el("span", { className: "name", textContent: songLabel(slot) }),
        play,
      );
      li.dataset.slot = slot;
      return li;
    }),
  );
  $("no-songs").hidden = songs.length > 0;
  $("setlist-count").textContent = `${songs.length} of ${state.slots} slots`;
}

function showBoard(info) {
  const { hello, channels } = info;
  $("dock").hidden = !moves(channels);  // only a board with a moving part has one to stop
  offerMidi(hello.features.includes("orchestrator-lite"));
  offerPiano(channels);
  $("device").textContent = `${hello.device_id} · ${hello.board}`;
  const items = [
    ...channels.map((c) => (wired(c) ? [true, CHANNELS[c.kind](c)] : [false, NO_MICROPHONE])),
    ...Object.entries(FEATURES).filter(([name]) => name !== "estop_button" || moves(channels)).map(([name, [has, lacks]]) => {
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
    $("status").dataset.state = "offline";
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
  if (info.bottles) showBottles(info);
  showDial(info.dial);
  showPractise();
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
// A board whose microphone is wired hears the pianist.
function practiceLink(url) {
  const { dial, link, channels, hello } = state.info;
  const through = dial.state === "connected" && dial.server === url && dial.key !== undefined;
  const board = through ? { link: dial.link, key: dial.key } : { link };
  const fields = hasCarriage()
    ? { link: board.link, rig_key: board.key, profile: hello.profile }
    : { lights: board.link, lights_key: board.key };
  if (channels.some((c) => c.kind === "microphone" && wired(c))) fields.mic = "1";
  return Object.fromEntries(Object.entries(fields).filter(([, v]) => v !== undefined));
}

const moves = (channels) => channels.some((c) => c.kind === "carriage_striker");  // a carriage to stop

function hasCarriage() {
  return moves(state.info.channels);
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
    say("song-message", `“${title}” is on the rig, in slot ${slot}.`, "ok");
  } catch (failure) {
    say("song-message", `The rig refused “${title}”: ${failure.message}.`);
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
    say("song-message", `“${title}” is on the rig, in slot ${slot}${notes}.`, "ok");
  } catch (failure) {
    say("song-message", `The rig could not plan “${title}”: ${failure.message}.`);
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
  showDialChoices(state.settings.dial);
  $("dial-key").value = "";
  $("dial-key-hint").textContent = state.settings.dial_key_set
    ? "Leave empty to keep the saved key."
    : "As the website knows this rig (its DUET_RIG_KEYS): 8-64 characters.";
  $("new-pin").value = "";
  $("no-pin").checked = false;
  $("no-pin-label").hidden = !state.settings.pin_set;
  $("pin-hint").textContent = state.settings.pin_set
    ? "Leave empty to keep the PIN as it is."
    : "4-8 digits, asked before songs or settings change. Leave empty for none.";
  if (state.settings.pin_set && !storedPin()) $("unlock").hidden = false;
  showPasswordHint();
}

const bare = (url) => url.replace(/\/+$/, "");  // an address as the rig saves the one it dials

// The Duet websites as typed in the form.
function typedServers() {
  return $("servers").value.split("\n").map((s) => s.trim()).filter(Boolean);
}

// The websites the rig may stay linked to: those typed in the form, and the saved one
// while it is not among them (so it is not lost), or none. ``chosen`` stays chosen while
// it is one of them.
function showDialChoices(chosen = $("dial").value) {
  const urls = new Set([...typedServers().map(bare), state.settings.dial].filter(Boolean));
  options($("dial"), [["", "None"], ...[...urls].map((url) => [url, url])]);
  $("dial").value = urls.has(chosen) ? chosen : "";
  showDialKey();
}

// The rig's key is asked for only with a website to link to.
function showDialKey() {
  $("dial-key-field").hidden = $("dial").value === "";
}

function showPasswordHint() {
  const { wifi_password_set, wifi_ssid } = state.settings;
  $("password-hint").textContent =
    wifi_password_set && $("wifi-ssid").value === wifi_ssid
      ? "Leave empty to keep the saved password."
      : "Leave empty for an open network.";
}

// On the setup network the form comes first, open; once on Wi-Fi it is at the end of
// "More", left open or folded as it was.
function placeSettings(setup) {
  $("settings-title").textContent = setup ? "Connect to Wi-Fi" : "Settings";
  $("setup-intro").hidden = !setup;
  if (setup) {
    $("practise").before($("settings"));
    $("settings").open = true;
  } else $("more").append($("settings"));
}

// What saving the settings did, in words: saved, or saved and restarting (to join a new
// network, to link to a Duet website, or linked to none).
function savedWords(wanted, restarts) {
  if (!restarts) return "Saved.";
  if (wanted.wifi_ssid !== state.settings.wifi_ssid || wanted.wifi_password !== undefined)
    return `Saved. The rig is restarting to join “${wanted.wifi_ssid}”. Connect this device to “${wanted.wifi_ssid}” ` +
      `too, then open http://${state.info.hello.device_id}.local`;
  if (wanted.dial) return "Saved. The rig is restarting to link to that Duet website.";
  return "Saved. The rig is restarting, linked to no Duet website.";
}

async function saveSettings(event) {
  event.preventDefault();
  const ssid = $("wifi-ssid").value;
  const password = $("wifi-password").value;
  const wanted = {
    wifi_ssid: ssid,
    servers: typedServers(),
  };
  const keeps = password === "" && state.settings.wifi_password_set && ssid === state.settings.wifi_ssid;
  if (!keeps) wanted.wifi_password = password;
  wanted.dial = $("dial").value;
  if ($("dial-key").value) wanted.dial_key = $("dial-key").value;
  if ($("new-pin").value) wanted.pin = $("new-pin").value;
  else if ($("no-pin").checked) wanted.pin = "";
  let answer;
  try {
    answer = await device("POST", "/api/settings", asJson(wanted));
  } catch (failure) {
    say("settings-message", `Not saved: ${failure.message}.`);
    return;
  }
  if (wanted.pin !== undefined) rememberPin(wanted.pin);  // this page may go on changing
  say("settings-message", savedWords(wanted, answer.restart), "ok");
  try {
    await loadSettings();
    await checkServers();
  } catch (failure) {
    // Restarting to join a network, the rig may not answer for a while; refresh shows
    // "Not answering" until it does. Any other failure is the person's to see.
    if (!answer.restart)
      say("settings-message", `Saved, but the rig did not answer after: ${failure.message}.`);
  }
}

// Servers ---------------------------------------------------------------------------
// A server adds practice when it can be reached; without one the rig still plays what is
// stored on it (docs/device-api.md).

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
  const urls = state.settings.servers.map(bare);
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
  showPractise();
}

// The board works with a server or on its own. With a server that answers (the one the
// rig is linked to, else the first: a website on the internet reaches the board only over
// its link), the section is ready, its button naming the server; its Play page is given
// this board in the link's fragment, which the browser never sends to a server. With none,
// the note says the board works on its own.
function showPractise() {
  const answering = state.serverChecks.filter((s) => s.state === "up");
  const up = answering.find((s) => s.url === state.info?.dial.server) ?? answering[0];
  const ready = up !== undefined && state.info !== null;
  $("practise").toggleAttribute("data-ready", ready);
  $("practise-ready").hidden = !ready;
  $("practise-link").hidden = !ready;
  $("practise-note").hidden = up !== undefined;
  if (ready) {
    $("practise-link").href = `${up.url}/#${new URLSearchParams(practiceLink(up.url))}`;
  }
}

// The piano and its lights (docs/device-api.md, "The piano and its lights"): the keys
// under the LED strip and where it lies over them, set up as KeyGlow has it. Calibrate
// lights every C; while it is lit, each change lights them again where they now fall. A
// key tapped in the drawing is lit alone, the same way.

const NOTE_NAMES = ["C", "C♯", "D", "D♯", "E", "F", "F♯", "G", "G♯", "A", "A♯", "B"];
const keyName = (midi) => `${NOTE_NAMES[midi % 12]}${Math.floor(midi / 12) - 1}`;
const isWhite = (midi) => !NOTE_NAMES[midi % 12].includes("♯");
const WHITE_KEYS = Array.from({ length: 88 }, (_, i) => 21 + i).filter(isWhite);  // A0-C8
const DENSITIES = [30, 60, 96, 144, 332];  // LEDs a metre: the strips sold, offered
const PREVIEW_MS = 200;  // a change while calibrating lights the Cs again after this pause

function offerPiano(channels) {
  if (!channels.some((c) => c.kind === "led_strip")) return;
  const keys = WHITE_KEYS.map((m) => [m, keyName(m)]);
  for (const id of ["piano-low", "piano-high", "piano-strip-key"]) options($(id), keys);
  options($("densities"), DENSITIES.map((d) => [d, `${d}`]));
  $("piano").hidden = false;
  loadPiano();
}

async function loadPiano() {
  const piano = await device("GET", "/api/piano");
  $("piano-low").value = piano.low;
  $("piano-high").value = piano.high;
  $("piano-strip-key").value = piano.strip_key;
  $("piano-leds").value = piano.leds;
  $("piano-density").value = piano.leds_per_m;
  $("piano-nudge").value = piano.nudge_mm;
  $("piano-reversed").checked = piano.reversed;
  $("piano-brightness").value = piano.brightness;
  $("piano-white-key").value = piano.white_key_mm;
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
    white_key_mm: number("piano-white-key"),
  };
}

const ledPitchMm = () => 1000 / Number($("piano-density").value);
// The strip's length: the furthest the board lets it be nudged either way (piano_problem).
const stripMm = () => Number($("piano-leds").value) * ledPitchMm();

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
    const rect = svg("rect", { class: cls + lit + part, x: kx, y: TOP, width: w, height: h,
      "data-midi": k.midi });
    rect.addEventListener("click", () => lightKey(k.midi));
    figure.append(rect);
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

// One LED either way; past the strip's length it stays, saying why.
function nudge(sign) {
  const mm = Math.round((Number($("piano-nudge").value) + sign * ledPitchMm()) * 10) / 10;
  if (Math.abs(mm) > stripMm()) {
    say("piano-message", `The nudge is at most the strip's length, ${Math.floor(stripMm())} mm: ` +
      "move “Strip starts at” for a bigger shift.");
    return;
  }
  say("piano-message", "");
  $("piano-nudge").value = mm;
  $("piano-form").dispatchEvent(new Event("input"));
}

async function calibrate() {
  try {
    await device("POST", "/api/piano/calibrate", asJson(pianoFields()));
  } catch (failure) {
    state.calibrating = false;
    say("piano-message", `Not lit: ${failure.message}.`);
    return;
  }
  state.calibrating = true;
  state.litKey = undefined;
  say("piano-message", "");
}

// A key tapped in the drawing, white or black: only its LEDs lit, white, until another
// is tapped or the lights go off. The message says how many LEDs it has.
async function lightKey(midi) {
  let span;
  try {
    span = await device("POST", "/api/piano/light", asJson({ ...pianoFields(), midi }));
  } catch (failure) {
    say("piano-message", `Not lit: ${failure.message}.`);
    return;
  }
  state.calibrating = false;
  state.litKey = midi;
  const leds = span.count === 1 ? "1 LED" : `${span.count} LEDs`;
  say("piano-message", span.count ? `${keyName(midi)} lights ${leds}.`
    : `${keyName(midi)}: the strip does not reach it.`, "ok");
}

// After a pause in the changes, the keys drawn again and, while calibrating, lit again.
function pianoChanged() {
  showPianoHints();
  clearTimeout(state.preview);
  state.preview = setTimeout(() => {
    showKeys();
    if (state.litKey !== undefined) lightKey(state.litKey);
    else if (state.calibrating) calibrate();
  }, PREVIEW_MS);
}

async function lightsOff() {
  state.calibrating = false;
  state.litKey = undefined;
  clearTimeout(state.preview);
  await command("/api/piano/lights-off", "piano-message");
}

async function savePiano(event) {
  event.preventDefault();
  try {
    await device("POST", "/api/piano", asJson(pianoFields()));
  } catch (failure) {
    say("piano-message", `Not saved: ${failure.message}.`);
    return;
  }
  state.calibrating = false;
  say("piano-message", "Saved. The rig is restarting with the new strip.", "ok");
}

// The bottles (docs/device-api.md, "The bottles"), on a board whose carriage has a distance
// sensor: found along the rail when asked, then saved.

// Where they stand, as found just now or else as saved: what the rail shows, and in words.
function bottlesNote({ state: now, why, needed, found, saved }) {
  if (now === "finding") return "Finding the bottles…";
  if (now === "failed") return `Not found: ${why}.`;
  if (now === "found" && found.length !== needed)
    return `Found ${found.length} of the ${needed} bottles.`;
  if (now === "found" && String(found) !== String(saved))
    return `Found all ${needed} bottles. Save to play by them.`;
  return saved.length ? `${needed} bottles, as last found.` : "Not found yet.";
}

function showBottles(info) {
  const { state: now, needed, most, found, saved } = info.bottles;
  const travel = info.channels.find((c) => c.kind === "carriage_striker").travel_steps;
  if ($("bottles").hidden) {  // the first time: from then on it is the person's to change
    $("bottle-count").value = needed;
    $("bottle-count").max = most;
    $("bottles").hidden = false;
  }
  $("rail").replaceChildren(railFigure(now === "found" ? found : saved, travel));
  $("bottles-note").textContent = bottlesNote(info.bottles);
  $("find-bottles").disabled = info.state !== "idle" || info.estopped;
  $("save-bottles").disabled =
    info.state !== "idle" || found.length !== needed || String(found) === String(saved);
}

// The rail, its home end at the left, a bottle over each place.
function railFigure(places, travel) {
  const W = 300, H = 34, EDGE = 12;
  const figure = svg("svg", { viewBox: `0 0 ${W} ${H}` });
  figure.append(svg("rect", { class: "bar", x: 0, y: H - 6, width: W, height: 4, rx: 2 }));
  for (const steps of places) {
    const x = EDGE + (steps / travel) * (W - 2 * EDGE);
    figure.append(svg("rect", { class: "bottle", x: x - 8, y: 4, width: 16, height: 20, rx: 5 }));
  }
  return figure;
}

function findBottles() {
  const bottles = Number($("bottle-count").value);
  return command("/api/bottles/find", "bottles-message", asJson({ bottles }));
}

async function saveBottles() {
  try {
    await device("POST", "/api/bottles");
  } catch (failure) {
    say("bottles-message", `Not saved: ${failure.message}.`);
    return;
  }
  const again = Object.keys(state.titles).length
    ? " The songs in the setlist were made for the old places: store them again."
    : "";
  say("bottles-message", `Saved. The rig is restarting.${again}`, "ok");
}

// The page ------------------------------------------------------------------------

// Runs ``task`` now and again ``ms`` after each run ends, so runs never pile up.
async function every(ms, task) {
  await task();
  setTimeout(() => every(ms, task), ms);
}

$("estop").addEventListener("click", () => command("/api/estop", "estop-message"));
$("stop").addEventListener("click", () => command("/api/stop", "status-message"));
$("settings-form").addEventListener("submit", saveSettings);
$("unlock").addEventListener("submit", unlock);
$("song-file").addEventListener("change", (event) => loadFile(event.target));
$("wifi-ssid").addEventListener("input", showPasswordHint);
$("servers").addEventListener("input", () => showDialChoices());
$("dial").addEventListener("change", showDialKey);
$("find-bottles").addEventListener("click", findBottles);
$("save-bottles").addEventListener("click", saveBottles);
$("piano-form").addEventListener("input", pianoChanged);
$("piano-form").addEventListener("submit", savePiano);
$("calibrate").addEventListener("click", calibrate);
$("lights-off").addEventListener("click", lightsOff);
$("nudge-left").addEventListener("click", () => nudge(-1));
$("nudge-right").addEventListener("click", () => nudge(1));
every(POLL_MS, refresh);
loadSettings().then(() => every(SERVER_CHECK_MS, checkServers));
