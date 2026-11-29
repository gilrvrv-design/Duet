# Duet back end — implementation plan

This plan turned the [functional spec](backend-functional-spec.md) into small deliveries,
and is kept as the record of the order they were built in. Each delivery was one commit
(or a few), shipped with tests, and left `make check` green. Every delivery below is
done. The names are today's; the [components](design/components.md) page defines them.

## Principles (from *The Pragmatic Programmer*)

- **Tracer bullets.** Get a thin path working end to end early (a prompt or MIDI file →
  song → plan → simulated performance), then thicken it.
- **Small steps, test as you go.** No delivery lands without tests. `make check` runs
  lint, the tests and the firmware's native tests; CI runs the same command.
- **DRY.** One source of truth for each piece of knowledge: pitch maths in
  `duet.music.pitch`, timing in `duet.music.timing`, motion physics in
  `duet.instruments.kinematics`. Everything else calls them.
- **Orthogonality.** The song model knows nothing about MIDI, LLMs or hardware. Adapters
  (MIDI, LLM, transcription, the Conductor's link to the players) sit at the edges behind
  small interfaces.
- **Design by contract.** Models validate their inputs (pydantic). Functions fail loudly
  with clear errors instead of guessing.
- **Don't live with broken windows.** Lint stays clean; no skipped tests.
- **Configuration over code.** Instrument facts (bottle pitches, speeds) live in YAML
  instrument files (`src/duet/instruments/profiles/`), not in code.
- **Easy to change.** The LLM and the transcription models are behind interfaces with
  fake implementations for tests, so tests never need the network or a GPU.

## Language and layout

The Hub is Python 3.12+ (the audio and ML libraries in the spec are Python): one package,
`duet`, under `src/`, with one subpackage per component and its tests in `tests/`. The
firmware is C++17 under `firmware/`: a core library (`firmware/lib/duet_core/`) shared by
every board, the native device and the tests, and a thin layer per board
(`firmware/boards/`). The [architecture](architecture.md#module-map) has the module map;
it is the one place that lists the modules.

## Deliveries

| # | Delivery | Spec | Test that proves it | Status |
|---|---|---|---|---|
| 0 | Project skeleton: package, `make check`, lint, CI | — | `pytest` runs; CI green | Done |
| 1 | Pitch utilities | §4.1 | Note names round-trip; A4 = 440 Hz | Done |
| 2 | Song model with validation | §4.1, FR-S1, FR-S2 | Valid song JSON loads; bad bars, beats, pitches rejected | Done |
| 3 | Timing: bar/beat → seconds | FR-S6 | Known events land at known times | Done |
| 4 | Instrument profile + kinematics + reachability matrix | §5.3 FR-R1, §7.2 | Travel time matches hand-worked trapezoid maths | Done |
| 5 | Robot feasibility checker | FR-S3 | Each rule triggers on a crafted song and passes on a good one | Done |
| 6 | Deterministic repair | FR-S4 | An infeasible song becomes feasible; every change logged | Done |
| 7 | Pianist difficulty rating | FR-S5 | Harder parts rate higher; range violations reported | Done |
| 8 | MIDI export and import | FR-S6, FR-S7 | Song → MIDI → Song round-trip | Done |
| 9 | Robot timeline and LED timeline | FR-S6, §5.3, §5.4 | Move starts before strikes; LED indices match keys | Done |
| 10 | Simulated rig + fixed-tempo Conductor + CLI (**tracer bullet**) | §5.5, §5.10 | `duet play song.mid --sim` performs; event log matches the plan | Done |
| 11 | Songwriter: composition with a fake LLM and the validate–repair loop | §5.1 | The fake LLM's bad draft gets repaired; feedback loop runs | Done |
| 12 | Claude provider for composition (`duet compose`) | §5.1 FR-C3 | Unit test with a stubbed client; live test skipped without a key | Done |
| 13 | Audio → MIDI, melody route (pYIN) behind the `Transcriber` interface | §5.14 FR-A3 | A synthesized tune is transcribed to the right notes | Done |
| 14 | Arranger: transcription → playable song | §5.14.3 | The transcribed melody fits the bottles and passes feasibility | Done |
| 15 | Studio API: REST API for compositions, transcriptions and MIDI download | §6 | API tests with the test client | Done |
| 16 | Full-mix route adapters (Demucs, Basic Pitch) as optional extras | §5.14 | Adapter tests skipped unless the extras are installed | Done |

## Next deliveries

| # | Delivery | Spec | Test that proves it | Status |
|---|---|---|---|---|
| 17 | Persistent Repertoire: a SQLite store beside the in-memory one (later one `Store`: SQLite, in memory or in a file) | §4.2 | API tests run against both stores | Done (SQLite) |
| 18 | Async jobs for composition and transcription, with progress streams | §6.2, FR-A5 | Job states and stream events in order | Done |
| 19 | The Conductor's WebSocket link to the players (the gateway) and clock sync, with the simulated rig over a real socket | §5.10 | Sync error under 2 ms on localhost | Done |
| 19b | Periodic clock resync during long sessions (every 2 s) and drift estimate | FR-D2 | Simulated drifting clock stays within 2 ms over 10 minutes | Done (tested at 2000 ppm) |
| 20 | ESP32 firmware: the Player and the Instruments run `move_at` / `strike_at` / `led_frame_at` | §5.10 | Hardware-in-the-loop timing test | Done: every board builds in CI, and the firmware runs the full loop in QEMU and as a native process; not yet run on hardware |
| 20b | The Conductor waits for "homed" telemetry before the count-in; the Player reports position and homing state | FR-R5, FR-D3 | Slow homing on the simulated rig delays the start instead of faulting | Done |
| 21 | Calibration: bottle positions, measured pitch, strike latency (`duet sweep`, `duet calibrate`) | §5.11 | Recorded strikes update the profile | Done (tested on synthesized recordings) |
| 22 | Listener and Teacher: MIDI input, grading, wait mode | §5.6 | A recorded performance is graded correctly | Done (MIDI path; real keyboard not tested here) |
| 22b | Follow mode: score following and tempo coupling | FR-H3, FR-H5 | The robot follows a pianist who speeds up and slows down | Done (sequential follower; online DTW later if needed) |
| 22c | Microphone input with robot self-filtering | FR-H1, FR-H2 | Acoustic piano notes graded while bottles ring | Done (synthesized piano and glass; no real microphone tested) |
| 23 | Composition evaluation set and gate (`duet eval`) | §9.3 | Pass rate reported per prompt-pack change | Done (30 cases; not yet run against the live API) |
| 24 | Call and response (`duet jam`): capture the pianist's phrase, answer on the bottles within one beat, recall earlier motifs | FR-H6, FR-G1, FR-G3 | Answers start within a beat and stay playable | Done (answers 62 ms after the turn) |
| 25 | Skill model, difficulty-targeted composition, lesson paths, "teach me this song" (`duet teach`) | FR-E1–E3, FR-A26 | A pianist's estimate moves with their results; paths step up | Done |
| 26 | Variations as edits (`duet vary`) and a Repertoire with versions, forks and search | FR-C8, FR-B1–B5 | "Easier" lowers difficulty; versions and forks are kept | Done (search is keyword-based; embeddings later) |
| 27 | Copyright guard: public-domain list and melody similarity | FR-C5 | A copied melody is flagged; public-domain tunes pass | Done (protected list supplied by the operator) |
| 28 | Ensembles (`duet ensemble`): a second robot (glockenspiel), part assignment from multi-track MIDI, one Conductor for several rigs | Phase 4 | Each line goes to the instrument that fits it; all rigs play from one clock | Done (simulated rigs) |

## After the plan

Later work, not in the plan above (see `git log` for the detail):

- **The full loop.** The Hub drives the real firmware core in real time, also in QEMU
  and Wokwi. The rig keeps plans in its Setlist and plays them with no Hub
  (`duet upload`, a play button).
- **ESP-first, steps 0 to 6.** The rig became the main interface: its own page (the Rig
  panel), plans in its Setlist, Orchestrator Lite on the rig, servers optional. See the
  [ESP-first design](design/esp-first.md#plan).
- **Review fixes.** Ten bugs fixed; one coded error type; one place for each musical
  rule; long functions split; dead code removed; test helpers consolidated.
- **The component refactoring.** Packages by component, the Song and plan names,
  protocol 6, the device API's `/api/setlist`, the Hub API's `/v1/songs`, and the
  conformance suite. See [components](design/components.md#the-plan-done).
