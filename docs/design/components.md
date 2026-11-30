# Components: the system named after a band

**Status: done.** The refactoring planned below is complete; the code now matches this
document. The plan is kept as history, with the old names beside the new ones.

Duet is described here as a band: a **songwriter** writes a song, an **orchestrator**
plans it for the instruments, a **conductor** runs the plan with the **players** and the
**instruments**, a **listener** hears the pianist, and a **teacher** grades them and picks
the next lesson. The **repertoire** keeps the songs; each rig's **setlist** keeps the
plans it can play now. This document defines each component and its contract, says
where each one runs, and records the refactoring that made the code match.

Before the refactoring, the code grew by feature and by place (the Hub, the rig), so one name covered
different jobs ("conductor" for both deciding and executing, "song" for both the music
and the compiled file, "library" for the store of songs). The refactoring renamed and
moved; it did not change behaviour, except where a step says so.

## The components

| Component | Job | In | Out | Runs on |
|---|---|---|---|---|
| **Songwriter** | Get a song both players can play | a request (CompositionRequest JSON), a recording (WAV, FLAC, OGG, AIFF; MP3 and others through FFmpeg) or a score file (MIDI, song JSON) | a **song** (song JSON) | server |
| **Repertoire** | Keep every song, with versions, forks and search | songs | songs | server (SQLite) |
| **Orchestrator** | Plan a song for the instruments: cast the parts, fit each to its instrument (check, repair), write each instrument's timeline | a song, and the instruments' profiles (YAML) | a **plan** (protocol commands; saved as a plan file, JSON Lines) | **Full** on the server; **Lite** on the rig (optional) |
| **Setlist** | Keep the plans a rig can play now | plan files | plans | rig (flash) |
| **Conductor** | Direct the players in real time: prepare, count in, send ahead, wait for or follow the pianist, coordinate several rigs | a plan, a mode (play, wait, follow), the pianist's notes | protocol commands to the players; a **performance record** | server |
| **Player** | Play a plan on the rig's clock: streamed from the conductor, or from the setlist at a fixed tempo | protocol commands, or a plan from the setlist | timed actions for the instruments; state (homed, faults) | rig |
| **Instruments** | Make the sound and show the guide, within the hardware's limits; a performer is part of an instrument (the bottles are played by a bot, the piano by a human) | timed actions (move, strike, MIDI note, light frame) | sound, light | rig |
| **Listener** | Hear the pianist | MIDI in, or a microphone | played notes (time in µs, pitch) | server (where the keyboard or microphone is) |
| **Teacher** | Grade a performance, keep the pianist's skill model, choose the next lesson | a performance record | a grade report (JSON), the skill model (JSON), the next lesson (CompositionRequest JSON, or a tempo for the orchestrator) | server |
| **Rig panel** | The rig's page and device API: play, stop, load plans, set up Wi-Fi | HTTP requests from the page | calls to the player and the setlist | rig |
| **Studio API** | The REST API and the command line | HTTP requests, commands | calls to the server's components | server |

### Lite and Full

One component may exist in two **profiles**: **Full** on the server and **Lite** on the
rig. Lite is a strict subset of Full: for any input within Lite's limits, both give the
same output. The conformance suite (once the contract tests) checks this. Only the
Orchestrator has two profiles. Orchestrator Lite plans two parts (bot and pianist) on
the built-in instruments, from a MIDI file, so a rig can turn a MIDI file into a plan
with no server; it includes the small MIDI importer it needs. The conformance suite is
`tests/conformance/`: `test_orchestrator_lite.py` (Lite's plans equal Full's, within
Lite's limits), `test_midi_reader.py` (Lite's MIDI importer equals the songwriter's)
and `test_firmware.py` (the rig's player and instruments behave as the Hub's simulated
rig, and both sides share their constants).

The other components that looked duplicated are different components, not profiles:
the Conductor decides *when*, the Player *does it*; the Repertoire *keeps* songs, the
Setlist *holds* the plans for now; the Instruments *play*, the Listener *hears*.

### The contracts

| From → to | What | Format |
|---|---|---|
| sources → Songwriter | request, recording, score file | see the table above |
| Songwriter → Repertoire → Orchestrator | song | song JSON (`duet-song/3`; `duetscore/2` loads by migration) |
| instruments' descriptions | profile | YAML (`duet-instrument/1`) |
| Orchestrator → Setlist, Conductor | plan | protocol commands; a plan file is JSON Lines: a title line, then one command per line |
| Conductor ↔ Player | commands, state | protocol 6 over a WebSocket or a serial link, with clock sync |
| Listener → Conductor | played notes | time in µs on the Hub clock, pitch |
| Conductor → Teacher | performance record | `duet-record/1` JSON: the planned notes, the played notes, the mode, the waits |
| Teacher → Songwriter, Orchestrator | next lesson | CompositionRequest JSON, or a tempo factor |

## Where the code goes

### Python (`src/duet/`)

One package per component. The vocabulary the components share (pitch, time, the
song model, instruments) has its own packages, `music` and `instruments`.

| Package | Before → Now |
|---|---|
| `duet/music/` (shared) | `pitch` (and the pianist's comfortable range), `timing`, `track` (a note on a source's track, before casting), `score` → `song` |
| `duet/instruments/` (shared descriptions; what the rig plays) | `instruments` → `instrument`, `profile`, `kinematics`, `calibration`, `profiles/` |
| `duet/songwriter/` | `compose/`, `audio/`, `midi_io`, `variations`, `copyright`, `evaluation`, `respond` (the quick answer writer the conductor's call-and-response uses) |
| `duet/repertoire/` | `storage` (`Record` → `Entry`), `library` → `songs` |
| `duet/orchestrator/` | `performers` (each part's performer and its checks), `ensemble` (casting), `feasibility`, `difficulty`, `repair`, `plans` → `timelines`, `midi_bot`, `build_messages` and `Program` from `conductor` → `plan` (`build_plan`, `Plan`), `songs` → `planfile` |
| `duet/conductor/` | `conductor` → `perform` (perform, wait gates, follow timing), `follow`, `session` (call and response), `live` (practices), `device/` → `conductor/link/` (gateway, lines, clock, limits, features) |
| `duet/listener/` | `listening` (key input, MIDI keys, simulated pianists; the expected and played notes moved to the top-level `record`), `mic` |
| `duet/teacher/` | grading from `listening` (Grade, Report, grade) → `grading`, `pedagogy`, `learning` |
| `duet/studio/` | `api/`, `cli`, `jobs` |
| `duet/rig_sim/` | `sim` → `rig`, `device/sim_server` → `server`: a simulated player and instruments, for tests and `duet device-sim`; played with the Hub or from the rig's memory, compared with the firmware's own core, and the firmware lab |
| `duet/` (top, shared) | `protocol` (the Conductor ↔ Player contract), `record` (the performance record: `Record`, `Expected`, `PlayedNote`, `Mode`), `clock` (the Hub clock), `errors`, `progress` |

Imports go one way, and `tests/test_architecture.py` checks it (its table `ALLOWED`).
The top-level shared modules may be imported by all. `music` may be imported by every
other component; `instruments` by every other component but the repertoire. Each component may import only these:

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
| `rig_sim` | `music`, `instruments`, `listener`, `orchestrator`, `conductor`, `songwriter` (MIDI files, as the rig's own planner reads them) |
| `studio` | anything |

Nothing imports `studio`.

### Firmware (`firmware/lib/duet_core/`)

| Component | Before | Now |
|---|---|---|
| Player | `Device` (`duet_device`): protocol, uploads, play and stop, the queue | `Player` (`duet_player`) |
| Instruments | `Executor` (`duet_executor`), `Hal` and the board layer | `Instruments` (`duet_instruments`), since split: `Instruments` is the scheduler, and each instrument is its own class behind `Instrument` (`CarriageStriker`, `LedStrip`, `MidiOut`), on its own part of `Hal`; the instrument table moves to `duet_instrument_table` |
| Setlist | `SongStore` (`duet_songs`), `flash_songs.h` | `Setlist` (`duet_setlist`), `flash_setlist.h` |
| Orchestrator Lite | `duet_planner`, `duet_midi`, `duet_midi_planner`, `rig_planner.h`, `DUET_PLANNER`, `esp32-*-planner` | `duet_plan` (the planning), `duet_midi`, `duet_orchestrator_lite` (`OrchestratorLite`), `rig_orchestrator.h`, `DUET_ORCHESTRATOR_LITE`, `esp32-*-lite`; feature `orchestrator-lite` |
| Rig panel | `Api` (`duet_api`), `web/` | `Panel` (`duet_panel`), `web/` |

## The plan (done)

Each step left `make check` green, built every board, ran the QEMU loop when it
touched the firmware or the protocol, and was one commit, pushed. Moves and renames went
in their own commits, never mixed with a change of behaviour. Nothing was deployed, so
names changed outright: no aliases or shims for the old ones.

### A. Python packages by component (moves only)

1. `music/` and `instruments/`: the shared vocabulary first, since everything imports it.
2. `repertoire/`: `storage` and `library`.
3. `listener/` and `teacher/`: split grading out of `listening` into `teacher/grading`.
4. `orchestrator/`: casting, checks, repair, timelines; `build_messages` and `Program`
   (since renamed `build_plan` and `Plan`) move out of `conductor`; `songs` becomes
   `planfile`.
5. `conductor/`: perform, follow, session, live, and the link to the players.
6. `songwriter/`: compose, audio, MIDI, variations, the copyright guard, evaluation,
   respond.
7. `studio/` and `rig_sim/`: the API, CLI, jobs; the simulated rig.
8. An import rule test: each package imports only what the table above allows.

### B. Python names and contracts

1. **Song.** `DuetScore` → `Song`, schema `duet-song/3`; `duetscore/2` and v1 load by
   migration, as v1 does today. The examples are rewritten in the new schema.
2. **Plan.** `Program` → `Plan`, `CompiledSong` → `PlanFile`, `compile_song` →
   `plan_file`; files `.song` → `.plan`; CLI `duet song` → `duet plan`.
3. **Repertoire API.** `/v1/duets` → `/v1/songs`, `/v1/duets/{id}/song` →
   `/v1/songs/{id}/plan`; `library` → `repertoire` in code and docs.
4. **Performance record** (new behaviour). The conductor returns a `duet-record/1`
   record; `/v1/performances` takes one and the teacher grades it; `duet grade` reads one.
   Before, the record lived only in memory, so a performance could be graded only where
   it was played.

### C. Firmware names (no change on the wire)

1. `Device` → `Player`.
2. `Executor` → `Instruments`.
3. `SongStore` → `Setlist`.
4. The planner → Orchestrator Lite: folder, build flag, PlatformIO environments
   (`esp32-classic-lite`, `esp32-s3-lite`), the feature name, CI's board list.
5. `Api` → `Panel`.

### D. The wire (both sides in one step each)

1. **Protocol 6.** The upload messages say `plan` instead of `song`; the Hub and the
   firmware move together, and the constants contract test checks the version.
2. **Device API.** `/api/songs` → `/api/setlist`, the MIDI upload under it; the page says
   "Setlist" and "Load a plan file"; the browser tests and `docs/device-api.md` follow.

### E. Lite ⊂ Full

1. The contract tests become the **conformance suite** (`tests/conformance/`), and
   Orchestrator Lite's limits are written down: two parts, the built-in instruments,
   MIDI input. The suite states the rule it checks: within Lite's limits, Lite equals
   Full.
2. **Shared kernel spike** (a decision, not a commitment): build the C++ core as a Python
   extension (pybind11 or nanobind) and let Orchestrator Full call it for what Lite
   covers, so the planning rules are written once. Measure the build cost and the
   speed, then decide.

   **Done; decided against, for now.** A pybind11 extension of Lite's planning (the MIDI
   reader and `plan_song`, about 40 lines of binding) built in 7 s into a 335 KB module.
   On the example and 60 random duets its plans were identical to Full's (61 of 61),
   at 0.3 ms per file against Full's 3.9 ms. But Full does more than Lite (any number of
   parts and instruments, song JSON in, ensembles), so it could hand Lite only the duo
   case and would keep its own rules for the rest: the rules would still be written
   twice. And the Hub would stop being pure Python: every install and CI run would
   need a C++ toolchain. The conformance suite already holds the two equal at little
   cost, so Lite and Full stay separate implementations. Revisit if the planning rules
   start changing often, or if Full's general rules move to C++.

### F. Documents

`docs/architecture.md` is rewritten around the components (its module map follows the
packages above); `docs/device-protocol.md`, `docs/device-api.md`, the rig guide and the
README use the new names.

## Decisions taken here, and why

- **Packages by component, not by layer.** A component is the unit people reason about
  and test; a package per component makes its boundary visible in imports.
- **Song for the music, plan for the compiled file.** "Song file" meant the compiled
  file, which hid the most important boundary in the system.
- **No compatibility shims.** Nothing is deployed; old names would only add code to
  delete later.
- **One practice at a time, on one rig.** A rig takes one Hub at a time, and a Hub
  drives one rig per performance, so the server runs one practice at a time: another
  asked for meanwhile is refused (PRACTICE_BUSY) until it ends. This holds for the
  simulated rig too, which is a rig like the real one: a server that lets people try
  Duet (tools/serve_with_rig.py) serves one person at a time. Serving many at once would
  mean a simulated rig per person, started when they begin and stopped when they leave,
  with a limit on how many run together: a change to how the server keeps its rigs, not
  to the components. Not built until it is needed.
- **The Orchestrator keeps two profiles for now.** Lite lets a rig plan a MIDI file
  alone. The conformance suite keeps the two equal until the shared kernel spike decides
  whether to write the rules once.

## Out of scope

- A MIDI keyboard plugged into the rig (MIDI in on the rig's board), which would let the
  rig's player hear the pianist and run wait mode without a server.
- Rig-to-rig clock sync for ensembles without a server.
- A Lite profile of the Conductor or the Teacher.
