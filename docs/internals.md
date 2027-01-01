# How the Hub works

Inside the Hub: the song, the orchestrator's work, the conductor, jobs and time, for anyone
changing that code. Start with the [architecture](architecture.md).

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
        levels: the left hand's levels its song has (for the piano)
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
  import and its arrangement, call and response) make it for a `Duo` (part names and
  instruments as data); features made for duets (swap, teaching a part) ask for
  `song.part_played_by("bot")`, which says clearly when a song is not a duet.
- A recording becomes a duet in two steps. `songwriter/audio` writes down what was
  played or sung as MIDI, its melody in a track (`transcription_to_midi`; SheetSage2
  hears it, `songwriter/audio/sheetsage.py`), and knows nothing of the rig. MIDI import's arrangement (`midi_io.arrange_midi_file`, the rules
  in `songwriter/arrange_midi.py`) is the only code that makes a duet of notes: it moves
  the song to the bottles' key, gives the pianist the tune (found note by note,
  `duet.songwriter.melody`, and kept with the song) over a light left hand the orchestrator chooses from the
  piece's other notes (`orchestrator/left_hand.py`, as on the piano alone; a tune
  with no accompaniment, as a recording's, gets no left hand), writes the
  bot a second voice from the chords and suggests a bottle retuning; the rig that plays
  it repairs the bot's part (`orchestrator/fitting.py`). A recording and a MIDI file with the
  same notes make the same duet.
- Pitches are stored as MIDI numbers and written as names (`"E5"`), so JSON stays readable.
- `duet.music.timing` is the only module that turns bars and beats into seconds.
- The composer (ChatGPT: `studio/api/app.py`, `composer_from_env`) never writes a song directly. It writes a
  smaller, strict **draft** JSON (`songwriter/compose/draft.py`), and code converts it.
  That lets the API enforce the draft's shape. Each composition is paid for, so a server
  composes at most `DUET_COMPOSE_PER_HOUR` an hour (`studio/api/budget.py`), as ChatGPT
  arranges within a budget of its own.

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
    fr -->|"ok"| plan["timelines.carriage_timeline<br/>timelines.light_plan"]
```

The robot rules come from the **reachability matrix**: the minimum time between strikes
on any two bottles. The rig says it of itself when a Hub connects (`describe`,
[protocol](device-protocol.md)): where its bottles stand and how fast its carriage goes stay
its own. For a rig not connected, it is worked out from the instrument file's numbers with the
firmware's rules (the trapezoid motion model in `duet/instruments/kinematics.py`). It is
the rig's, not the composer's: a duet is written for the instruments, and the rig that
plays it repairs it (`orchestrator/fitting.py`). Only the orchestrator applies the rig's
limits: the songwriter never calls its repair (`tests/test_architecture.py`), not even for
a swap of the parts or an answer in call and response, which the conductor has fitted as
it plays.

<details>
<summary>Reachability matrix for <code>bottles-v1</code> (ms between consecutive strikes)</summary>

| from \ to | C5 | D5 | E5 | F5 | G5 | A5 | B5 | C6 |
|---|---|---|---|---|---|---|---|---|
| **C5** | 60 | 98 | 120 | 137 | 152 | 165 | 180 | 194 |
| **D5** | 98 | 60 | 98 | 120 | 137 | 152 | 165 | 180 |
| **E5** | 120 | 98 | 60 | 98 | 120 | 137 | 152 | 165 |
| **F5** | 137 | 120 | 98 | 60 | 98 | 120 | 137 | 152 |
| **G5** | 152 | 137 | 120 | 98 | 60 | 98 | 120 | 137 |
| **A5** | 165 | 152 | 137 | 120 | 98 | 60 | 98 | 120 |
| **B5** | 180 | 165 | 152 | 137 | 120 | 98 | 60 | 98 |
| **C6** | 194 | 180 | 165 | 152 | 137 | 120 | 98 | 60 |

The diagonal is the solenoid's recovery time. Off the diagonal: the 30 ms pulse, then
travel, then 15 ms to settle; rounded up to whole milliseconds. Regenerate with `reachability(robot_profile()).as_table()`.
</details>

### Fitting the pianist's part onto the keys

How many keys the part is played on is the piano that plays it. A real piano's are its
board's: the piano board's strip says its keys, `low` to `high` (protocol 9), as set up on
the board (on its own page, else `DUET_PIANO` in its firmware), and `keyboards_set_up` gives
the person's keyboard those keys; a board over a 25-key keyboard has two octaves. The
site's piano, on screen or the virtual pianist's, is the keyboard profile's (`piano-88`,
A0 to C8), or the size chosen on the Play page: `piano-25` (25 keys, C3 to C5) or
`piano-88` (`piano` of `POST /v1/live`): only its keys are used. A piano part made from a tune at any level is the tune over a left hand in the
octave under it, where its piece has an accompaniment (`for_piano.both_hands`), and every level is fitted onto the keys alike.
The Play page draws a real piano's own keys at every level; the site's piano at a size
chosen, all its keys, and at Fit the keys around the pianist's notes. A practice (`duet.conductor.live.play_live`), its score before Start
(`POST /v1/live/planned`, given the board as it describes itself) and a plan file for
the board (`plan_file`) then fit each person's part onto them with one function,
`fitted_to_keys` in `duet.orchestrator.performers`:

1. The keys are the piano's; of them, on the site's piano of a size, its keys; where a
   microphone listens, those of them it hears
   (`keys_to_play`), by the way it is heard (`keys_heard` in `duet.listener.rig_ears`): on
   the Hub each key has a look of its own length (`look_s` in `duet.listener.expected`:
   longer for a low key, shorter for a high one), and Basic Pitch hears a full piano's
   keys, a typical piano's bar C2 to C7 (`TYPICAL_RANGE`), as a piano's own learned sound
   does of the keys not learned; a
   rig's own ears `WAITED_RANGE` in wait mode, where they are told which key to listen
   for, else `HEARD_RANGE`, the keys they can name (`duet.music.pitch`).
2. The whole part moves by the whole octaves that put the most of its notes on the keys
   (of those, the smallest move, then upward).
3. Where notes are still off them, whole passages move by octaves
   (`duet.orchestrator.passages`), never a note alone, which would make a leap of a step:
   each hand's for itself, as few as can be, beginning after a rest or where the tune
   leaps anyway, and off the keys the other hand holds where there is a choice.
4. Of two notes that would then sound at once on one key, one is dropped: the left
   hand's, as the right mostly has the tune.

Times and durations stay as written; the bots' parts are not moved, since an octave keeps
the harmony. A part already on the keys is left as it is. What changed (`KeysFit`: the
octaves moved, the notes of passages moved besides, `folded`, and those dropped, the keys) goes with the planned song, and
the Play page says it in one line under the score ("Moved down an octave, 3 notes in
another octave, to fit C3–C5."). A board's piano has an octave of keys at least, as its firmware has it,
so a note always has somewhere to fold. A song tried for the site (`POST /v1/songs/try`)
is still refused when it goes past the 88 keys of the keyboard profile.

### How a strike is planned

The Hub says when a bottle is to sound (`ring_at`); the rig works out the rest
(`duet_carriage_plan.cpp`, and `duet.rig_sim.carriage_plan` for the simulated rig). The
carriage leaves **as late as possible**, so it waits at the last bottle while that
bottle rings. The solenoid fires early by the strike-to-sound latency, so the sound lands
on the beat.

![Move and strike timing](images/strike-timeline.svg)

## The conductor

The conductor (`duet.conductor.perform`) takes the plan (`build_plan` in
`duet.orchestrator.plan`) and streams its messages to the players ahead of time. Every
part is played: each bot part's notes (for a rig, each `ring_at` with a `ready_at` before it,
so that the carriage sets off even when a waited-for note's time is not known yet), each human part's light cues (the
first human part's lights also count everyone in, and the last one's flash the whole
strip white three times once the song has ended, `Light.FINISH`, as KeyGlow's does; never after
a stop, which clears the boards).
A key lights white (`Light.PLAY`) only when it is to be played, for as long as the note
is held (`timelines.light_plan`; in wait mode too, its end shifted as the performance
waited); it shows one light at a time, and a key lit just before goes dark for
`DARK_GAP_S` first, so a key held and then pressed again, or played twice in a row,
goes out and flashes afresh; so does a key let go as the key beside it is due, since a
sparse strip may have one LED for the two. With
`show_next` (`POST /v1/live`, the Play page's "Show next key"), each key lights dim
(`Light.NEXT`) from when the note two before it is played (in wait mode, just after) until
it turns white. The plan says which key and which light (`light_at`); the LEDs and the
colour are the board's ([device protocol](device-protocol.md#channels)). `routes` say which devices play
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
| **Wait** | The pianist | Commands up to the next pianist note are sent; the rest, a bot's note due with it included, wait until the key is pressed, then shift by the wait. A key is the note's however early it is pressed, after the key that answered the note before (so one press answers one note); by microphone, which may hear a note still sounding as pressed again, or its attack as a key that shares its overtones, also once the note before on that key has ended as written (`keys_free`) and, for such a key, the attack of the last is over (`MicrophoneKeys.counts_from`): pressed early, also several notes ahead (the keys are heard between the waits too), the rig does not wait, and the teacher grades it early (within `HIT_MS` of the note, a hit, as in play mode) | 500 ms |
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
        C->>D: ready_at / ring_at / light_at<br/>(150 ms ahead)
    end
```

## Hearing the pianist

Through the microphone (`duet.listener`), the Hub names any note heard in play and follow
modes (`MicListener`), and wait mode asks only whether the notes it waits for were played
(`ExpectedNotes`, which also hears chords; the method and its rules are in its module).
A note alone counts when four measures (`Ratios`) clear a bar: its power against its
neighbouring semitones', against what the octave below would add, its odd overtones
against its even ones (else it is the octave above), and its share of all the sound.

**A keyboard's own sound** (`duet.listener.keyboard`). The bar is a typical piano's
(`TYPICAL`). A small keyboard's speaker can play a low key thinly: with a weak third
overtone, C3's odd overtones fall under a tenth of its even ones, and it passes for C4.
So the Microphone page learns the keyboard key by key (`POST /v1/live/learn`): the key
lights, the board sends its sound, and the Hub measures the four in the looks just after
the key's first press (`KeyLearner`, `MEASURED_FRAMES`). That key's bar is then half of
what it measured (`MARGIN`), never higher than a typical piano's and never under
`FLOOR`, which still tells the key from its neighbours (a semitone away, its power sits
beside the key's) and from the octave above (almost no odd overtones). `MicListener`
also takes a sound named as the key above a learned one for that key when it holds as
it. An unlearned key keeps the typical bar, so chords, unlearned keys and the board's own
ears hear as before. The keyboard is kept in the store by the device id of the board whose
microphone heard it (`StoredKeyboards`), shown and forgotten through
`/v1/mic/keyboards/{device_id}`, and every practice heard on the Hub hears that board's
piano by it (always for a board that dialed in), unless the Microphone page's
**Standard: any piano** (`hub-typical`) is saved. The board's own ears (`duet_hearing`, used
with `DUET_HEARING=rig`) do not use it yet.

## Background jobs

Composition and transcription can take seconds to minutes, so the API can run them in
the background and stream progress.

```mermaid
sequenceDiagram
    participant Page
    participant API
    participant Runner as Job runner
    participant Store
    participant Work as compose / transcribe

    Page->>API: POST /v1/compositions?background=true
    API->>Runner: submit(work)
    Runner->>Store: job queued
    API-->>Page: 202 { id, links.stream }
    Page->>API: WebSocket /v1/jobs/{id}/stream
    Runner->>Work: run(progress)
    Work-->>Runner: progress("drafting")
    Runner->>Store: event
    API-->>Page: { event: drafting }
    Work-->>Runner: progress("checking") ... ("ready")
    Runner->>Store: state = succeeded, result
    API-->>Page: { job: succeeded, result }
```

Jobs live in the store, so they work the same with the in-memory store and SQLite. A
job kept by nobody, a song described on the Play page (`POST /v1/compositions/try`, open
on a read-only server), lives in the runner's own memory instead, followed the same way
until an hour after it ends: the page keeps its id in the browser and asks
`GET /v1/jobs/{id}` every second, again once it is shown after losing the site (a phone
locked), or opened again, so the song is composed once and not lost.

Work whose result must not be kept, a visitor's recording tried as a duet
(`POST /v1/transcriptions/try`, open on a read-only server), is not a job: its answer is the progress itself, a stream of JSON lines (`studio/api/streams.py`), each stage as it
begins and said again every 10 s (no proxy on the way takes the connection for idle),
then the result or the problem. The transcription service answers the same way, and the
Hub relays its stages (`studio/api/transcriber.py`).

```mermaid
sequenceDiagram
    participant Page as Play page
    participant Hub
    participant Service as Transcription service (SheetSage2)

    Page->>Hub: POST /v1/transcriptions/try (recording)
    Hub-->>Page: {stage: started}
    Hub->>Service: POST /v1/transcribe (Flycast; Fly starts the machine)
    Hub-->>Page: {stage: connecting}
    Service-->>Hub: {stage: listening} ... {stage: ready}
    Hub-->>Page: {stage: listening} ... {stage: ready}
    Service-->>Hub: {result: transcription}
    Hub-->>Page: {stage: arranging}
    Hub-->>Page: {result: the duet, tried for the rig}
```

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
