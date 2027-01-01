# Device API

The device answers HTTP requests from the page it serves, and from anything else
on the network. This is the **rig panel** ([components](design/components.md)). Every
board answers alike: the answers are decided in the firmware core (`Panel` in
`firmware/lib/duet_core/src/duet_panel.cpp`). Only the transport differs, which is
the ESP32's web server or the native device's socket (`firmware/host/http_server.hpp`).

Every path outside `/api/` is the page (`firmware/web/`: plain HTML, CSS and
JavaScript, with no build step). `firmware/tools/embed_web.py` compiles it into the
firmware gzipped, so a board serves it from program flash. It shows what the board
can do and what it cannot, and plays and stops the plans in its setlist. Top to bottom:
the board's state (with Stop while it plays), its two ways of working, each named with
one short line ("Online": practice on a Duet website's Play page, a server's; "On its own": the
setlist, no server needed), and the rest folded under "More" (the piano and its lights on a board with an LED strip, adding a song, what the
board has, the settings). A board with something that moves keeps its emergency stop at
the bottom of the screen. Each message shows under the control that caused it.
`tests/test_web_app.py` drives it in Chromium against the native device.

## Orchestrator Lite

Orchestrator Lite is an optional module: with it, the rig plans a MIDI file itself, with
no Hub and no server, exactly as the Hub's orchestrator would
([Orchestrator Full and Lite](architecture.md#orchestrator-full-and-lite)). Whoever builds
the firmware chooses whether to install it. It adds about 40 KB of program and, while it
plans, up to about 150 KB of RAM:

```bash
cd firmware && pio run -e esp32-classic-lite -t upload
```

(`esp32-s3-lite` likewise.) The board then reports the `orchestrator-lite` feature, and
the page offers MIDI files as well as plan files. Every board, with the module or
without, takes plan files made by the Hub (`duet plan`).

## Servers

The servers saved in the settings add what the rig cannot do alone. The page checks each
one's `/v1/health` when it opens, every 30 seconds, and after the settings change. It
shows each server as up, not reachable, or failing ("Online"). While one is up,
the section is ready ("Connected", outlined in the accent) and its one pink button,
full width, opens that server's Play page ("Open the Play page"): the server the rig is
linked to ("Dialing a server") while it is up, since a server on the internet reaches the
board only over that link, else the first that answers, where the songs, the score, the tempo and the next key are ("Practice"
below). With no server up, the section stays plain with no button and says in one line
that the board works on its own, from the setlist, and that a Duet website (a server) is
added in Settings. The page says "Duet website" for a server throughout.

The browser talks to the servers itself; the rig never waits on one. A server lets
pages served from `.local` names and local-network addresses call it (CORS);
`DUET_DEVICE_ORIGINS` (a regular expression) replaces that. The server must be reachable
from the network (`make serve HOST=0.0.0.0`), and its address (say
`http://192.168.1.20:8000`) saved in the rig's settings.
`tests/test_web_servers.py` runs the page with servers up, down and failing.

The Hub's real-time link is the [device protocol](device-protocol.md). The API is
for people: it shows what the device is, and it plays the plans stored on it.

| Request | Answer |
|---|---|
| `GET /api/info` | `{"hello":{..},"channels":[..],"state":"idle"\|"homing"\|"playing","slot":k,"estopped":bool,"network":"station"\|"setup","link":"..","dial":{..}}`, and on a board with a carriage `"carriage":{"pitches":[..],"jump_ms":[[..],..],"home_ms":[..],"latency_ms":..}`, what it plays and how soon, as `POST /v1/songs/plan` takes it. `hello` and `channels` are the messages the Hub hears on connecting. `slot` is the plan playing or last played (-1 before any). `network` is `setup` while the board serves its setup network. `link` is how a Hub reaches the rig: `ws://<its address>:8765` on the ESP32, the serial link's `tcp://` address on the native device. `dial` is the link to the server the rig dials ("Dialing a server"): `{"state":"off"\|"dialing"\|"connected","server":..,"link":"rig://<device id>","key":..}`, with `key` only for a caller who could change the settings (no PIN set, or the right one in `X-Duet-PIN`). |
| `GET /api/setlist` | `{"slots":8,"plans":[{"slot":k,"title":".."},..]}`: the slots that hold a plan, and its title |
| `PUT /api/setlist/<k>` | Store a plan in slot *k*. The body is a plan file (below). A bad line refuses the whole plan, `400 {"error":"bad plan line 12: <why>"}` (the first bad line, and why: `no LED strip on channel 1`, `LEDs 0-175, this strip has 60`, `time before the start`, `line too long`), and the old plan stays. |
| `PUT /api/setlist/<k>/midi?title=..` | On a board with Orchestrator Lite: plan a MIDI file (the body) into slot *k*, as the Hub would (above). Answers `{"ok":true,"warnings":[..]}` (what the import ignored), or why not (below). |
| `DELETE /api/setlist/<k>` | Forget the plan in slot *k* |
| `POST /api/setlist/<k>/play` | Home, then play stored plan *k* |
| `POST /api/stop` | Stop playing |
| `POST /api/estop` | Emergency stop, latched as with the hardware button |
| `GET /api/settings` | `{"wifi_ssid":..,"wifi_password_set":bool,"pin_set":bool,"dial":..,"dial_key_set":bool,"servers":[..]}`. The password, the PIN and the dial key are never sent back. |
| `POST /api/settings` | Body `{"wifi_ssid":..,"wifi_password":..,"servers":[..],"pin":".."}`; `wifi_ssid` and `servers` are required. Leave out `wifi_password`, `pin`, `dial` or `dial_key` to keep the saved one; `"pin":""` removes the PIN, `"dial":""` the server to dial. `dial` is a server's `http://` or `https://` address, which needs `dial_key`, the rig's key there (8-64 characters, no spaces). A new network, or a new server to dial, answers `{"ok":true,"restart":true}`, and the board restarts to join or dial it. |
| `GET /api/piano` | `{"low":21,"high":108,"strip_key":36,"nudge_mm":0,"leds":60,"leds_per_m":60,"reversed":false,"brightness":50,"white_key_mm":23.5}`: the piano and its lights (below). On a board with no LED strip, `404`. |
| `POST /api/piano` | The same fields; any left out keep their saved value. Saved, `{"ok":true,"restart":true}`, and the board restarts with the new strip. |
| `POST /api/piano/calibrate` | Light every C the strip reaches, middle C white: the saved setup, or the body's fields tried over it without saving. `409` while playing. |
| `POST /api/piano/light` | `{"midi":60,..}`: only that key (white or black, `low`-`high`) lit white, for the saved setup or the body's other fields tried over it without saving. Answers its LEDs, `{"first":20,"count":2}`, counted from the strip's left (count 0: the strip does not reach it). `409` while playing. |
| `POST /api/piano/lights-off` | The calibration's lights, or the key's, off |
| `POST /api/bottles/find` | On a board with a distance sensor: find the bottles along the rail, `{"bottles":6}` of them (below; none sent: as many as before). `409` while the rig plays or finds them already. |
| `POST /api/bottles` | Save the places just found. `{"ok":true,"restart":true}`, and the board restarts to play by them. `409` unless it found as many bottles as it was told of. |
| `POST /api/piano/keys` | `{"low":21,"keys":[[0,0],..,[0,1],..]}`: each key's LEDs from the piano's lowest key up, `[first, count]` (count 0: the strip does not reach it), for the saved setup or the body's fields over it. The page draws its keyboard by it. |

### The PIN

Anyone on the rig's network can use its page. A PIN (4-8 digits, set in the settings)
keeps changes to whoever knows it: once one is set, `POST /api/settings`,
`POST /api/piano`, `POST /api/bottles`, `PUT /api/setlist/<k>` (and `/midi`) and `DELETE /api/setlist/<k>` need it in an
`X-Duet-PIN` header, and answer `403` without it or with a wrong one. Playing, stopping
and the emergency stop never need it, nor lighting the calibration
(`/api/piano/calibrate`) or one key (`/api/piano/light`) and turning them off: they save nothing, and a playing rig refuses the calibration. After five wrong PINs in a row, changes are refused
for 30 seconds (`429`), so a PIN cannot be found by trying them all. The page asks for the
PIN when the rig has one and keeps it for the tab.

A forgotten PIN: hold the play button while the rig powers on. Only someone at the rig
can, and the PIN is gone (the Wi-Fi settings and the setlist stay).

### The piano and its lights

The board's page sets up the piano under the LED strip, as KeyGlow does: its lowest and
highest keys (`low`, `high`: white keys, A0-C8, an octave at least) and how wide a white
key is (`white_key_mm`, 15-30: a full-size piano's is 23.5, a 25-key mini keyboard's about
20; an octave, C to C, measured and divided by 7; the black keys and the dark gaps between
the keys' lights scale with it), the white key whose
left edge the strip's first LED starts at (`strip_key`), the strip's LEDs (`leds`, 1-600)
and LEDs a metre (`leds_per_m`, 10-400: any density, the common ones offered), which end its first LED is at (`reversed`: the
right), how bright it shines (`brightness`, 1-255) and how far right of `strip_key` it
really starts (`nudge_mm`, at most the strip's length either way). Each key lights the LEDs over it, at most
as many as the piano profile gives a white or a black key (`white_key_leds`,
`black_key_leds`: the middle ones; the highest key all of them); a key the strip does not reach stays dark. The board tells the Hub where the strip lies in its
LED strip's channel ([protocol](device-protocol.md)), so a practice lights the keys as
the board's calibration does. Until a setup is saved, the board's own holds (the SP805E:
60 LEDs at 60 a metre from C2, brightness 50; other boards 176 at 144 a metre from A0).

To calibrate: Calibrate lights every C. The nudge buttons move the strip one LED either
way, and while the lights are on each change lights the Cs again where they now fall. A
press that would nudge it further than its own length leaves it, and the page says so:
"Strip starts at" moves it further. A key tapped in the page's drawing of the keyboard,
white or black, is lit alone, and the page says how many LEDs it has; it stays lit, and is
lit again after each change, until another is tapped, Calibrate is pressed or the lights
go off.
When each C sits over its key, save.

### The bottles

On a board whose carriage has a distance sensor (`esp32-bench`), the page has a Bottles
part. Find bottles is told how many stand there (`{"bottles":6}`; 1 up to the instrument
file's notes), homes the carriage, then runs it along the rail at the homing speed until it
has passed that many, and back: ten seconds at most, striking nothing. Seeing fewer, it goes
to the rail's far end as the firmware has it (`travel_steps`). A bottle stands in the middle of where
the sensor sees it (two readings in a row must agree), and its place is the middle of the
two runs, as a reading is a little old by the time it is taken. The runs must see the same
bottles, each within 10 mm. Stop, the emergency stop, or a song from the Hub ends it.

`GET /api/info` has the state on such a board: `"bottles":{"state":..,"why":..,"needed":8,
"most":8,"found":[..],"saved":[..]}`: `state` is `idle`, `finding`, `found` or `failed` (`why` says
why, in words), `needed` how many bottles it looks for, `most` how many it can
have, `found` and `saved` the places
in carriage steps from home, empty for none.

Saved places stay when the power is off. Fewer bottles than the file has notes are its lowest
notes, the lowest nearest home; the rig then has no others, and refuses them
(`no bottle sounds that note`). The rig plays by the places (its own MIDI planning too), and
keeps them to itself: the Hub is told which notes there are and how soon one can follow
another (`describe`, [protocol](device-protocol.md)), and fits songs to that. A song stored on
the rig before was fitted to the old places: store it again. To tell
two bottles apart the sensor must see a gap between them; eight bottles on the 229 mm rail
stand 28 mm apart, which has not been tried on the bench.

### Other sites' pages

A browser on the rig's network would carry out any web page's requests to it. So the API
answers only the rig's own page: a request whose `Origin` header is not
`http://<its Host header>` is refused with `403`
(`only the rig's own page may use its API`), playing and stopping included. A request
with no `Origin` (the Hub, curl, a script) is not a page's, and is answered. The ESP32's
WebSocket link (`ws://<address>:8765`) refuses any handshake with an `Origin`: the Hub's
never has one, and a page's always does.

Success is `200 {"ok":true}`. Errors are `{"error":"..."}` with one of these statuses:
- 400: a bad request body. Settings: no `wifi_ssid` or `servers`, or not a network name
  of 1-32 bytes, a password of 8-63 characters or none, at most 4 `http://` or
  `https://` servers of at most 128 characters each, a PIN of 4-8 digits or none. A plan
  file: empty, no title line (or a bad title), a bad line (`bad plan line 12: <why>`), or no
  timed command (`bad plan length`). A MIDI file: one the device cannot read, or a bad
  `title`;
- 403: another site's page sent it, or the rig has a PIN and the request did not give it
  (or gave a wrong one);
- 404: no such path, no plan in that slot (`no plan in that slot`), or a MIDI file on a
  board without Orchestrator Lite (`this board cannot plan MIDI files: it has no
  Orchestrator Lite`);
- 405: the wrong method;
- 409: the device cannot do it now (`already playing`, `emergency stop`, `the rig is
  busy playing`, `playing from memory`, `another plan is being stored`: the texts the
  firmware sends);
- 413: a MIDI file larger than 32 KB;
- 422: a MIDI file whose song Orchestrator Lite does not plan (say a key off the keyboard,
  which the Hub fits onto the keys);
- 429: too many wrong PINs; try again in 30 seconds;
- 500: the device failed (flash it could not write; an Orchestrator Lite bug);
- 507: no room in flash for the plan.

The device decides each status from the kind of refusal (`Refusal` in
`firmware/lib/duet_core/src/duet_player.hpp`), never from its wording.

## Plan files

A plan file (JSON Lines, `.plan`) is how the device keeps a plan in its setlist, and how
its API takes one. The first line is the title, `{"title":"Rain on the Bottles"}` (at most
64 bytes). Then comes one timed command per line, exactly as in the device protocol
([device protocol](device-protocol.md#play-from-the-setlist), which has the rules a plan
keeps), with `t_us` counted from the plan's start. The Hub writes one
with `duet plan song.json -o song.plan`, or in code with `plan_file(...).text()`
(`duet.orchestrator.planfile`). A plan holds the parts the board has a channel for: a
piano's own board (a light strip, no carriage) gets the pianist's light cues and no
bottles.

```text
{"title":"Rain on the Bottles"}
{"type":"ring_at","seq":0,"t_us":66000,"pitch":72,"vel":90,"ch":0}
{"type":"ring_at","seq":1,"t_us":780285,"pitch":76,"vel":90,"ch":0}
```

The ESP32 streams the body into flash as it arrives (its web server's raw upload), so
a 4000-line plan never has to fit in RAM. A plan uploaded this way plays exactly like
one from the Hub: every line passes the same checks.

On the ESP32 the page is at `http://duet-rig-1.local` (port 80, announced over mDNS).
Boards that serve it report the `web` feature; QEMU's serial-only board does not.

## Wi-Fi setup

A board with nothing saved, or one that cannot join its saved network within 20 seconds,
opens an open network called `Duet-setup` (the bottle rig, `esp32-bench`:
`Duet-setup-bottles`). On that network, every name leads to the
board (a captive portal), so a phone shows the setup page by itself. The page puts the
Wi-Fi form first while `network` is `setup`. The board keeps trying a saved network
meanwhile, and closes `Duet-setup` once it has joined. The site's Setup page
(`/v1/setup`) gives these steps with a QR code that joins `Duet-setup`.

While a phone is on `Duet-setup` the board does not try its saved network: its one
radio would leave the setup network's channel to look for the router, and the phone
would lose the page. The serial monitor says why a join failed: the network not found
(its name, or a 5 GHz network), the password refused, or a security the board cannot
join (`duet_wifi_join.hpp`).

A board that loses its network later (a router restarting, a weak signal) asks to rejoin
it at growing intervals: 1, 2, 4 ... at most 30 seconds apart. If it is not back after
two minutes, the board also opens `Duet-setup`, so a person at the rig can see what is
wrong; it keeps trying meanwhile. Back on the network, it announces its address again.
A plan playing from the setlist plays on; a Hub's performance stops (the watchdog) and is
started again. The rules are in `firmware/lib/duet_core/src/duet_network_watch.hpp`,
tested natively; the radio itself only on a real board.

The settings are kept in NVS, the ESP32's non-volatile storage, where ESP-IDF keeps its
own Wi-Fi credentials. Anyone holding the board and a USB cable can read them. NVS
encryption (with flash encryption) would close that gap; it is not enabled.

The native device keeps settings in RAM and starts with none (`network` is `setup`).
Saving a network stands for the restart that joins it.

## Practice

A server can also play a song from its repertoire on the rig live, while it listens to
the pianist:
- **Play together:** the bot plays in time.
- **Wait:** the bot waits for each of the pianist's notes.
- **Follow:** the bot keeps the pianist's tempo.

The listening needs the rig's own microphone (a board with one wired, such as the
SP805E), or the keys of the Play page (on screen or a computer keyboard). With neither,
the practice can only play together.

The rig's page links to the server's Play page with this board in the link's fragment
(`#link=…&profile=…`, or `#lights=…` for a piano's own board; the browser never sends a
fragment to a server). While the address carries it, reloads included, the Play page
practises with the board; without it, the page is the plain Play page. The page keeps the
fragment in the browser, for the bottle rig and for the piano rig, so that one with a board
of its own each plays a duet: each board's page opens the Play page once, and from then on,
opened from either, the other joins when it answers (lights and microphone on the piano's,
bottles on the rig's). One that is off changes nothing. The status bar asks each
(`POST /v1/live/board`) and shows a light for it, as the Play page's choices do: every 15 s
one that dialed in; one at its own address (`ws://`), which goes to the last Hub that
connects, only on the pages that practise with it (Play and Microphone) and only until it
is ready, so that no other Hub's performance is cut off; the Play page asks it once more
when a plan file is saved for it, and when a practice on it fails. A fragment holds the board's key to
the server, so the browser then does too: a board whose page has not opened the site, and that no practice played on, for two days is
forgotten there. On Start it asks the server (`POST /v1/live`) with the song, the
`mode`, the `tempo`, how to reach the board, and as `input` the board's microphone
(`rig_microphone` from `GET /v1/live/inputs`) when the fragment says it has one wired
(`mic`). How to reach it is the `link` from `/api/info` (`ws://…` or `tcp://…`), or
`rig://<device id>` and its key for a rig that dialed the server ("Dialing a server"
below), with its carriage instrument (`profile`); the Play page draws that rig
(`GET /v1/live/rig?profile=…`). The server connects to the board over that link and plays
(`duet.conductor.practices`); the Play page follows it and at the end shows how it went. Stop
ends it and the rig goes quiet: the protocol's `stop` clears what the Hub has queued. A
server runs one practice at a time on each board, as a rig takes one Hub at a time.

With a board whose microphone is wired (`mic` in the fragment), the Play page links to
the microphone test (`/v1/mic`, with the same fragment): the server listens through the
microphone a practice would hear the pianist with, on the same path (`POST
/v1/live/listen`: on the board, or on the Hub for a board that dialed in, as
`DUET_HEARING` says, or as chosen on the page, for the practices started from that browser
too), and each note heard lights on a piano on the page, with the range
of keys a microphone names. Its "Learn this keyboard" lights each key of the board's
piano in turn (`POST /v1/live/learn`), and the Hub learns how each sounds there. With no
board at hand, its **Virtual pianist** is heard by the site's own simulated rig instead.

## Dialing a server

A server on the internet cannot reach a rig behind a home router: the router drops a
connection that starts outside. So the rig dials the server instead and keeps the
connection open, and the server plays it over that connection.

- On the rig's page, Settings: "Duet website to stay linked to" (`dial`, e.g.
  `https://duet-p8mykg.fly.dev`), chosen from the "Duet websites" as typed in the form, or
  "None" (`"dial":""`); a saved one no longer among them stays a choice until another is
  saved. With a website chosen, "The rig's key on that website" (`dial_key`). The
  rig restarts and dials it, and dials again every 5 s while it does not answer or after
  the link drops. Over `https://` it checks the server's certificate against Let's
  Encrypt's roots (`firmware/src/dial_roots.h`).
- The rig opens the WebSocket `wss://<server>/v1/rigs/link` with its device id in
  `X-Duet-Rig` and its key in `Authorization: Bearer <key>`. The server keeps the rigs it
  knows in `DUET_RIG_KEYS` (`<device id>=<key>`, comma-separated) and refuses any other
  before the socket opens (403).
- While it is connected, the server knows it as `rig://<device id>`. A practice names that
  link, and the rig's key in `rig_key`; without the key it is refused (`RIG_KEY_INVALID`,
  403). A read-only server plays such a rig too: it is not dialed by the server.
- The page shows the link under "Online". Its link to that server's Play
  page carries `rig://<device id>` and the key, from `/api/info`; a rig with a PIN shows
  its key only once the PIN is given.
- A board without a carriage (a piano's own, with its LED strip: the SP805E) is sent as the
  practice's `lights` (and `lights_key`) instead: the server's own rig plays the bot parts
  and the board lights the pianist's keys. In "play together" the pianist then plays along
  by the lights, unheard.
- While a Hub on the home network is connected (`ws://…:8765`), it has the rig: what the
  dialed server sends meanwhile is not heard.
- Over the connection the protocol is the same as over a serial port: the Hub greets
  first (`greet`), and the rig answers with its greeting. The rig takes one Hub at a time,
  and stays connected between practices. A rig that dials again replaces its old
  connection.

The internet adds its delay (about 50-150 ms) between the Hub and the rig. The rig plays
its timed commands at their times, so the bottles keep the beat, but they answer the
pianist later than on the home network. An open connection also keeps the server
awake.

## The native device

The native device prints `http <port>` as its second line, and `--http-port N` chooses
the port. The tests in `tests/test_device_api.py` run against it.
