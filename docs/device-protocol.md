# Device protocol

The contract between the **conductor** on the Hub (Python, `src/duet/protocol.py`,
`src/duet/conductor/link/gateway.py`) and the **player** on the rig (ESP32 firmware,
`firmware/lib/duet_core/`: `Player` in `duet_player`, `Instruments` in
`duet_instruments`, and one class per instrument: `CarriageStriker`, `LedStrip`, `MidiOut`). See [components](design/components.md) for the names. Both sides must follow this page exactly. The contract test
(`tests/conformance/test_firmware.py`) runs the Hub's real command stream through the C++
core and checks that it agrees with the Python simulator.

**Protocol version: 9** (sent by the device in `hello`).

## Channels

A board drives a few things, one **channel** each: today a carriage with its striker
(`carriage_striker`), the LED strip over the keys (`led_strip`), a MIDI out port
(`midi_out`) and the microphone by the piano (`microphone`). The board lists them
(`firmware/boards/<board>/board.h`); the device describes them on connect; every timed
command carries `ch`, and the device refuses a command for a channel it does not have,
or of the wrong kind (`error: no such channel`).

| Kind | Commands | Described with |
|---|---|---|
| `carriage_striker` | `ring_at`, `ready_at` | `count`: its notes (bottles); `latency_ms`: from a strike until its bottle sounds; `duty_limit`, `duty_window_us`: the solenoid's limit it enforces; and, when asked, how soon one note can follow another (`describe`) |
| `led_strip` | `light_at`, `led_frame_at` | `lights`: whether it takes `light_at` (below); `count`: its number of LEDs; `strip_key`: the white key (MIDI) whose left edge its first LED starts at, `nudge_mm` further right; `leds_per_m`; `white_key_mm`: the piano's white keys' width, its black keys and the gaps between keys' lights scaled with it; `low`, `high`: the piano's lowest and highest keys (MIDI) (as the board's page sets them up, `/api/piano`) |
| `midi_out` | `note_at` | — (a MIDI out port, 31250 baud) |
| `microphone` | `listen`, `expect`, `bottle` | `count`: its samples a second (0: none is wired) |

The Hub never assumes channel numbers: the conductor sends each message on the target
device's channel of that message's kind. Today's boards have the carriage on 0, the
strip on 1, MIDI out on 2 and the microphone on 3.

**The bottles are the board's job.** The Hub says which note is to sound, and when
(`ring_at`). Where the bottle stands, how fast the carriage goes, when it must leave, when
the striker must fire and for how long is worked out on the board
(`duet_carriage_plan.cpp`). What a planner needs of it the board says when asked: its notes,
and the shortest time from each to each (`reach`). Firmware before this has no `count` in
its carriage channel and would not know the notes: the Hub refuses it and says to update it.

**The lights are the board's job.** The Hub says which key to light and what the light
means (`light_at`); the board knows its strip, so it works out which LEDs are over the
key, and in which colour (`duet_lights.hpp`; the same table on the Hub is
`duet.instruments.lights`). Firmware without this does not say `lights`, and works as
before: the gateway turns each `light_at` into the `led_frame_at` that shows it on the
strip the board described. So `lights` needs no new protocol number, and a board need not
be updated for it; updated firmware still takes `led_frame_at`, which stored plans use.
A Hub older than `lights` cannot read the greeting of a board that says it: update the
Hub first.

## At a glance

```mermaid
flowchart LR
    subgraph hub["Hub"]
        cond["Conductor<br/>Hub-clock times"]
        gw["Gateway<br/>converts to device time<br/>tracks acks"]
        bg["Background tasks<br/>heartbeat every 250 ms<br/>resync every 2 s"]
    end
    subgraph dev["Device (ESP32)"]
        parse["Parser"]
        q[("Command queue<br/>256 slots, time order")]
        set[("Setlist")]
        ex["Instruments<br/>safety rules"]
        hw["Motor · solenoid · LEDs · MIDI out"]
    end
    cond -->|"ring_at · ready_at · note_at · light_at<br/>home · estop · plan · play · stop"| gw
    bg --> gw
    gw -->|"JSON messages<br/>(greet first on serial)"| parse
    parse -->|"timed"| q
    parse -->|"plan lines"| set
    set -->|"play"| q
    q -->|"when due"| ex
    parse -->|"home · estop · stop · ping · heartbeat<br/>immediately"| ex
    ex --> hw
    ex -->|"hello · channel · ack · time_pong · telemetry · fault"| gw
```

## Transport

| | WebSocket (normal) | USB serial (bench, fallback) |
|---|---|---|
| Where | `ws://<rig>:8765/` on the LAN | 115200 baud, the ESP32's USB port |
| Finding the rig | mDNS: service `_duet._tcp`, host `duet-rig-1.local` | the serial port name |
| Framing | one JSON object per text frame | one JSON object per line (`\n`) |
| Size limit | 255 bytes per message (device buffer) | 255 bytes per line |
| Clients | one Hub at a time; a new connection takes over | — |
| The Hub's address for it | `ws://duet-rig-1.local:8765` | `serial:///dev/<port>` (`serial://COM3` on Windows), or `tcp://host:port` for a serial port over TCP (QEMU, ser2net) |

The device mirrors everything it sends to serial too, so a serial monitor shows the
whole conversation during bench work.

## Message envelope

Every message is a flat JSON object with a `type` and a `seq`:

```json
{"type":"ring_at","seq":42,"ch":0,"t_us":987654321012,"pitch":76,"vel":90}
```

- **UTF-8.** Messages travel as UTF-8 JSON. The Hub writes text (a plan's title) as
  UTF-8, not `\u` escapes: the firmware refuses escaped surrogate pairs.
- **No nesting**, except lists of numbers (`rgb`, `pitches`, `after_ms`). The firmware parser is a small flat-object
  reader with no JSON library.
- **Integers for times**: microseconds, always on the **device's own clock** when on the
  wire. Inside the Hub, times are on the Hub clock; the gateway converts them.
- **`seq`** identifies a message for acknowledgements:

| Who sends it | `seq` values |
|---|---|
| Gateway (every command and clock ping) | 1, 2, 3 ... counting up for the whole connection |
| Device (`hello`, `channel`, `telemetry`, `fault`) | 0 |
| Device (`ack`, `time_pong`) | the `seq` of the message being answered |

A command sent twice with the same `seq` (a resend) runs once: the device answers it
with the same `ack` as the first time. It remembers its last 32 answers, and forgets them
when a Hub connects (on `greet`, or a new WebSocket), since a new connection numbers
from 1 again. `time_ping` is always answered afresh.

The conductor numbers each performance's plan from 0. The gateway puts its **own**
counter on the wire and remembers which plan number each wire `seq` stands for, so two
performances on one connection can never mix up their acknowledgements, and errors are
reported with the plan's number.

## Messages

### Hub → device

| Type | Fields | Timed? | Answer | What the device does |
|---|---|---|---|---|
| `home` | — | no | `ack`, then `telemetry` when homed | Clears the queue, drives toward the sensor, sets position 0 |
| `ring_at` | `ch`, `t_us`, `pitch`, `vel` (1–127) | yes | `ack` on receipt; `error: no bottle sounds that note` | The bottle of `pitch` sounds at `t_us`, struck as hard as `vel`: the device works out the move and the strike |
| `ready_at` | `ch`, `t_us`, `pitch` | yes | `ack` on receipt; `error: no bottle sounds that note` | At `t_us`, the carriage leaves for the bottle of `pitch`, to be there when its `ring_at` comes: a live performance does not always know that time yet (wait mode, follow mode). Sent after the `ring_at` of the note before |
| `note_at` | `ch`, `t_us`, `midi` (MIDI channel 0–15), `pitch`, `vel` (0 = note off) | yes | `ack` on receipt | At `t_us`, sends the MIDI note on (or off). Needs no homing |
| `light_at` | `ch`, `t_us`, `light` (`play`, `next`, `early`: a key's; `count_in`, `finish`, `your_turn`: the whole strip's), `on`, `key` (MIDI; only for a key's light) | yes | `ack` on receipt | At `t_us`, shows the light over the key, or the whole strip, or puts it out. Two keys that share an LED: it shows the one to play. A key past the strip's end stays dark |
| `led_frame_at` | `ch`, `t_us`, `first`, `count`, `rgb` | yes | `ack` on receipt | At `t_us`, fills LEDs `first … first+count−1` with `rgb` and shows |
| `estop` | — | no | `ack` | Stops motion, solenoid off, clears the queue, latches |
| `time_ping` | `t1` (Hub clock) | no | `time_pong` | Answers immediately |
| `heartbeat` | — | no | none | Only resets the watchdog |
| `plan` | `slot` (0–7), `lines`, `title` (optional: one line of UTF-8, at most 64 bytes, no control characters) | no | one `ack`, after the last line | The next `lines` timed commands are stored as a plan in the setlist (below) |
| `play` | `slot` | no | `ack` | Homes, then plays the stored plan on its own (below) |
| `stop` | — | no | `ack` | Stops playing: a stored plan, or the Hub's queued commands (a live performance stopped from the page). Clears the queue, stops the carriage, LEDs and MIDI notes off |
| `greet` | — | no | `hello`, then the `channel`s | The Hub's first message on a serial link (below) |
| `describe` | — | no | `reach`, one for each note | Asks the carriage what it can play. The bench's firmware (`esp32-bench`) has the notes of the bottles it last found ([device API](device-api.md#the-bottles)) |
| `listen` | `ch`, `on`, `sound` (optional) | no | `ack`; `error` with no microphone wired, or no ears to name the notes | Starts (or stops) sending what the microphone hears: the notes, or with `sound` the sound itself (below) |
| `expect` | `ch`, `t_us`, `pitches` (1–10) | yes | `ack`; `error: not listening` unless listening for notes | Wait mode: listens for these notes, pressed at `t_us` or later |
| `bottle` | `ch`, `t_us`, `pitch` | yes | `ack`; `error: no bottle sounds that note` while listening for notes | A bottle another board strikes sounds `pitch` at `t_us`: not the pianist. Ignored unless listening for notes |

### Device → Hub

| Type | Fields | When |
|---|---|---|
| `hello` | `protocol`, `device_id`, `board`, `profile`, `features` (list), `channels` (how many) | When a WebSocket connects; on a serial link, in answer to `greet` |
| `channel` | `ch`, `kind`; a carriage: `count` (its notes), `latency_ms`, `duty_limit`, `duty_window_us`; a strip: `count`, `strip_key`, `nudge_mm`, `leds_per_m`, `white_key_mm`, `low`, `high`, `lights` (left out if false); anything else: `count` | Right after `hello`, one per channel |
| `reach` | `seq` 0, `ch`, `pitch`, `home_ms`, `after_ms` | In answer to `describe`, one for each of its notes, lowest first: how soon `pitch` can sound from the home position, and after each of the notes, in the same order (whole ms, rounded up). The Hub fits songs to these |
| `ack` | `status`: `ok` or `error: …` | For every command except `heartbeat` and `time_ping`, and the lines of a plan upload (one ack after the last) |
| `time_pong` | `t1`, `t2` (arrived), `t3` (left), device clock | Answer to `time_ping` |
| `telemetry` | `homed`, `position` (steps), `queued` | When homing ends; when position stops being trusted |
| `fault` | `code`, `detail` | When a safety rule refuses or stops something (below) |
| `heard` | `seq` 0, `ch`, `t_us` (pressed), `pitch`, `vel`, `expected` | While listening for notes: a note the pianist played, named at its attack, or one waited for (`expected`, `vel` 0) |
| `sound` | `seq` 0, `ch`, `t_us`, `pcm` | While listening with `sound`: up to 256 samples heard from `t_us` on, base64 of 16-bit little-endian, at the channel's `count` a second. Over Wi-Fi only |

### Examples

```json
{"type":"hello","seq":0,"protocol":9,"device_id":"duet-rig-1","board":"esp32-classic","profile":"bottles-v1","features":["wifi","flash","play_button","estop_button","web"],"channels":3}
{"type":"channel","seq":0,"ch":0,"kind":"carriage_striker","count":8,"latency_ms":12,"duty_limit":0.200,"duty_window_us":10000000}
{"type":"channel","seq":0,"ch":1,"kind":"led_strip","count":176,"strip_key":21,"nudge_mm":0,"leds_per_m":144,"white_key_mm":23.5,"low":21,"high":108,"lights":true}
{"type":"channel","seq":0,"ch":2,"kind":"midi_out","count":0}
{"type":"home","seq":0}
{"type":"ack","seq":0,"status":"ok"}
{"type":"telemetry","seq":0,"homed":true,"position":0,"queued":0}
{"type":"describe","seq":0}
{"type":"reach","seq":0,"ch":0,"pitch":72,"home_ms":66,"after_ms":[60,98,120,137,152,165,180,194]}
{"type":"ready_at","seq":7,"ch":0,"t_us":5012640345,"pitch":79}
{"type":"ring_at","seq":8,"ch":0,"t_us":5012767345,"pitch":79,"vel":90}
{"type":"light_at","seq":8,"ch":1,"t_us":5012767345,"light":"play","on":true,"key":67}
{"type":"led_frame_at","seq":9,"ch":1,"t_us":5012767345,"first":93,"count":2,"rgb":[255,255,255]}
{"type":"time_ping","seq":17,"t1":81234567}
{"type":"time_pong","seq":17,"t1":81234567,"t2":1068889101,"t3":1068889102}
{"type":"heartbeat","seq":0}
{"type":"fault","seq":0,"code":"NOT_ARRIVED","detail":"strike before the carriage arrived"}
```

### Units

| Field | Unit | Notes |
|---|---|---|
| `t_us`, `t1`, `t2`, `t3` | µs, 64-bit | device clock on the wire (`esp_timer_get_time()`) |
| `position` | microsteps from home | `bottles-v1`: 80 steps per mm, 0 … 18 288 |
| `home_ms`, `after_ms`, `latency_ms` | ms | `latency_ms` may have a fraction |
| `first`, `count` | LED index, LED count | 0 … 175 on the 88-key strip |
| `rgb` | 0–255 each | the device also applies a global brightness limit |

## A session, start to finish

```mermaid
sequenceDiagram
    autonumber
    participant H as Hub gateway
    participant D as Device

    H->>D: open WebSocket (on a serial link: send greet)
    D-->>H: hello {protocol 9, device_id, board, profile, features, channels 4}
    D-->>H: channel {ch 0, carriage_striker, count 8}
    D-->>H: channel {ch 1, led_strip, count 176}
    D-->>H: channel {ch 2, midi_out}
    H->>D: describe
    D-->>H: reach {ch 0, pitch 72, …}, one for each note

    rect rgb(235, 245, 255)
    Note over H,D: Clock sync: 16 pings, the fastest round trip wins
    loop 16 times
        H->>D: time_ping {t1}
        D-->>H: time_pong {t1, t2, t3}
    end
    end

    par every 250 ms
        H->>D: heartbeat
    and every 2 s
        H->>D: time_ping … (resync, drift estimate)
    end

    rect rgb(240, 255, 240)
    Note over H,D: Prepare
    H->>D: home
    D-->>H: ack ok
    Note right of D: carriage creeps to the sensor
    D-->>H: telemetry {homed: true, position: 0}
    end

    rect rgb(255, 248, 235)
    Note over H,D: Perform: each command 500 ms ahead of its time
    H->>D: light_at (count-in) …
    H->>D: ring_at {t_us: T, pitch, vel}
    D-->>H: ack ok
    Note right of D: queues the move and the strike,<br/>so that the bottle sounds at T
    end
```

## Timing rules

![What is on the wire around one strike](images/wire-timeline.svg)

| Rule | Value | Where |
|---|---|---|
| Lookahead (fixed, wait, jam, ensemble) | 500 ms | `duet.conductor.perform.LOOKAHEAD_US` |
| Lookahead (follow mode) | 150 ms | `duet.conductor.perform.FOLLOW_LOOKAHEAD_US` |
| Start buffer before the count-in | 300 ms | `duet.conductor.perform.BUFFER_S` |
| Heartbeat | every 250 ms | `HEARTBEAT_EVERY_S` in `duet.conductor.link.gateway` |
| Watchdog | 1 s of silence while moving | `Config::watchdog_us` |
| Clock sync at connect | 16 pings | `SYNC_SAMPLES` in `duet.conductor.link.gateway` |
| Resync | every 2 s | `DeviceGateway(resync_every_s=2.0)` |
| Target sync error | under 2 ms | tested on localhost and at 2000 ppm drift |
| Device queue | 256 commands | `kQueueSize` |
| Counted as late | over 5 ms | `Config::late_tolerance_us` |
| Homing timeout (device) | 20 s | `Config::homing_timeout_us` |
| Homing wait (Hub) | 30 s | `duet.conductor.perform.HOMING_TIMEOUT_S` |
| Gateway request timeout | 5 s | `DeviceGateway(timeout_s=5)` |

Why the heartbeat exists: without it, a long carriage move can come more than 1 s after
the Hub's last command, and the watchdog stops the rig mid-performance. The contract test
`test_heartbeats_keep_the_watchdog_quiet` shows both cases.

## A board on another protocol

The greeting (`hello`) gives the protocol number. A board on another number than the Hub's
is refused before anything is sent, and the error says which side is the older one: older
firmware is to be updated (the Play and Microphone pages link to the steps); for newer
firmware, the Hub is.

## Clock sync

```mermaid
sequenceDiagram
    participant H as Hub clock
    participant D as Device clock
    H->>D: time_ping, sent at t1
    Note right of D: t2 = when it arrived
    Note right of D: t3 = when the pong left
    D-->>H: time_pong {t1, t2, t3}
    Note left of H: t4 = when it arrived
    Note over H,D: offset = ((t2 − t1) + (t3 − t4)) / 2   (device minus Hub)<br/>delay = (t4 − t1) − (t3 − t2)   (time on the wire)
```

- Of the 16 samples, the one with the **smallest delay** wins: it was least disturbed by
  the network, and the true offset is within ±delay/2 of it.
- Every resync also estimates **drift** (how fast the device crystal runs, in ppm), from
  how the offset changes between syncs, smoothed 50/50 with the previous estimate.
- The gateway converts every timed command:
  `device_t = hub_t + offset + drift_ppm × (hub_t − sync_time) / 10⁶`.

## Device state

```mermaid
stateDiagram-v2
    [*] --> NOT_HOMED: power on
    NOT_HOMED --> HOMING: home
    HOMING --> READY: sensor triggers<br/>(telemetry homed true)
    HOMING --> NOT_HOMED: 20 s timeout<br/>(fault HOMING_TIMEOUT)
    READY --> READY: timed commands run in time order
    READY --> NOT_HOMED: 1 s silent while moving or holding a note<br/>(fault WATCHDOG, telemetry homed false)
    READY --> HOMING: home
    NOT_HOMED --> ESTOPPED: estop / button
    HOMING --> ESTOPPED: estop / button
    READY --> ESTOPPED: estop / button
    ESTOPPED --> [*]: power cycle only
```

### How the queue runs

- Timed commands are kept in **time order** (ties by `seq`), whatever order they arrive in.
- Each loop the device runs every command whose `t_us` has passed. A command that is
  already late still runs, and counts as late if more than 5 ms behind.
- `home` and `estop` clear the queue.
- A `ring_at` becomes a move, if the carriage is at another bottle, and a strike, when it
  arrives: the move as late as it can be, the strike `latency_ms` before `t_us`. Notes are
  planned in the **order they arrive**, each from where the one before leaves the carriage.
  One asked for too soon after the last is struck as soon as it can be, and counts as late.
  One that comes while the carriage homes is planned once it has.
- A move due while the solenoid is still on starts once it lets go.
- A strike only fires if the carriage is **not moving and is where the last move sent it**,
  with no move still waiting for the solenoid.
  Otherwise it is refused with `NOT_ARRIVED`.
- On a rig with a distance sensor on the carriage, a strike is also refused
  (`OFF_BOTTLE`) when the sensor, reading since the carriage stopped, sees no bottle
  above it. A strike sooner after arriving than the sensor's next reading (about 20 ms)
  is not judged.

## Answers and faults

### `ack` statuses

| Status | Meaning | Hub should |
|---|---|---|
| `ok` | Accepted (queued, or done for `home` / `estop`) | nothing |
| `error: message too long` | A message longer than 255 bytes; sent with `seq` 0, since the message was cut | log it; it is a Hub bug |
| `error: cannot parse` | Not valid JSON, unknown type, or missing fields (a timed command without `ch`) | log it; it is a Hub bug |
| `error: not supported` | A command the device's instruments do not run (an untimed command no handler takes) | log it; it is a Hub bug |
| `error: no such channel` | A timed command for a channel the device does not have, or of the wrong kind; `home` on a device with no carriage | log it; it is a Hub bug |
| `error: LEDs outside the strip` | An LED frame past the end of the device's strip | plan for the device's strip (its `channel` count) |
| `error: the key is not on the piano` | A `light_at` for a key outside the piano's `low` to `high` | fit the part to the keys the board says; a practice does |
| `error: no bottle sounds that note` | A `ring_at` or `ready_at` for a note the rig does not have | fit the part to the notes the rig says; a practice does |
| `error: queue full` | 256 commands already waiting | send less far ahead |
| `error: emergency stop` | The rig is latched in emergency stop | stop the performance; a person must power-cycle |
| `error: playing from memory` | A live timed command or an upload while a stored plan plays | send `stop` first |
| `error: already playing` | `play` while a stored plan plays | send `stop` first |
| `error: no plan in that slot` | `play` of an empty slot | upload the plan |
| `error: bad plan line` / `bad plan length` / `bad plan slot` / `bad plan title` | A `plan` upload broke a rule below; nothing was stored | fix the upload |
| `error: another plan is being stored` | An upload while another plan is being stored (from the device API) | wait, then upload again |
| `error: upload replaced` | A new `plan` upload began before this one's lines all came; this one was dropped | nothing, if the new upload was meant |
| `error: upload stalled` | No plan line for 2 s during an upload; nothing was stored | upload again |
| `error: storage full` | The device's flash is full | upload to a slot already in use |
| `error: storage failed` | Flash could not delete a plan (the device API's delete; not sent as an ack) | try again; check the flash |

### What the gateway does with answers

- The gateway refuses a device on another protocol version, then compares its
  carriage channel's duty limit and the notes it says it has with the profile the Hub plans with, and
  refuses to connect if they differ (`DeviceMismatch`): a song the Hub thinks playable
  would otherwise be refused mid-performance.
- `board` and `features` say what this device can do beyond the core (feature names:
  `firmware/lib/duet_core/src/duet_features.hpp` and `duet.conductor.link.features`;
  `orchestrator-lite` means the rig can plan a MIDI file itself). The Hub and the app decide from the
  features, never from the board's name.
- Any `error: …` ack, a `WATCHDOG`, `HOMING_TIMEOUT` or `STALL` fault, or a lost connection stops
  the performance: every waiting call wakes at once and the next `send` or wait raises
  `DeviceFault`. Other faults are recorded in `gateway.faults` and the music plays on.

### Fault codes

| Code | Cause | Device action | Hub / person should |
|---|---|---|---|
| `NOT_HOMED` | A move or strike before homing | refuses it | send `home` and wait for telemetry |
| `SOFT_LIMIT` | A bottle beyond the rail | refuses the move | find the bottles again, or fix the instrument file's positions |
| `MOVE_OVERLAP` | A move began before the last one ended | starts the new move | a firmware bug: it plans its own moves |
| `NOT_ARRIVED` | Strike while the carriage was still moving | skips the strike | the carriage is slower than the firmware has it: check the belt and the motor, or lower its speed |
| `OFF_BOTTLE` | Strike where the distance sensor sees no bottle above the carriage (rigs with that sensor) | skips the strike | find the bottles again on the rig's page |
| `SENSOR_SILENT` | The distance sensor gave no reading for 1 s (reported once, until it reads again) | plays on, striking unchecked | check the sensor's wiring; the board restarts it by itself |
| `DUTY_CYCLE` | Solenoid over 20% on-time in 10 s | skips the strike | the score is too dense; repair should have caught it |
| `WATCHDOG` | 1 s with no message while moving or holding a MIDI note | stops, silences MIDI, clears the queue, un-homes | check Wi-Fi; re-home and restart |
| `HOMING_TIMEOUT` | The sensor never triggered within 20 s | stops | check the sensor wiring and its distance to the carriage |
| `LOST_STEPS` | Homing found the sensor more than 1 mm (80 steps) from where the count put it: the motor skipped or the carriage jammed since the last homing; the detail says how far | recounts from the sensor and plays on | if it recurs, check the belt tension and the motor current, or lower the profile's speed |
| `STALL` | The home sensor sees the carriage while its count is more than 10 mm (800 steps) from home | stops, clears the queue, un-homes | free the carriage, then re-home |
| `PLAN_CORRUPT` | A stored plan line cannot be read back | stops playing | store the song again: firmware from before `ring_at` stored it, or the file is damaged |
| `PLAYS_LATE` | A stored song asks for a bottle sooner than the carriage can be there (reported once a song) | plays on, the bottles late | store the song again, made for this rig |
| `PLAY_FAILED` | A stored command was refused (e-stop, or not for this board) | stops playing | check the e-stop; upload the song again |

## Play from the setlist

The rig can play a stored plan with no Hub: upload once, then press the play button.
The rig keeps its plans in its **setlist** (`Setlist` in `duet_setlist.hpp`; 8 slots).
The orchestrator does all the thinking at upload time (`duet upload song.json --device …`,
`plan_file` in `duet.orchestrator.planfile`): the plan is the same timed commands a live
performance would send, count-in included, starting from the home position, with `t_us`
counted from the plan's start.

```mermaid
sequenceDiagram
    participant H as Hub
    participant D as Device
    H->>D: plan {seq 41, slot 2, lines 40}
    H->>D: ring_at {t_us …, ...} ... 40 timed lines (heartbeats may come between)
    D-->>H: ack {seq 41, ok}
    Note over H,D: later, with or without the Hub
    H->>D: play {slot 2}  (or: the play button)
    D->>D: home, wait 0.5 s, then run the plan on its own clock
```

Rules the device keeps:

- **Uploading.** Only timed commands count as plan lines; heartbeats and clock pings
  in between are handled as usual. Every line must have `0 ≤ t_us ≤ 1 h`
  (`kMaxPlanUs`): a stored plan lasts at most an hour, and the Hub's `plan_file` and
  Orchestrator Lite refuse a longer one ("the plan lasts over an hour: a stored plan
  holds at most one"). If any line
  is bad, nothing is stored and the slot keeps its old plan. At most 4000 lines
  (`kMaxPlanLines`).
- **Made for the rig as it was.** A plan holds notes, not places: it still plays after the
  bottles are found again, but a slower carriage may then be late (`PLAYS_LATE`). Plans stored by firmware
  before `ring_at` cannot be read (`PLAN_CORRUPT`): store them again.
- **Playing.** Always homes first: a plan is made from the home position. Stored
  commands are queued half a second ahead, exactly as the Hub's conductor sends them,
  so every safety rule (homing, travel, duty cycle, e-stop) still applies. The device
  is its own conductor, so the watchdog does not stop it. The plan ends when its last
  move and strike have finished.
- **While playing**, live timed commands and uploads are refused; `home`, `estop` and
  `stop` stop the plan first.
- **The play button** plays the next stored plan (cycling through the slots); pressed
  while one plays, it stops it.
- **Storage.** The rig keeps its setlist in flash (LittleFS, `FlashSetlist` in
  `firmware/src/flash_setlist.h`), so it survives power-off. The QEMU build and the native
  device keep it in RAM (`MemorySetlist`).

## Safety rules the device keeps on its own

These hold whatever the Hub sends; the faults they raise are in the
[fault codes](#fault-codes).

- Timed commands run in time order on the device's own clock; the Hub converts times.
- Nothing moves before homing, nor outside `0..travel_steps`, and the carriage never
  moves while the solenoid is on.
- A strike only fires when the carriage has arrived where the last move sent it, and
  each pulse is capped at 50 ms.
- Solenoid on-time stays under 20% of any 10 s window.
- If the Hub is silent for 1 s while the carriage moves or a MIDI note is held, the
  device stops and asks to re-home (the watchdog). The Hub's gateway sends a heartbeat
  every 250 ms, so this only fires when the link is lost.
- Emergency stop (the button, which the firmware reads every loop, or the message)
  latches until power is cycled.
- **MIDI out never hangs a note.** Stopping a plan, an emergency stop and the watchdog
  send All Notes Off (controller 123) on all 16 MIDI channels.
- A plan from the setlist plays through the same queue and rules, from home.

## Listening to the pianist

The microphone is on the rig, by the piano. Where the pianist's notes are named in its
sound is a setting on the Hub (`DUET_HEARING`, [configuration](configuration.md)):

- **On the rig** (`listen {on: true}`): the rig's ears (`duet_hearing`, the same method
  as the Hub's `MicListener`) name each note and send `heard`. In wait mode the Hub sends
  `expect` for the next notes it waits for as soon as it stops waiting for the ones
  before, with `t_us` when a key becomes theirs (after the key that answered the notes
  before, maybe still to come), so a key pressed early is heard however long before the
  wait it came, also one pressed several notes ahead. When another board strikes the
  bottles, the Hub sends `bottle` for each, so their sound is not taken for the pianist.
- **On the Hub** (`listen {on: true, sound: true}`): the rig sends its sound, and the Hub
  hears it. `expect` is refused and `bottle` ignored, since the Hub knows both itself.
  A board that dialed the server is always heard this way: its encrypted link leaves
  its ears too little memory (`error: not enough memory to listen`).

**Learning the keyboard.** The Microphone page's "Learn this keyboard" (`POST
/v1/live/learn`) lights each key in turn and asks the board for its sound (`listen {on:
true, sound: true}`) wherever `DUET_HEARING` says, and the Hub learns how the key sounds
from its press ([how the Hub hears](internals.md#hearing-the-pianist)). What is learned is
used where the Hub hears the pianist: always for a board that dialed in, and with
`DUET_HEARING=hub`. The board's own ears do not use it yet: with `DUET_HEARING=rig`, they
judge every key as a typical piano's.

Listening stops when the Hub falls silent or another Hub connects. `t_us` in all these
messages is device time; the gateway converts it both ways.

## Changing the protocol

1. Add the message to `src/duet/protocol.py`. The Python registry picks up every
   `Message` subclass automatically.
2. Add it to the firmware: `Type` and `parse()` in `duet_protocol.hpp/.cpp`, and handle it
   in `Player::on_message` (uploads, play, stop) or `Instruments::on_command` (answered and
   queued); a timed command is run by its instrument's `run` (`CarriageStriker`, `LedStrip`
   or `MidiOut`), which may refuse one it cannot play in `refuses`.
3. Add a round-trip test in `tests/test_device_link.py` and, if it changes what the rig
   does, a case in `tests/conformance/test_firmware.py`.
4. Update this page. Raise `protocol` in `hello` for any change an old device would not
   understand.
