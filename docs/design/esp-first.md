# Design: the ESP32 as the product, instruments as data, many boards

Status: built. The components named here are defined in [components](components.md).

## Goals

1. **The ESP32's web page is the main interface.** The rig works with no PC: play the
   plans in its Setlist, or load a MIDI file. Servers add composing and transcription
   (the Songwriter), the Repertoire, lessons (the Teacher) and the adaptive modes when
   they can be reached.
2. **Instruments are data.** The bottle xylophone and the piano are two instances of one
   model. Any instrument can be played by a **bot** or by a **human**.
3. **Many boards.** Each board offers what it can; the rest is shown as unavailable,
   with the reason.

## Architecture

```mermaid
flowchart LR
    browser["Browser<br/>phone or laptop"]
    subgraph esp["ESP32 (any supported board)"]
        app["Rig panel: web app<br/>static files in flash"]
        api["Rig panel: device API<br/>setlist · info · play"]
        lite["Orchestrator Lite (optional)<br/>MIDI → plan"]
        core["Player · Instruments · Setlist<br/>timing · safety"]
        board["Board layer<br/>pins · drivers · features"]
        app --- api --- core --- board
        api --- lite
    end
    subgraph servers["Server(s), optional"]
        svc["Songwriter · Repertoire · Teacher ·<br/>Orchestrator Full · Conductor"]
    end
    browser -->|"http://duet-rig-1.local"| app
    browser -->|"HTTPS, CORS"| svc
    svc -->|"plans, live commands"| api
```

- **The browser talks to servers, not the ESP32.** The ESP32's memory and real-time
  loop are not spent on long requests. Servers allow the rig page's origin (CORS); the
  page checks each configured server's `/v1/health` when it starts.
- **With a server:** results reach the rig as plans in its Setlist (the `plan` upload
  message, or `PUT /api/setlist/<k>`), or as a live performance that the Conductor
  streams to the Player.
- **Without one:** play the plans in the Setlist, or load a plan from the page. Every
  board takes a **plan file**: one the Hub wrote (`duet plan`), already planned for the
  rig. A board built with the optional **Orchestrator Lite** also takes a MIDI file, and
  plans it itself. Orchestrator Lite costs flash and RAM, so whoever builds the firmware
  chooses whether to install it: the build flag `DUET_ORCHESTRATOR_LITE`, set by the
  environments `esp32-classic-lite` and `esp32-s3-lite`. The board reports it as the
  `orchestrator-lite` feature, and the page offers MIDI files only where it is.
- **First boot:** the rig opens a setup network ("Duet-setup") with a page for the
  Wi-Fi and server addresses.
- **Browser limit:** a page served over plain `http://` cannot use the microphone or
  Web MIDI (browsers require a secure context). The Listener therefore runs on a
  server, or later on the rig itself on boards with a USB MIDI host.

## Instruments

| Concept | What it is | Examples |
|---|---|---|
| Instrument | What sounds: pitches and their layout | bottles-v1, piano-88, a glockenspiel (glock-v1), any MIDI synth |
| Performer | Who plays it: a bot or a human | bot on the bottles, human on the piano, bot on a digital piano, human on the bottles |
| Bot mechanism | How a bot plays: physical limits and the commands it needs | carriage + striker (today), MIDI out (the rig plays a digital piano), later one solenoid per bar |
| Human guide and listener | How a human is shown notes and heard | LED strip over keys or bottles, the screen; MIDI in, microphone |

- A song has **N parts**; each names an instrument and a performer. Version-1 duet
  files load as two parts: bottles played by a bot, piano played by a human.
- **Each performer owns its feasibility rule.** A bot's mechanism decides what it can
  play (travel times, polyphony, duty cycle); a human's skill level decides what they
  can play (the difficulty rules, generalised). The Orchestrator checks, repairs, rates
  and plans each part against that rule.
- **Instrument files** (`src/duet/instruments/profiles/*.yaml`, schema
  `duet-instrument/1`) say what sounds (notes, measured pitch, sound) and how it can be
  played: a `bot:` section (a mechanism and its limits) and/or a `human:` section (how
  notes are shown). An instrument offers only the performers it has a section for.
- `RobotProfile` and `KeyboardProfile` are thin, read-only views of an instrument (how
  the Orchestrator sees a carriage-striker bot, how the light guide sees a keyboard).
  They hold no facts and no rules of their own: every rule is the instrument's.
- **Bot mechanisms today:** `carriage_striker` (one striker on a moving carriage; one
  note at a time, travel takes time) and `midi_out` (the rig sends notes to a digital
  piano or synth; nothing moves, so any note in range can follow any other, and
  `polyphony` limits how many sound at once). `piano-88` has both a `human:` and a
  `bot: {mechanism: midi_out}` section, so a song can give the piano to a bot.
- **The Player exposes channels** (`carriage_striker`, `led_strip`, `midi_out`) in its
  greeting ([device protocol](../device-protocol.md)); every timed command names its
  channel. One rig can serve one moving bot and any number of MIDI bots.

## Boards

A board is a folder, `firmware/boards/<name>/board.h` (pins, identity, the features it
compiles in), plus a PlatformIO environment (chip, flash layout). The core never names a
board. The Player reports its board and features in `hello`, and the Rig panel at
`/api/info`; the page and the Hub decide from those, never from the board's name.

The boards, their flash layouts and their features are listed in the
[firmware README](../../firmware/README.md#boards). A feature is declared by a board only
once it exists in the code. A feature that does not fit a board is switched off for that
board, explicitly. CI builds every board.
