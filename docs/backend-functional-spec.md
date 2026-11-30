# Duet — Back-End Functional Specification

**Status:** Draft v2.0 · 2026-11-29. Brought up to date with the code after the
refactoring into components.
**Scope:** Every non-UI software component behind Duet: the Songwriter (composition,
audio-to-MIDI transcription, MIDI import), the Repertoire, the Orchestrator (checks,
repair, plans), the Conductor and its link to the rig, the Player and Instruments on the
rig, the Listener, the Teacher, the Rig panel and the Studio API.
**Source:** xylophonebot.com ("Duet — human and robot duet · in progress") plus the
assumptions in §2.

The component names are defined in [components](design/components.md); how the code fits
together is in the [architecture](architecture.md). The wire format is the
[device protocol](device-protocol.md), and the rig's own page and HTTP API are the
[device API](device-api.md).

**How to read the requirements.** Each requirement keeps its ID (FR-S6 and so on); the
code cites them. Each one ends with its status:

- **Built.** The code does it, and tests cover it.
- **Partly built.** The code does part of it; the note says which part.
- **Not built yet.** It is still a requirement, but no code does it today.

Nothing here has been measured on the real rig yet. "Built" means it works in tests: on
the simulated rig, on the firmware running natively or in QEMU, and on synthesized audio.

---

## 0. Vision

> *Recorded music is cheap now. Live playing still counts.*

Duet works like this: someone types a request (or hands over a recording or a MIDI file),
the Songwriter writes a two-part song, a robot plays one part on eight glass bottles, and
a beginner plays the other part on a piano by following lights.

The bold version is a **musical partner, not a playback device**. The back end should
grow into a system that:

1. **Composes for the instruments it actually has.** It knows how far the carriage must
   travel, how long a bottle rings, and how good this pianist is. It never writes a note
   that can't be played.
2. **Listens.** It follows the human, waits when they hesitate, speeds up when they're
   confident, and answers a phrase with a phrase.
3. **Teaches without sheet music.** Each session makes the pianist a little better. The
   system knows what they've learned and writes the next piece to stretch them.
4. **Scales from one bench to an ensemble.** Any robotic instrument (bottles today; a
   glockenspiel, a digital piano played over MIDI, drums or a second robot later) plugs
   in through an instrument file. Duets become trios, and people in two different cities
   can play together.
5. **Turns any sound into a duet.** Drop in a song file, a voice memo of someone humming,
   a video of a school concert, or a recording of a bird. Duet separates it into
   instruments, writes them down as MIDI, works out the tempo, key and chords, and
   arranges a version the robot and *this* pianist can play together. Later it can even
   play along with the original recording, with the robot taking the melody and the
   pianist taking the bass.
6. **Rewrites its own instrument.** Given a song, Duet tells you how to retune the
   bottles ("retune bottle 3 to F#5: add water") so the robot can play it more
   faithfully. The robot adapts to the music, not only the music to the robot.

All of this rests on one idea: a **constraint-aware song model** (the *Song*, song JSON
`duet-song/3`). It sits between every input (an LLM, an audio file, a MIDI file, a live
player) and the hardware. Each input becomes a Song. The Orchestrator checks it against
physics and pedagogy, repairs what fails, and plans it: each instrument's timeline as
protocol commands, the **plan**. The Conductor then performs the plan live with the human,
or the plan is saved as a **plan file** and kept in the rig's **Setlist**.

```
 text request ──► Songwriter: compose ───┐
 audio / video file ─► Songwriter: audio ┤
 hummed melody ──► Songwriter: audio ────┼──► Song ─► Orchestrator: check / repair / plan
 MIDI file ──► Songwriter: midi_io ──────┤              │
 pianist's phrase ─► Songwriter: respond ┘              ├─► plan ─► Conductor ─► Player
                                                        └─► plan file ─► Setlist ─► Player
```

---

## 1. Current State

| Component | Status | Notes |
|---|---|---|
| Robot mechanics | Done (on the site) | 8 tuned bottles, NEMA 17 + timing belt carriage, push-pull solenoid striker (JF-1039B), inductive homing sensor (LJ12A3), ESP32 |
| Player and Instruments (firmware) | Built; not yet run on hardware | Stepper motion, solenoid, LED strip and MIDI out from timed commands, with the safety rules. Every board builds in CI; the firmware runs the full loop in QEMU and as a native process |
| LED guide | Built (planning and firmware) | 144 LED/m addressable RGB strip, about 2 LEDs per semitone, on the same ESP32 |
| Song model and MIDI | Built | One format for everything (`duet.music.song`); MIDI import and export (`duet.songwriter.midi_io`) |
| Orchestrator Full | Built | Casting, checks, repair, timelines, plans (`duet.orchestrator`) |
| Orchestrator Lite | Built (optional firmware module) | Plans a two-part MIDI file on the rig; the conformance suite holds it equal to Full |
| Setlist | Built | 8 plan slots in flash; plays with no Hub |
| Songwriter: LLM | Built | A typed request becomes a checked song, through Claude |
| Songwriter: audio | Built | Melody route; full-mix route as optional extras (Demucs, Basic Pitch) |
| Conductor | Built | Play, wait and follow modes; call and response; ensembles on several rigs |
| Listener | Built; no real keyboard or microphone tested | MIDI keys, microphone with robot self-filtering |
| Teacher | Built | Grading, skill model, lesson paths |
| Repertoire | Built | Songs with versions, forks and keyword search, in memory or SQLite |
| Rig panel | Built | The rig's own web page and device API |
| Studio API | Built | The `duet` command line and the REST API |
| Accounts, rigs, cloud services | Not built yet | §5.12, §5.13 |

Pipeline: **ask → write → plan → perform → grade.**

---

## 2. Assumptions

These are decided rather than left open. Each one can be changed later through
configuration.

| # | Assumption |
|---|---|
| A1 | The bottles form one diatonic octave (C5 to C6, 8 notes) by default. The real pitch of each bottle is measured during calibration and stored in the instrument file (§7.2). |
| A2 | The robot is monophonic: one striker, so one note at a time. |
| A3 | A **Duet Hub** runs the back end: a laptop or a Raspberry Pi 5 class machine on the same LAN as the ESP32. It runs the Studio (CLI and REST API), the Repertoire, the Songwriter, Orchestrator Full, the Conductor, the Listener and the Teacher. The only cloud service used today is the Claude API, for composition. Real-time timing never depends on the internet. The rig also works with no Hub: it plays the plans in its Setlist. |
| A4 | ESP32 ↔ Hub uses WebSocket over Wi-Fi as the primary link, with USB serial as a fallback and for bench work (protocol 6). The ESP32 is a timed executor, not a decision maker. |
| A5 | The piano is any acoustic or digital piano. Digital pianos give MIDI over USB (BLE not built yet). Acoustic pianos are heard through a microphone with pitch detection. A digital piano can also be played by a bot, over the rig's MIDI out. |
| A6 | The LLM is a hosted frontier model (the Claude family), set by `DUET_MODEL`. Not built yet: a fast model for interactive composition and a stronger one for hard or long pieces. |
| A7 | Target users are beginners, families, classrooms, makers and live audiences (exhibitions and demos). |
| A8 | The first deployment is one rig. Multi-rig and multi-user features come later (Phase 4); one Conductor can already play an ensemble on several rigs. |
| A9 | Transcription runs on the Hub today: the melody route always, the full-mix route when its optional libraries are installed. Not built yet: cloud GPU workers for separation and polyphonic transcription. |
| A10 | Users upload only audio they have the right to use. Duet keeps the transcription (notes, tempo, key) and the songs made from it, not the original audio: the server deletes the upload when the job ends. Download from streaming sites is not supported (§5.14 FR-A12). |
| A11 | Open-source libraries are used where their licence allows commercial use. Libraries or model weights with non-commercial or copyleft licences are kept out of the shipped product unless the licence is cleared (§5.14.4). |

---

## 3. System Architecture

The system is a band of components, each with one job and a contract
([components](design/components.md)).

```
                        ┌──────────────── CLOUD (optional) ─────────────────┐
                        │ Claude API (composition)                          │
                        └──────────────▲────────────────────────────────────┘
                                       │ HTTPS
   Phone / web app ───► ┌──────────────┴──── DUET HUB (LAN) ───────────────────────┐
                        │ Studio API (duet CLI · REST API · jobs)                  │
                        │   Songwriter ─► Repertoire (SQLite) ─► Orchestrator Full │
                        │   Conductor (+ link: gateway, clock sync) ◄─ Listener    │
                        │   Teacher (grading · skill model · lessons)              │
                        └──────────────┬───────────────────────────────────────────┘
                                       │ protocol 6: timed commands, acks, faults
  Browser on the LAN ─► ┌──────────────┴──── RIG (ESP32) ──────────────────────────┐
                        │ Rig panel (page + device API) · Orchestrator Lite (opt.) │
                        │ Setlist (flash) · Player · Instruments                   │
                        │ stepper + carriage · solenoid · home sensor · LED strip  │
                        └──────────────────────────────────────────────────────────┘
```

### 3.1 Components

| Component | Where | Responsibility | Code | Status |
|---|---|---|---|---|
| Songwriter | Hub | Every way of getting a song: a text request through the LLM, a recording, a MIDI file, a variation, a quick answer for call and response; the copyright guard; the evaluation set | `duet.songwriter` | Built |
| Repertoire | Hub | Saved songs, versions, forks, featured examples, search | `duet.repertoire` | Built |
| Orchestrator Full | Hub | Cast the parts, check and repair each for its instrument, write each instrument's timeline as a plan | `duet.orchestrator` | Built |
| Orchestrator Lite | Rig (optional) | Plan a two-part MIDI file on the rig, with no server | `duet_plan`, `duet_midi`, `duet_orchestrator_lite` | Built |
| Setlist | Rig | Keep the plans the rig can play now (8 slots) | `duet_setlist.hpp`, `flash_setlist.h` | Built |
| Conductor | Hub | Run a plan in real time: prepare, count in, send ahead, wait for or follow the pianist, call and response, several rigs | `duet.conductor` | Built |
| Conductor link | Hub | Protocol to the ESP32, clock sync, acknowledgements, heartbeats | `duet.conductor.link` | Built |
| Player | Rig | Play a plan on the rig's clock: streamed from the Conductor, or from the Setlist | `duet_player` | Built |
| Instruments | Rig | Run timed actions; device-side safety | `duet_instruments` (the scheduler), `duet_carriage_striker`, `duet_led_strip.hpp`, `duet_midi_out.hpp` (descriptions: `duet.instruments`) | Built |
| Listener | Hub | Piano input (MIDI, microphone), robot self-filtering | `duet.listener` | Built |
| Teacher | Hub | Grading, skill model, difficulty targeting, lesson paths | `duet.teacher` | Built |
| Rig panel | Rig | The rig's page and device API: play, stop, load plans, Wi-Fi and server settings | `duet_panel`, `firmware/web/` | Built |
| Studio API | Hub | The REST API, the command line, background jobs | `duet.studio` | Built |
| Calibration | Hub | Measure pitch, decay, latency and strike positions from a recording | `duet.instruments.calibration` | Partly built (§5.11) |
| Simulated rig | Hub (tests) | A simulated Player and Instruments (carriage, striker, home sensor), and their sound | `duet.rig_sim` | Built |

Services from the first version of this spec that are **not built yet**: an Identity
service (users, households, classrooms, rig pairing), a Session service, a Telemetry and
analytics service, a Hub Agent (pairing, sync, updates), a cloud API gateway and cloud
GPU transcription workers.

**One set of planning rules, two profiles.** Orchestrator Full (Python, on the Hub) and
Orchestrator Lite (C++, on the rig) are separate implementations. Lite is a strict
subset of Full: for any input within Lite's limits (two parts, bot and pianist, on the
built-in instruments, from a MIDI file), both give the same plan. The conformance suite
(`tests/conformance/`) checks this, and checks that the rig's Player and Instruments
behave as the Hub's simulated rig. A shared C++ kernel was tried and decided against for
now ([components](design/components.md), step E2).

---

## 4. Core Data Model

### 4.1 Song (song JSON, `duet-song/3`)

The LLM never writes raw MIDI bytes, and it never writes a Song directly. It writes a
smaller, strict **draft** JSON under a structured-output schema
(`duet.songwriter.compose.draft`), and code turns the draft into a Song. MIDI and plans
are made from the Song.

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
  id, §7.2) and a `performer` (`bot` or `human`). Code asks a part's performer what it
  can play; it never asks whether a part is "the robot".
- Pitches are stored as MIDI numbers and written as names (`"E5"`), so JSON stays
  readable. They are resolved against the instrument.
- `turns` makes call-and-response explicit.
- Optional pedagogy fields (`finger`, `hint`) support beginner guidance; `confidence`
  (0–1) carries a transcription's confidence per note.
- Songs are immutable. Every change makes a new song.
- Older files load by migration: `duetscore/2` has the same shape under its old name;
  version 1 (`duetscore/1`, exactly "robot" and "pianist" with `instrument_profile`)
  becomes two parts, a bot and a human.
- The Orchestrator adds the derived data: absolute times, carriage positions, LED indices
  and the protocol commands of the plan. Feasibility is reported as a list of problems,
  not as scores per event.
- Not built yet: section repeats (`repeat` must be 1; a song writes its bars out).

### 4.2 Main entities

What the store keeps today (`duet.repertoire.storage.Store`: SQLite, in memory or in a file;
an entry is identified by its kind and its id):

| Entity (store kind) | Key fields | Status |
|---|---|---|
| Song (`song`) | id, Song, source (json, midi, composition, transcription, variation, repair, fork, example), version line (root, parent, version), forked_from, visibility, own_work, provenance (prompt, explanation, rounds, repairs, warnings) | Built |
| Transcription (`transcription`) | id, filename, notes (pitch, start, end, velocity, confidence, track), tempo, key, duration, model, route, warnings | Built |
| Skill model (`skills`) | user id, per-feature mastery estimates | Built |
| Lesson (`lesson`) | id, title, user, steps (title, difficulty, tempo factor, song id, passed) | Built |
| Job (`job`) | id, type, state, progress events, result or error | Built |
| Instrument | id, notes (name, measured Hz), sound, bot section (mechanism, positions, kinematics, striker), human section (guide), calibration (version, date, source) | Built, as YAML files (§7.2), not in the store |
| Performance record | `duet-record/1` JSON: title, mode, expected pianist notes, played notes, commands sent, time waited, final tempo rate | Built, as a file or a request body; not kept in the store |

Not built yet: `User` (display name, role, locale, consent flags for minors), `Rig`
(owner, devices, instruments, calibration version, status), `Device` (firmware version,
last seen, health), `Session`, `AudioAsset` (kept audio with rights confirmation),
transcription stems and MusicXML, and a stored `Performance` with a recording.

---

## 5. Functional Requirements by Component

### 5.1 Songwriter: composition

Code: `duet.songwriter.compose` (`service`, `claude`, `draft`, `prompts`). CLI:
`duet compose`. API: `POST /v1/compositions`.

**FR-C1 Request intake.** Accept free text plus optional structured hints: style, mood,
length, tempo, piano difficulty (1–5), who leads, and a seed song name. Detect the
language and keep the original prompt.
*Partly built:* `CompositionRequest` takes `prompt`, `difficulty` (1–5), `bars` (1–64),
`lead` (`bot` or `human`), `pianist_range`, `tempo_bpm`, `time_signature` and `focus`
(what the pianist should practise). The prompt is kept in `meta.prompt`. Not built yet:
separate style and mood fields (they go in the prompt), length in seconds, a seed song,
language detection.

**FR-C2 Context assembly.** Each LLM call gets:
- the draft schema;
- the **instrument capabilities sheet** for the rig: the bottle pitches, monophony, the
  reachability table (minimum time between two bottles, §5.3) and the decay time;
- the pianist profile: allowed range, target difficulty, what to focus on (from §5.8);
- style guides and safety rules.

*Partly built:* the prompts are built from the instrument profiles
(`duet.songwriter.compose.prompts`), with the reachability table and the decay time; the
request carries the pianist's range, level and focus. Not built yet: style guides and
safety rules.

**FR-C3 Generation.** Call the LLM with a structured-output schema. Defaults: fast model
for under 32 bars; stronger model for long pieces, complex styles, or a second repair
pass. Stream progress so the UI can show "composing".
*Partly built:* `ClaudeComposer` uses structured outputs, streaming (so long answers do
not time out) and server-side fallbacks to another model. Progress events go to the job
stream (§6.2). Not built yet: choosing a fast or a strong model per request; streaming
partial drafts.

**FR-C4 Validate–repair loop.** Run the Orchestrator's checks (§5.2). If it reports
problems, send them back to the LLM as a structured list ("bar 6 beat 2: robot needs
0.41 s to reach G5 but has 0.25 s") and ask for a fix. At most 3 rounds. If problems
remain, apply deterministic repair (§5.2 FR-S4). Record the whole repair log in the
song's provenance.
*Built* (`MAX_FEEDBACK_ROUNDS = 3`; rounds, repairs and warnings are kept with the
song). Not built yet: asking for a fix of only the affected bars (the model answers with
the whole draft).

**FR-C5 Copyright guard.** For named copyrighted songs, write an original piece "in the
style of" rather than reproducing the melody, unless the work is in the public domain.
Keep a public-domain melody list and a similarity check against it.
*Built* (`duet.songwriter.copyright`): melodies are compared by their intervals, so a
transposed copy is found. Public-domain melodies ship with Duet; protected ones come
from a file the operator supplies (`DUET_PROTECTED_MELODIES`). The composer gets a
protected match as a problem to fix, and a song that still copies one is refused.

**FR-C6 Content safety.** Moderate titles, annotations and lyrics-like text. Settings for
minors are stricter. *Not built yet.*

**FR-C7 Explanations.** Optionally write a short plain-language note ("The robot sings
the melody; you play the bass notes on every first beat"). *Built:* the draft carries an
explanation, kept with the song.

**FR-C8 Variations.** Support "easier", "harder", "slower", "make the robot lead", "add a
section" and "same song in a minor key" as edits to an existing song. Each edit makes a
new version and asks the model for an edit rather than regenerating everything.
*Built* (`duet.songwriter.variations`, `duet vary`,
`POST /v1/songs/{song_id}/variations`): `slower`, `faster`, `easier` and `swap` are done
in code; anything else goes to the composer with the current duet to edit
(`revise`). Each result is a new version.

**FR-C9 Determinism and caching.** Cache by (normalized prompt, profile hash, difficulty,
model). A "Surprise me" flag skips the cache. *Not built yet.*

### 5.2 Orchestrator: check, repair, plan

Code: `duet.orchestrator` (`performers`, `feasibility`, `difficulty`, `repair`,
`timelines`, `plan`, `planfile`, `midi_bot`, `ensemble`). Song and MIDI formats:
`duet.music.song`, `duet.songwriter.midi_io`. CLI: `duet check`, `duet repair`,
`duet convert`, `duet plan`. Each performer owns the rule for what it can play: a bot's
rule comes from its mechanism, a human's from the difficulty levels.

**FR-S1 Schema validation** with exact error paths. *Built* (pydantic; the API answers
`SONG_INVALID` with the error).

**FR-S2 Musical validation:** time signatures make sense, bars are complete, no
zero-length notes, sections and turns are consistent.
*Partly built:* supported time signatures, every beat inside its bar, durations above
zero, parts named by events and turns exist, sections and turns inside the song's bars.
Not built yet: a check that bars are complete.

**FR-S3 Physical feasibility (robot):**
- Every robot pitch must map to a bottle (±50 cents tolerance after calibration;
  otherwise transpose or substitute).
- No overlapping robot notes (monophonic).
- For consecutive robot notes *i → j*: `onset_j − onset_i ≥ travel_time(pos_i, pos_j) +
  strike_cycle + safety_margin`, using the trapezoidal motion model in §5.3.
- A repeated note on the same bottle needs at least `solenoid_recovery` time between
  strikes (default 60 ms, calibrated).
- The solenoid stays under its duty limit (FR-R6).

*Built* (`feasibility.check_robot`; problem codes `NOT_ON_BOTTLE`, `SIMULTANEOUS`,
`TOO_FAST`, `DUTY_CYCLE`). A MIDI bot (`midi_bot`) has its own rule: every note in the
instrument's range, and no more notes at once than its polyphony.

**FR-S4 Deterministic repair, in order:** (1) octave-fold an unplayable pitch onto a
bottle (or the nearest bottle); (2) keep only the highest of notes that start together;
(3) push a note that is slightly too fast (at most half a beat) later to the next grid
point, otherwise drop it; (4) drop notes that break the solenoid duty limit; (5) if more
than 20% of the notes were dropped, lower the tempo globally (never below 40 bpm) and
start again. Every change is logged and can be shown to the user.
*Built* (`duet.orchestrator.repair`; `duet repair`, `POST /v1/songs/{song_id}/repair`).

**FR-S5 Pedagogical feasibility (pianist):** range limits, maximum interval jump,
maximum notes per second, polyphony, and rhythm vocabulary allowed at this difficulty
(for example, no offbeats at level 1). Score difficulty 1–5 transparently.
*Built* (`duet.orchestrator.difficulty`): each level has plain rules (notes per second,
largest jump, notes at once, offbeats, black keys). A part's difficulty is the lowest
level whose rules it meets, so the score is easy to explain ("level 3 because it has a
6-note jump"). Not built yet: polyphony per hand and hand independence.

**FR-S6 Compile to:**
- **MIDI Type 1**: track 0 holds tempo, time signature and markers for sections and
  turns; then one track per part, named after it, on its own channel, with its
  instrument's General MIDI program. *Built.*
- **Plan**: every part's timed protocol commands, count-in included (`build_plan`,
  `Plan` in `duet.orchestrator.plan`). A bot on the carriage gets `move_at` and
  `strike_at`; a MIDI bot gets `note_at`; a human part gets `led_frame_at` light cues.
  *Built.*
- **Plan file**: the plan saved for the rig's Setlist, JSON Lines: a title line, then one
  timed command per line, times from the plan's start (`plan_file`, `PlanFile` in
  `duet.orchestrator.planfile`; `duet plan`, `POST /v1/songs/{song_id}/plan`). *Built.*
- **Simulation bundle**: for a web simulation, with audio samples and the plan. *Not
  built yet.*

**FR-S7 MIDI import.** Accept user MIDI files. Classify tracks automatically (melody vs.
accompaniment), suggest the split between robot and piano, then run the same checks and
repair.
*Built* (`read_midi`; `duet repair`, `duet convert`, `POST /v1/songs/import`): tracks
named after the parts are used as they are; otherwise the track with the highest average
pitch goes to the bot, and a single track is split by its top notes. A multi-track file
can also be cast to an ensemble (`duet ensemble`, Phase 4).

### 5.3 Robot timing (Orchestrator, Conductor, Player)

**FR-R1 Kinematic model.** Configurable parameters, measured during calibration, in the
instrument file (`bottles-v1.yaml`; physics in `duet.instruments.kinematics`):

| Parameter | Default |
|---|---|
| Steps per mm | 80 (GT2 belt, 20T pulley, 1/16 microstepping) |
| Bottle positions | in steps from home (placeholders until measured) |
| Travel | 0 … 48 000 steps |
| v_max | 500 mm/s |
| a_max | 5 000 mm/s² |
| Strike pulse width | 15–30 ms, mapped from velocity |
| Strike-to-sound latency | 12 ms (measured by calibration) |
| Solenoid recovery | 60 ms |
| Settle time after move | 15 ms |

With these defaults, adjacent bottles (80 mm apart) need about 0.31 s between strikes and
the full span (560 mm) about 1.27 s. The **reachability matrix** (8×8 minimum
intervals) goes into the LLM prompt and is served at
`GET /v1/profiles/{profile_id}/reachability`. *Built.*

**FR-R2 Motion planning.** For each strike, move just in time: depart as late as the
trapezoidal profile allows, so the carriage waits at the previous bottle while it rings.
Also support a "lookahead parking" mode for dense passages, where the carriage moves to a
midpoint during long rests.
*Partly built:* just-in-time moves are built. Not built yet: lookahead parking.

**FR-R3 Timing.** Strikes are sent as absolute timestamps on the shared clock (§5.10),
pre-compensated by `strike_to_sound_latency`, ahead of time. Target: perceived onset
within **±10 ms** of the plan (p95).
*Built:* the Conductor sends 500 ms ahead (150 ms in follow mode), after a 300 ms start
buffer. Not yet measured on the real rig.

**FR-R4 Dynamics.** Map velocity 1–127 to pulse width using a per-bottle curve, so every
bottle sounds equally loud at the same velocity.
*Partly built:* velocity maps to 15–30 ms with one curve for all bottles. Not built yet:
per-bottle curves.

**FR-R5 Homing and recovery.** Home on power-up, at session start, and after any fault.
If position confidence drops (missed steps detected through stall-guard or because home
does not match the expected count), stop, re-home and resume at the next bar line.
*Partly built:* the Conductor homes every carriage before each performance and waits
for the `homed` telemetry; a stored plan always homes first. A watchdog fault un-homes
the carriage. Missed steps are detected: homing finds the sensor further from the count than
`lost_steps_tolerance` (`LOST_STEPS`, recounted), or the sensor sees the carriage where its
count is far from home (`STALL`, which un-homes it). Not built yet: homing on power-up,
stall-guard, and resuming at the next bar line.

**FR-R6 Safety.** Soft travel limits; solenoid duty-cycle limit (no more than 20% over
any 10 s window) with thermal estimation; an emergency stop from the UI or a physical
button cuts motion and solenoid power.
*Partly built:* soft limits, the duty limit (checked by the Orchestrator and enforced by
the device) and the emergency stop (the rig's button, `POST /api/estop`, the `estop`
message) are built. Not built yet: thermal estimation.

### 5.4 Light guide (Orchestrator timelines, Instruments)

Code: `led_plan` and `led_span` in `duet.orchestrator.timelines`; the guide in
`piano-88.yaml`.

**FR-L1 Key mapping.** Map each MIDI pitch to a range of LEDs (about 2 LEDs per semitone
at 144/m, 23.5 mm per white key). Calibrate per piano: the user taps the lowest and
highest keys, and a fine-offset wizard lines up the light with each key.
*Partly built:* the mapping is built, from the strip's `leds_per_m`, `white_key_mm` and
`first_led_mm` in the instrument file. Not built yet: the tap and offset wizard.

**FR-L2 Cue language (colors configurable and color-blind safe):**

| Cue | Default | Status |
|---|---|---|
| Next key (pre-cue) | dim white, `lead_time` before the onset (1 beat) | Built (not adaptive) |
| Play now | bright, at the onset | Built |
| Hold | stays lit for the duration, fading toward the end | Partly built: stays lit, no fade |
| Count-in | the whole strip flashes on each beat | Built |
| Your turn (call and response) | the whole strip glows soft blue | Built |
| Correct hit (Phase 2+) | short green flash | Not built yet |
| Wrong key (Phase 2+) | amber on the pressed key, the correct key pulses | Not built yet |
| Robot's turn | slow "breathing" pattern over the robot's note range | Not built yet |
| Left / right hand | two hues | Not built yet |

Not built yet: configurable and color-blind-safe colors (they are constants).

**FR-L3 Look-ahead depth.** Show 1–3 upcoming notes at decreasing brightness, depending on
difficulty level. *Partly built:* one pre-cue per note. Not built yet: deeper look-ahead.

**FR-L4 Count-in.** Run a full-strip count-in in time with the tempo before the first
note. *Built* (one bar).

**FR-L5 Power budget.** Limit brightness and the number of lit LEDs to the 5 V supply
rating (current estimate per frame).
*Partly built:* the firmware applies a global brightness limit (`LED_BRIGHTNESS` in
`firmware/src/rig.h`). Not built yet: a current estimate per frame.

### 5.5 Conductor

Code: `duet.conductor` (`perform`, `follow`, `session`, `live`). CLI: `duet play`,
`duet jam`, `duet ensemble`. API: `/v1/live`.

**FR-P1 State machine:**
`IDLE → PREPARING (home, sync, plan) → COUNT_IN → PLAYING ⇄ WAITING → ENDING → REVIEW`.
*Partly built:* these states are built. A device fault (a homing timeout, the watchdog,
an error ack, a lost link) raises `DeviceFault` from the link and ends the performance;
there is no `FAULT` state. Not built yet: `PAUSED`.

**FR-P2 Playback modes:**

| Mode | Behavior | Phase | Status |
|---|---|---|---|
| **Fixed tempo** (`play`) | The robot keeps time; the lights lead the pianist | 1 | Built |
| **Practice loop** | Loop selected bars, optionally slower | 1 | Not built yet |
| **Wait mode** (`wait`) | The system pauses at each pianist note until the right key is played | 2 | Built |
| **Follow mode** (`follow`) | Tempo follows the pianist (score following, §5.6) within limits | 2 | Built |
| **Call & response** | Turns; the robot answers what the pianist actually played | 3 | Built (`duet jam`) |
| **Jam** | Real-time co-improvisation within a key and groove | 3 | Not built yet |
| **Ensemble** | One stream for several rigs, each message to its own rig | 4 | Built (simulated rigs) |

Play, wait and follow can be started from the command line (`duet play --wait`,
`--follow`) or from the rig's page through the server (`POST /v1/live`).

**FR-P3 Transport control:** play, pause, resume, stop, seek to a bar, change tempo
(±50%), loop A–B, and mute either part (robot-only demo, piano-only practice).
*Partly built:* play, stop (Ctrl-C, `POST /v1/live/{practice_id}/stop`, the rig's
`POST /api/stop`), and one part alone (`duet play --only robot` or `--only pianist`).
The tempo can be changed before playing (`duet vary ... slower` or `faster`). Not built
yet: pause, resume, seek, a tempo change while playing, and loop A–B.

**FR-P4 Event log.** Record every planned event alongside its actual outcome (sent,
acknowledged, sounded, pianist hit time and pitch) for review and analytics.
*Partly built:* the performance record (`duet-record/1`, `duet.record`) keeps the
pianist's planned and played notes, the commands sent, the time waited and the final
tempo rate (`duet play --record FILE`). The simulated rig checks every strike. Not built
yet: a log of every command with its acknowledgement and when it sounded.

**FR-P5 Degraded operation.** If the LED device fails, continue with robot-only plus
on-screen keys. If the robot faults, the Hub plays its part as audio through a speaker so
the session continues ("the show goes on"). *Not built yet.*

### 5.6 Listener — Phase 2+

Code: `duet.listener` (`listening`, `mic`); grading in `duet.teacher.grading`.

**FR-H1 Inputs:** USB/BLE MIDI from digital pianos (preferred; latency under 5 ms), or a
microphone with pitch and onset detection (target: under 40 ms, ≥95% note accuracy for
one-hand beginner material).
*Partly built:* MIDI keys (`MidiKeys`, `--midi-in`) and the microphone (`MicKeys`,
`--mic`, one pianist note at a time) are built. Not built yet: BLE MIDI, and measuring
the latency and accuracy targets with a real keyboard and microphone.

**FR-H2 Robot self-filtering.** With a microphone, ignore the bottles: the Conductor
knows exactly when and which bottle sounds, and the instrument knows each bottle's
partials. *Built* (onset attribution and spectral masking; tested on synthesized
piano and glass).

**FR-H3 Score following.** Online alignment of pianist input against the expected part.
It reports position, local tempo and confidence 20 times per second.
*Partly built:* a sequential follower (`duet.conductor.follow`) re-anchors at every
matched note and keeps a smoothed tempo estimate. Not built yet: online DTW or an HMM,
and reports of confidence 20 times per second.

**FR-H4 Hit grading.** Each expected note is graded `hit / early / late / wrong / missed`,
with millisecond offset; notes nobody expected are counted as extras. *Built.*

**FR-H5 Tempo coupling.** In follow mode, the Conductor smooths tempo (limited rate of
change). The robot's next strikes are re-timed, within kinematic limits, when the tempo
shifts. *Built:* speed-ups are capped by the robot's slack.

**FR-H6 Phrase capture.** In call and response, capture the pianist's phrase and hand it
to the answer writer (§5.7). *Built.*

### 5.7 Call and response (Songwriter `respond`, Conductor `session`) — Phase 3

**FR-G1 Fast local reply.** A local answer writer (rule-based) answers a captured phrase
within one beat: echo, transpose, invert, or rhythmic variation, constrained to the
bottles. *Built* (`duet.songwriter.respond`; answers about 62 ms after the turn in
tests).

**FR-G2 LLM-enhanced reply.** When the turn structure allows at least 2 bars of
look-ahead, ask the LLM for a richer answer; use it if it arrives in time, otherwise fall
back to FR-G1. *Not built yet.*

**FR-G3 Style memory.** Keep motifs from the session so the robot can develop the
pianist's ideas over the piece. *Built:* a phrase memory lets the robot bring back the
pianist's first idea later.

### 5.8 Teacher — Phase 2+

Code: `duet.teacher` (`grading`, `pedagogy`, `learning`). CLI: `duet grade`,
`duet teach`. API: `/v1/performances`, `/v1/users/{user}/...`, `/v1/lessons/...`.

**FR-E1 Skill model.** Bayesian estimates per skill (black keys, offbeats, jumps, chords,
fast passages, ...), updated from graded performances. *Built:* each feature keeps a
Beta estimate; the pianist's level is the highest level whose new features they have
mastered (`GET /v1/users/{user}/skills`).

**FR-E2 Targeted composition.** Give the Songwriter "target zone" constraints: mostly
familiar material and some new challenge. *Built:* the skill model picks the next level
and what to focus on (`POST /v1/users/{user}/compositions`).

**FR-E3 Paths.** Curated and generated lesson paths ("First five notes", "Waltz time",
"Both hands"). Each step is a duet with completion rules (for example ≥90% hits).
*Partly built:* generated paths from a recording ("Teach me this song", FR-A26); a step
passes at 90% right or better (`POST /v1/lessons/{lesson_id}/steps/{n}/attempts`). Not
built yet: curated paths, and a tempo condition on passing.

**FR-E4 Feedback.** After the performance: a summary, the hardest bars, a "try this bar
slower" suggestion, a streak, and a recording.
*Partly built:* accuracy, the result per note, the hardest bars and feedback in plain
words (`duet grade`, `POST /v1/performances`). Not built yet: streaks and recordings.

**FR-E5 Teacher / classroom.** A teacher assigns paths, sees student progress, and runs a
rig in "kiosk" mode for many players. *Not built yet.*

### 5.9 Repertoire

Code: `duet.repertoire` (`storage`, `songs`). API: `/v1/songs`.

**FR-B1** Save, rename, version, fork and delete songs. *Partly built:* save
(`POST /v1/songs`, `POST /v1/songs/import`), versions (variations and repairs add a
version; `GET /v1/songs/{song_id}/versions`), fork (`POST /v1/songs/{song_id}/fork`) and
delete. Not built yet: rename.

**FR-B2** Visibility: private, link-shared, or public (public requires moderation).
*Partly built:* songs are private until published (`POST /v1/songs/{song_id}/publish`),
which runs the copyright guard and the rights rule (FR-A11). Not built yet: link-shared
songs, and moderation beyond the copyright guard.

**FR-B3** Search by style, difficulty, length, rig profile and mood.
*Partly built:* keyword search over title, prompt, key and style tags, with filters for
difficulty, bars, featured and public (`GET /v1/songs?q=&difficulty=&max_bars=`). Not
built yet: search by rig profile, and embeddings.

**FR-B4** Curated "Featured" songs, including the pre-written examples. *Built:* the
examples (`DUET_EXAMPLES`) are added once and marked featured.

**FR-B5** Compatibility check: re-run the checks when a song is opened on a rig with a
different profile, and offer an automatic re-fit.
*Partly built:* asking for a song's plan for a rig (`POST /v1/songs/{song_id}/plan`)
repairs it for that rig's carriage instrument first; a song's view lists what the
default instruments cannot play. Not built yet: offering the re-fit as a new version.

### 5.10 Conductor link and device protocol

Code: `duet.protocol` (the messages), `duet.conductor.link` (gateway, lines, clock,
limits, features), `firmware/lib/duet_core/` (`Player`, `Instruments`). The wire format
is the [device protocol](device-protocol.md), **protocol 6**.

**FR-D1 Transport.** WebSocket over Wi-Fi (`ws://<rig>:8765/`); the same message set over
USB serial. Discovery by mDNS (`_duet._tcp`).
*Partly built:* WebSocket and serial (115200 baud, one JSON object per line; a serial
port can also be reached over TCP, `tcp://`, as QEMU exposes it) and mDNS are built.
Every message is a flat JSON object of at most 255 bytes. Not built yet: compact CBOR
for timed events, and COBS framing.

**FR-D2 Clock sync.** NTP-style ping exchange (16 pings at connect, then every 2 s); the
Hub keeps the offset and drift of each device clock, using the lowest-delay sample, and
converts every timed command to that device's own clock before sending. Firmware only
deals with its local time. Target sync error under 2 ms. *Built* (tested on localhost and
at 2000 ppm drift).

**FR-D3 Message set (minimum):**

| Direction | Message | Payload |
|---|---|---|
| Hub→Dev | `greet` | — (serial link: ask for `hello`) |
| Hub→Dev | `home` | — |
| Hub→Dev | `move_at` | ch, t_us, target_steps, v_max_mm_s, a_max_mm_s2 |
| Hub→Dev | `strike_at` | ch, t_us, pulse_us |
| Hub→Dev | `note_at` | ch, t_us, midi, pitch, vel |
| Hub→Dev | `led_frame_at` | ch, t_us, first, count, rgb |
| Hub→Dev | `estop` | — |
| Hub→Dev | `heartbeat` | — (resets the watchdog) |
| Hub→Dev | `plan` | slot, lines, title (upload to the Setlist) |
| Hub→Dev | `play` / `stop` | slot / — |
| Dev→Hub | `hello` | protocol, device_id, board, profile, features, channels |
| Dev→Hub | `channel` | ch, kind, and its limits or LED count |
| Dev→Hub | `ack` | seq, status |
| Dev→Hub | `telemetry` | homed, position, queued |
| Dev→Hub | `fault` | code, detail |
| Both | `time_ping` / `time_pong` | t1, t2, t3 |

*Built.* The device describes its channels and limits; the gateway refuses a device on
another protocol version, or whose carriage limits differ from the profile the Hub plans
with. Not built yet: a `clear` after an emergency stop (it needs a power cycle), and
telemetry of solenoid temperature, Wi-Fi RSSI and heap.

**FR-D4 Buffering.** The device keeps a queue of timed commands (512); the Hub keeps
500 ms of look-ahead in it (150 ms in follow mode). Commands are acknowledged by sequence
number, and are idempotent by it: a command sent twice is answered as the first time and
runs once (the device remembers its last 32 answers per connection). *Built.*

**FR-D5 Firmware updates** over the air, signed, A/B partitions with rollback, managed by
the Hub. *Not built yet* (the `esp32-classic` flash layout has no OTA partition).

**FR-D6 Device-side safety** does not depend on the Hub: soft limits, a solenoid duty
limit, a watchdog (stop if the Hub is silent for more than 1 s while moving or holding a
MIDI note; the Hub sends a heartbeat every 250 ms), and an emergency-stop input. MIDI out
never hangs a note. *Built.*

### 5.11 Calibration (Hub)

Code: `duet.instruments.calibration`. CLI: `duet sweep`, `duet calibrate`; every command
takes the result with `duet --robot calibrated.yaml ...`.

**FR-K1 Bottle positions.** A guided jog wizard finds each bottle's strike position; an
optional automatic sweep uses the microphone to find the loudest strike point.
*Partly built:* `best_strike_positions` picks the loudest strike near each bottle from
(steps, loudness) samples. Not built yet: the jog wizard, and a command that runs the
position sweep.

**FR-K2 Tuning.** Strike each bottle, measure fundamental frequency and decay, store
pitch in Hz. Warn if a bottle has drifted by more than 15 cents. Phase 3: suggest how
much water to add or remove.
*Built:* `duet sweep` writes a song that strikes every bottle; `duet calibrate` measures
a recording of it and writes a new instrument file, with warnings (drift over 15 cents,
a bottle not heard, a bottle that now sounds another note, which is renamed). The
warning says whether to add or pour out water; not built yet: how much.

**FR-K3 Latency.** Measure strike-to-sound latency per bottle with the microphone.
*Built* (from the same recording).

**FR-K4 LED alignment.** See FR-L1. *Not built yet* (set by hand in the instrument file).

**FR-K5 Versioning.** Each calibration gets a version; songs are planned against a
specific version. *Partly built:* each calibration raises the instrument's calibration
version and records its date and source. Not built yet: songs or plans that name the
calibration version they were planned for.

### 5.12 Identity, Sessions & Rigs

**FR-I1** Sign in with email magic link or OAuth; guest mode on a rig for demos. *Not
built yet.* (The API names users in its paths, `/v1/users/{user}/...`, with no sign-in.)

**FR-I2** Households and classrooms with roles. Child accounts are created by a parent or
teacher, with parental consent (COPPA/GDPR-K) and no public sharing by default. *Not
built yet.*

**FR-I3** Pair a rig to an account with a one-time code shown on the Hub. *Not built
yet.* (The rig's page keeps a list of server addresses in its settings, and a server
lets pages from `.local` names and local-network addresses call it.)

**FR-I4** A rig can be "claimed" for a session; one active session per rig at a time;
spectator links for a live audience. *Partly built:* a rig takes one Hub at a time (a
new connection takes over), and a server runs one practice at a time
(`PRACTICE_BUSY`). Not built yet: claiming, and spectator links.

### 5.13 Telemetry, Recording & Analytics

**FR-T1** Device health dashboard and alerts (offline, repeated faults, thermal limits).
*Not built yet.*
**FR-T2** Performance metrics: timing error distribution, pianist accuracy, mode use,
composition success rate, repair rate, LLM latency and cost per song. *Partly built:*
the evaluation set (§9.3) measures composition success and repair rates. Not built yet:
collecting the rest.
**FR-T3** Optional audio/video recording of a performance, with a shareable clip (consent
required). *Not built yet.*
**FR-T4** Product analytics with privacy-preserving defaults; no raw audio leaves the Hub
without consent. *Not built yet* (no analytics are collected).

### 5.14 Songwriter: audio to MIDI

This part of the Songwriter takes **any audio file** and turns it into MIDI: one track
per instrument, with tempo and key. It can go one step further and arrange a duet for the
rig. It is a first-class way to create songs, next to text requests.

Code: `duet.songwriter.audio` (`io`, `analysis`, `melody`, `fullmix`, `notes`,
`pipeline`, `arranger`). CLI: `duet transcribe`, `duet teach`. API:
`/v1/transcriptions`.

#### 5.14.1 Pipeline

```
 upload ─► 1 decode ─► 2 analyse ─► 3 separate ─► 4 transcribe ─► 5 rhythm
        ─► 6 key & chords ─► 7 clean ─► 8 export ─► 9 arrange
```

| Stage | What it does | Library | Status |
|---|---|---|---|
| 1 Decode | Accept common audio and video files; decode to mono at 22.05 kHz; refuse files over 15 minutes | `soundfile` (WAV, FLAC, OGG, AIFF), **FFmpeg** for the rest | Built. Not built yet: trimming silence, loudness normalisation |
| 2 Analyse | Detect whether the input is one voice or chords and a band; choose a route | `looks_polyphonic` (in-house) | Partly built. Not built yet: music vs. speech detection, a solo-piano route |
| 3 Separate | Split a full mix into stems: vocals, drums, bass, piano, guitar, other | **Demucs** (`htdemucs_6s`) | Built (optional extra) |
| 4 Transcribe | Turn each stem into notes: pitch, onset, offset, velocity, confidence | `librosa.pyin` for one voice and for the vocal and bass stems; **Basic Pitch** for the other stems | Built. Not built yet: a piano transcription model, MT3, drums |
| 5 Rhythm | Tempo | `librosa` beat tracker, or the most common gap between onsets | Partly built. Not built yet: downbeats, time signature, a tempo curve |
| 6 Key & chords | Global key; a chord per bar for the arrangement | Krumhansl–Schmuckler key profiles (in-house); chords in the arranger | Partly built. Not built yet: key changes, a chord recognition model |
| 7 Clean | Merge flickering notes, drop very short ones, flag low-confidence notes, quantise to the beat grid at a chosen strength (0–1) | in-house, `numpy` | Built |
| 8 Export | Type 1 MIDI with one track per instrument, tempo, and the key as a marker | `mido` | Built. Not built yet: General MIDI programs per stem, MusicXML, stem audio files |
| 9 Arrange | Reduce the transcription to a robot part and a pianist part (§5.14.3) | Arranger + Orchestrator | Built |

#### 5.14.2 Functional requirements

**FR-A1 Formats.** Accept WAV, AIFF, FLAC, MP3, AAC/M4A, OGG/Vorbis, Opus, WMA, and the
audio track of MP4, MOV, MKV and WebM video. Reject DRM-protected files with a clear
message. Limits: 200 MB and 15 minutes per file by default (configurable per plan).
*Built:* WAV, FLAC, OGG and AIFF are read directly; everything else goes through FFmpeg.
Uploads are limited to 200 MB (`FILE_TOO_LARGE`) and audio to 15 minutes. Not built yet:
a specific message for DRM-protected files, and limits per plan.

**FR-A2 Input sources.** File upload (resumable, chunked); recording in the app
(microphone, for humming or singing); recording on the Hub's microphone ("play it to the
robot"); and a cloud-storage link the user owns.
*Partly built:* a file upload (`POST /v1/transcriptions`, multipart) and a file on the
command line. Not built yet: resumable uploads, recording in the app or on the Hub, and
storage links.

**FR-A3 Routes.** The analyser picks the cheapest route that gives good results; the user
can override it (`route`: `auto`, `melody`, `full`):

| Route | Used for | Stages | Status |
|---|---|---|---|
| **Melody** | humming, whistling, singing, a single instrument | decode → pitch track (pYIN) → rhythm → clean → export. Runs on the Hub, no GPU | Built |
| **Piano** | solo piano recordings | decode → piano transcription → rhythm → clean → export | Not built yet |
| **Full mix** | songs and bands | all stages, including separation | Built (optional extras: `uv pip install demucs basic-pitch`, and FFmpeg) |
| **Full mix, high quality** | when the user asks for best quality | full mix with MT3 and a longer model ensemble | Not built yet |

`auto` takes the full-mix route for chords or a band when it is installed; otherwise it
takes the melody route and warns.

**FR-A4 Outputs.** For every job:
- a MIDI file with all transcribed instruments, one track each
  (`GET /v1/transcriptions/{tid}/midi?quantize=`); *built*;
- a report with tempo, key, duration, route, model, note count and warnings (including
  low-confidence notes) (`GET /v1/transcriptions/{tid}`); *built*;
- *not built yet:* a separate melody-only MIDI file, a chord MIDI file and chord list
  with timings, a MusicXML lead sheet, stems as audio files, per-track confidence and a
  list of uncertain passages.

**FR-A5 Progress and preview.** Stream stage progress over the job stream (§6.2):
`decoding`, `analysing`, `transcribing:melody`, `separating`, `rhythm`, `ready`. Return a
first rough preview within 10 seconds so the user hears something before the full job
ends. *Partly built:* the progress stream. Not built yet: the preview.

**FR-A6 Editing.** The user can fix the result before arranging: change tempo or
downbeat, transpose, delete or move notes, choose which stem is "the melody", and change
quantise strength. Each edit makes a new version, kept so a model upgrade can re-run the
job and keep the user's corrections.
*Partly built:* quantise strength, when the MIDI is fetched or written
(`?quantize=`, `duet transcribe --quantize`). Not built yet: the other edits and
versions of a transcription.

**FR-A7 Confidence everywhere.** Every note has a confidence value. Low-confidence notes
show up faded in the editor and are the first to go when the arranger needs to simplify.
*Partly built:* every note has a confidence; it is carried into the arranged song, and
low-confidence notes are reported. Not built yet: the editor, and the arranger dropping
low-confidence notes first.

**FR-A8 Re-runnable.** Jobs record the model versions used. When a better model ships,
the user can re-run an old job with one click. *Partly built:* each transcription
records the models used. Not built yet: re-running.

**FR-A9 Caching and de-duplication.** Cache by file hash and options. The same file
uploaded twice returns the stored result immediately. *Not built yet.*

**FR-A10 Privacy and retention.** Original audio is deleted when the job ends unless the
user keeps it. Stems follow the same rule. Recordings of children follow the stricter
minor settings (§5.12). *Partly built:* the server deletes the upload as soon as the
job ends, and keeps no stems. Not built yet: keeping audio on request, and minor
settings.

**FR-A11 Rights confirmation.** Before upload, the user confirms they have the right to
use the audio. Public sharing of an arrangement made from a recording is blocked unless
the user marks it as their own work or it is a public-domain piece, and the copyright
guard (FR-C5) checks melody similarity. *Built* (`rights_confirmed` on
`POST /v1/transcriptions`; `own_work` on `POST /v1/songs/{song_id}/publish`; codes
`RIGHTS_NOT_CONFIRMED`, `COPYRIGHT_MATCH`).

**FR-A12 No ripping.** The service does not download from streaming platforms (YouTube,
Spotify and similar). Only files and storage links the user owns. *Built* (it takes
uploaded files only).

**FR-A13 MIDI also in, not only out.** The same editor and arranger accept MIDI imports
(FR-S7). Audio and MIDI inputs share one path after stage 7. *Not built yet:* MIDI
imports go through the Orchestrator's checks and repair (FR-S7), not through the
arranger.

#### 5.14.3 From transcription to duet (the Arranger)

Code: `arrange` in `duet.songwriter.audio.arranger`. CLI: `duet transcribe --duet`. API:
`POST /v1/transcriptions/{tid}/arrangements`.

**FR-A20 Part assignment.** Choose which material goes to the robot and which to the
pianist. Default: the robot takes the melody, the pianist takes a harmony part. The user
can swap. *Built* (swap with `duet vary ... swap`, or the `swap` variation).

**FR-A21 Fit to the bottles.** Transpose the robot part to the key that puts the most
melody notes on the available bottles. Notes that still don't fit go through the full
check (FR-S3) and repair (FR-S4). *Built.*

**FR-A22 Fit to the pianist.** Write the pianist part at the target difficulty, from the
chords: one chord tone held for the bar at level 1, more notes at higher levels. Use the
skill model (FR-E2) when the pianist is known. *Partly built:* the part is written at
the requested level. Not built yet: taking the level from a known pianist's skill model
in the arrangement request.

**FR-A23 LLM arrangement.** For a richer result, give the LLM the transcription summary
(key, chords, melody contour, structure) and ask for a song that keeps the original
recognisable while fitting both players. The output runs through the same
validate–repair loop as text requests (FR-C4). *Not built yet.*

**FR-A24 Retuning suggestions.** Compare the song's pitch usage with the bottles'
current tuning. If retuning one or two bottles would raise melody coverage meaningfully,
suggest it with the change in cents and an estimate of the water to add or remove. After
retuning, calibration verifies it (FR-K2). *Partly built:* suggestions with the target
note, the change in cents and whether to add or pour out water. Not built yet: an
estimate of how much water.

**FR-A25 Play along with the original.** Optionally keep the separated stems and play
them through the Hub speaker during the performance, with the transcribed parts muted.
The Conductor syncs stem playback to its clock; in follow mode, stems are time-stretched
to the pianist's tempo. *Not built yet.*

**FR-A26 "Teach me this song".** One action creates a lesson path from a transcription:
the first step is the easiest pianist part at a slow tempo, and each step raises the
difficulty until the pianist plays the target level at full speed. *Built*
(`duet teach`, `POST /v1/transcriptions/{tid}/lessons`; every step's song goes into the
Repertoire).

#### 5.14.4 Library licence notes

| Library / model | Licence (to be confirmed by legal before ship) | Use | Used today |
|---|---|---|---|
| FFmpeg | LGPL 2.1+ (if built without GPL parts) | Decode; use an LGPL build | Yes (an external program) |
| librosa | ISC | pYIN pitch tracking, beats, features | Yes |
| mido | MIT | MIDI reading and writing | Yes |
| Demucs | MIT | Source separation | Yes (optional extra) |
| Basic Pitch | Apache 2.0 | Polyphonic transcription | Yes (optional extra) |
| ByteDance piano transcription | Check repository and weights licence | Piano route | No |
| MT3 | Apache 2.0 (code); check weights | High-quality route | No |
| torchcrepe | MIT | Melody route | No (pYIN is used) |
| Beat This! | MIT | Beats and downbeats | No |
| music21 | BSD | MusicXML | No |
| pyrubberband / Rubber Band | Rubber Band is GPL or commercial | Time-stretch; needs a commercial licence or an alternative | No |
| madmom (chords, beats) | Code BSD, **model weights non-commercial** | Research only unless the weights are licensed | No |
| Essentia | **AGPL** | Avoid in the shipped product, or license it commercially | No |

Every model runs behind a small interface: `Transcriber.transcribe(audio, sr)`
(`songwriter/audio/notes.py`; `PyinTranscriber`, `BasicPitchTranscriber`) and
`Separator.separate(path)` (`songwriter/audio/fullmix.py`; `DemucsSeparator`). Any one
of them can be replaced without changing the rest of the pipeline.

#### 5.14.5 Infrastructure

- **Background jobs** (`duet.studio.jobs`): composition, transcription and variations can
  run in the background (`?background=true`), with their state and progress events kept
  in the store. *Built.*
- *Not built yet:* a job queue with separate CPU and GPU pools; GPU workers that
  autoscale on queue depth and scale to zero; an object store with lifecycle rules for
  audio and stems.
- **Hub light path**: the melody route runs on the Hub's CPU, so humming to duet works
  offline. *Built.*

---

## 6. API Surface (versioned `/v1`)

The Studio API (`duet.studio.api`; `make serve`, then `/docs` for the OpenAPI page).
Routes live in `src/duet/studio/api/routes/`, one module per area. Data is kept in
memory, or in SQLite with `DUET_DB`.

### 6.1 REST

Built:

| Method & Path | Purpose |
|---|---|
| `GET /v1/health` | Status and version (the rig's page checks it) |
| `GET /v1/profiles/{profile_id}/reachability` | The reachability matrix of a carriage instrument |
| `POST /v1/compositions` | Compose a song from a request (`CompositionRequest`); `?background=true` returns a job |
| `GET /v1/songs?q=&difficulty=&max_bars=&featured=&public=&limit=` | Search the Repertoire |
| `POST /v1/songs` | Add a song (song JSON) |
| `POST /v1/songs/import` | Upload MIDI |
| `GET /v1/songs/{song_id}` · `DELETE` | A song, with each part's problems, its difficulty and copyright status |
| `GET /v1/songs/{song_id}/midi` | MIDI download |
| `POST /v1/songs/{song_id}/plan` | The song as a plan file for a rig: `{profile, channels}`, as the rig's `/api/info` says |
| `POST /v1/songs/{song_id}/repair` | Repair; a new version with the changes |
| `POST /v1/songs/{song_id}/variations` | A variation: `{instruction}`; `?background=true` |
| `GET /v1/songs/{song_id}/versions` | The song's versions |
| `POST /v1/songs/{song_id}/publish` | Make public: `{own_work}` |
| `POST /v1/songs/{song_id}/fork` | Fork |
| `POST /v1/transcriptions` | Transcribe an upload: multipart `file`, `rights_confirmed`, `route` (`auto`, `melody`, `full`); `?background=true` |
| `GET /v1/transcriptions/{tid}` | The transcription report |
| `GET /v1/transcriptions/{tid}/midi?quantize=` | MIDI download, quantised at a strength 0–1 |
| `POST /v1/transcriptions/{tid}/arrangements` | Arrange a duet: `{difficulty, title}` |
| `POST /v1/transcriptions/{tid}/lessons` | "Teach me this song": `{target_level, user}` |
| `GET /v1/lessons/{lesson_id}` | A lesson path |
| `POST /v1/lessons/{lesson_id}/steps/{n}/attempts` | Grade a try at a step: `{played, user}` |
| `POST /v1/performances` | Grade a performance record (`duet-record/1`) |
| `POST /v1/users/{user}/performances` | Grade what a user played of a song (`{song_id, played}`) and update their skill model |
| `GET /v1/users/{user}/skills` | A user's skill model |
| `POST /v1/users/{user}/compositions` | Compose the next song at the user's level: `{prompt, bars}` |
| `GET /v1/jobs/{job_id}` | A background job's state and result |
| `GET /v1/live/inputs` | How this server can hear the pianist (MIDI inputs, microphone) |
| `POST /v1/live` | Practise a song on a rig, live: `{song_id, link, profile, mode, input}` |
| `GET /v1/live/{practice_id}` | The practice's state; once done, its grade |
| `POST /v1/live/{practice_id}/stop` | Stop the practice; the rig goes quiet |
| `GET /v1/live/rig` | The rig this server plays on (`DUET_RIG_LINK`, `DUET_RIG_PROFILE`), with what a page needs to draw it |
| `WS /v1/live/{practice_id}/stream` | Follow a practice: what the rig's hardware does (a simulated rig reports it), its state, the grade at the end; the page sends the keys it presses (`{"press": pitch}`), heard when the practice's input is `Browser` |
| `GET /` | The page for playing a duet with the server's rig |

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
  `ready`. Transcription events: `decoding`, `analysing`, `transcribing:melody`,
  `separating`, `rhythm`, `ready`. *Built.*
- *Not built yet:* a live session stream (Conductor state, current bar and beat,
  upcoming cues, hit grades, tempo, faults) for drawing an on-screen keyboard and robot.
  The rig's page polls `GET /v1/live/{practice_id}` instead.

### 6.3 Errors

Errors use RFC 9457 problem details (`application/problem+json`), with stable codes
(`duet.errors.STATUS`): `NOT_FOUND`, `SONG_INVALID`, `LINE_UP_INVALID`, `MIDI_INVALID`,
`FILE_TOO_LARGE`, `FILE_EMPTY`, `RIGHTS_NOT_CONFIRMED`, `COPYRIGHT_MATCH`,
`AUDIO_INVALID`, `ROUTE_UNAVAILABLE`, `VARIATION_INVALID`, `PLAN_INVALID`,
`RECORD_INVALID`, `LIVE_INVALID`, `PRACTICE_BUSY`, `COMPOSITION_FAILED`, `LLM_ERROR`,
`SEPARATION_FAILED` and `INTERNAL`. *Built.* Not built yet: `RIG_OFFLINE`,
`CALIBRATION_STALE`, `LLM_TIMEOUT` and `CONTENT_BLOCKED`.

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
`glock-v1`, `piano-88`). A file says what the instrument is (notes, as measured, and its
sound) and how it can be played: by a bot (`bot:`, a mechanism and its limits) and by a
human (`human:`, how the notes are shown). `duet calibrate` writes a calibrated copy.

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
  positions: [1200, 7600, 14000, 20400, 26800, 33200, 39600, 46000]  # carriage steps
  kinematics: { steps_per_mm: 80, v_max_mm_s: 500, a_max_mm_s2: 5000, settle_ms: 15, travel_steps: 48000 }
  striker: { pulse_us: [15000, 30000], recovery_ms: 60, latency_ms: 12, duty_limit: 0.2 }
```

Bot mechanisms today are `carriage_striker` (one striker on a moving carriage) and
`midi_out` (the rig sends notes to a digital piano or synth). Every new robotic
instrument is a new file, plus a mechanism if it is played a new way. The Songwriter,
the Orchestrator and the Conductor stay the same.

---

## 8. Non-Functional Requirements

These are targets. What has been measured so far is in the last column.

| Area | Requirement | Measured |
|---|---|---|
| Real-time timing | Robot onset error ≤ ±10 ms p95; LED cue error ≤ ±15 ms p95; Hub→device command jitter ≤ 2 ms | Clock sync under 2 ms on localhost and at 2000 ppm drift; not yet on the rig |
| Listening latency | MIDI input→grade ≤ 20 ms; microphone input→grade ≤ 60 ms | Not yet |
| Composition latency | First progress in ≤ 3 s; checked 16-bar duet ready in ≤ 10 s p90; ≤ 25 s for 64 bars | Not yet |
| Composition quality | ≥ 98% of generated duets pass the checks after repair; ≥ 90% pass with no deterministic repair (by Phase 2) | The evaluation set measures it; not yet run against the live API |
| Transcription speed | Melody route on the Hub ≤ 2× real time on CPU; full mix ≤ 0.5× real time on one GPU; first preview ≤ 10 s | Not yet |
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
The firmware itself runs the full loop in QEMU and as a native process. *Built.* Not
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

---

## 10. Phased Roadmap

Each phase leaves a working, demo-ready system. Each item says whether it is built.

### Phase 0 — "It Plays"
**Goal:** the robot and the lights perform a hand-written two-part MIDI file together,
locally.

- Firmware: homing, `move_at` / `strike_at`, LED frames, estop, watchdog (§5.10, FR-D6).
  *Built; not yet run on hardware.*
- Orchestrator: MIDI import (FR-S7), robot checks (FR-S3), plans (FR-S6). *Built.*
- Hub: the `duet` CLI with a fixed-tempo Conductor (FR-P1), serial link, clock sync.
  *Built.*
- Calibration: bottle positions and LED key mapping in the instrument file. *Built (by
  hand).*

**Exit criteria:** a 32-bar duet plays end to end; robot onset error ≤ ±20 ms p95; no
missed strikes at 120 bpm eighth notes between adjacent bottles. *Not yet measured on
hardware.*

### Phase 1 — "First Duet" (the LLM connection)
**Goal:** type a request, hear the duet a minute later.

- Song schema, Songwriter with validate–repair loop (FR-C1…C4). *Built.* Content safety
  (FR-C6) and caching (FR-C9). *Not built yet.*
- Reachability matrix in the prompt; deterministic repair (FR-S4); difficulty scoring
  (FR-S5). *Built.*
- Wi-Fi WebSocket link, mDNS discovery, 2 ms clock sync (FR-D1…D4). *Built.*
- Transport controls and practice loop (FR-P3). *Partly built* (stop, one part alone).
- Repertoire basics (FR-B1, B4). *Built.* Accounts and rig pairing (FR-I1, I3). *Not
  built yet.*
- The rig's own page: play its Setlist, load plan files, use servers, practise live
  through the server. *Built.* A live session stream for an app (§6.2) and the web
  simulation driven by real compositions. *Not built yet.*
- Calibration from a microphone recording (FR-K1…K3). *Partly built* (FR-K2, K3).
- **Audio → MIDI v1:** upload an audio file; the melody route (FR-A1, A3, A4); simple
  arranger (FR-A20…A22); "hum to duet" on the Hub. *Built.* The piano route. *Not built
  yet.*

**Exit criteria:** ≥ 95% of evaluation prompts produce playable duets; 16-bar duet ready
in ≤ 10 s p90; onset error ≤ ±10 ms p95; a non-technical person completes a duet with no
help; a hummed 8-bar tune becomes a playable duet in under 30 s. *Not yet measured.*

### Phase 2 — "It Listens"
**Goal:** the system hears the pianist and plays with them, not just next to them.

- Listener: MIDI input, then microphone with robot self-filtering (FR-H1…H4). *Built.*
- Wait mode and follow mode (FR-P2, FR-H5). *Built.* Hit and miss LED feedback (FR-L2).
  *Not built yet.*
- Performance review and grading (FR-E4); skill model (FR-E1) feeding composition
  (FR-E2). *Built.*
- Variations as edits (FR-C8). *Built.* Lesson paths (FR-E3). *Partly built.*
- Degraded-mode audio fallback (FR-P5); telemetry dashboards (FR-T1, T2). *Not built
  yet.*
- **Audio → MIDI v2, full songs:** Demucs separation and per-stem transcription, key.
  *Built (optional extras).* Chords as a track, MusicXML, editor (FR-A6), GPU job queue
  (§5.14.5), LLM arrangement (FR-A23). *Not built yet.* Confidence (FR-A7). *Partly
  built.* "Teach me this song" (FR-A26). *Built.*

**Exit criteria:** score following stays locked on ≥ 95% of beginner performances;
measurable improvement (accuracy +15%) over 5 sessions for test users; follow mode feels
"natural" in user testing (≥ 4/5); ≥ 70% of uploaded pop songs give a recognisable,
playable duet with no manual edits. *Not yet measured.*

### Phase 3 — "It Responds"
**Goal:** a real musical conversation.

- Call and response (FR-P2) with local fast replies and style memory (FR-G1, G3).
  *Built.* Jam mode and LLM-enhanced replies (FR-G2). *Not built yet.*
- Voice requests ("play something happy") through speech-to-text on the Hub. *Not built
  yet.*
- Expressive robot dynamics per bottle (FR-R4 full); lookahead parking (FR-R2). *Not
  built yet.*
- Water-level tuning hints (FR-K2). *Partly built* (direction, not amount). Classroom
  and kiosk mode (FR-E5); performance recording and sharing (FR-T3). *Not built yet.*
- Copyright guard with similarity check (FR-C5); explanations (FR-C7). *Built.*
- **Audio → MIDI v3, play along and retune:** bottle retuning suggestions (FR-A24).
  *Partly built.* Play along with the original stems (FR-A25), the MT3 high-quality
  route, re-running old jobs on new models (FR-A8). *Not built yet.*
- **Live listening:** transcribe a song played into the Hub microphone in real time, so
  someone can put on a record and the robot joins in after a few bars. *Not built yet.*

**Exit criteria:** the robot answers a phrase within one beat ≥ 99% of the time; users
rate responses "musical" ≥ 4/5; a classroom runs 20 students through one rig in a
lesson; the robot joins a live recording within 8 bars and stays in time. *Answers
within one beat in tests; the rest not yet measured.*

### Phase 4 — "Ensemble & Platform"
**Goal:** Duet becomes a platform for human–robot music anywhere.

- **Instruments as data:** bottles, a robot glockenspiel (`glock-v1`) and a digital
  piano played by a bot over MIDI. *Built.* Drum robot, polyphonic multi-striker
  bottles, an SDK and reference firmware for makers. *Not built yet* (boards are already
  folders with their own features).
- **Ensembles:** N robots plus M humans, with the Orchestrator assigning parts to
  instruments by range and capability (`duet ensemble`); one Conductor for several rigs.
  *Built (simulated rigs).* A trio or quartet from one prompt. *Not built yet.*
- **Remote duets:** two rigs in different places, with network latency hidden through
  look-ahead and turn-based structures. *Not built yet.*
- **Community library:** public songs, remixes and forks, moderation, featured artists
  and teachers, rating. *Partly built* (publish, forks, featured).
- **Live show mode:** audience votes on the next style; a projector view; multi-rig
  synchronized performance. *Not built yet.*
- **Open API and webhooks** for schools, museums and creative coders, including
  **audio → MIDI as a public API** for any app. *Partly built:* the REST API exists, with
  no accounts or webhooks.
- **Audio → ensemble:** one uploaded song becomes a full arrangement for every robot and
  human in the room, each part fitted to its instrument. *Not built yet.*
- Scale and NFR targets for Phase 4 (§8). *Not built yet.*

**Exit criteria:** at least 3 instrument types supported by instrument files alone; a
remote duet across continents rated playable; a third-party robot integrated using only
the SDK. *Three instrument files exist; the rest not yet.*

### Phase summary

| | Phase 0 | Phase 1 | Phase 2 | Phase 3 | Phase 4 |
|---|---|---|---|---|---|
| Theme | It plays | First duet | It listens | It responds | Ensemble |
| Composition | hand-written MIDI | LLM + repair | skill-targeted | real-time replies | multi-part ensembles |
| Audio → MIDI | — | hum + piano files | full songs, stems, editor | play-along, retune, live | public API, ensembles |
| Pianist | follows lights | follows lights | graded, wait/follow | conversation | anywhere, remote |
| Robot | fixed tempo | fixed tempo | tempo-following | expressive, improvising | many instruments |
| Platform | local CLI | accounts + library | progress + lessons | classrooms, sharing | community + SDK |
| Built | yes (not on hardware) | most; no accounts, pairing or piano route | most; no LED hit feedback, editor or GPU queue | call and response; no jam, play-along or live listening | instruments as data, ensembles on simulated rigs |

---

## 11. Risks & Mitigations

| Risk | Mitigation |
|---|---|
| LLM writes musically weak or infeasible songs | Constraint-aware prompts, reachability matrix, validate–repair loop, evaluation gate, featured examples |
| The carriage is too slow for interesting melodies | Composition is designed around the reachability matrix; parking moves; a multi-striker instrument (Phase 4) |
| Wi-Fi jitter at exhibitions | Absolute-time commands sent 500 ms ahead; USB serial fallback; device watchdog; plans in the Setlist play with no link at all |
| Bottle tuning drift | Calibration warnings; pitch-tolerant mapping (±50 cents); water-level hints |
| Microphone confuses bottles with piano | Robot self-filtering from the known plan; prefer MIDI input on digital pianos |
| Children's privacy | On-Hub audio processing, parental consent, no public sharing for minors by default |
| Copyright | Style-not-melody policy, public-domain list, similarity check |
| LLM cost and latency | Caching, fast default model, partial repair, streaming |
| Transcription errors on dense mixes | Separation first; confidence-based simplification; quick preview plus editor; melody-first arrangement only needs one good line |
| GPU cost of transcription | Route selection (cheapest route that works); hash cache; scale-to-zero workers; Hub light path for humming |
| Licence of transcription models | Licence table (§5.14.4) checked before ship; swappable `Transcriber` and `Separator` interfaces |
| Users upload copyrighted songs | Rights confirmation, no streaming downloads, audio deleted after the job, sharing blocked unless cleared |
| Orchestrator Lite and Full drift apart | The conformance suite holds Lite's plans equal to Full's |

---

## 12. Glossary

- **Song** — the one format every input becomes (song JSON, `duet-song/3`): named parts,
  each with an instrument and a performer, plus notes, sections, turns and annotations.
- **Part** — one line of a song, played by one performer on one instrument.
- **Performer** — who plays a part: a bot or a human. It owns the rule for what it can
  play.
- **Plan** — every part's timed protocol commands for a song, made by the Orchestrator.
- **Plan file** — a plan saved as JSON Lines (`.plan`): a title line, then one command
  per line. The rig's Setlist keeps plan files.
- **Setlist** — the plans a rig keeps in flash and can play with no Hub (8 slots).
- **Repertoire** — the store of songs, with versions, forks and search.
- **Performance record** — what the Conductor hands the Teacher (`duet-record/1`): the
  pianist's planned and played notes, and how the performance went.
- **Reachability matrix** — minimum time between strikes for every pair of bottles.
- **Hub** — the local machine that runs the back end next to the rig.
- **Rig** — one robot, LED guide, piano and ESP32.
- **Instrument file** — the YAML (`duet-instrument/1`) that says what an instrument is and
  how it can be played, and how fast.
- **Orchestrator Full / Lite** — the planner on the Hub, and its optional subset on the
  rig; within Lite's limits both make the same plan.
- **Wait / follow mode** — the robot waits for the pianist, or follows their tempo.
- **Stem** — one separated instrument from a mixed recording (vocals, drums, bass, piano,
  guitar, other).
- **Transcription** — the notes, tempo and key recovered from audio.
- **Arranger** — the step that turns a transcription into a playable robot part and
  pianist part.
