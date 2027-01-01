# Duet — Back-End Functional Specification

**Status:** Draft v2.0, kept up to date with the code.
**Scope:** Every non-UI software component behind Duet: the Songwriter (composition,
audio-to-MIDI transcription, MIDI import), the Repertoire, the Orchestrator (checks,
repair, plans), the Conductor and its link to the rig, the Player and Instruments on the
rig, the Listener, the Teacher, the Rig panel and the Studio API.

The component names are defined in [components](design/components.md); how the code fits
together is in the [architecture](architecture.md). The wire format is the
[device protocol](device-protocol.md), and the rig's own page and HTTP API are the
[device API](device-api.md).

**How to read the requirements.** Each requirement keeps its ID (FR-S6 and so on), which
some code comments cite. Each table says what of it is **built** (the code does it, and
tests cover it) and what is **not built yet** (still a requirement, but no code does it
today). A dash means nothing.

Little here has been measured on real hardware: the carriage's travel has, and the piano
rig's microphone has heard a real piano; the carriage's speed, the bottles' positions and
the strike's delay have not. "Built" means it works in tests: on
the simulated rig, on the firmware running natively or in QEMU, and on synthesized audio.

---

## 0. Vision

*Recorded music is cheap now. Live playing still counts.* Duet is a **musical partner,
not a playback device**: someone types a request (or hands over a recording or a MIDI
file), the Songwriter writes a two-part song, a robot plays one part on eight glass
bottles, and a beginner plays the other on a piano by following lights. The back end
should grow into a system that composes for the instruments it actually has (how far the
carriage must travel, how long a bottle rings, how good this pianist is), never writing a
note that can't be played; that listens, following the human, waiting when they hesitate,
speeding up when they're confident and answering a phrase with a phrase; that teaches
without sheet music, knowing what the pianist has learned and writing the next piece to
stretch them; that scales from one bench to an ensemble, any robotic instrument (bottles
today; a glockenspiel, a digital piano played over MIDI, drums or a second robot later)
plugging in through an instrument file, duets becoming trios, and people in two cities
playing together; that turns any sound (a song file, a voice memo of someone humming, a
video of a school concert, a recording of a bird) into a duet, separating it into
instruments, writing them down as MIDI, working out tempo, key and chords, arranging a
version the robot and *this* pianist can play, and later playing along with the original
(the pianist taking the melody, the robot a second voice); and that rewrites its own
instrument, saying how to retune the bottles ("retune bottle 3 to F#5: add water") so the
robot adapts to the music, not only the music to the robot. All of this rests on one
**constraint-aware song model**, the *Song* (song JSON, `duet-song/3`), between every
input (an LLM, an audio file, a MIDI file, a live player) and the hardware: each input
becomes a Song, the Orchestrator checks it against physics and pedagogy, repairs what
fails and plans it (each instrument's timeline as protocol commands, the **plan**), and
the Conductor performs the plan live with the human, or the plan is saved as a **plan
file** in the rig's **Setlist**.

---

## 1. Current State

Pipeline: **ask → write → plan → perform → grade.** The status of each component is in
§3.1; of each requirement, in §5.

---

## 2. Assumptions

These are decided rather than left open. Each one can be changed later through
configuration.

| # | Assumption |
|---|---|
| A1 | The bottles form one diatonic octave (C5 to C6, 8 notes) by default. The real pitch of each bottle is measured during calibration and stored in the instrument file (§7.2). |
| A2 | The robot is monophonic: one striker, so one note at a time. |
| A3 | A **Duet Hub** runs the back end: a laptop or a Raspberry Pi 5 class machine on the same LAN as the ESP32. It runs the Studio (CLI and REST API), the Repertoire, the Songwriter, Orchestrator Full, the Conductor, the Listener and the Teacher. The cloud services used today are ChatGPT (the OpenAI API), to arrange and compose, and the transcription service. Real-time timing never depends on the internet. The rig also works with no Hub: it plays the plans in its Setlist. |
| A4 | ESP32 ↔ Hub uses WebSocket over Wi-Fi as the primary link, with USB serial as a fallback and for bench work (protocol 9). The ESP32 is a timed executor, not a decision maker. |
| A5 | The piano is any acoustic or digital piano. Digital pianos give MIDI over USB (BLE not built yet). Acoustic pianos are heard through a microphone with pitch detection. A digital piano can also be played by a bot, over the rig's MIDI out. |
| A6 | The LLM is a hosted frontier model (ChatGPT), set by `DUET_CHATGPT_MODEL`. Not built yet: a fast model for interactive composition and a stronger one for hard or long pieces. |
| A7 | Target users are beginners, families, classrooms, makers and live audiences (exhibitions and demos). |
| A8 | The first deployment is one rig. Multi-rig and multi-user features come later (Phase 4); one Conductor can already play an ensemble on several rigs. |
| A9 | Transcription runs SheetSage2 on a CPU: on the Hub when its optional extra is installed, else on the transcription service, a machine of its own started for each recording and stopped when idle (§5.14.5). |
| A10 | Users upload only audio they have the right to use. Duet keeps the transcription (notes, tempo, key) and the songs made from it, not the original audio: the server deletes the upload when the job ends. Download from streaming sites is not supported (§5.14 FR-A12). |
| A11 | Open-source libraries are used where their licence allows commercial use. Libraries or model weights with non-commercial or copyleft licences are kept out of the shipped product unless the licence is cleared (§5.14.4). One exception, for this non-commercial project: SheetSage2's weights (CC BY-NC 4.0), credited on the page that uses them; a commercial product needs a licence from their authors or another model. |

---

## 3. System Architecture

The system is a band of components, each with one job and a contract
([components](design/components.md)). What each does, and where each runs, is in the
[architecture](architecture.md#the-components-and-their-contracts).

### 3.1 Components

| Component | Where | Code | Status |
|---|---|---|---|
| Robot mechanics | Rig | — | Done (on the site): 8 tuned bottles, NEMA 17 + timing belt carriage, push-pull solenoid striker (JF-1039B), inductive homing sensor (LJ12A3), ESP32 |
| Songwriter | Hub | `duet.songwriter` | Built: a typed request becomes a checked song through ChatGPT; recordings to MIDI by SheetSage2 (an optional extra, or the transcription service); MIDI import and export (`duet.songwriter.midi_io`); variations, call-and-response answers, the copyright guard, the evaluation set |
| Song model | Hub | `duet.music.song` | Built: one format for everything |
| Repertoire | Hub | `duet.repertoire` | Built: songs with versions, forks, featured examples and keyword search, in memory or SQLite |
| Orchestrator Full | Hub | `duet.orchestrator` | Built: casting, checks, repair, timelines, plans |
| Orchestrator Lite | Rig (optional) | `duet_plan`, `duet_midi`, `duet_orchestrator_lite` | Built (optional firmware module): plans a two-part MIDI file on the rig; the conformance suite holds it equal to Full |
| Setlist | Rig | `duet_setlist.hpp`, `flash_setlist.h` | Built: 8 plan slots in flash; plays with no Hub |
| Conductor | Hub | `duet.conductor` | Built: play, wait and follow modes; call and response; ensembles on several rigs |
| Conductor link | Hub | `duet.conductor.link` | Built: protocol to the ESP32, clock sync, acknowledgements, heartbeats |
| Player | Rig | `duet_player` | Built; runs on the rig. Every board builds in CI; the firmware runs the full loop in QEMU and as a native process |
| Instruments | Rig | `duet_instruments` (the scheduler), `duet_carriage_striker`, `duet_led_strip.hpp`, `duet_midi_out.hpp` (descriptions: `duet.instruments`) | Built; runs on the rig: stepper motion, solenoid, LED strip and MIDI out from timed commands, with the safety rules. The LED guide (planning and firmware): a 144 LED/m addressable RGB strip, about 2 LEDs per semitone, on the same ESP32 |
| Listener | Hub | `duet.listener` | Built: MIDI keys, microphone with robot self-filtering; the piano rig's microphone (SP805E) heard a real piano; no real MIDI keyboard tested |
| Teacher | Hub | `duet.teacher` | Built: grading, skill model, difficulty targeting, lesson paths |
| Rig panel | Rig | `duet_panel`, `firmware/web/` | Built: the rig's own page and device API |
| Studio API | Hub | `duet.studio` | Built: the `duet` command line, the REST API (§6), background jobs |
| Calibration | Hub | `duet.instruments.calibration` | Partly built (§5.11) |
| Simulated rig | Hub (tests) | `duet.rig_sim` | Built: a simulated Player and Instruments (carriage, striker, home sensor), and their sound (§9.1); the firmware lab (§9.6) |
| Accounts, rigs, cloud services | — | — | Not built yet: an Identity service (users, households, classrooms, rig pairing), a Session service, a Telemetry and analytics service, a Hub Agent (pairing, sync, updates), a cloud API gateway and cloud GPU transcription workers (§5.12, §5.13, §5.14.5) |

Orchestrator Full and Lite are separate implementations, held equal by the conformance
suite ([Orchestrator Full and Lite](architecture.md#orchestrator-full-and-lite)); a shared
C++ kernel was tried and decided against for now
([decisions](design/components.md#decisions-taken-here-and-why)).

---

## 4. Core Data Model

### 4.1 Song (song JSON, `duet-song/3`)

MIDI and plans are made from the Song. How the song model is built (immutable, pitches
stored as MIDI numbers, older files migrated, LLM drafts converted by code) is in the
[architecture](internals.md#the-song-one-format-for-everything).

```jsonc
{
  "schema": "duet-song/3",
  "meta": {
    "title": "Rain on the Bottles",
    "prompt": "a gentle lullaby, easy piano part",
    "key": "C major", "time_signature": [3, 4], "tempo_bpm": 84,
    "style_tags": ["lullaby", "waltz"], "difficulty_target": 1
  },
  "parts": {
    "robot":   { "instrument": "bottles-v1", "performer": "bot",   "role": "melody" },
    "pianist": { "instrument": "piano-88",   "performer": "human", "role": "accompaniment",
                 "hand": "right", "range": ["C4", "C5"] }
  },
  "events": [
    { "part": "robot",   "bar": 1, "beat": 1, "dur": 1, "pitch": "E5", "vel": 90 },
    { "part": "pianist", "bar": 1, "beat": 1, "dur": 3, "pitch": "C4", "vel": 70,
      "finger": 1, "hint": "hold" }
  ],
  "sections": [ { "name": "A", "bars": [1, 4] } ],
  "turns": [ { "bars": [1, 2], "lead": "robot" }, { "bars": [3, 4], "lead": "pianist" } ],
  "annotations": [ { "bar": 3, "text": "Your turn to lead!" } ]
}
```

Rules:
- A song has one or more **parts**, each named, each with an `instrument` (an instrument
  id, §7.2) and a `performer` (`bot` or `human`).
- Pitches are resolved against the instrument.
- `turns` makes call-and-response explicit.
- Optional pedagogy fields (`finger`, `hint`) support beginner guidance; `confidence`
  (0–1) can carry how sure a note is. Nothing fills it yet: SheetSage2 gives no
  confidence for a note, and a duet is arranged from the transcription's MIDI, which has
  no place for it (FR-A7).
- The Orchestrator adds the derived data: absolute times, the lights for the pianist
  and the protocol commands of the plan. Feasibility is reported as a list of problems,
  not as scores per event.
- Not built yet: section repeats (`repeat` must be 1; a song writes its bars out).

### 4.2 Main entities

What the store keeps today (`duet.repertoire.storage.Store`: SQLite, in memory or in a file;
an entry is identified by its kind and its id):

| Entity (store kind) | Key fields | Status |
|---|---|---|
| Song (`song`) | id, Song, source (json, midi, composition, transcription, variation, fork, example), version line (root, parent, version), forked_from, visibility, own_work, provenance (prompt, explanation, rounds, repairs, warnings) | Built |
| Transcription (`transcription`) | id, filename, notes (pitch, start, end), tempo, key, duration, model, warnings | Built |
| Skill model (`skills`) | user id, per-feature mastery estimates | Built |
| Lesson (`lesson`) | id, title, user, steps (title, difficulty, tempo factor, song id, passed) | Built |
| Job (`job`) | id, type, state, progress events, result or error | Built |
| Instrument | id, notes (name, measured Hz), sound, bot section (mechanism, positions, kinematics, striker), human section (guide), calibration (version, date, source) | Built, as YAML files (§7.2), not in the store |
| Firmware test (`firmware_test`) | id, the firmware lab's report, its animated view (HTML) | Built |
| Performance record | `duet-record/2` JSON: title, mode, the pianist's notes when each was due (by mode; in wait mode also from when a key was the note's, `from_us`) and how long it is held, played notes, the beat, commands sent, time waited, final tempo rate | Built, as a file or a request body; not kept in the store |

Not built yet: `User` (display name, role, locale, consent flags for minors), `Rig`
(owner, devices, instruments, calibration version, status), `Device` (firmware version,
last seen, health), `Session`, `AudioAsset` (kept audio with rights confirmation),
transcription stems and MusicXML, and a stored `Performance` with a recording.

---

## 5. Functional Requirements by Component

### 5.1 Songwriter: composition

Code: `duet.songwriter.compose`. `service` writes a duet or changes one, and `arranging`
arranges a piece as one. Both hold a `conversation` with a `composer`
(`chatgpt`), in the words of `prompts`, about a `draft`. `faithful` compares an arrangement
with its piece, and `lengths` gives its notes their written lengths. CLI:
`duet compose`. API: `POST /v1/compositions`, and `POST /v1/compositions/try` (the Play
page's "Compose a song"). The server composes with ChatGPT; without its key
(`CHATGPT_Midi_Converter`), composing is `COMPOSER_NOT_SET_UP`. At most `DUET_COMPOSE_PER_HOUR` compositions an hour.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-C1 Request intake | Accept free text plus optional structured hints: style, mood, length, tempo, piano difficulty (1–5), who leads, and a seed song name. Detect the language and keep the original prompt. | `CompositionRequest` takes `prompt`, `difficulty` (1–5), `bars` (1–64), `lead` (`human`, the default: the pianist plays the tune and the robot a second voice, `prompts.STYLE`; or `bot`), `pianist_range`, `tempo_bpm`, `time_signature` and `focus` (what the pianist should practise); the prompt is kept in `meta.prompt` | separate style and mood fields (they go in the prompt), length in seconds, a seed song, language detection |
| FR-C2 Context assembly | Each LLM call gets the draft schema; the **instrument capabilities sheet** for the rig (the bottle pitches, monophony, the decay time; not the reachability table of §5.3, which is the rig's: it fits the duet when it plays); the pianist profile (allowed range, target difficulty, what to focus on, from §5.8); style guides and safety rules. | the prompts are built from the instrument profiles (`duet.songwriter.compose.prompts`), with the reachability table and the decay time; the request carries the pianist's range, level and focus | style guides and safety rules |
| FR-C3 Generation | Call the LLM with a structured-output schema. Defaults: fast model for under 32 bars; stronger model for long pieces, complex styles, or a second repair pass. Stream progress so the UI can show "composing". | `ChatGPTComposer` answers in the draft's strict JSON schema; progress events go to the job (§6.2) | choosing a fast or a strong model per request; streaming partial drafts |
| FR-C4 Validate–repair loop | Run the Orchestrator's checks of what the duet asks of the instruments (`written_problems`: notes the bottles have, one at a time, the keys and the level; how fast a carriage moves is the rig's, fitted when it plays). If it reports problems, send them back to the LLM as a structured list ("bar 6 beat 2: robot can only play one note at a time; E5 starts with another note") and ask for a fix. At most 3 rounds. If problems remain, apply deterministic repair (§5.2 FR-S4). Record the whole repair log in the song's provenance. | all (`MAX_FEEDBACK_ROUNDS = 3`; rounds, repairs and warnings are kept with the song) | asking for a fix of only the affected bars (the model answers with the whole draft) |
| FR-C5 Copyright guard | For named copyrighted songs, write an original piece "in the style of" rather than reproducing the melody, unless the work is in the public domain. Keep a public-domain melody list and a similarity check against it. | all (`duet.songwriter.copyright`): melodies are compared by their intervals, so a transposed copy is found. Public-domain melodies ship with Duet; protected ones come from a file the operator supplies (`DUET_PROTECTED_MELODIES`). The composer gets a protected match as a problem to fix, and a song that still copies one is refused | — |
| FR-C6 Content safety | Moderate titles, annotations and lyrics-like text. Settings for minors are stricter. | — | all |
| FR-C7 Explanations | Optionally write a short plain-language note ("The robot sings the melody; you play the bass notes on every first beat"). | all: the draft carries an explanation, kept with the song | — |
| FR-C8 Variations | Support "easier", "harder", "slower", "make the robot lead", "add a section" and "same song in a minor key" as edits to an existing song. Each edit makes a new version and asks the model for an edit rather than regenerating everything. | all (`duet.songwriter.variations`, `duet vary`, `POST /v1/songs/{song_id}/variations`): `slower`, `faster`, `easier` and `swap` are done in code; anything else goes to the composer with the current duet to edit (`revise`). Each result is a new version | — |
| FR-C9 Determinism and caching | Cache by (normalized prompt, profile hash, difficulty, model). A "Surprise me" flag skips the cache. | — | all |

### 5.2 Orchestrator: check, repair, plan

Code: `duet.orchestrator` (`performers`, `feasibility`, `difficulty`, `repair`,
`timelines`, `plan`, `planfile`, `midi_bot`, `ensemble`). Song and MIDI formats:
`duet.music.song`, `duet.songwriter.midi_io`. CLI: `duet check`, `duet repair`,
`duet convert`, `duet plan`, `duet upload`. Each performer owns the rule for what it can
play: a bot's rule comes from its mechanism, a human's from the difficulty levels.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-S1 Schema validation | With exact error paths. | all (pydantic; the API answers `SONG_INVALID` with the error) | — |
| FR-S2 Musical validation | Time signatures make sense, bars are complete, no zero-length notes, sections and turns are consistent. | supported time signatures, every beat inside its bar, durations above zero, parts named by events and turns exist, sections and turns inside the song's bars | a check that bars are complete |
| FR-S3 Physical feasibility (robot) | Every robot pitch must map to a bottle (±50 cents tolerance after calibration; otherwise transpose or substitute). No overlapping robot notes (monophonic). For consecutive robot notes *i → j*: `onset_j − onset_i ≥ travel_time(pos_i, pos_j) + strike_cycle + safety_margin`, using the trapezoidal motion model in §5.3. A repeated note on the same bottle needs at least `solenoid_recovery` time between strikes (default 60 ms, calibrated). The solenoid stays under its duty limit (FR-R6). | all (`feasibility.check_robot`; problem codes `NOT_ON_BOTTLE`, `SIMULTANEOUS`, `TOO_FAST`, `DUTY_CYCLE`). A MIDI bot (`midi_bot`) has its own rule: every note in the instrument's range, and no more notes at once than its polyphony | — |
| FR-S4 Deterministic repair | In order: (1) octave-fold an unplayable pitch onto a bottle (or the nearest bottle); (2) keep only the highest of notes that start together; (3) push a note that is slightly too fast (at most half a beat) later to the next grid point, otherwise drop it; (4) drop notes that break the solenoid duty limit; (5) if more than 20% of the notes were dropped, lower the tempo globally (never below 40 bpm) and start again. Every change is logged and can be shown to the user. | all (`duet.orchestrator.repair`; `duet repair`) | — |
| FR-S5 Pedagogical feasibility (pianist) | Range limits, maximum interval jump, maximum notes per second, polyphony, and rhythm vocabulary allowed at this difficulty (for example, no offbeats at level 1). Score difficulty 1–5 transparently. | `duet.orchestrator.difficulty`: each level has plain rules (notes per second, largest jump of either hand, notes at once, offbeats, black keys). Two hands are told apart where notes sound together an octave or more from each other; a line is one hand's. A part's difficulty is the lowest level whose rules it meets, so the score is easy to explain ("level 3 because it has a 6-note jump") | polyphony per hand and hand independence |
| FR-S6 Compile to | **MIDI Type 1**: track 0 holds tempo, time signature and markers for sections and turns; then one track per part, named after it, on its own channel, with its instrument's General MIDI program. **Plan**: every part's timed protocol commands, count-in included. **Plan file**: the plan saved for the rig's Setlist. **Simulation bundle**: for a web simulation, with audio samples and the plan. | MIDI Type 1; the plan (`build_plan`, `Plan` in `duet.orchestrator.plan`): a bot on the carriage gets `ring_at` for each note, and live a `ready_at` before it where the bottle changes, a MIDI bot `note_at`, a human part `light_at` light cues; the plan file, JSON Lines: a title line, then one timed command per line (its lights as `led_frame_at`, which every firmware plays), times from the plan's start, of the parts the rig has a channel for (a piano's own board, with a light strip and no carriage, gets the light cues and no bottles; a rig with a channel for no part is refused) (`plan_file`, `PlanFile` in `duet.orchestrator.planfile`; `duet plan`, `POST /v1/songs/{song_id}/plan`, `POST /v1/songs/plan` and the Play page's "Save plan file"; `duet upload` stores one in a rig's Setlist) | the simulation bundle |
| FR-S7 MIDI import | Accept user MIDI files. Classify tracks automatically (melody vs. accompaniment), suggest the split between robot and piano, then run the same checks and repair. | all (`read_midi`; `duet repair`, `duet convert`, `POST /v1/songs/import`): tracks named after the parts are used as they are; otherwise the track with the highest average pitch goes to the bot, and a single track is split by its top notes (split `top`). Split `line` arranges instead (§5.14.3, `arrange_midi_file`): the song moved to the bottles' key, its tune in the pianist's right hand over a light left hand, a second voice for the bot from the chords; the rig that plays it repairs it (`orchestrator.fitting`). Split `chatgpt` has ChatGPT arrange the file as written (`compose.arranging.arrange`: the pianist plays the tune, at whatever level it takes, the bottles a second voice; checked for the tune it keeps, then repaired), and falls back to `line`, saying why. Neither takes a level: a duet's piano part is the tune. Split `piano` makes no duet: the pianist's part alone, the same tune in the right hand over a left hand chosen from the file's other notes at the chosen `difficulty`, with no bottle part (`piano_midi_file`, §5.14.3); split `tune`, the same with no left hand; a practice of it homes no carriage and lights the keys, and its plan file, for either board, is light cues only. A multi-track file can also be cast to an ensemble (`duet ensemble`) | — |

### 5.3 Robot timing (Orchestrator, Conductor, Player)

**FR-R1 Kinematic model.** Configurable parameters, measured during calibration, in the
instrument file (`bottles-v1.yaml`; physics in `duet.instruments.kinematics`). *Built.*

| Parameter | Default |
|---|---|
| Steps per mm | 80 (GT2 belt, 20T pulley, 1/16 microstepping) |
| Bottle positions | in steps from home, evenly spread over the travel (28 mm apart; placeholders until measured) |
| Travel | 0 … 18 288 steps (229 mm, measured on the bench) |
| v_max | 2 000 mm/s (not measured yet) |
| a_max | 40 000 mm/s² (not measured yet) |
| Strike pulse width | 15–30 ms, mapped from velocity |
| Strike-to-sound latency | 12 ms (not measured yet: `duet calibrate` measures it) |
| Solenoid recovery | 60 ms |
| Settle time after move | 15 ms |

How long the carriage needs between two strikes follows from these numbers, for every pair
of bottles: the **reachability matrix** (8×8 minimum intervals), a table on the How it
works page, served at
`GET /v1/profiles/{profile_id}/reachability`.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-R2 Motion planning | For each strike, move just in time: depart as late as the trapezoidal profile allows, so the carriage waits at the previous bottle while it rings. Also support a "lookahead parking" mode for dense passages, where the carriage moves to a midpoint during long rests. | just-in-time moves | lookahead parking |
| FR-R3 Timing | Strikes are sent as absolute timestamps on the shared clock (§5.10), pre-compensated by `strike_to_sound_latency`, ahead of time. Target: perceived onset within **±10 ms** of the plan (p95). | the Conductor sends 500 ms ahead (150 ms in follow mode), after a 300 ms start buffer | measuring it on the real rig |
| FR-R4 Dynamics | Map velocity 1–127 to pulse width using a per-bottle curve, so every bottle sounds equally loud at the same velocity. | velocity maps to 15–30 ms with one curve for all bottles | per-bottle curves |
| FR-R5 Homing and recovery | Home on power-up, at session start, and after any fault. If position confidence drops (missed steps detected through stall-guard or because home does not match the expected count), stop, re-home and resume at the next bar line. | the Conductor homes every carriage before each performance and waits for the `homed` telemetry; a stored plan always homes first; a watchdog fault un-homes the carriage. Missed steps are detected: homing finds the sensor further from the count than `lost_steps_tolerance` (`LOST_STEPS`, recounted), or the sensor sees the carriage where its count is far from home (`STALL`, which un-homes it) | homing on power-up, stall-guard, resuming at the next bar line |
| FR-R6 Safety | Soft travel limits; solenoid duty-cycle limit (no more than 20% over any 10 s window) with thermal estimation; an emergency stop from the UI or a physical button cuts motion and solenoid power. | soft limits, the duty limit (checked by the Orchestrator and enforced by the device) and the emergency stop (the rig's button, `POST /api/estop`, the `estop` message) | thermal estimation |

### 5.4 Light guide (Orchestrator timelines, Instruments)

Code: when each key lights, `light_plan` in `duet.orchestrator.timelines`; which LEDs and
colour show it, the board (`duet_led_strip.hpp`, `duet_lights.hpp`) or, for older
firmware, `duet.instruments.lights`; the guide in `piano-88.yaml`. CLI: `duet calibrate-lights`.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-L1 Key mapping | Map each MIDI pitch to a range of LEDs (about 2 LEDs per semitone at 144/m, 23.5 mm per white key). Calibrate per piano: the user taps the lowest and highest keys, and a fine-offset wizard lines up the light with each key. | the mapping, from the strip's `leds_per_m`, `white_key_mm` and `first_led_mm` in the instrument file, at most `white_key_leds` LEDs a white key and `black_key_leds` a black key, all of them for the highest key; `duet calibrate-lights` lights every C (middle C white) so `first_led_mm` can be set by hand ([rig guide](rig-guide.md#the-led-strip-over-the-keys)) | the tap and offset wizard |
| FR-L2 Cue language | Colors configurable and color-blind safe; the cues below. | the cues marked built below | configurable and color-blind-safe colors (they are constants) |
| FR-L3 Look-ahead depth | Show 1–3 upcoming notes at decreasing brightness, depending on difficulty level. | one pre-cue per note; with `show_next`, the next keys too | deeper look-ahead |
| FR-L4 Count-in | Run a full-strip count-in in time with the tempo before the first note. | all (one bar) | — |
| FR-L5 Power budget | Limit brightness and the number of lit LEDs to the 5 V supply rating (current estimate per frame). | a global brightness limit in the firmware (`LED_BRIGHTNESS` in `firmware/src/rig.h`) | a current estimate per frame |

| Cue (FR-L2) | Default | Status |
|---|---|---|
| Get ready (pre-cue) | none: a key lights only when it is to be played (a stored plan, planned by the rig's own planner, still has a dim grey one) | Removed |
| Play now | bright white, at the onset; the key goes dark for `DARK_GAP_S` before it if lit just before, so a repeated key flashes afresh | Built |
| Next key (`show_next`) | dim azure, on each key from when the note two before it is played until it is to be played | Built |
| Finish | the whole strip flashes white `FINISH_FLASHES` times, `FINISH_FLASH_S` on and as long off, once a song has ended (not after a stop), as KeyGlow's does | Built |
| Hold | stays lit for the duration, fading toward the end | Partly built: stays lit until the key is to be let go (in wait mode too), no fade |
| Count-in | the whole strip flashes on each beat | Built |
| Your turn (call and response) | the whole strip glows soft blue | Built |
| Correct hit | short green flash | Not built yet |
| Wrong key | amber on the pressed key, the correct key pulses | Not built yet |
| Robot's turn | slow "breathing" pattern over the robot's note range | Not built yet |
| Left / right hand | two hues | Not built yet |

### 5.5 Conductor

Code: `duet.conductor` (`perform`, `follow`, `session`, `live`). CLI: `duet play`,
`duet jam`, `duet ensemble`. API: `/v1/live`.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-P1 State machine | `IDLE → PREPARING (home, sync, plan) → COUNT_IN → PLAYING ⇄ WAITING → ENDING → REVIEW`. | these states. A device fault (a homing timeout, the watchdog, an error ack, a lost link) raises `DeviceFault` from the link and ends the performance; there is no `FAULT` state | `PAUSED` |
| FR-P2 Playback modes | The modes below. Play, wait and follow can be started from the command line (`duet play --wait`, `--follow`) or from the rig's page through the server (`POST /v1/live`). | the modes marked built below | the practice loop and jam |
| FR-P3 Transport control | Play, pause, resume, stop, seek to a bar, change tempo (±50%), loop A–B, and mute either part (robot-only demo, piano-only practice). | play, stop (Ctrl-C, `POST /v1/live/{practice_id}/stop`, the rig's `POST /api/stop`), and one part alone (`duet play --only robot` or `--only pianist`); the tempo can be changed before playing (`duet vary ... slower` or `faster`) | pause, resume, seek, a tempo change while playing, loop A–B |
| FR-P4 Event log | Record every planned event alongside its actual outcome (sent, acknowledged, sounded, pianist hit time and pitch) for review and analytics. | the performance record (`duet-record/2`, `duet.record`) keeps the pianist's planned and played notes, the commands sent, the time waited and the final tempo rate (`duet play --record FILE`); the simulated rig checks every strike | a log of every command with its acknowledgement and when it sounded |
| FR-P5 Degraded operation | If the LED device fails, continue with robot-only plus on-screen keys. If the robot faults, the Hub plays its part as audio through a speaker so the session continues ("the show goes on"). | — | all |

| Mode (FR-P2) | Behavior | Phase | Status |
|---|---|---|---|
| **Fixed tempo** (`play`) | The robot keeps time; the lights lead the pianist | 1 | Built |
| **Practice loop** | Loop selected bars, optionally slower | 1 | Not built yet |
| **Wait mode** (`wait`) | The system pauses at each pianist note until the right key is played. The key counts however early it is pressed (after the key that answered the note before; by microphone, also once the note before on the same key has ended and, for a key that shares overtones with the last one pressed, once that one's attack is over, `ATTACK_US`), and is then graded early (a hit when as near the note as play mode's hit, `HIT_MS`) | 2 | Built |
| **Follow mode** (`follow`) | Tempo follows the pianist (score following, §5.6) within limits | 2 | Built |
| **Call & response** | Turns; the robot answers what the pianist actually played | 3 | Built (`duet jam`) |
| **Jam** | Real-time co-improvisation within a key and groove | 3 | Not built yet |
| **Ensemble** | One stream for several rigs, each message to its own rig | 4 | Built (simulated rigs) |

### 5.6 Listener

Code: `duet.listener` (`listening`, `mic`); grading in `duet.teacher.grading`.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-H1 Inputs | USB/BLE MIDI from digital pianos (preferred; latency under 5 ms), or a microphone with pitch and onset detection (target: under 40 ms, ≥95% note accuracy for one-hand beginner material). | MIDI keys (`MidiKeys`, `--midi-in`) and the microphone (`MicKeys`, `--mic`, one pianist note at a time) | BLE MIDI; measuring the latency and accuracy targets with a real keyboard and microphone |
| FR-H2 Robot self-filtering | With a microphone, ignore the bottles: the Conductor knows exactly when and which bottle sounds, and the instrument knows each bottle's partials. | all (onset attribution and spectral masking; tested on synthesized piano and glass) | — |
| FR-H3 Score following | Online alignment of pianist input against the expected part. It reports position, local tempo and confidence 20 times per second. | a sequential follower (`duet.conductor.follow`) re-anchors at every matched note and keeps a smoothed tempo estimate | online DTW or an HMM; reports of confidence 20 times per second |
| FR-H4 Hit grading | Each expected note is graded `hit / early / late / wrong / missed`, with millisecond offset; notes nobody expected are counted as extras. A key played together with the right one (within 50 ms) makes no note wrong, but one of the same chord that was not played: a microphone may hear a key and its octave. | all | — |
| FR-H5 Tempo coupling | In follow mode, the Conductor smooths tempo (limited rate of change). The robot's next strikes are re-timed, within kinematic limits, when the tempo shifts. | all: speed-ups are capped by the robot's slack | — |
| FR-H6 Phrase capture | In call and response, capture the pianist's phrase and hand it to the answer writer (§5.7). | all | — |

### 5.7 Call and response (Songwriter `respond`, Conductor `session`)

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-G1 Fast local reply | A local answer writer (rule-based) answers a captured phrase within one beat: echo, transpose, invert, or rhythmic variation, constrained to the bottles. | all (`duet.songwriter.respond`; answers about 62 ms after the turn in tests) | — |
| FR-G2 LLM-enhanced reply | When the turn structure allows at least 2 bars of look-ahead, ask the LLM for a richer answer; use it if it arrives in time, otherwise fall back to FR-G1. | — | all |
| FR-G3 Style memory | Keep motifs from the session so the robot can develop the pianist's ideas over the piece. | all: a phrase memory lets the robot bring back the pianist's first idea later | — |

### 5.8 Teacher

Code: `duet.teacher` (`grading`, `pedagogy`, `learning`). CLI: `duet grade`,
`duet teach`. API: `/v1/performances`, `/v1/users/{user}/...`, `/v1/lessons/...`.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-E1 Skill model | Bayesian estimates per skill (black keys, offbeats, jumps, chords, fast passages, ...), updated from graded performances. | all: each feature keeps a Beta estimate; the pianist's level is the highest level whose new features they have mastered (`GET /v1/users/{user}/skills`) | — |
| FR-E2 Targeted composition | Give the Songwriter "target zone" constraints: mostly familiar material and some new challenge. | all: the skill model picks the next level and what to focus on (`POST /v1/users/{user}/compositions`) | — |
| FR-E3 Paths | Curated and generated lesson paths ("First five notes", "Waltz time", "Both hands"). Each step is a duet with completion rules (for example ≥90% hits). | generated paths from a recording ("Teach me this song", FR-A26); a step passes at 90% right or better (`POST /v1/lessons/{lesson_id}/steps/{n}/attempts`) | curated paths; a tempo condition on passing |
| FR-E4 Feedback | After the performance: a summary, the hardest bars, a "try this bar slower" suggestion, a streak, and a recording. | accuracy, the result per note, the hardest bars and feedback in plain words (`duet grade`, `POST /v1/performances`) | streaks and recordings |
| FR-E5 Teacher / classroom | A teacher assigns paths, sees student progress, and runs a rig in "kiosk" mode for many players. | — | all |

### 5.9 Repertoire

Code: `duet.repertoire` (`storage`, `songs`). API: `/v1/songs`.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-B1 | Save, rename, version, fork and delete songs. | save (`POST /v1/songs`, `POST /v1/songs/import`), versions (a variation adds a version; `GET /v1/songs/{song_id}/versions`), fork (`POST /v1/songs/{song_id}/fork`) and delete | rename |
| FR-B2 | Visibility: private, link-shared, or public (public requires moderation). | songs are private until published (`POST /v1/songs/{song_id}/publish`), which runs the copyright guard and the rights rule (FR-A11) | link-shared songs; moderation beyond the copyright guard |
| FR-B3 | Search by style, difficulty, length, rig profile and mood. | keyword search over title, prompt, key and style tags, with filters for difficulty, bars, featured and public (`GET /v1/songs?q=&difficulty=&max_bars=`) | search by rig profile; embeddings |
| FR-B4 | Curated "Featured" songs, including the pre-written examples. | all: the examples (`DUET_EXAMPLES`) are added once and marked featured | — |
| FR-B5 | Compatibility check: re-run the checks when a song is opened on a rig with a different profile, and offer an automatic re-fit. | asking for a song's plan for a rig (`POST /v1/songs/{song_id}/plan`) repairs it for that rig's carriage instrument first; a song's view lists what the default instruments cannot play | offering the re-fit as a new version |

### 5.10 Conductor link and device protocol

Code: `duet.protocol` (the messages), `duet.conductor.link` (gateway, lines, clock,
limits, features), `firmware/lib/duet_core/` (`Player`, `Instruments`). The details are
the [device protocol](device-protocol.md), **protocol 9**.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-D1 Transport | WebSocket over Wi-Fi, the same messages over USB serial, discovery by mDNS ([transport](device-protocol.md#transport)). | WebSocket, serial (also reached over TCP, `tcp://`, as QEMU exposes it) and mDNS | compact CBOR for timed events; COBS framing |
| FR-D2 Clock sync | NTP-style pings; the Hub keeps each device clock's offset and drift and converts every timed command to it, so firmware only deals with its local time. Target sync error under 2 ms ([clock sync](device-protocol.md#clock-sync)). | all (tested on localhost and at 2000 ppm drift) | — |
| FR-D3 Message set | The [messages](device-protocol.md#messages) both ways. | all; the device describes its channels and limits; the gateway refuses a device on another protocol version, one whose firmware cannot say what its carriage can play, or one whose duty limit or notes differ from the profile the Hub plans with | a `clear` after an emergency stop (it needs a power cycle); telemetry of solenoid temperature, Wi-Fi RSSI and heap |
| FR-D4 Buffering | A queue of timed commands on the device, kept ahead by the Hub; commands acknowledged by sequence number, and idempotent by it ([timing rules](device-protocol.md#timing-rules)). | all | — |
| FR-D5 Firmware updates | Over the air, signed, A/B partitions with rollback, managed by the Hub. | — | all (the `esp32-classic` flash layout has no OTA partition) |
| FR-D6 Device-side safety | Does not depend on the Hub ([safety rules](device-protocol.md#safety-rules-the-device-keeps-on-its-own)). | all | — |

### 5.11 Calibration (Hub)

Code: `duet.instruments.calibration`. CLI: `duet sweep`, `duet calibrate`,
`duet calibrate-lights`; every command takes the result with
`duet --robot calibrated.yaml ...`.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-K1 Bottle positions | A guided jog wizard finds each bottle's strike position; an optional automatic sweep uses the microphone to find the loudest strike point. | `best_strike_positions` picks the loudest strike near each bottle from (steps, loudness) samples | the jog wizard; a command that runs the position sweep |
| FR-K2 Tuning | Strike each bottle, measure fundamental frequency and decay, store pitch in Hz. Warn if a bottle has drifted by more than 15 cents. Suggest how much water to add or remove. | `duet sweep` writes a song that strikes every bottle; `duet calibrate` measures a recording of it and writes a new instrument file, with warnings (drift over 15 cents, a bottle not heard, a bottle that now sounds another note, which is renamed); the warning says whether to add or pour out water | how much water |
| FR-K3 Latency | Measure strike-to-sound latency per bottle with the microphone. | all (from the same recording) | — |
| FR-K4 LED alignment | See FR-L1. | `duet calibrate-lights`, then `first_led_mm` set by hand in the instrument file | the wizard |
| FR-K5 Versioning | Each calibration gets a version; songs are planned against a specific version. | each calibration raises the instrument's calibration version and records its date and source | songs or plans that name the calibration version they were planned for |

### 5.12 Identity, Sessions & Rigs

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-I1 | Sign in with email magic link or OAuth; guest mode on a rig for demos. | — (the API names users in its paths, `/v1/users/{user}/...`, with no sign-in) | all |
| FR-I2 | Households and classrooms with roles. Child accounts are created by a parent or teacher, with parental consent (COPPA/GDPR-K) and no public sharing by default. | — | all |
| FR-I3 | Pair a rig to an account with a one-time code shown on the Hub. | — (the rig's page keeps a list of server addresses in its settings, and a server lets pages from `.local` names and local-network addresses call it) | all |
| FR-I4 | A rig can be "claimed" for a session; one active session per rig at a time; spectator links for a live audience. | a rig takes one Hub at a time (a new connection takes over), and a server runs one practice at a time on each board ([where it runs](architecture.md#where-it-runs)) | claiming; spectator links |

### 5.13 Telemetry, Recording & Analytics

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-T1 | Device health dashboard and alerts (offline, repeated faults, thermal limits). | — | all |
| FR-T2 | Performance metrics: timing error distribution, pianist accuracy, mode use, composition success rate, repair rate, LLM latency and cost per song. | the evaluation set (§9.3) measures composition success and repair rates | collecting the rest |
| FR-T3 | Optional audio/video recording of a performance, with a shareable clip (consent required). | — | all |
| FR-T4 | Product analytics with privacy-preserving defaults; no raw audio leaves the Hub without consent. | — (no analytics are collected) | all |

### 5.14 Songwriter: audio to MIDI

This part of the Songwriter takes **any audio file** and turns it into MIDI: its
melody, with tempo and key. It is a first-class way to create songs, next to
text requests. It writes down what was played or sung and nothing more: it knows
nothing of the bottles, the robot or the pianist. A duet is made from its MIDI in a
second step, the one that makes a duet of an imported MIDI file (§5.14.3, FR-S7), so a
recording and a MIDI file with the same notes make the same duet.

Code: `duet.songwriter.audio` (`io`, `sheetsage`, `pipeline`), and the transcription
service and its client, `duet.studio.api.transcriber`. CLI: `duet transcribe`,
`duet teach`. API: `/v1/transcriptions`, `/v1/transcriptions/try`.

One model does it all: **SheetSage2** (m-a-p, https://huggingface.co/m-a-p/SheetSage2;
weights CC BY-NC 4.0, §5.14.4). On 12 test clips (piano, singing, a harmonica and four
band recordings) it was the best of the open models and of Duet's earlier routes (pYIN
for one voice, Demucs and Basic Pitch for a full mix) on whole songs (note F1 0.71
against 0.27), and as good as any on clean piano (1.00) and singing (0.36; the notes'
order 0.99), at 50–60 s a song on 4 CPU cores and 3.7 GB at its peak.

#### 5.14.1 Pipeline

```
 upload ─► 1 decode ─► 2 transcribe (SheetSage2) ─► 3 export ─► 4 arrange
```

| Stage | What it does | Library | Status |
|---|---|---|---|
| 1 Decode | Accept common audio and video files; decode to mono at 24 kHz; refuse files over 15 minutes | `soundfile` (WAV, FLAC, OGG, AIFF), **FFmpeg** for the rest | Built. Not built yet: trimming silence, loudness normalisation |
| 2 Transcribe | The melody, vocal and instrumental, as one line of notes (pitch, onset, offset), on the model's own beat grid; the beats; the key, section by section | **SheetSage2** (`songwriter/audio/sheetsage.py`), on the Hub or on the transcription service | Built. Not used yet: its chords, structure and ABC score |
| 3 Export | Type 1 MIDI: the tempo (from the most common time between beats), the metre heard over the most beats, the key heard longest as a marker, and the melody in a track of its own, each note where it fell among the beats SheetSage2 heard, so that a player who speeds up or slows down stays on the beat, quantised to the beat grid at a chosen strength (0–1); its bar lines where most of those heard are (a tune that starts before its first strong beat keeps its pickup) | `mido` | Built. Not built yet: a chord track, MusicXML |
| 4 Arrange | Reduce the MIDI to a robot part and a pianist part, as an imported MIDI file is (§5.14.3) | MIDI import's arrangement + Orchestrator | Built |

#### 5.14.2 Functional requirements

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-A1 Formats | Accept WAV, AIFF, FLAC, MP3, AAC/M4A, OGG/Vorbis, Opus, WMA, and the audio track of MP4, MOV, MKV and WebM video. Reject DRM-protected files with a clear message. Limits: 200 MB and 15 minutes per file by default (configurable per plan). | WAV, FLAC, OGG and AIFF are read directly; everything else goes through FFmpeg. Audio uploads are limited to 64 MB (`FILE_TOO_LARGE`: six minutes of CD-quality WAV, far more compressed) and 15 minutes | a specific message for DRM-protected files; limits per plan |
| FR-A2 Input sources | File upload (resumable, chunked); recording in the browser (microphone, for humming or singing); recording on the Hub's microphone ("play it to the robot"); and a cloud-storage link the user owns. | a file upload (`POST /v1/transcriptions`, and `POST /v1/transcriptions/try`, multipart; the Play page loads MP3, WAV and M4A) and a file on the command line | resumable uploads; recording in the app or on the Hub; storage links |
| FR-A3 One model | One model transcribes every recording, from humming to a band: SheetSage2 (§5.14.1). | all | — |
| FR-A4 Outputs | For every job: a MIDI file with all transcribed instruments, one track each; a report with tempo, key, duration, model, note count and warnings; a separate melody-only MIDI file; a chord MIDI file and chord list with timings; a MusicXML lead sheet; stems as audio files; per-track confidence and a list of uncertain passages. | the MIDI file (`GET /v1/transcriptions/{tid}/midi?quantize=`) and the report (`GET /v1/transcriptions/{tid}`) | the melody-only and chord MIDI files, the chord list, the MusicXML lead sheet, stems as audio, per-track confidence, uncertain passages |
| FR-A5 Progress and preview | Stream stage progress (§6.2): `decoding`, `waiting` (for the recording before it), `loading` (the model), `listening`, `transcribing`, `ready`; through the transcription service, `connecting` first. Return a first rough preview within 10 seconds so the user hears something before the full job ends. | the progress, over the job stream, or as the answer of `POST /v1/transcriptions/try` | the preview |
| FR-A6 Editing | The user can fix the result before arranging: change tempo or downbeat, transpose, delete or move notes, choose which stem is "the melody", and change quantise strength. Each edit makes a new version, kept so a model upgrade can re-run the job and keep the user's corrections. | quantise strength, when the MIDI is fetched or written (`?quantize=`, `duet transcribe --quantize`) | the other edits; versions of a transcription |
| FR-A7 Confidence everywhere | Every note has a confidence value. Low-confidence notes show up faded in the editor and are the first to go when the arranger needs to simplify. | — | all (SheetSage2 gives no confidence for a note) |
| FR-A8 Re-runnable | Jobs record the model versions used. When a better model ships, the user can re-run an old job with one click. | each transcription records the models used | re-running |
| FR-A9 Caching and de-duplication | Cache by file hash and options. The same file uploaded twice returns the stored result immediately. | — | all |
| FR-A10 Privacy and retention | Original audio is deleted when the job ends unless the user keeps it. Stems follow the same rule. Recordings of children follow the stricter minor settings (§5.12). | the server, and the transcription service, keep the upload on disk only while it is transcribed; `POST /v1/transcriptions/try` stores nothing at all | keeping audio on request; minor settings |
| FR-A11 Rights confirmation | Before upload, the user confirms they have the right to use the audio. Public sharing of an arrangement made from a recording is blocked unless the user marks it as their own work or it is a public-domain piece, and the copyright guard (FR-C5) checks melody similarity. | all (`rights_confirmed` on `POST /v1/transcriptions`, which keeps the recording; not asked by `POST /v1/transcriptions/try`, which keeps nothing, nor on the Play page; `own_work` on `POST /v1/songs/{song_id}/publish`; codes `RIGHTS_NOT_CONFIRMED`, `COPYRIGHT_MATCH`) | — |
| FR-A12 No ripping | The service does not download from streaming platforms (YouTube, Spotify and similar). Only files and storage links the user owns. | all (it takes uploaded files only) | — |
| FR-A13 MIDI also in, not only out | The same editor and arranger accept MIDI imports (FR-S7). Audio and MIDI inputs share one path after stage 3. | the arrangement: a transcription's MIDI is arranged as an imported MIDI file is with split `line` (§5.14.3) | the editor |

#### 5.14.3 From MIDI to duet (the arrangement)

One step makes a duet of notes, whatever brought them: an imported MIDI file (FR-S7,
split `line`) or a transcription's MIDI (stage 3). The pianist plays the song: the whole
song moves to the key that puts the most of its notes on the bottles' pitch classes, the
tune (found note by note, as for the piano alone, below) is the pianist's right hand over
a light left hand the orchestrator chooses from the piece's other notes, where it has any
(level 1 unless the CLI or a lesson asks for another),
the same both hands as `split=piano` makes. The robot plays a second voice from each
bar's chord (`second_voice`): a chord tone a third or a sixth from the tune on the strong
beats, and an answer on each beat the tune holds a note or rests; never the tune note's
own pitch class, nor one that clashes with a note the piano has sounding. The duet is
written for the instruments, not for a rig: the rig that plays it repairs the robot's part
for its carriage (`orchestrator.fitting`), and a bottle retuning is suggested where it puts
more of the chords on the bottles. The stored duet records the transposition, the chords'
share on the bottles before and after, the chord of each bar and the retuning advice.

Code: `arrange_midi_file` in `duet.songwriter.midi_io`, the rules in
`duet.songwriter.arrange_midi`. CLI: `duet transcribe --duet`. API:
`POST /v1/transcriptions/{tid}/arrangements`, `POST /v1/transcriptions/try`, and
`POST /v1/songs/import` and `POST /v1/songs/try` with `split=line`.

A song on the piano alone is a way to play it, so the orchestrator's to adapt
(`duet.orchestrator.for_piano`, by rules only), not another song: nothing stores it, and
the Play page keeps none. With `split=piano` the tune
and its accompaniment make one part, the pianist's: the tune in the right hand, where a
tune lies on the piano (its profile's `tune` keys, C4 to E6: a tune written elsewhere moves
by the whole octaves that put the most of it there), over a left hand at the chosen level. The orchestrator chooses
the left hand (`duet.orchestrator.left_hand`) from the piece's own notes that are not the
tune's, none made up: it strikes where they do and rests where they rest, as often and
with as many notes at once as the level allows (`HANDS`); the bass first, on the strong
beats, then the notes above it. A tune that comes alone, as a recording's does, has no
left hand at any level, and its part offers none: the rules never make up chords for a
piece that has none (a left hand ChatGPT wrote in a duet is kept, and chosen from). The left hand is in
the octave under the tune's lowest note, so a level adds that octave at most to the keys
the part needs. Nothing is transposed or repaired: no
bottles play. The song knows no keyboard and no microphone: a practice fits it to them
([internals](internals.md#fitting-the-pianists-part-onto-the-keys)). A
stored song made for the piano alone (`POST /v1/songs/{song_id}/piano`, `song_for_piano`)
is made from its original where it has one: the MIDI file it was arranged from (a
recording's: what the transcriber heard), kept with it as it came, because a duet shares
the tune out and changes notes. A fork keeps the original and the melody; a variation is
other music and does not. The examples made
from another piece have theirs in `examples/originals`, whole: the MIDI file they were
arranged from (Mutopia Project, public domain), or the tune the transcriber heard. A song with none
(composed) is adapted from the song itself, all its parts. The Play page, whose added
songs no site stores, keeps their originals in the browser with them: a file added for
the piano alone is kept as its original only, and its duet is written when it is asked
for.

With `split=tune` the right hand plays the tune alone. The piano's song opens at the bar
of its first note: whole bars before it, where it has nothing, are left out. For both, the tune is
found note by note in all the parts of a stored song, or all the tracks of a file but the
drums (`duet.songwriter.melody`): no role, name or height of a track is taken for it, as
players often share a tune. A player who mostly takes it over octaves away has all their
notes brought to the others' octave. A file of more than `MOST_NOTES` notes, or of drums alone, is
`MIDI_INVALID`. Music of one note at a time, as a transcription is, is all tune.

A song's tune is found once, as it is written, and kept with it until it is removed: on
the server in its entry, by the Play page in the song it keeps, which it sends back as
`melody`. Each is kept by the notes it was found in, with the finder's name, so a tune is
never another music's, and a new finder changes no song that has its melody. The examples'
are saved in `examples/melodies`; `tools/melodies.py` compares them with what the finder
finds now. A song kept before melodies were is given its own as it is next played.

| ID | Requirement | Built | Not built yet |
|---|---|---|---|
| FR-A20 Part assignment | Choose which material goes to the robot and which to the pianist. Default: the pianist plays the song itself (the tune, with a light left hand), the robot a second voice. The user can swap. | all (swap with `duet vary ... swap`, or the `swap` variation) | — |
| FR-A21 Fit to the bottles | Transpose the song to the key that puts the most of its notes on the bottles' pitch classes, so the robot's second voice has its chords. Notes that still don't fit go through the full check (FR-S3) and repair (FR-S4). | all | — |
| FR-A22 Fit to the pianist | The pianist part is the tune as written over a left hand chosen from the piece's other notes: its bass, held, at level 1, two notes a bar at level 2, more of its notes and rhythm at higher levels; none for a tune alone. Use the skill model (FR-E2) when the pianist is known. | the left hand at level 1, or as `duet transcribe --duet --difficulty` and a lesson (FR-A26) ask | taking the level from a known pianist's skill model in the arrangement request |
| FR-A23 LLM arrangement | For a richer result, give the LLM the transcription summary (key, chords, melody contour, structure) and ask for a song that keeps the original recognisable while fitting both players. The output runs through the same validate–repair loop as text requests (FR-C4). | — | all |
| FR-A24 Retuning suggestions | Compare the song's chords with the bottles' current tuning. If retuning one or two bottles would raise the chords' coverage meaningfully, suggest it with the change in cents and an estimate of the water to add or remove. After retuning, calibration verifies it (FR-K2). | suggestions with the target note, the change in cents and whether to add or pour out water | an estimate of how much water |
| FR-A25 Play along with the original | Optionally keep the separated stems and play them through the Hub speaker during the performance, with the transcribed parts muted. The Conductor syncs stem playback to its clock; in follow mode, stems are time-stretched to the pianist's tempo. | — | all |
| FR-A26 "Teach me this song" | One action creates a lesson path from a transcription: the first step is the easiest pianist part at a slow tempo, and each step raises the difficulty until the pianist plays the target level at full speed; a level that adds nothing is left out, so a tune alone (as a recording's is) has one level. | all (`duet teach`, `POST /v1/transcriptions/{tid}/lessons`; every step's song goes into the Repertoire): the tune is the same in every step, its left hand a level harder | — |

#### 5.14.4 Library licence notes

| Library / model | Licence (to be confirmed by legal before ship) | Use | Used today |
|---|---|---|---|
| FFmpeg | LGPL 2.1+ (if built without GPL parts) | Decode; use an LGPL build | Yes (an external program) |
| librosa | ISC | Resampling | Yes |
| mido | MIT | MIDI reading and writing | Yes |
| SheetSage2 (Junyan Jiang, Ruibin Yuan et al., m-a-p; arXiv:2610.05336) and the MERT-v2-FullSong model it is built on | Code: see the model card. Weights: **CC BY-NC 4.0, non-commercial only** | Transcription (§5.14.1), credited on the Play page, in `docs/cli.md` and in `Dockerfile.transcriber` | Yes (optional extra `sheetsage`; the transcription service) |
| Basic Pitch (Spotify), ONNX Runtime | Apache 2.0, MIT | A listener ([Basic Pitch](design/basic-pitch.md)) | When chosen (optional extra `pitch`) |
| The tune finder's trees (`duet.songwriter.melody`: melodyline 1.3.0, github.com/gilrvrv-design/melodyline), learned from CMU's melody labels (Z. Jiang and R. B. Dannenberg, SMC 2019), POP909, folk tunes and Bach chorales in music21's corpus, Mutopia Project pieces, PDMX and other public-domain scores, Hauptstimme and OpenScore Orchestra, the Lakh MIDI data set, karaoke files and other MIDI files found on the web | Labels CC BY 4.0; POP909 MIT; Mutopia: public domain, CC BY or CC BY-SA by piece; PDMX and OpenScore scores CC0, the orchestral melody marks CC BY-SA; **the terms of the folk tunes, the Lakh files and the files found on the web are not checked** | `split=tune` (§5.14.3): only the learned numbers are kept, none of the music | Yes |
| PyTorch, transformers | BSD-style, Apache 2.0 | Run SheetSage2 | Yes (optional extra `sheetsage`) |

Not used today: ByteDance piano transcription (piano route; check the repository's and
the weights' licence), MT3 (high-quality route; Apache 2.0 code, check the weights),
Demucs (MIT) and Basic Pitch, which an earlier full-mix route used,
torchcrepe (MIT), Beat This! (MIT; beats and downbeats),
music21 (BSD; MusicXML), pyrubberband / Rubber Band (time-stretch; Rubber Band is GPL or
commercial, so it needs a commercial licence or an alternative), madmom (chords, beats;
code BSD, but its **model weights are non-commercial**: research only unless licensed)
and Essentia (**AGPL**: avoid it in the shipped product, or license it commercially).

The model runs behind a small interface, `Transcriber.transcribe(path, progress)`
(`songwriter/audio/pipeline.py`; `SheetSage2`, and `RemoteTranscriber`, the transcription
service's client): another model can replace it without changing the rest of the
pipeline.

#### 5.14.5 Infrastructure

| What | Built | Not built yet |
|---|---|---|
| Background jobs (`duet.studio.jobs`) | composition, transcription, variations and firmware tests can run in the background (`?background=true`; firmware tests always do), with their state and progress events kept in the store | a job queue with separate CPU and GPU pools; GPU workers that autoscale on queue depth and scale to zero; an object store with lifecycle rules for audio and stems |
| Transcription service (`duet.studio.api.transcriber`, `Dockerfile.transcriber`, `fly.transcriber.toml`) | SheetSage2 on a machine of its own (4 performance CPUs, 8 GB), with its weights in its image; the Hub sends it a recording when `DUET_TRANSCRIBER_URL` names it, over Fly's private network (Flycast); Fly starts it for a recording and stops it when idle, so it is billed only while it runs (about $0.004 a song, a minute's work; plus about $1–1.5 a month for its stopped disk). One recording at a time; the answer is a stream of its stages, then the transcription; nothing kept | more than one machine; GPU |
| Hub light path | with the `sheetsage` extra, the Hub transcribes on its own CPU (4 cores, 4 GB free), offline once the weights are downloaded | — |

---

## 6. API Surface (versioned `/v1`)

The Studio API (`duet.studio.api`; `make serve`, then `/docs` for the OpenAPI page).
Routes live in `src/duet/studio/api/routes/`, one module per area. Data is kept in
memory, or in SQLite with `DUET_DB` (§7.3).

### 6.1 REST

Built:

| Method & Path | Purpose |
|---|---|
| `GET /v1/health` | Status and version (the rig's page checks it) |
| `GET /v1/profiles/{profile_id}/reachability` | The reachability matrix of a carriage instrument |
| `POST /v1/compositions` | Compose a song from a request (`CompositionRequest`); `?background=true` returns a job |
| `POST /v1/compositions/try` | Compose a duet from a description without storing it (`{prompt}`: at most 300 characters), 16 bars, the pianist playing its tune over a light left hand (level 3, C3 to C6) and the bottles a second voice, with at most 2 rounds of feedback (each is paid for), tried as `POST /v1/songs/try` tries a file. A background job kept by nobody (202, as `?background=true` answers): in the server's memory, not its store, followed at `GET /v1/jobs/{id}` (or its stream) until it ends and for an hour after, so a page that lost its connection (a phone locked) finds the song again, composed once. Its stages: `drafting`, `checking`, `revising:<n>`, `repairing`, `ready`; its result what `POST /v1/songs/try` answers and `composed` (`{rounds, explanation}`), or its error (`COMPOSITION_FAILED`, `LLM_ERROR`, and that route's). Refused before it starts with `COMPOSER_NOT_SET_UP` (no key) or `LLM_ERROR` (past `DUET_COMPOSE_PER_HOUR`). Open with `DUET_READ_ONLY=1` |
| `GET /v1/songs?q=&difficulty=&max_bars=&featured=&public=&limit=` | Search the Repertoire |
| `POST /v1/songs` | Add a song (song JSON) |
| `POST /v1/songs/import` | Upload MIDI (multipart `file`, `split`: `top`, the default, `line`, `chatgpt` or `piano`, as FR-S7, and with `piano` the left hand's `difficulty`, default 1; a duet takes none, its piano part being the tune). With `line` the stored duet is repaired and records what arranging found, as an arrangement of a transcription does (§5.14.3) |
| `POST /v1/songs/try` | Try a MIDI file (multipart `file`, `split` and `difficulty`, as `POST /v1/songs/import`) without storing it: the duet it makes, checked, repaired and planned for the server's rig as a practice would be, with `{song, title, bars, tempo_bpm, pianist_range, difficulty, melody, report}` (`melody`: the tunes found in it, for the page to keep with it and send back, as the form's `melody`, JSON, or to `POST /v1/songs/piano`: they are not looked for again; a song for the piano alone, `split=piano` with both hands or `split=tune` with the tune alone, needs no part for the rig's carriage) (the report: notes shifted, dropped and folded, a tempo change, each change, `stopped`, what would stop a practice of it on the server's rig, in words, else null, the reader's warnings, and `arranger`, who arranged it with `split=chatgpt`: `ChatGPT (1 round)` or `the rules: why`; else null, and `opening_of`, the file's bars where only its opening was arranged, else null); a duet that rig cannot play is answered all the same, so it is not lost: `POST /v1/live` refuses it there (`SONG_UNPLAYABLE`); what is no song to play on any rig is a problem (`MIDI_INVALID`; `SONG_UNPLAYABLE`, a part with no notes; `SONG_TOO_LONG`; `COPYRIGHT_MATCH`) saying what and how much. `?background=true`: a job kept by nobody (202), as `POST /v1/compositions/try` answers, so a page that lost its connection (a phone locked) finds the song; its stages with `split=chatgpt` are a composition's, a try each. Open with `DUET_READ_ONLY=1` |
| `GET /v1/songs/{song_id}` · `DELETE` | A song, with each part's problems, its difficulty and copyright status |
| `GET /v1/songs/{song_id}/midi` | MIDI download |
| `POST /v1/songs/plan` | A song that is not stored (`{song, profile, board}`, the song as `POST /v1/songs/try` gives it; `profile` the rig's carriage instrument, by default the server's rig's) as a plan file, as `duet plan` writes it, for `board`: `"rig"` (the default) or `"piano"` (the piano's own board, the SP805E), as the firmware builds them, or `{channels, strip}` as a board describes itself (`POST /v1/live/board`), the pianist's part fitted onto its piano's keys as a practice fits it; stored nowhere. Open with `DUET_READ_ONLY=1` |
| `POST /v1/songs/piano` | A song that is not stored (`{song, original, melody, split, difficulty, bottles}`), its piano part made as `POST /v1/songs/{song_id}/piano` makes a stored one's: for a duet, a composed song, or one whose original its page does not have. `original`, the MIDI file it was arranged from (base64), is optional and read only with `bottles` (`MIDI_INVALID`); a pianist's part on an instrument there is none of, or one no person plays, is `LINE_UP_INVALID` |
| `POST /v1/songs/{song_id}/piano` | The stored song with its piano part made so, not stored: `{split, difficulty, bottles}`, `split` `piano` (both hands, the left at `difficulty`, the default) or `tune` (the tune alone); for the piano alone (`bottles` false, the default) from the MIDI file it was arranged from where it has one, else from the duet (§5.14.3); with `bottles` true, from the duet: its bottles as written, its piano part, where it has an original with the same tune, that tune all the way through, also where the duet gives it to the bottles, but for the bars it leaves the pianist silent (the left hand may play there), in the duet's key, beginning in the bar that tune or the pianist's part begins in, whichever is first (since 2026-12-26: an introduction the pianist has nothing to play in, and nobody the tune of, is left out, the bottles' notes in it too; with a left hand in it, it is played; what the duet gives the pianist before the tune begins is left-hand material, not tune), over a left hand chosen from the original's other notes; else the tune of its own part, found note by note. A left hand the original has none of is chosen from the duet's own part (`duet.orchestrator.left_hand`). The pianist's part says the levels the song's own music has (`levels`, of 1, 2 and 4; `orchestrator.for_piano.levels`): a level is offered where, besides the tune, the song sounds something under it in any bar, the others left blank (1), strikes in both halves of the bar (2) or sounds three pitch classes together (4) in at least half its bars with a chord; the same at every `split` and `difficulty`. Answered and refused as `POST /v1/songs/try` (`SONG_UNPLAYABLE`, `SONG_TOO_LONG`, `COPYRIGHT_MATCH`). Open with `DUET_READ_ONLY=1` |
| `POST /v1/songs/{song_id}/plan` | The song as a plan file for a rig: `{profile, channels, strip}`, as the rig's `/api/info` says (`channels` kind → number; `strip` its LED strip channel's `count`, `strip_key`, `nudge_mm`, `leds_per_m`, `white_key_mm`, `low`, `high`, optional; `carriage` what the rig says its carriage can play, as `/api/info` has it: `pitches`, `jump_ms`, `home_ms`, `latency_ms`; optional: its profile's without it); only the parts it has a channel for, the light cues on its strip as it is set up. A strip no board can have is `PLAN_INVALID` |
| `POST /v1/songs/{song_id}/variations` | A variation: `{instruction}`; `?background=true` |
| `GET /v1/songs/{song_id}/versions` | The song's versions |
| `POST /v1/songs/{song_id}/publish` | Make public: `{own_work}` |
| `POST /v1/songs/{song_id}/fork` | Fork |
| `POST /v1/transcriptions` | Transcribe an upload: multipart `file`, `rights_confirmed`; `?background=true` |
| `POST /v1/transcriptions/try` | A recording made into a duet without storing anything (multipart `file`, `split` as `POST /v1/songs/try` takes it, `line` unless given, and with `piano` the left hand's `difficulty`): transcribed, its MIDI made into the duet as `POST /v1/songs/try` makes a file's, and tried as that route tries it. The answer is a stream of JSON lines (`application/x-ndjson`, `duet.studio.api.streams`): each stage as it begins (`{"stage", "progress"}`, said again every 10 s while it lasts), then `{"result"}`, what `POST /v1/songs/try` answers `heard` (`{model, tempo_bpm, key, duration_s, notes, warnings}`) and `midi` (the MIDI heard, base64, for the page to keep and make the song another way from), or `{"problem"}` (`AUDIO_INVALID`, `TRANSCRIBER_UNAVAILABLE`, `TRANSCRIPTION_FAILED`, and that route's). `?background=true`: such a job instead, as `POST /v1/songs/try`'s. Open with `DUET_READ_ONLY=1` |
| `GET /v1/transcriptions/{tid}` | The transcription report |
| `GET /v1/transcriptions/{tid}/midi?quantize=` | MIDI download, quantised at a strength 0–1 |
| `POST /v1/transcriptions/{tid}/arrangements` | Arrange a duet from the transcription's MIDI, as `POST /v1/songs/import` with `split=line` would: `{title}`. A transcription with no notes is `SONG_UNPLAYABLE` |
| `POST /v1/transcriptions/{tid}/lessons` | "Teach me this song": `{target_level, user}` |
| `GET /v1/lessons/{lesson_id}` | A lesson path |
| `POST /v1/lessons/{lesson_id}/steps/{n}/attempts` | Grade a try at a step: `{played, user}` |
| `POST /v1/performances` | Grade a performance record (`duet-record/2`) |
| `POST /v1/users/{user}/performances` | Grade what a user played of a song (`{song_id, played}`) and update their skill model |
| `GET /v1/users/{user}/skills` | A user's skill model |
| `POST /v1/users/{user}/compositions` | Compose the next song at the user's level: `{prompt, bars}` |
| `GET /v1/jobs/{job_id}` | A background job's state and result (its id unguessable: only who asked for it knows it) |
| `GET /v1/live/inputs` | How a rig's page can have this server hear the pianist (`inputs`: MIDI inputs, the rig's microphone), and the names of the rig's microphone (`rig_microphone`), a page's keys (`browser`) and the virtual pianist (`virtual`); `hearings`: the ways this server can hear the microphone of the board at `?board=<link>` (`DUET_HEARING`'s; not `rig` for one that dialed in), and `hearing`: its own way for it |
| `POST /v1/live` | Practise a song on a rig, live: `{song_id, link, profile, mode, tempo, input, piano, take_over, show_next, hearing}`; `tempo` is a share of the song's tempo, 0.3-2 (default 1); `show_next` (default false) lights the pianist's next keys on the strip too, as the Play page's "Show next key" marks them; `link` is `ws://`, `tcp://` or `serial://`; with `DUET_READ_ONLY=1`, only the server's own rig's (else `READ_ONLY`). `input` is what hears the pianist, in every mode, and `hearing` how the rig's microphone is heard, one of `hearings` (default: as `DUET_HEARING` says; one not installed is `LIVE_INVALID`): one of `GET /v1/live/inputs`, `Browser` (the page's keys: its piano, the computer keys, or a MIDI keyboard the browser hears, which the Play page offers under Real, its notes pressed as those keys are) or `Virtual pianist` (the server plays the part, heard and graded as a person's keys); with none, nobody is heard and the rig plays the piano part too (play mode only). Refused (`PRACTICE_BUSY`) while another practice plays, unless `take_over`: then that one is stopped first. `piano` is the site's piano the pianist plays, of a size: `piano-25` (25 keys, C3 to C5) or `piano-88`, keyboard profiles; the part is fitted onto its keys as onto a board's (`fitted_to_keys`); none: the keyboard the song is written for; another is refused (422), as is any with `lights`, the piano's own board, whose piano's keys the pianist plays (`LIVE_INVALID`). In place of `song_id`, `song`: a song that is not stored (as `POST /v1/songs/try` gives it), tried as that route tries it |
| `POST /v1/live/planned` | The song as a practice of it would plan it, before one starts (`{song_id, profile, lights, tempo, input, piano, mode, board, hearing}`, as `POST /v1/live` takes them (`mode` by default `wait`), or `song` in place of `song_id`; `profile` the rig's carriage instrument, by default the server's rig's; `board` the board that lights the keys as it describes itself, `{channels, strip}` as `POST /v1/live/board` gives it, by default the keyboard profile's 88 keys; nothing connects): the practice stream's `planned` without `start_ms` (parts, bars, sections, every planned note, `at_ms` from bar 1 beat 1 at the chosen tempo, and `fit`: the pianist's part fitted onto the board's piano's keys, those a microphone hears in that mode if one listens, heard as `hearing` says, as the practice fits it). The Play page draws the score from it before Start, with the board that answered it, and says the fit under it. A strip the board cannot have is `LIVE_INVALID`. Stores nothing |
| `GET /v1/live/{practice_id}` | The practice's state; once done, its grade. The latest 20 that ended are kept (`duet.conductor.practices.KEPT_ENDED`); an older one is `NOT_FOUND` |
| `POST /v1/live/{practice_id}/stop` | Stop the practice; the rig goes quiet |
| `POST /v1/live/listen` | Hear the pianist through the microphone a practice on these boards would hear them with (`{link, rig_key, profile, lights, lights_key, hearing}`, as `POST /v1/live` takes them), naming each note as play and follow modes do, until stopped: a practice that plays nothing (`mode` null, `input` the rig's microphone), followed, stopped and refused (`PRACTICE_BUSY`) as one is. While it listens, the page may strike virtual bottles through its speaker and say so on the stream (`{"bottle": pitch, "at_ms": when}`): the microphone is told of each as of a rig's, so that it is not taken for the pianist. With `link` `"page"` no rig is there: the page sends the sound of its own device's microphone on the stream, in binary frames (when its first sample was heard, as `at_ms`, a little-endian double; then 16-bit little-endian samples, 22050 a second), heard the standard way as any piano or by Basic Pitch, and kept nowhere. The microphone test's page uses it |
| `POST /v1/live/learn` | Learn how one key sounds on the piano the microphone a practice on these boards would hear (`{link, rig_key, profile, lights, lights_key, pitch}`, as `POST /v1/live/listen` takes them, and the key's MIDI pitch, one of a full piano's): the key lights on the board's strip, the board sends its sound (`listen {on: true, sound: true}`, wherever `DUET_HEARING` says a practice hears it), and the Hub learns the key from its first press within a few seconds (`LEARN_S`), kept by the device id of the board whose microphone heard it (`duet.listener.keyboard`). A practice that plays nothing, titled `Learning <key>`, followed, stopped and refused (`PRACTICE_BUSY`) as one is; its stream's `{"learned": {pitch, device_id, key}}` says what was learned (`key`: `measured`, `bar`, `typical`, as `GET /v1/mic/keyboards/{device_id}` gives them; null: no press of the key was heard). A key off the board's piano fails it. With `DUET_READ_ONLY=1`, only for a board that dialed in, with its key (else `READ_ONLY`) |
| `POST /v1/live/record` | Record the Microphone page's script on these boards (`{link, rig_key, profile, lights, lights_key, with_bottles}`, as `POST /v1/live/listen` takes them): the board whose microphone a practice would hear the pianist with sends its sound (`listen {on: true, sound: true}`) and the Hub keeps it, on its own clock, as the page plays the script (`duet.listener.recording`) and tells it on the practice's stream what it does: `{"step": i}` (lit the script's step `i`: the Hub lights its keys on the board's strip, as keys to play now, and keeps when they showed), `{"dark": true}` (put them out), `{"bottle": pitch}` (sounded a virtual bottle through the computer's speaker: kept with when the Hub heard of it) and `{"done": true}` (the script's end: the practice is done). At most `RECORD_MAX_S` (4 minutes) of sound is kept. A practice that plays nothing, titled `Recording keys` or `Recording keys with bottles`, followed, stopped and refused (`PRACTICE_BUSY`) as one is; a step whose keys are off the board's piano fails it. Kept in memory only, the latest recording's, for an hour; nothing is stored, so a site with `DUET_READ_ONLY=1` records too (a board it may play) |
| `GET /v1/live/{practice_id}/recording` | A recording practice's recording once done, as one zip (`application/zip`, an attachment): `sound.wav`, the microphone's sound at its rate, 16-bit mono, and `labels.json`, each step played (`step`, `kind`, `pitches`, `from_s` when it lit and `to_s` when the next did, in seconds from the sound's start) and each bottle (`pitch`, `at_s`, `step`), the board's device id, the bottles' robot profile, the keyboard's learned sound (as `GET /v1/mic/keyboards/{device_id}` keeps it; null: none) and the Hub's commit. `NOT_FOUND` for a practice that is not a recording, one stopped or failed, or one a newer recording replaced. `duet hearing-check` scores the listeners on it ([command line](cli.md)) |
| `POST /v1/live/board` | Whether a board answers this server, before a practice plays on it: `{link, key, profile}` (as `POST /v1/live` takes them) → `{answers, simulated, detail, device_id, board}`, whether it is a program standing in for a rig (the native build or QEMU), its firmware's board, device id (`device_id` too) and protocol, and `board` as it describes itself (`{channels, strip}`, for `POST /v1/songs/plan`); `answers` null while a practice plays (it is not asked); one that cannot be reached also gives `off`, and a board whose firmware speaks an older protocol also gives `update`, where the Setup page says how to update it (`/v1/setup#update-firmware`), which the Play and Microphone pages link to. Refused as `POST /v1/live` refuses the board (`RIG_KEY_INVALID`, `READ_ONLY`) |
| `GET /v1/live/rig` | The rig this server plays on (`DUET_RIG_LINK`, `DUET_RIG_PROFILE`), with what a page needs to draw it; with `?profile=`, a board's own rig with that carriage instrument (`link` null) |
| `GET /v1/firmware-lab` | The firmware lab's page ([firmware README](../firmware/README.md#firmware-lab-try-your-own-firmware-code)) |
| `GET /v1/firmware-lab/files` | Whether this server runs the lab, the core's files that can be replaced, the ready-made examples and the limits |
| `GET /v1/firmware-lab/files/{name}` | The core's current version of a file |
| `GET /v1/firmware-lab/examples/{name}` | A ready-made change's files (name → text), to read and edit in the lab's editor before trying it |
| `GET /v1/firmware-lab/objects` | The core's objects by part, each with its file (`duet.studio.architecture`, as the firmware diagram draws them), and the files each example changes: the lab's page outlines the objects a change touches |
| `POST /v1/firmware-tests` | Build and test the core with other files (multipart `files`, or an `example`; `song_id`, `source`, `mode`, `carriage`) and play a song on it: `202` and a job, whose result links the report and the view. Refused with `FIRMWARE_LAB_OFF` unless the server runs with `DUET_FIRMWARE_LAB=1` and can sandbox the code (§9.6), and with `FIRMWARE_LAB_BUSY` while another upload is being built |
| `GET /v1/firmware-tests/{id}` · `/view` | A firmware test's report, and its animated view |
| `GET /v1/deployed` | What runs here: the Hub's version and commit, when its image was built (the release) and when the server started, the protocol, the server's rig and whether it answers (`simulated`: the firmware's native build or QEMU), and `linked`: how many rigs are linked to it now by dialing in (null where none may, `DUET_RIG_KEYS`). Every page's status bar shows it, its light the linked rigs where rigs may dial in, else the server's own rig; on a page linked to boards (its address's fragment), a light for each, asked with `POST /v1/live/board` (one at its own address only on the Play and Microphone pages, until it is ready: it goes to the last Hub that connects); refreshed every 15 s while the page is in view and used; so does the system check |
| `GET /v1/system-check` · `/scenarios` | The system check's page (§9.7); the scenarios a check plays, the stored song they play, and the system's components they go through (`duet.studio.architecture`) |
| `POST /v1/system-checks` · `GET` | Run the system check on the server's rig (`{scenarios}`, by name; all by default): `202` and a job, whose result is the run; refused with `PRACTICE_BUSY` while someone plays or another check runs. `GET`: the last runs |
| `GET /v1/system-checks/{check_id}` | One run: each scenario's checks |
| `GET /v1/architecture` · `/{name}.svg` | The architecture page, and its diagrams (`system-architecture`, `firmware-objects`, from `docs/images`) |
| `GET /v1/how` · `/wiring/{name}.html` | How it works: a practice step by step, the system diagram, the rig emulator, what the firmware lab does, and how fast the carriage moves (the reachability of the server's rig's profile); every number read from the code and the profile. Its last section frames the bench's wiring page (`bench-wiring`, from `docs/`) |
| `GET /v1/arrange-lab` | The arranging lab: ChatGPT arranges a piece in words edited on the page (the system prompt's style, `prompts.STYLE`, and the arranging instructions, `arranging.ARRANGING`), and each try is scored and can be heard; the page keeps the pieces, words and tries, the server nothing |
| `POST /v1/arrange-lab/pieces/midi` | A piece as written, for the lab, from a MIDI file (multipart `file`; `MIDI_INVALID`): `{piece, warnings}` |
| `POST /v1/arrange-lab/pieces/recording` | A piece as written, for the lab, from a recording (multipart `file`, `rights_confirmed`), transcribed to its tune as `POST /v1/transcriptions/try` does, and answered as a stream of JSON lines like it, then `{piece, warnings}` |
| `POST /v1/arrange-lab/tries` | One try (`{piece, difficulty, style, instructions, effort}`, `effort` how hard ChatGPT thinks: `low`, `medium`, `high`, or its own): the piece arranged by ChatGPT in those words, within its budget an hour, repaired for the rig. A stream of JSON lines, then `{"result"}`: `{song, scores, rounds, feedback, repairs, explanation, warnings}`, `scores` as `faithful.arrangement_scores` gives them, or `{"problem"}` (`COMPOSITION_FAILED`, `LLM_ERROR`). Open with `DUET_READ_ONLY=1` |
| `GET /` | The page for playing a duet with the server's rig, in four cards. 1 Song: a site's song (named by its title), a MIDI file or a recording added (`POST /v1/songs/try`, `POST /v1/transcriptions/try`), or a song described in words ("Compose a song", `POST /v1/compositions/try`); while one is made, a window over the page holds it and follows its job (what it is at, from the job's stages, and a bar of the time it usually takes); its X asks before the song is canceled; then the song made is the one chosen, and the window has Start, or says why none was made, with "Try again"; the song chosen is kept in the browser, and the card folds to one line ("Song · its title"), which a press opens and folds again. 2 Who plays: the piano (Real, On screen, Virtual pianist) and the bottles (Bottle rig, On screen, or Off: piano solo); a choice that cannot be made says why on its button. 3 Difficulty, each with its small line at every width, Melody and the levels the song has (its part's `levels`), a level chosen that it has not falling to the highest it has below: Melody, the right hand alone; Easy, Medium, Hard: a left hand added at that level, with the bottles as written or alone, made when chosen (`POST /v1/songs/{song_id}/piano`, `POST /v1/songs/piano`; an added song on the piano alone as it is made), each added song kept in the browser; another song opens at Melody, whatever level was chosen before (the same one made again keeps its level), the card folded to one line ("Difficulty · Melody · right hand"), which a press opens (not where the song has Melody alone), and a level chosen or another press folds again. The score and cards 2 and 4 open and fold the same way, each kept in the browser as last left. 4 Practice: the mode and the tempo, as a share of the song's (100%: as written). The piano drawn is the one chosen: a real piano's own keys, as its board describes them, at every level; the site's piano, on screen and for the virtual pianist, at the size chosen on a switch (a radio group) over its keys' top right corner, "Fit · 25 · 88" (Fit: the keys around the pianist's notes, the part as written; 25 or 88: the keyboard profile's keys drawn whole, the part fitted onto them, `piano` of `POST /v1/live`), kept in the browser and held while a practice plays, and a line under the keys names those shown ("Fit: the keys the song uses · C4–G5", "25 keys · C3–C5"); a real piano has no switch. On the score the lanes' names keep to a gutter at the left, so no word covers another. Chips over Start sum the choices up; "More", at the foot, holds "Save plan file", the system as a note goes through it and the Hub's messages to the rig. A pianist is heard by the board's microphone, the page's keys, or a MIDI keyboard plugged into the computer (Web MIDI, where the browser has it), whose note-ons and note-offs press and release the page's keys |
| `GET /v1/mic` | The microphone test: with a board with a microphone in the address's fragment (as the Play page has it), with the piano on the page (On screen: tapped, sounded by the device's speaker, heard by its microphone; over https, or on the Hub's own machine), or with the virtual pianist (heard by the server's own rig, where it is a simulated one: three notes), as chosen under Who plays, named as on the Play page, it listens (`POST /v1/live/listen`) and each note heard lights on a piano with the keys the board's has (88 without a board), marked right, not played or missed, with a count of each, where the page knows what was played (On screen and the virtual pianist), with the xylophone in the background if asked (Keys with bottles: virtual bottles through the computer's speaker); it learns the board's piano key by key, from its lowest key to its highest that a microphone names (`POST /v1/live/learn`), or one key on its own (one missed, or learned again), and forgets it; it records the script (Record: keys only, or keys with bottles, which the page sounds through the computer's speaker; `POST /v1/live/record`), on the steps whose keys are all on the board's piano, and downloads the recording at the end (`GET /v1/live/{practice_id}/recording`); out of the nav bar, linked from the Play page |
| `GET /v1/mic/keyboards/{device_id}` | What was learned of the piano the board `device_id`'s microphone hears: `{device_id, keys}`, each learned key by MIDI pitch (`measured`: its power against its neighbouring semitones', against what the octave below would add, its odd overtones against its even ones, and its share of the sound; `bar`: what it must now clear, half of that, between a floor and a typical piano's; `typical`: whether a typical piano's bar hears it too). Every practice heard on the Hub hears that piano by it |
| `POST /v1/mic/keyboards/{device_id}/forget` | Forget it (`{key}`: with `DUET_READ_ONLY=1`, the dialed rig's key, else `READ_ONLY`); `NOT_FOUND` if nothing was learned |
| `GET /v1/setup` | Setting up the system, a section each: a rig onto a new Wi-Fi, through its own open network (`SETUP_SSID`, opened after `JOIN_TIMEOUT_MS`, `duet.protocol`), with a QR code that joins it; and a rig's firmware updated, each board's command (`duet.studio.api.routes.setup`, as the rig guide gives them) |
| `GET /piano/{name}.mp3` | One of that page's piano recordings |

The rig's own HTTP API (`/api/info`, `/api/setlist`, `/api/stop`, `/api/estop`,
`/api/settings`) is the [device API](device-api.md).

Not built yet:

| Method & Path | Purpose |
|---|---|
| `POST /v1/audio/uploads` | Start a resumable upload |
| `GET /v1/transcriptions/{tid}/musicxml` · `/stems/{kind}` | Lead sheet and stems |
| `PATCH /v1/transcriptions/{tid}` | Save edits (FR-A6) as a new version |
| `GET /v1/transcriptions/{tid}/retuning?rig_id=` | Bottle retuning suggestions on their own (FR-A24; today they come with the arrangement) |
| `PATCH /v1/songs/{song_id}` | Rename (FR-B1) |
| `POST /v1/rigs/pair` · `GET /v1/rigs/{id}` | Rig pairing and status |
| `GET /v1/rigs/{id}/profile` · `PUT /v1/rigs/{id}/calibration` | A rig's instruments and calibration |
| `POST /v1/sessions/{id}/transport` | pause / seek / tempo / loop (FR-P3) |
| `GET /v1/users/me/progress` | Progress for the signed-in user (needs FR-I1) |

### 6.2 Real-time streams (WebSocket)

- `/v1/jobs/{job_id}/stream` — a background job's progress events, then the job when it
  ends. Composition events: `drafting`, `checking`, `revising:<round>`, `repairing`,
  `ready`. Transcription events: `connecting` (to the transcription service),
  `decoding`, `waiting`, `loading`, `listening`, `transcribing`, `ready`. *Built.*
- `/v1/live/{practice_id}/stream` — follow a practice: its conversation with the rig in
  order, from its start (to a page that comes late too): each message the Hub writes to
  the rig (`{"sent": {message, hub_us, at_ms}}`, heartbeats and clock pings included),
  each the rig answers (`{"reply": {message, at_ms}}`) and what its hardware does
  (`{"rig": {kind, ..., at_ms, done_ms}}`, as a simulated rig reports it; `done_ms`: when
  it did it, the rig's clock read on the Hub's); each key the pianist plays, as the Hub
  hears it (`{"heard": {pitch, at_ms, dur_ms}}`, `dur_ms` how long the
  virtual pianist holds it, null for a person; once, before the first, which board's microphone
  hears them, `{"listening": {board, device_id, link, heard_on, at_ms}}`, `heard_on` "rig",
  "hub", "hub-typical" or "basic-pitch"), and each of the pianist's notes graded as its
  window closes, and again if a key that came late changes its grade (`{"graded": {note,
  result}}`: `note` its index in the planned notes; on the beat in play along and follow, within a beat of its cue in wait);
  once, before the count-in, the song as
  the rig plays it (`{"planned": {start_ms, bar_ms, bars, beats_per_bar, parts, sections,
  notes, fit}}`: repaired for the rig and fitted onto the keys of the board that lights
  them, each planned note `at_ms` from bar 1 beat 1; `fit`, one `{part, octaves, folded,
  dropped, keys}` for each person's part that was moved onto the keys, none when every
  note was on them; [internals](internals.md#fitting-the-pianists-part-onto-the-keys)), then where
  the practice is in it (`{"timing": {at_ms, score_ms, rate}}`: from `at_ms` on the
  practice's clock, at `score_ms`, moving `rate` score time per clock time; 0 while the rig
  waits for the pianist, the follower's tempo in follow mode); the practice's state as it
  changes, and at the end the summary and the
  teacher's grade of each of the pianist's notes (`grades`); the page sends the keys it
  presses (`{"press": pitch, "at_ms": when}`: `at_ms` is when it was pressed, in the log's time from the practice's start, as the page maps its own clock onto it; heard no later than it arrives and no more than 1 s before), heard when the practice's input is `Browser`, and only from the latest stream to follow it; while it records the script (`POST /v1/live/record`), what the page does instead (`{"step"}`, `{"dark"}`, `{"bottle"}`, `{"done"}`, each stamped as it arrives); a page
  that leaves stops a practice it played the piano part of, or one that only listens,
  once no new stream has followed it for `STREAM_GRACE_S` (`duet.studio.api.followers`); with
  `?watch=true` it only watches (no key is heard, and leaving stops nothing: the system
  check's page); with `?from=N` its log starts at entry N (its state is sent as ever).
  *Built;* the Hub's play page uses it (its score: the song, a playhead
  and each note's grade; the system as a note goes through it, each part lit as it works
  and marked when late or faulted), while the rig's page polls `GET /v1/live/{practice_id}`.
  A practice plays on when its stream drops (a phone's network, a page put away a while):
  the play page opens the stream again from the entries it has not heard and plays on
  to the end, its on-screen keys then heard over the new stream (one the page plays waits
  `STREAM_GRACE_S` for it; an older stream going away later stops nothing); a practice the server no longer has (`{"error": {"code": "NOT_FOUND"}}`, a
  server that restarted) is said to be lost.

### 6.3 Errors

Errors use RFC 9457 problem details (`application/problem+json`), with stable codes;
`duet.errors.STATUS` gives each its HTTP status. *Built:*

| Status | Codes |
|---|---|
| 403 | `FIRMWARE_LAB_OFF` (this server does not build and run uploaded firmware code), `READ_ONLY` (this server keeps nothing sent to it: `DUET_READ_ONLY=1`) |
| 404 | `NOT_FOUND` |
| 409 | `PRACTICE_BUSY` |
| 429 | `FIRMWARE_LAB_BUSY` (the lab is building another upload: one at a time), `JOBS_BUSY` (8 background jobs of its lane, `duet.studio.jobs.Lane`, are queued or running) |
| 413 | `FILE_TOO_LARGE` (a MIDI file over 2 MB, audio over 64 MB, or any request over 65 MB, refused before it is read) |
| 422 | `SONG_INVALID`, `LINE_UP_INVALID`, `MIDI_INVALID`, `FILE_EMPTY`, `RIGHTS_NOT_CONFIRMED`, `COPYRIGHT_MATCH`, `AUDIO_INVALID`, `VARIATION_INVALID`, `PLAN_INVALID`, `SONG_UNPLAYABLE` (the rig or the pianist could not play the song: a part with no notes, a transcription with no notes to arrange, too many notes dropped to fit the rig, notes outside the keyboard profile's 88 keys, no plan), `SONG_TOO_LONG` (more notes, or longer, than a practice plays: 20,000 notes, 15 minutes), `RECORD_INVALID`, `LIVE_INVALID`, `FIRMWARE_FILES_INVALID` (not the core's files, or too many or too large) |
| 500 | `INTERNAL` |
| 502 | `COMPOSITION_FAILED`, `LLM_ERROR`, `TRANSCRIPTION_FAILED` (the transcription service did not answer with a transcription) |
| 503 | `COMPOSER_NOT_SET_UP` (no `CHATGPT_Midi_Converter` key here), `JOB_INTERRUPTED` (the server stopped while a background job ran: failed when it starts again), `TRANSCRIBER_UNAVAILABLE` (SheetSage2 is not installed here and no transcription service is named, or it cannot be reached) |
| 504 | `JOB_TIMEOUT` (a background job ran out of time: failed, and the processes it started killed) |

Not built yet: `RIG_OFFLINE`, `CALIBRATION_STALE`, `LLM_TIMEOUT` and `CONTENT_BLOCKED`.

---

## 7. Configuration Artifacts

### 7.1 Composition prompt pack

The prompts (`duet.songwriter.compose.prompts`) are built from the instrument profiles,
so they never go stale. The evaluation set (`evals/prompts.yaml`) and its results carry
a prompt-pack id, a hash of the exact prompts sent, so runs are compared only when they
should be. Prompts change only through the evaluation gate (§9.3). *Built.* Not built
yet: few-shot examples per style.

### 7.2 Instrument file (`duet-instrument/1`)

Instruments are data: YAML files in `src/duet/instruments/profiles/` (`bottles-v1`,
`bottles-virtual`, `glock-v1`, `piano-25`, `piano-88`). A file says what the instrument is (notes, as measured, and its
sound) and how it can be played: by a bot (`bot:`, a mechanism and its limits) and by a
human (`human:`, how the notes are shown). `duet calibrate` writes a calibrated copy.

The physical bottle rig and the virtual xylophone (the emulated rig the site plays) have
a file each. Songs name `bottles-v1`; `bottles-virtual` says it `stands_in_for:
bottles-v1` and plays the same songs at the most the firmware allows (2 m/s, 100 m/s²),
with next to no time for a strike. A piano needs no second file: its board
describes itself (its keys and LED strip) when it connects. A bottle rig may do so too:
songs are fitted to the speeds, strike times and bottle positions it gives
(docs/device-protocol.md), and to the profile's where it gives none. The
bench's firmware gives its speeds, and its bottles' places once it has found them.

```yaml
schema: duet-instrument/1
id: bottles-v1
name: Bottle xylophone
notes:
  - { name: C5, hz: 523.25 }
  - { name: D5, hz: 587.33 }
  # … 8 entries, from calibration
sound: { decay_ms: 1800 }
midi_program: 13  # General MIDI xylophone
bot:
  mechanism: carriage_striker
  positions: [1200, 3440, 5680, 7920, 10160, 12400, 14640, 16880]  # carriage steps
  kinematics: { steps_per_mm: 80, v_max_mm_s: 2000, a_max_mm_s2: 40000, settle_ms: 15, travel_steps: 18288 }
  striker: { pulse_us: [15000, 30000], recovery_ms: 60, latency_ms: 12, duty_limit: 0.2 }
```

Bot mechanisms today are `carriage_striker` (one striker on a moving carriage) and
`midi_out` (the rig sends notes to a digital piano or synth). Every new robotic
instrument is a new file, plus a mechanism if it is played a new way. The Songwriter,
the Orchestrator and the Conductor stay the same.

### 7.3 Environment variables

| Variable | What it sets |
|---|---|
| `CHATGPT_Midi_Converter` | The OpenAI API key: ChatGPT arranges MIDI files and recordings, and composes (FR-C3) |
| `DUET_COMPOSE_PER_HOUR` | Compositions an hour, at most (default 20); past it, composing is `LLM_ERROR`, saying so |
| `DUET_DB` | An SQLite file for the store; without it, data is kept in memory |
| `DUET_EXAMPLES` | A folder of songs added once to the Repertoire as featured (FR-B4); `make serve` sets `examples` |
| `DUET_PROTECTED_MELODIES` | A file of protected melodies for the copyright guard (FR-C5) |
| `DUET_RIG_LINK`, `DUET_RIG_PROFILE` | A rig this server plays on, which its pages offer, and its carriage instrument (`bottles-v1` if unset; `bottles-virtual` for an emulator started with `--carriage bottles-virtual`) |
| `DUET_RIG_PROGRAM`, `DUET_RIGS` | Without a link: the simulated rig as a program, started for each practice, and how many play at once at most (4 if unset) |
| `DUET_DEVICE_ORIGINS` | A regular expression for the origins of rigs' pages allowed to call the server (CORS); by default `.local` names and local-network addresses, on any port |
| `DUET_FIRMWARE_LAB` | `1` lets the server build and run uploaded firmware code (§9.6), in its sandbox: on a machine with bubblewrap and user namespaces, else the lab stays off |
| `DUET_READ_ONLY` | `1` makes the server read-only: every route that stores what it is sent (adding, importing, composing, arranging, variations, publishing, forking and deleting songs; transcriptions, lessons and their attempts; a user's performances) answers `READ_ONLY`, before it reads an upload; reading songs, trying a MIDI file, a recording (`POST /v1/transcriptions/try`) or a description (`POST /v1/compositions/try`), grading a record, practising and the system check (which keeps the server's own runs) stay open. In memory it still holds, for an hour at most, the result of a song tried in the background and the Microphone page's last recording, and the latest 20 practices that ended; and it stores what it learned of a dialed rig's keyboard (`POST /v1/live/learn`: numbers, not sound) until that is forgotten |
| `DUET_FIRMWARE` | The firmware sources the lab builds; by default the checkout's `firmware/` |
| `DUET_COMMIT` | The git commit the server runs, which the status bar and the system check show, if given. Otherwise an image's build reads it from the checkout's git metadata (`.git/HEAD` and its ref: the `Dockerfile`, `duet.studio.release`), and a server run from a checkout reads the checkout's; the `Dockerfile` also takes it as a build argument |
| `DUET_TRANSCRIBER_URL` | The transcription service that turns recordings into MIDI (§5.14.5), e.g. `http://duet-p8mykg-transcriber.flycast`; unset, SheetSage2 runs on this machine (the `sheetsage` extra). The command line reads it too |
| `DUET_IDLE_STOP_S` | The server stops itself after this many seconds with nothing to do (no request or WebSocket open, no job, no practice; the status bar's own polls of `GET /v1/deployed` and `POST /v1/live/board` do not count), so that a host which starts it on the next visit (Fly.io, `fly.toml`) runs it only while it is used |

---

## 8. Non-Functional Requirements

These are targets. What has been measured so far is in the last column.

| Area | Requirement | Measured |
|---|---|---|
| Real-time timing | Robot onset error ≤ ±10 ms p95; LED cue error ≤ ±15 ms p95; Hub→device command jitter ≤ 2 ms | Clock sync under 2 ms on localhost and at 2000 ppm drift; not yet on the rig |
| Listening latency | MIDI input→grade ≤ 20 ms; microphone input→grade ≤ 60 ms | Not yet |
| Composition latency | First progress in ≤ 3 s; checked 16-bar duet ready in ≤ 10 s p90; ≤ 25 s for 64 bars | Not yet |
| Composition quality | ≥ 98% of generated duets pass the checks after repair; ≥ 90% pass with no deterministic repair (by Phase 2) | The evaluation set measures it; not yet run against the live API |
| Transcription speed | ≤ 2× real time on CPU; first preview ≤ 10 s | SheetSage2 on 4 CPU cores: 40–60 s a recording of 20–60 s (most of it the model's decoding, whatever the length up to a 300 s window), 3.7 GB at its peak; its service on Fly adds its start, a few seconds |
| Transcription quality | Note-level F1 (onset, `mir_eval`): ≥ 0.90 on solo piano (MAESTRO), ≥ 0.85 on monophonic melody, ≥ 0.60 per stem on full mixes (Slakh2100); beat F-measure ≥ 0.90; key accuracy ≥ 85% | Not yet |
| Call and response | The robot answers within one beat | About 62 ms after the turn, in tests |
| Availability | Cloud 99.9%; the Hub plays songs fully offline; the rig plays its Setlist with no Hub | The Hub and the rig work offline (except composition) |
| Scale (Phase 4) | 10 000 rigs, 1 000 concurrent compositions, 100 concurrent remote duets | — |
| Security | TLS everywhere; device identity by per-device keys; signed firmware; least-privilege API tokens; secrets never stored on the ESP32 in plain text | Not built yet: the rig's Wi-Fi password is kept in NVS without encryption |
| Privacy | Audio is processed on the Hub by default; child data minimized; data export and deletion | Audio is processed on the Hub and deleted after the job |
| Cost | LLM cost per composed duet tracked; target ≤ $0.05 average through caching, a fast default model and partial-bar repair | Not tracked yet |
| Observability | Structured logs, traces across cloud→Hub→device (correlation id per session), metrics dashboards | Not built yet |

---

## 9. Testing & Quality

`make check` runs lint, every Python test (including the web app's browser tests
against the native device) and the native firmware tests. CI runs the same and builds
every board.

### 9.1 Digital twin
A simulated rig (`duet.rig_sim`: `rig` and `server`) runs the device messages against
the physics with the same safety rules and fault codes as the firmware. It runs offline
in tests, or on a real WebSocket (`duet device-sim`) with a deliberately offset clock.
Homing takes its real time from where the carriage stands, and a broken sensor
(`home_sensor=False`) ends in `HOMING_TIMEOUT`. It can be heard (`duet play --sim --audio`):
the bottles at their measured pitch, the solenoid's click, the stepper's whine, and the
piano. And watched (`--view`): an animated page shows the carriage, solenoid and home
sensor, the bottles ringing, the piano's LED strip, a scrubbable timeline and every
message the Hub sent, all from what the rig recorded, with the bottles and the piano
synthesised as they sound, MIDI-style. With `--firmware` the same messages, at the
moments they arrived, are replayed on the firmware's C++ core on simulated hardware; the
page draws the firmware's run, with the model's carriage as a faint outline, and lists
every difference. The firmware itself runs the full loop in QEMU and as a native process.
*Built.* Not
built yet: synthetic audio of a whole performance, and a web simulation that is a client
of the twin.

### 9.2 Hardware-in-the-loop
A bench rig with a contact microphone measures real onset timing against the plan on
every firmware or Conductor release. *Not built yet.*

### 9.3 Composition evaluation gate
A fixed set of prompts across styles and difficulties (`duet eval`). Metrics: pass
rate, first drafts that need no feedback or repair, feedback rounds and repairs, and
difficulty accuracy (target vs. scored). A prompt or model change ships only if it does
not regress against the baseline (`duet eval --baseline`).
*Partly built:* 30 cases, not yet run against the live API. Not built yet: 200 or more
prompts, musicality ratings (listeners or an LLM judge), and copyright similarity as a
metric.

### 9.4 Transcription benchmarks
Every model or pipeline change runs against fixed test sets: MAESTRO (piano), Slakh2100
(multi-instrument), MedleyDB (melody), plus an in-house set of phone recordings of
humming, kids' singing and noisy rooms, scored with `mir_eval`. A second check measures
end-to-end usefulness: the share of uploaded songs whose arrangement plays on the rig
with no manual edits. *Not built yet* (the tests use synthesized audio).

### 9.5 Conformance and contract tests
The conformance suite (`tests/conformance/`): Orchestrator Lite's plans equal Full's
(`test_orchestrator_lite.py`), Lite's MIDI importer equals the Songwriter's
(`test_midi_reader.py`), and the rig's Player and Instruments behave as the simulated
rig, with shared constants and the protocol version (`test_firmware.py`). Older song
files (`duetscore/2`, version 1) load by migration. The import rules between packages
are checked by `tests/test_architecture.py`. *Built.* Not built yet: tests of old
firmware against a new Hub.

### 9.6 Firmware lab
`duet firmware-test` and the server's firmware lab (`/v1/firmware-lab`, with
`DUET_FIRMWARE_LAB=1`) build changed firmware core files, run the core's unit tests and
fuzzer on them, and play a song on them, compared with the Hub's model of the rig and
with the firmware at another commit
([firmware README](../firmware/README.md#firmware-lab-try-your-own-firmware-code)).
Every build and program runs in a sandbox (`duet.rig_sim.sandbox`: bubblewrap, as a user
that is not the server's, with no network and nothing of the machine but the toolchain,
within limits of time, memory, processes, disk and output); one upload is built at a time,
and every background job has a time limit. *Built.*

### 9.7 System check
The server's system check (`/v1/system-check`, `duet.studio.system_check`) tries the
deployed system end to end on its own rig: each scenario plays the stored example song as
a practice (listen; wait with a pianist on time, early, late, and with a wrong note
first; follow a pianist who speeds up then slows down; a second practice refused; a stop
mid-song), with a scripted pianist whose keys go in as the play page's do, and compares
the rig's hardware reports with what the Hub planned and sent. As a scenario plays, the
job's progress stages say what each component is doing (`scenario · component=state ·
detail`), and each check settles the component it tests: the page draws the system with
them. `tests/test_system_check.py`
runs some of the same scenarios in CI. *Built.* Not built: a rig that disconnects
mid-song (the server's one rig is shared, so the check does not cut it off).

---

## 10. Phased Roadmap

Each phase leaves a working, demo-ready system. Each requirement's status is in §5.

| | Phase 0 | Phase 1 | Phase 2 | Phase 3 | Phase 4 |
|---|---|---|---|---|---|
| Theme | It plays | First duet | It listens | It responds | Ensemble |
| Composition | hand-written MIDI | LLM + repair | skill-targeted | real-time replies | multi-part ensembles |
| Audio → MIDI | — | hum + piano files | full songs, stems, editor | play-along, retune, live | public API, ensembles |
| Pianist | follows lights | follows lights | graded, wait/follow | conversation | anywhere, remote |
| Robot | fixed tempo | fixed tempo | tempo-following | expressive, improvising | many instruments |
| Platform | local CLI | accounts + library | progress + lessons | classrooms, sharing | community + SDK |
| Built | yes (not on hardware) | most; no accounts, pairing or piano route | most; no LED hit feedback, editor or GPU queue | call and response; no jam, play-along or live listening | instruments as data, ensembles on simulated rigs |

Planned and not in §5, none built yet: voice requests ("play something happy") through
speech-to-text on the Hub (Phase 3); live listening, which transcribes a song played into
the Hub microphone in real time so the robot joins in after a few bars (Phase 3); and in
Phase 4 a drum robot, polyphonic multi-striker bottles, an SDK and reference firmware for
makers (boards are already folders with their own features), a trio or quartet from one
prompt, remote duets between two rigs with network latency hidden through look-ahead and
turn-based structures, a community library with remixes, moderation, featured artists
and teachers and rating (publish, forks and featured are built), a live show mode
(audience votes on the next style, a projector view, multi-rig synchronized performance),
webhooks and audio → MIDI as a public API (the REST API exists, with no accounts), one
uploaded song arranged for every robot and human in the room, and the scale targets of §8.

Exit criteria, none yet measured on hardware:

- **Phase 0:** a 32-bar duet plays end to end; robot onset error ≤ ±20 ms p95; no missed
  strikes at 120 bpm eighth notes between adjacent bottles.
- **Phase 1:** ≥ 95% of evaluation prompts produce playable duets; 16-bar duet ready in
  ≤ 10 s p90; onset error ≤ ±10 ms p95; a non-technical person completes a duet with no
  help; a hummed 8-bar tune becomes a playable duet in under 30 s.
- **Phase 2:** score following stays locked on ≥ 95% of beginner performances;
  measurable improvement (accuracy +15%) over 5 sessions for test users; follow mode
  feels "natural" in user testing (≥ 4/5); ≥ 70% of uploaded pop songs give a
  recognisable, playable duet with no manual edits.
- **Phase 3:** the robot answers a phrase within one beat ≥ 99% of the time (in tests it
  does); users rate responses "musical" ≥ 4/5; a classroom runs 20 students through one
  rig in a lesson; the robot joins a live recording within 8 bars and stays in time.
- **Phase 4:** at least 3 instrument types supported by instrument files alone (three
  files exist); a remote duet across continents rated playable; a third-party robot
  integrated using only the SDK.

---

## 11. Risks & Mitigations

The risks whose mitigations are not requirements above:

| Risk | Mitigation |
|---|---|
| The carriage is too slow for interesting melodies | Composition is designed around the reachability matrix; parking moves; a multi-striker instrument (Phase 4) |
| Wi-Fi jitter at exhibitions | Absolute-time commands sent 500 ms ahead; USB serial fallback; device watchdog; plans in the Setlist play with no link at all |
| Bottle tuning drift | Calibration warnings; pitch-tolerant mapping (±50 cents); water-level hints |
| LLM cost and latency | Caching, fast default model, partial repair, streaming |
| Transcription errors on dense mixes | A model that hears the melody of a whole song (SheetSage2); quick preview plus editor; melody-first arrangement only needs one good line |
| Cost of transcription | A CPU machine started for each recording and stopped when idle (§5.14.5); hash cache; the Hub's own CPU with the `sheetsage` extra |

---

## 12. Glossary

The other terms are defined where they are used: the song, parts and performers (§4.1),
plans and plan files ([device API](device-api.md#plan-files)), the components
([components](design/components.md)), the reachability matrix (§5.3) and instrument
files (§7.2).

- **Hub** — the local machine that runs the back end next to the rig.
- **Rig** — one robot, LED guide, piano and ESP32.
- **Stem** — one separated instrument from a mixed recording (vocals, drums, bass, piano,
  guitar, other).
- **Transcription** — the notes, tempo and key recovered from audio.
- **Arranger** — the step that turns a transcription into a playable robot part and
  pianist part.
