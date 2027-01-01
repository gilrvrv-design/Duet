# Modules

Which package and file does what, and where to plug in, for anyone finding their way in
the code. Start with the [architecture](architecture.md).

## Module map

All Python code is in `src/duet/`, one package per component. Two shared packages hold
the vocabulary every component uses: `music` and `instruments`. A few shared modules at
the top hold the contracts and the common parts. Arrows mean "may import"; the arrows to
`music` and `instruments` are left out (see below).

```mermaid
flowchart TB
    subgraph shared["Shared"]
        music["music<br/>pitch · timing · song · track"]
        instruments["instruments<br/>instrument · profile · kinematics<br/>reachability · calibration · lights"]
        top["protocol · record · clock · errors · progress"]
    end

    listener["listener<br/>listening · mic"]
    orchestrator["orchestrator<br/>for_piano · left_hand · accompaniment<br/>performers · ensemble · feasibility · difficulty<br/>repair · timelines · plan · planfile · midi_bot"]
    songwriter["songwriter<br/>compose/ · audio/ · melody/ · midi_io · arrange_midi<br/>variations · copyright · evaluation · respond · excerpt"]
    repertoire["repertoire<br/>storage · songs"]
    conductor["conductor<br/>perform · follow · session · live<br/>practices · rigs · boards · link/"]
    teacher["teacher<br/>grading · pedagogy · learning"]
    rig_sim["rig_sim<br/>rig · server · audio · view · firmware · firmware_lab · play"]
    studio["studio<br/>api/ · cli · jobs<br/>system_check · architecture"]

    instruments --> music
    songwriter --> orchestrator
    repertoire --> songwriter
    repertoire --> orchestrator
    conductor --> orchestrator
    conductor --> listener
    teacher --> orchestrator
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
| `repertoire` | `music`, `orchestrator`, `songwriter` |
| `conductor` | `music`, `instruments`, `listener`, `orchestrator` |
| `teacher` | `music`, `instruments`, `orchestrator`, `repertoire`, `songwriter` |
| `rig_sim` | `music`, `instruments`, `listener`, `orchestrator`, `conductor`, `songwriter` |
| `studio` | anything |

| Package | Modules | One-line purpose |
|---|---|---|
| `duet` (top) | `protocol`, `record`, `clock`, `errors`, `progress` | The Conductor ↔ Player contract, the performance record, the Hub clock, the problems a request can have, progress reports |
| `duet.music` | `pitch`, `timing`, `song`, `track` | The vocabulary: notes and the pianist's range, time, the song model, a note on a source's track before casting |
| `duet.instruments` | `instrument`, `profile`, `kinematics`, `reachability`, `calibration`, `lights`, `profiles/` | What each instrument is and can do: its YAML description, motion physics, the notes a rig has and how soon one can follow another (as it says, or worked out), calibration from a recording, and the lights on the strip over a keyboard: which LEDs, in which colour |
| `duet.songwriter` | `compose/`, `audio/`, `melody/`, `midi_io`, `arrange_midi`, `variations`, `copyright`, `evaluation`, `respond`, `excerpt` | Every way of getting a song: ChatGPT, MIDI (as written, or arranged into a duet: `arrange_midi`, with the piano part from the orchestrator's `for_piano`), a recording (`audio/` transcribes it to MIDI only; MIDI import makes the duet), a variation, a quick answer for call and response; the opening of a piece too long to arrange (`excerpt`); the melody guard; measuring the composer; and finding the tune in a piece's notes, whoever plays it (`melody/`), once for each song: it is kept with the song (`melody/kept`), whatever finder comes later, and `tools/melodies.py` compares the examples' saved ones with what the finder finds now |
| `duet.repertoire` | `storage`, `songs` | The store (entries by kind and id), and songs with versions, forks and search, as plain functions over it; each song's original and melody are part of its entry, so they go when it does |
| `duet.orchestrator` | `performers`, `fitting`, `ensemble`, `feasibility`, `difficulty`, `repair`, `for_piano`, `left_hand`, `accompaniment`, `passages`, `timelines`, `plan`, `planfile`, `midi_bot` | Adapt a song to the piano alone (`for_piano`: its tune, as the songwriter found it, over a left hand chosen from its other notes by `left_hand`, on the chords `accompaniment` reads in it; a tune with nothing under it stays a tune), cast the parts, check and repair them, fit a song to the rig that plays it (`fitting`: its carriage and the keys its board lights, the notes moved in `passages`), write the timelines, build the protocol commands (`Plan`), save them as a plan file (`PlanFile`, `plan_file`) |
| `duet.conductor` | `perform`, `ahead`, `follow`, `watcher`, `stopping`, `session`, `live`, `boards`, `microphone`, `recording`, `practices`, `practice`, `practice_log`, `rigs`, `link/` (`link`, `gateway`, `lines`, `clock`, `limits`, `features`, `dialed`, `reports`) | Run a plan in real time (play, wait, follow; in wait mode `ahead` hears the notes played early), telling whoever follows it (`Watcher`); call and response; the same on real boards (`live`, on `boards`, heard by their `microphone`), and recording the script; the practices a server runs (`practices`), each with its log and how it ended (`practice`), on a rig at a link or a simulated one of its own (`rigs`); the link to the rigs, also those that dial the site (`dialed`), and what a simulated rig's hardware reports on it (`reports`) |
| `duet.listener` | `listening`, `mic`, `expected`, `keyboard`, `rig_ears`, `basic_pitch`, `recording`, `hearing_check` | Key input: MIDI keys, a microphone (naming any note, or hearing the notes waited for), a keyboard's own sound as learned, the rig's microphone, simulated pianists; the Microphone page's recording script, and scoring the listeners on its recordings |
| `duet.teacher` | `grading`, `pedagogy`, `learning` | Grade a record, the skill model, lessons |
| `duet.rig_sim` | `rig`, `carriage_plan`, `server`, `audio`, `view`, `firmware`, `firmware_ears`, `firmware_lab`, `play`, `program`, `sandbox`, `reaper` | A simulated player and instruments, for tests and `duet device-sim`, what they sound like (`duet play --sim --audio`) and an animated page of them playing (`duet play --sim --view`), also replayed on the firmware's own core to compare (`--firmware`), and a recording heard by its ears (`duet hearing-check --rig-ears`); changed core files built, tested and played (`duet firmware-test`, the Studio's firmware lab) in a `sandbox` (its launcher: `reaper`); the simulated rig as a `program`, started and stopped at need |
| `duet.studio` | `api/`, `cli/` (commands about `songs`, `playing`, the `rig`), `jobs`, `system_check/`, `architecture`, `release` | The outside interfaces (`api/app.py` only wires; routes live in `api/routes/`, one module per area; `api/transcriber.py` is also the transcription service, an app of its own), the system check, and the description of the system's components and the firmware's objects that the diagrams and the pages share; which commit runs here (`release`) |

### Firmware (`firmware/lib/duet_core/src/`)

Its objects, what each does, and the interfaces (`Hal`, `Sink`, `Setlist`,
`SettingsStore`, `Orchestrator`) through which the same core runs on the ESP32, in the
simulator and on a PC:

![The rig firmware's objects](images/firmware-objects.svg)

Besides the files in the [component table](architecture.md#the-components-and-their-contracts): the Player speaks the protocol through
`duet_protocol`; the Instruments' scheduler keeps its queue (`duet_queue.hpp`), answers
the commands and owns the e-stop and the watchdog, while each instrument runs its own
commands and keeps its own hardware safe, on its own part of `Hal` (`CarriageHal`,
`LedStripHal`, `MidiOutHal`, and the microphone's `MicrophoneHal` in `duet_hal.hpp`; the boards' pins in `firmware/boards/`).
The Setlist is `Setlist` and `MemorySetlist` (`duet_setlist.hpp`) or `FlashSetlist`, up to
`kSetlistSlots` plans. Orchestrator Lite also has the instrument table
(`duet_instrument_table.hpp`) and is installed by `firmware/src/rig_orchestrator.h`; the
Rig panel calls it through the `Orchestrator` interface. The xylophone demo
(`duet_xylophone_demo`) stands apart from all of these: a firmware of its own
(`xylophone-demo`) that homes the carriage and plays one built-in song through
`CarriageStriker`. The
[firmware README](../firmware/README.md#layout) lists the rest of the files.

## Extension points

Each of these is a small interface with a fake implementation in the tests, so tests
never need the network, a GPU or hardware.

| Interface | Where | Real implementations | Test stand-in |
|---|---|---|---|
| `Composer.write(system, messages)` | `songwriter/compose/composer.py` | `ChatGPTComposer` | `ScriptedComposer` |
| `Transcriber.transcribe(path, progress)` | `songwriter/audio/pipeline.py` | `SheetSage2`, `RemoteTranscriber` (the transcription service, `studio/api/transcriber.py`) | `SheetSage2` with a `FakeSheetSage2` model (`tests/helpers.py`) |
| `Rig` (opened, greeting, refusal) | `conductor/rigs.py` | `LinkedRig`, `SimulatedRigs` | `LinkedRig` to the firmware as a PC program |
| `Watcher` (planned, timed, …) | `conductor/watcher.py` | `Practice` | a subclass that stops it |
| `Answers` (predict_first, answer) | `conductor/session.py` | `PhraseAnswers` (`songwriter/respond.py`) | the same |
| `Player.send(msg)` | `conductor/perform.py` | `DeviceGateway` | `SimulatedRig` |
| `KeyInput` (poll, wait_for) | `listener/listening.py` | `MidiKeys` (`midi_keys`), `MicKeys` (`Microphone.keys`) | `SimulatedPianist`, `TempoPianist`, `PhrasePianist` |
| `Instrument` (C++): `refuses`, `run`, `poll`, `check`, `busy`, `at_rest`, `quiet`, `cancel`, `distrust` | `firmware/lib/duet_core/src/duet_instrument.hpp` | `CarriageStriker`, `LedStrip`, `MidiOut` | the same classes, on `SimHal` |
| `CarriageHal`, `LedStripHal`, `MidiOutHal` (C++), together `Hal` | `firmware/lib/duet_core/src/duet_hal.hpp` | `Esp32Hal` | `SimHal`, `ReportingHal` |
