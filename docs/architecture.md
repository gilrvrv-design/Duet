# Duet architecture (as built)

How the code that exists today fits together. The system is described as a band of
components, each with one job and a contract; [components](design/components.md) defines
them. For the wire format between the Hub and the rig, see the
[device protocol](device-protocol.md); for the rig's own page, the
[device API](device-api.md); for building the rig, the [rig guide](rig-guide.md).

## The system

![Duet system architecture](images/system-architecture.svg)

The **Hub** (a laptop or a Raspberry Pi) writes, keeps, plans and conducts songs and
teaches the pianist. The songwriter takes a song from three sources: it composes one from
a request (with Claude), transcribes a recording, or imports a MIDI file or song JSON. The
**rig** (an ESP32) plays two instruments. The bot plays the **bottle xylophone**
(`bottles-v1`): a stepper and belt move the carriage, a solenoid strikes the tuned glass
bottles, a home sensor finds position 0. The pianist plays the **piano** (`piano-88`),
guided by the LED strip over its keys. The Hub and the rig talk
[protocol 6](device-protocol.md) on the local network or over USB. The
rig also works alone: its own page, served to any browser on the network, plays the plans
in its setlist, and on the lite builds plans a MIDI file itself. The diagram is drawn by
`tools/make_architecture_diagram.py`; a test fails if it is out of date.

## The big picture

A **songwriter** writes a **song** (song JSON, `duet-song/3`). The **repertoire** keeps
it. The **orchestrator** plans it for the instruments: it checks each part against its
instrument and the pianist's level, repairs it if needed, and writes each instrument's
timeline as a **plan** (protocol commands). The **conductor** runs the plan with the
rig's **player** and **instruments**, while the **listener** hears the pianist. The
conductor returns a **performance record**, and the **teacher** grades it and picks the
next lesson. A plan can also be saved as a **plan file** and kept in the rig's
**setlist**, to play with no Hub.

```mermaid
flowchart LR
    subgraph ways["Ways in"]
        prompt["Text request"]
        audio["Audio or video file"]
        midi["MIDI file"]
        json["Song JSON"]
        phrase["Pianist's phrase<br/>(call and response)"]
    end

    songwriter["Songwriter"]
    repertoire[("Repertoire")]

    subgraph orch["Orchestrator"]
        check["Check<br/>robot physics + pianist level"]
        repair["Repair<br/>fold · shift · drop · slow"]
        plans["Plan<br/>moves + strikes · LED cues"]
    end

    conductor["Conductor<br/>play · wait · follow"]
    listener["Listener<br/>MIDI keys · microphone"]
    teacher["Teacher<br/>grade · skills · lessons"]

    subgraph rig["Rig"]
        player["Player"]
        instruments["Instruments"]
        setlist[("Setlist")]
    end

    prompt --> songwriter
    audio --> songwriter
    midi --> songwriter
    json --> songwriter
    phrase --> songwriter
    songwriter -->|"song"| repertoire
    repertoire -->|"song"| check
    check -->|"problems"| repair
    repair --> check
    check -->|"playable"| plans
    plans -->|"plan"| conductor
    plans -->|"plan file"| setlist
    listener -->|"played notes"| conductor
    conductor -->|"protocol 6"| player
    setlist --> player
    player --> instruments
    conductor -->|"performance record"| teacher
    teacher -->|"next lesson"| songwriter
```

## The components and their contracts

| Component | Job | Code |
|---|---|---|
| **Songwriter** | Get a song both players can play, from a request, a recording or a score file | `duet.songwriter` |
| **Repertoire** | Keep every song, with versions, forks and search | `duet.repertoire` |
| **Orchestrator Full** | Cast the parts, check and repair each for its instrument, write the plan | `duet.orchestrator` |
| **Orchestrator Lite** (optional) | Plan a two-part MIDI file on the rig, with no server | `duet_plan`, `duet_orchestrator_lite` and `duet_midi` in `firmware/lib/duet_core/src/` |
| **Setlist** | Keep the plans a rig can play now (8 slots) | `duet_setlist.hpp`, `firmware/src/flash_setlist.h` |
| **Conductor** | Run a plan in real time: prepare, count in, send ahead, wait for or follow the pianist, coordinate several rigs | `duet.conductor` (the link to the rigs: `duet.conductor.link`) |
| **Player** | Play a plan on the rig's clock, streamed or from the setlist | `duet_player` |
| **Instruments** | Make the sound and show the guide, within the hardware's limits | `duet_instruments` (the scheduler) and one class per instrument (`duet_carriage_striker`, `duet_led_strip.hpp`, `duet_midi_out.hpp`) on the rig; their descriptions in `duet.instruments` |
| **Listener** | Hear the pianist | `duet.listener` |
| **Teacher** | Grade a performance, keep the skill model, choose the next lesson | `duet.teacher` |
| **Rig panel** | The rig's page and device API | `duet_panel`, `firmware/web/` |
| **Studio API** | The REST API and the command line | `duet.studio` |

| From → to | What | Format |
|---|---|---|
| Songwriter → Repertoire → Orchestrator | song | song JSON (`duet-song/3`; `duetscore/2` and version 1 load by migration) |
| instruments' descriptions | profile | YAML (`duet-instrument/1`, in `src/duet/instruments/profiles/`) |
| Orchestrator → Setlist, Conductor | plan | protocol commands; a plan file is JSON Lines: a title line, then one command per line |
| Conductor ↔ Player | commands, state | [protocol 6](device-protocol.md) over a WebSocket or a serial link, with clock sync |
| Listener → Conductor | played notes | time in µs on the Hub clock, pitch |
| Conductor → Teacher | performance record | `duet-record/1` JSON (`duet.record`): the planned notes, the played notes, the mode, the waits |
| Teacher → Songwriter, Orchestrator | next lesson | CompositionRequest JSON, or a tempo factor |

### Orchestrator Full and Lite

Orchestrator Lite is a strict subset of Full: for any input within Lite's limits (two
parts, bot and pianist, on the built-in instruments, from a MIDI file), both give the same
plan. The conformance suite in `tests/conformance/` checks this:
`test_orchestrator_lite.py` (Lite's plans equal Full's), `test_midi_reader.py` (Lite's MIDI
importer equals the songwriter's) and `test_firmware.py` (the rig's player and instruments
behave as the Hub's simulated rig, and both sides share their constants). Lite is built only
with `DUET_ORCHESTRATOR_LITE` (the `esp32-classic-lite` and `esp32-s3-lite` environments,
and the native `firmware/build/duet_device`), and the rig then reports the feature
`orchestrator-lite`.

The firmware's builds (`firmware/platformio.ini`): `esp32-classic` and `esp32-s3`, the rig
as designed; `esp32-bench`, the classic board with no emergency stop button wired yet (it
then leaves the floating pin alone and does not report `estop_button`); `esp32-lights`,
the same firmware under its own name (`duet-lights-1`) for a second board that only lights
the piano; `wokwi` and `qemu`, the simulators.

## Where it runs

```mermaid
flowchart TB
    subgraph cloud["Cloud (optional)"]
        claude["Claude API<br/>composition"]
    end

    subgraph hub["Duet Hub: laptop or Raspberry Pi"]
        studio["Studio<br/>duet CLI · REST API + jobs"]
        db[("Repertoire<br/>SQLite store")]
        sw["Songwriter"]
        orchfull["Orchestrator Full"]
        cond["Conductor<br/>link: gateway · clock sync"]
        listen["Listener<br/>MIDI keyboard · microphone · page keys"]
        teach["Teacher"]
    end

    subgraph rigbox["Rig: ESP32"]
        panel["Rig panel<br/>page + device API"]
        lite["Orchestrator Lite<br/>(optional)"]
        setl[("Setlist<br/>flash")]
        play["Player"]
        inst["Instruments"]
        motor["Stepper + belt<br/>carriage"]
        sol["Solenoid striker"]
        sensor["Home sensor"]
        leds["LED strip<br/>over the piano"]
    end

    app["Phone / web app<br/>or the Hub's play page"] -->|"HTTPS"| studio
    browser["Browser on the LAN"] -->|"HTTP"| panel
    studio --- db
    studio --> sw
    studio --> orchfull
    studio --> cond
    studio --> teach
    sw -->|"HTTPS"| claude
    listen --> cond
    cond <-->|"WebSocket on the LAN<br/>or USB serial"| play
    panel --> lite
    lite --> setl
    panel --> play
    setl --> play
    play --> inst
    inst --> motor
    inst --> sol
    sensor --> inst
    inst --> leds
```

Real-time timing never depends on the internet: the Hub and the rig talk on the local
network, and every command is sent ahead of time with an absolute time stamp.

**Without hardware.** To try Duet, the Hub and a rig run together on one machine or in
one container (`tools/serve_with_rig.py`, the `Dockerfile`, `.devcontainer`): the rig is
the firmware's own core built as a PC program, on simulated hardware, linked to the Hub
over TCP as a serial rig is. The Hub's play page (`GET /`) lets a person play the piano
part in the browser: its keys reach the Listener, and the rig's hardware reports reach
the page live (`/v1/live/{id}/stream`).

**One person at a time (a design decision).** A rig takes one Hub at a time and the
server runs one practice at a time, so such a server serves one person at a time; the
next is told the rig is busy until the practice ends. Serving many at once would mean a
simulated rig per person, started on demand and stopped when they leave, under a limit:
a change to how the server keeps its rigs, not to the components
([decisions](design/components.md#decisions-taken-here-and-why)).

## Module map

All Python code is in `src/duet/`, one package per component. Two shared packages hold
the vocabulary every component uses: `music` and `instruments`. A few shared modules at
the top hold the contracts and the common parts. Arrows mean "may import"; the arrows to
`music` and `instruments` are left out (see below).

```mermaid
flowchart TB
    subgraph shared["Shared"]
        music["music<br/>pitch · timing · song · track"]
        instruments["instruments<br/>instrument · profile · kinematics · calibration"]
        top["protocol · record · clock · errors · progress"]
    end

    listener["listener<br/>listening · mic"]
    orchestrator["orchestrator<br/>performers · ensemble · feasibility · difficulty<br/>repair · timelines · plan · planfile · midi_bot"]
    songwriter["songwriter<br/>compose/ · audio/ · midi_io · variations<br/>copyright · evaluation · respond"]
    repertoire["repertoire<br/>storage · songs"]
    conductor["conductor<br/>perform · follow · session · live · link/"]
    teacher["teacher<br/>grading · pedagogy · learning"]
    rig_sim["rig_sim<br/>rig · server · audio · view · firmware · firmware_lab · play"]
    studio["studio<br/>api/ · cli · jobs"]

    instruments --> music
    songwriter --> orchestrator
    repertoire --> orchestrator
    conductor --> orchestrator
    conductor --> listener
    conductor --> songwriter
    teacher --> repertoire
    teacher --> songwriter
    rig_sim --> orchestrator
    rig_sim --> conductor
    rig_sim --> listener
    rig_sim --> songwriter
    studio --> conductor
    studio --> teacher
    studio --> rig_sim
```

Imports go one way, and `tests/test_architecture.py` checks them against its table
(`ALLOWED`): each component may import only the components whose contracts it consumes.
Every package may import the shared modules at the top. Every component may import
`music`, and every component but `repertoire` may import `instruments`.
`studio` may import anything; nothing imports `studio`.

| Component | May import |
|---|---|
| `music` | nothing |
| `instruments` | `music` |
| `listener` | `music`, `instruments` |
| `orchestrator` | `music`, `instruments` |
| `songwriter` | `music`, `instruments`, `orchestrator` |
| `repertoire` | `music`, `orchestrator` |
| `conductor` | `music`, `instruments`, `listener`, `orchestrator`, `songwriter` |
| `teacher` | `music`, `instruments`, `repertoire`, `songwriter` |
| `rig_sim` | `music`, `instruments`, `listener`, `orchestrator`, `conductor`, `songwriter` |
| `studio` | anything |

| Package | Modules | One-line purpose |
|---|---|---|
| `duet` (top) | `protocol`, `record`, `clock`, `errors`, `progress` | The Conductor ↔ Player contract, the performance record, the Hub clock, the problems a request can have, progress reports |
| `duet.music` | `pitch`, `timing`, `song`, `track` | The vocabulary: notes and the pianist's range, time, the song model, a note on a source's track before casting |
| `duet.instruments` | `instrument`, `profile`, `kinematics`, `calibration`, `profiles/` | What each instrument is and can do: its YAML description, motion physics, calibration from a recording |
| `duet.songwriter` | `compose/`, `audio/`, `midi_io`, `variations`, `copyright`, `evaluation`, `respond` | Every way of getting a song: Claude, a recording, MIDI, a variation, a quick answer for call and response; the melody guard; measuring the composer |
| `duet.repertoire` | `storage`, `songs` | The store (entries by kind and id), and songs with versions, forks and search, as plain functions over it |
| `duet.orchestrator` | `performers`, `ensemble`, `feasibility`, `difficulty`, `repair`, `timelines`, `plan`, `planfile`, `midi_bot` | Cast the parts, check and repair them, write the timelines, build the protocol commands (`Plan`), save them as a plan file (`PlanFile`, `plan_file`) |
| `duet.conductor` | `perform`, `follow`, `session`, `live`, `link/` (`gateway`, `lines`, `clock`, `limits`, `features`) | Run a plan in real time (play, wait, follow), call and response, practices run from the server, the link to the rigs |
| `duet.listener` | `listening`, `mic` | Key input: MIDI keys, a microphone, simulated pianists |
| `duet.teacher` | `grading`, `pedagogy`, `learning` | Grade a record, the skill model, lessons |
| `duet.rig_sim` | `rig`, `server`, `audio`, `view`, `firmware`, `firmware_lab`, `play` | A simulated player and instruments, for tests and `duet device-sim`, what they sound like (`duet play --sim --audio`) and an animated page of them playing (`duet play --sim --view`), also replayed on the firmware's own core to compare (`--firmware`); changed core files built, tested and played (`duet firmware-test`, the Studio's firmware lab) |
| `duet.studio` | `api/`, `cli`, `jobs` | The outside interfaces (`api/app.py` only wires; routes live in `api/routes/`, one module per area) |

### Firmware (`firmware/lib/duet_core/src/`)

Its objects, what each does, and the interfaces (`Hal`, `Sink`, `Setlist`,
`SettingsStore`, `Orchestrator`) through which the same core runs on the ESP32, in the
simulator and on a PC:

![The rig firmware's objects](images/firmware-objects.svg)

| Component | Code | Purpose |
|---|---|---|
| Player | `Player` (`duet_player`), `duet_protocol` | The protocol, uploads, play and stop |
| Instruments | `Instruments` (`duet_instruments`): the scheduler, with its queue (`duet_queue.hpp`); one class per instrument behind the `Instrument` interface (`duet_instrument.hpp`): `CarriageStriker` (`duet_carriage_striker`), `LedStrip` (`duet_led_strip.hpp`), `MidiOut` (`duet_midi_out.hpp`), each on its own hardware interface (`CarriageHal`, `LedStripHal`, `MidiOutHal` in `duet_hal.hpp`); the board layer (`firmware/boards/`) | The scheduler queues timed commands, answers them, and owns the e-stop and the watchdog; each instrument runs its own commands and keeps its own hardware safe |
| Setlist | `Setlist` and `MemorySetlist` (`duet_setlist.hpp`); `FlashSetlist` (`firmware/src/flash_setlist.h`) | Keep up to `kSetlistSlots` plans |
| Orchestrator Lite | `duet_plan` (the planning), `duet_midi` (the MIDI importer), `OrchestratorLite` (`duet_orchestrator_lite`), the instrument table (`duet_instrument_table.hpp`); installed by `firmware/src/rig_orchestrator.h` | Plan a MIDI file into the setlist (only with `DUET_ORCHESTRATOR_LITE`) |
| Rig panel | `Panel` (`duet_panel`), the `Orchestrator` interface it calls, `firmware/web/` | The device API and the page |

## The song: one format for everything

Everything turns into one format, the **song** (`Song` in `src/duet/music/song.py`, read with
`load_song`).

```mermaid
classDiagram
    class Song {
        schema: "duet-song/3"
        meta: Meta
        parts: name → PartInfo
        events: Event[]
        sections: Section[]
        turns: Turn[]
    }
    class Meta {
        title
        key
        time_signature: (beats, unit)
        tempo_bpm
        difficulty_target: 1..5
    }
    class Event {
        part: a part's name
        bar: 1-based
        beat: 1-based
        dur: beats
        pitch: "C4" or MIDI number
        vel: 1..127
    }
    class PartInfo {
        instrument: "bottles-v1"
        performer: bot | human
        range: (low, high)
    }
    Song --> Meta
    Song --> "many" Event
    Song --> "many" PartInfo
```

- Songs are **immutable** (frozen pydantic models). Every change makes a new song.
- Each part names an **instrument** (`duet.instruments`) and its **performer**: a bot or
  a human (`duet.orchestrator.performers`), which owns the rule for what it can play.
  `duetscore/2` files load as `duet-song/3` (the same shape); version-1 files (exactly
  "robot" and "pianist", with `instrument_profile`) are migrated too.
- Code never asks for "the robot part". Things that make a duet (the composer, MIDI
  import, the arranger, call and response) make it for a `Duo` (part names and
  instruments as data); features made for duets (swap, teaching a part) ask for
  `song.part_played_by("bot")`, which says clearly when a song is not a duet.
- Pitches are stored as MIDI numbers and written as names (`"E5"`), so JSON stays readable.
- `duet.music.timing` is the only module that turns bars and beats into seconds.
- Claude never writes a song directly. It writes a smaller, strict **draft** JSON
  (`songwriter/compose/draft.py`), and code converts it. That lets the API enforce the draft's shape.

## Check, repair, plan

This is the orchestrator's work (`duet.orchestrator`).

```mermaid
flowchart LR
    s["Song"] --> fr{"Robot rules<br/>feasibility.check_robot"}
    fr -->|"NOT_ON_BOTTLE"| fold["Octave-fold<br/>to a bottle"]
    fr -->|"SIMULTANEOUS"| top["Keep the<br/>highest note"]
    fr -->|"TOO_FAST"| shift{"Small move?<br/>≤ 0.5 beat"}
    shift -->|"yes"| later["Shift to the<br/>next grid point"]
    shift -->|"no"| drop["Drop the note"]
    fr -->|"DUTY_CYCLE"| drop
    drop --> many{"More than 20%<br/>dropped?"}
    many -->|"yes, and tempo may change"| slow["Slow the tempo<br/>and start again"]
    fr -->|"ok"| plan["timelines.carriage_timeline<br/>timelines.led_plan"]
```

The robot rules come from the **reachability matrix**: the minimum time between strikes
on any two bottles, from the trapezoid motion model in `duet/instruments/kinematics.py`. The same table is
put in Claude's prompt, so drafts are usually playable before any repair.

<details>
<summary>Reachability matrix for <code>bottles-v1</code> (ms between consecutive strikes)</summary>

| from \ to | C5 | D5 | E5 | F5 | G5 | A5 | B5 | C6 |
|---|---|---|---|---|---|---|---|---|
| **C5** | 60 | 305 | 465 | 625 | 785 | 945 | 1105 | 1265 |
| **D5** | 305 | 60 | 305 | 465 | 625 | 785 | 945 | 1105 |
| **E5** | 465 | 305 | 60 | 305 | 465 | 625 | 785 | 945 |
| **F5** | 625 | 465 | 305 | 60 | 305 | 465 | 625 | 785 |
| **G5** | 785 | 625 | 465 | 305 | 60 | 305 | 465 | 625 |
| **A5** | 945 | 785 | 625 | 465 | 305 | 60 | 305 | 465 |
| **B5** | 1105 | 945 | 785 | 625 | 465 | 305 | 60 | 305 |
| **C6** | 1265 | 1105 | 945 | 785 | 625 | 465 | 305 | 60 |

The diagonal is the solenoid's recovery time. Off the diagonal: the 30 ms pulse, then
travel, then 15 ms to settle. Regenerate with `reachability(robot_profile()).as_table()`.
</details>

### How a strike is planned

The carriage leaves **as late as possible**, so it waits at the last bottle while that
bottle rings. The solenoid fires early by the strike-to-sound latency, so the sound lands
on the beat.

![Move and strike timing](images/strike-timeline.svg)

## The conductor

The conductor (`duet.conductor.perform`) takes the plan (`build_plan` in
`duet.orchestrator.plan`) and streams its messages to the players ahead of time. Every
part is played: each bot part's moves and strikes, each human part's light cues (the
first human part's lights also count everyone in). `routes` say which devices play
each part: `one_rig(song, devices)` for the usual single board, `lights_apart(song, rig,
lights)` for the bots on the rig and the people's lights on a board of their own (a piano
too far away; `duet play --lights`), or a rig per part for an ensemble. Two bot parts on one device are refused: one carriage cannot be in two
places. `instruments` are the ones in use (say, a calibrated rig), before the
built-in ones. When it ends, `Performance.record()` gives the performance record
(`duet.record.Record`) that the teacher grades: `duet play --record FILE` saves it,
`duet grade FILE` grades it, and `POST /v1/performances` grades one sent to the server.

```mermaid
stateDiagram-v2
    [*] --> IDLE
    IDLE --> PREPARING: perform()
    PREPARING --> COUNT_IN: every device reports homed
    COUNT_IN --> PLAYING: first beat
    PLAYING --> WAITING: wait mode, pianist note due
    WAITING --> PLAYING: right key pressed
    PLAYING --> ENDING: last message sent
    ENDING --> REVIEW
    REVIEW --> [*]
    note right of PLAYING
        A device fault (a homing timeout, the watchdog)
        raises DeviceFault from the link, not a state
    end note
```

The mode is a `Mode` (`duet.record`): `perform()` takes `"play"`, `"wait"` or `"follow"`.

| Mode | Who sets the time | How it works | Lookahead |
|---|---|---|---|
| **Play** (fixed tempo) | The song | Every command at its planned time | 500 ms |
| **Wait** | The pianist | Commands up to the next pianist note are sent; later ones wait until the key is pressed, then shift by the wait | 500 ms |
| **Follow** | The pianist | Every command is timed through the follower's tempo map; speed-ups are capped by the robot's slack | 150 ms |
| **Call and response** | Turns | The pianist plays a phrase; the robot answers right after | 500 ms |
| **Ensemble** | The song | One stream for several rigs; each message goes to its own rig | 500 ms |

```mermaid
sequenceDiagram
    autonumber
    participant C as Conductor
    participant K as Key input<br/>(MIDI or mic)
    participant F as Follower
    participant D as Device

    Note over C,D: Follow mode: the robot keeps the pianist's tempo
    loop until the song ends
        C->>K: poll()
        K-->>C: notes played since the last poll
        C->>F: hear(note)
        F-->>F: re-anchor at this note,<br/>blend the new tempo,<br/>cap by the robot's slack
        C->>F: when is the next command?
        F-->>C: clock time
        C->>D: move_at / strike_at / led_frame_at<br/>(150 ms ahead)
    end
```

## Background jobs

Composition and transcription can take seconds to minutes, so the API can run them in
the background and stream progress.

```mermaid
sequenceDiagram
    participant App
    participant API
    participant Runner as Job runner
    participant Store
    participant Work as compose / transcribe

    App->>API: POST /v1/compositions?background=true
    API->>Runner: submit(work)
    Runner->>Store: job queued
    API-->>App: 202 { id, links.stream }
    App->>API: WebSocket /v1/jobs/{id}/stream
    Runner->>Work: run(progress)
    Work-->>Runner: progress("drafting")
    Runner->>Store: event
    API-->>App: { event: drafting }
    Work-->>Runner: progress("checking") ... ("ready")
    Runner->>Store: state = succeeded, result
    API-->>App: { job: succeeded, result }
```

Jobs live in the store, so they work the same with the in-memory store and SQLite.

## Extension points

Each of these is a small interface with a fake implementation in the tests, so tests
never need the network, a GPU or hardware.

| Interface | Where | Real implementations | Test stand-in |
|---|---|---|---|
| `Composer.write(system, messages)` | `songwriter/compose/service.py` | `ClaudeComposer` | `ScriptedComposer` |
| `Transcriber.transcribe(audio, sr)` | `songwriter/audio/notes.py` | `PyinTranscriber`, `BasicPitchTranscriber` | synthesized audio |
| `Separator.separate(path)` | `songwriter/audio/fullmix.py` | `DemucsSeparator` | `FakeSeparator` |
| `Player.send(msg)` | `conductor/perform.py` | `DeviceGateway` | `SimulatedRig` |
| `KeyInput` (poll, wait_for) | `listener/listening.py` | `MidiKeys` (`midi_keys`), `MicKeys` (`microphone_keys`) | `SimulatedPianist`, `TempoPianist`, `PhrasePianist` |
| `Instrument` (C++): `fits`, `run`, `poll`, `check`, `busy`, `at_rest`, `quiet`, `cancel`, `distrust` | `firmware/lib/duet_core/src/duet_instrument.hpp` | `CarriageStriker`, `LedStrip`, `MidiOut` | the same classes, on `SimHal` |
| `CarriageHal`, `LedStripHal`, `MidiOutHal` (C++), together `Hal` | `firmware/lib/duet_core/src/duet_hal.hpp` | `Esp32Hal` | `SimHal`, `ReportingHal` |

## Time

There is one clock on the Hub: `duet.clock.hub_now_us()` (monotonic microseconds). Clock
sync with each rig is in `duet.conductor.link.clock`.

```mermaid
flowchart LR
    song["Song time<br/>bar 3 beat 2"] -->|"timing"| sec["Seconds from bar 1<br/>2.667 s"]
    sec -->|"+ start_us"| hub["Hub clock<br/>hub_now_us()"]
    hub -->|"+ offset + drift<br/>(gateway, per device)"| dev["Device clock<br/>esp_timer_get_time()"]
```

- Timelines (`duet.orchestrator.timelines`) are in seconds from bar 1. The conductor adds
  the start time; a plan file keeps times from the start, and the player adds its own.
- The gateway converts Hub time to each device's own clock, so firmware never deals with
  offsets. See [device protocol: clock sync](device-protocol.md#clock-sync).

## How it is tested

```mermaid
flowchart TB
    unit["Unit tests<br/>pitch, kinematics, repair, grading...<br/>import rules (test_architecture.py)"]
    prop["Property tests (Hypothesis)<br/>repair always ends playable, 'easier' lowers the level,<br/>songs survive JSON and MIDI, a repaired song plays without a fault"]
    sim["Simulated rig<br/>Python physics, checks every strike"]
    socket["Real socket<br/>simulated device on a WebSocket,<br/>offset and drifting clock"]
    contract["Conformance suite<br/>tests/conformance/: Lite equals Full,<br/>firmware core equals the Python sim"]
    native["Native firmware tests<br/>make -C firmware test"]
    hw["Hardware in the loop<br/>(not yet)"]

    unit --> prop --> sim --> socket --> contract --> hw
    native --> contract
```

`make check` runs lint, every Python test (including the web app's browser tests against
the native device) and the native firmware tests. CI runs the same.

### What stands in for what

![Testing without the hardware](images/test-setup.svg)

In every test the Hub runs its real code; only what is around it is replaced. Four rigs
stand in for the real one, from the fastest to the closest to it: the simulated rig
(Python), the native device (the C++ core on Linux), QEMU (the real ESP32 image) and
Wokwi (the real firmware with virtual parts). Simulated pianists play the human part, and
fakes stand in for Claude and the stem separator. The
[README](../README.md#development-tools) lists the tools and how to run them.
