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
a request (with ChatGPT), imports a MIDI file or song JSON, or transcribes a recording to
MIDI and imports that, so a recording becomes a duet exactly as a MIDI file does. The
**rig** (an ESP32) plays two instruments. The bot plays the **bottle xylophone**
(`bottles-v1`): a stepper and belt move the carriage, a solenoid strikes the tuned glass
bottles, a home sensor finds position 0, and on the bench a distance sensor checks there is a
bottle to strike. The pianist plays the **piano** (`piano-88`),
guided by the LED strip over its keys. The Hub and the rig talk
[protocol 9](device-protocol.md) on the local network or over USB. The
rig also works alone: its own page, served to any browser on the network, plays the plans
in its setlist, and on the lite builds plans a MIDI file itself. The diagram is drawn by
`tools/make_architecture_diagram.py`; a test fails if it is out of date.

The site names each ESP32 for what it plays: the **bottle rig** (the carriage, the
striker and the bottles) and the **piano rig** (the piano's own board, the SP805E: the LED
strip over the keys and the microphone). Either one alone is "the rig".

## The big picture

A **songwriter** writes a **song** (song JSON, `duet-song/3`). The **repertoire** keeps
it, on the server or, for a song added on the Play page, in the browser. The
**orchestrator** plans it for the instruments: it makes the piano's part from the song's
melody, checks each part against its instrument and the pianist's level, repairs it if needed, and writes each instrument's
timeline as a **plan** (protocol commands). The **conductor** runs the plan with the
rig's **player** and **instruments**, while the **listener** hears the pianist. The
conductor returns a **performance record**, and the **teacher** grades it and picks the
next lesson (through the API: no page asks for one yet). A plan can also be saved as a **plan file** and kept in the rig's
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

    songwriter["Songwriter<br/>transcribe → read notes → find the melody (model: melodyline)<br/>→ arrange (ChatGPT), or compose (ChatGPT)"]
    subgraph repertoire["Repertoire"]
        server[("Server<br/>its songs and their versions")]
        browser[("Browser<br/>songs added on this device")]
    end


    subgraph orch["Orchestrator"]
        piano["Piano part<br/>the melody, over a left hand at the level"]
        check["Check<br/>robot physics + pianist level"]
        repair["Repair<br/>fold · shift · drop · slow"]
        plans["Plan<br/>moves + strikes · LED cues"]
    end

    conductor["Conductor<br/>play · wait · follow"]
    listener["Listener<br/>MIDI keys · page keys · notes the rig heard"]
    teacher["Teacher<br/>grades each note"]

    subgraph rig["Rig"]
        player["Player"]
        instruments["Instruments"]
        setlist[("Setlist")]
    end

    prompt --> songwriter
    audio -->|"transcribed to MIDI:<br/>tune, metre, bar lines"| midi
    midi --> songwriter
    json --> songwriter
    phrase --> songwriter
    songwriter -->|"song and its melody"| server
    songwriter -->|"song added on the Play page"| browser
    server -->|"song and its melody"| piano
    browser -->|"song, sent with the practice"| piano
    piano --> check
    check -->|"problems"| repair
    repair --> check
    check -->|"playable"| plans
    plans -->|"plan"| conductor
    plans -->|"plan file"| setlist
    listener -->|"played notes"| conductor
    conductor -->|"protocol 9"| player
    setlist --> player
    player --> instruments
    conductor -->|"performance record;<br/>notes so far, as it plays"| teacher
    teacher -->|"live grades"| conductor
```

## The components and their contracts

| Component | Job | Code |
|---|---|---|
| **Songwriter** | Get a song written for both instruments, from a request, a recording or a score file; find its melody, note by note, whoever plays it, once a song. The model that judges each note is melodyline: decision trees learned from other people's music, read from about 400 clues a note, kept and measured in its own repository (github.com/gilrvrv-design/melodyline) | `duet.songwriter` (the melody: `duet.songwriter.melody`) |
| **Repertoire** | Keep every song, its melody and the file it was made from with it, until it is removed: on the server, with versions, forks and search; in the browser, the songs a person adds on the Play page, which the live site does not store | `duet.repertoire`; `src/duet/studio/api/play/kept_songs.js` |
| **Orchestrator Full** | Make the piano's part from the song's melody, cast the parts, check and repair each for its instrument, write the plan | `duet.orchestrator` |
| **Orchestrator Lite** (optional) | Plan a two-part MIDI file on the rig, with no server | `duet_plan`, `duet_orchestrator_lite` and `duet_midi` in `firmware/lib/duet_core/src/` |
| **Setlist** | Keep the plans a rig can play now (8 slots) | `duet_setlist.hpp`, `firmware/src/flash_setlist.h` |
| **Conductor** | Run a plan in real time: prepare, count in, send ahead, wait for or follow the pianist, coordinate several rigs | `duet.conductor` (the link to the rigs: `duet.conductor.link`) |
| **Player** | Play a plan on the rig's clock, streamed or from the setlist | `duet_player` |
| **Instruments** | Make the sound and show the guide, within the hardware's limits | `duet_instruments` (the scheduler) and one class per instrument (`duet_carriage_striker`, with `duet_carriage_plan` to work out a note's move and strike; `duet_led_strip.hpp`, `duet_midi_out.hpp`) on the rig; their descriptions in `duet.instruments` |
| **Listener** | Hear the pianist: MIDI keys, the page's keys, or the board's microphone (one, on the piano's board), named on the board or on the Hub ([where](configuration.md#where-the-pianist-is-heard)) | `duet.listener`; on the board `duet_hearing` and `firmware/src/esp32_microphone.h` |
| **Teacher** | Grade a performance, keep the skill model, choose the next lesson | `duet.teacher` |
| **Rig panel** | The rig's page and device API | `duet_panel`, `firmware/web/` |
| **Studio API** | The REST API and the command line | `duet.studio` |

| From → to | What | Format |
|---|---|---|
| Songwriter → Repertoire → Orchestrator | song: on the site every one goes through a repertoire, the server's or the browser's, and the browser sends its song with the practice (the command line plays a file as it is given, and call and response answers a phrase at once) | song JSON (`duet-song/3`; `duetscore/2` and version 1 load by migration) |
| Songwriter → Repertoire → Orchestrator | the song's melody, kept with it: found again only for notes that changed | `duet.songwriter.melody.kept`: for each set of notes a tune was found in, the finder and the notes that are the tune |
| instruments' descriptions | profile | YAML (`duet-instrument/1`, in `src/duet/instruments/profiles/`) |
| Orchestrator → Setlist, Conductor | plan (the Conductor is given the song and has the Orchestrator plan it as it starts) | protocol commands; a plan file is JSON Lines: a title line, then one command per line |
| Conductor ↔ Player | commands, state | [protocol 9](device-protocol.md) over a WebSocket or a serial link, with clock sync |
| Listener → Conductor | played notes | time in µs on the Hub clock, pitch |
| Conductor → Teacher | performance record | `duet-record/2` JSON (`duet.record`): the planned notes, the played notes, the mode, the waits |
| Conductor ↔ Teacher, as it plays | the notes so far; each grade as its note's window closes, and again if a key that came late changes it | a function the Studio hands the Conductor (`Grader` in `duet.conductor.practice`), which imports nothing of the Teacher |
| Teacher → Songwriter, Orchestrator | next lesson, through the API only | CompositionRequest JSON, or a tempo factor |

### Orchestrator Full and Lite

Orchestrator Lite is a strict subset of Full: for any input within Lite's limits (two
parts, bot and pianist, on the built-in instruments, from a MIDI file, the pianist's notes
on the keyboard's keys), both give the same plan; a key off the keyboard Full fits onto it
and Lite refuses. The conformance suite in `tests/conformance/` checks this, on about a hundred files:
`test_orchestrator_lite.py` (Lite's plans equal Full's), `test_midi_reader.py` (Lite's MIDI
importer equals the songwriter's) and `test_firmware.py` (the rig's player and instruments
behave as the Hub's simulated rig, and both sides share their constants). Lite plans for
the rig's own instruments (`PROFILE_ID` and `KEYBOARD_ID` in `firmware/src/rig.h`), whose
data is compiled in from the Hub's instrument files, so a rig's own calibration still goes
through the Hub (`duet --robot calibrated.yaml plan ...`). Lite is built only with
`DUET_ORCHESTRATOR_LITE` (the `esp32-classic-lite` and `esp32-s3-lite` environments, and
the native `firmware/build/duet_device`), and the rig then reports the feature
`orchestrator-lite`.

The firmware's builds, one per board, are listed in the
[firmware README](../firmware/README.md#boards).

## Where it runs

```mermaid
flowchart TB
    subgraph cloud["Cloud (optional)"]
        chatgpt["ChatGPT (OpenAI API)<br/>arranging · composition"]
        transcriber["Transcription service<br/>SheetSage2, a Fly app of its own"]
    end

    subgraph hub["Duet Hub: laptop, Raspberry Pi or the cloud (Fly)"]
        studio["Studio<br/>duet CLI · REST API + jobs"]
        db[("Repertoire: server<br/>SQLite store")]
        sw["Songwriter"]
        orchfull["Orchestrator Full"]
        cond["Conductor<br/>link: gateway · clock sync"]
        listen["Listener<br/>MIDI keyboard · page keys · notes the rig heard"]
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
        mic["Microphone<br/>(piano rig)"]
        ears["Ears<br/>hearing on the board"]
    end

    browserpage["Phone or browser<br/>the Play page"] --- kept[("Repertoire: browser<br/>songs added on this device")]
    browserpage -->|"HTTPS"| studio
    browser["Browser on the LAN"] -->|"HTTP"| panel
    studio --- db
    studio --> sw
    studio --> orchfull
    studio --> cond
    studio --> teach
    sw -->|"HTTPS"| chatgpt
    sw -->|"recording<br/>(Fly private network)"| transcriber
    listen --> cond
    cond <-->|"WebSocket on the LAN, USB serial,<br/>or the rig dials the server (rig://)"| play
    panel --> lite
    lite --> setl
    panel --> play
    setl --> play
    play --> inst
    inst --> motor
    inst --> sol
    sensor --> inst
    inst --> leds
    mic --> ears
    ears -->|"heard notes"| listen
    mic -->|"sound, when heard on the Hub<br/>(always for a dialed board)"| listen
```

Every command is sent ahead of time with an absolute time stamp, so a note is not late
for a short delay on the network: the local one, or the internet for a rig that dials the
server.

**Without hardware.** To try Duet, the Hub and a rig run together on one machine or in
one container (`tools/serve_with_rig.py`, the `Dockerfile`, `.devcontainer`): the rig is
the firmware's own core built as a PC program, on simulated hardware, linked to the Hub
over TCP as a serial rig is. The Hub's play page (`GET /`) lets a person play the piano
part in the browser: its keys reach the Listener, and the rig's hardware reports reach
the page live (`/v1/live/{id}/stream`). The page lights each part a note goes through as
it works (the piano heard, the Conductor, the carriage, the solenoid, the bottle) and
marks one that is late or that the rig reports a fault about.

**One practice at a time on each rig (a design decision).** A
board takes one Hub at a time, and a Hub drives one rig per performance, so the server
runs one practice at a time on each board: another is refused with `PRACTICE_BUSY`, or
takes it over when asked to (the Play page's Start). Practices on different boards play at
the same time. A server that lets people try Duet without hardware
(`tools/serve_with_rig.py`) has a simulated rig for each practice: started with it and
stopped after it, at most `DUET_RIGS` at once, so nobody stops anybody else's song
([decisions](design/components.md#decisions-taken-here-and-why)).

## Read next

- [How the Hub works](internals.md): the song, check, repair and plan, the conductor,
  background jobs and time.
- [Modules](modules.md): the module map, the firmware's files and the extension points.
- [Testing](testing.md): how it is tested, and the development tools.
- [Command line](cli.md): the `duet` commands and the server's API.
