# Components: the system named after a band

Duet is described here as a band: a **songwriter** writes a song, an **orchestrator**
plans it for the instruments, a **conductor** runs the plan with the **players** and the
**instruments**, a **listener** hears the pianist, and a **teacher** grades them and picks
the next lesson. The **repertoire** keeps the songs; each rig's **setlist** keeps the
plans it can play now. This document defines each component and says where each one
runs. Their contracts, the code behind each and the import rules are in the
[architecture](../architecture.md#the-components-and-their-contracts).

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
rig. Only the Orchestrator has two: Orchestrator Lite plans a MIDI file on the rig with no
server, and the conformance suite holds it equal to Full
([Orchestrator Full and Lite](../architecture.md#orchestrator-full-and-lite)).

The other components that looked duplicated are different components, not profiles:
the Conductor decides *when*, the Player *does it*; the Repertoire *keeps* songs, the
Setlist *holds* the plans for now; the Instruments *play*, the Listener *hears*.

## Where the code goes

Python: one package per component in `src/duet/`, with the vocabulary the components
share (pitch, time, the song model, instruments) in `music` and `instruments`
([module map](../modules.md#module-map), with the import rules that
`tests/test_architecture.py` checks). Firmware: `firmware/lib/duet_core/`
([its components](../modules.md#firmware-firmwarelibduet_coresrc)).

## Decisions taken here, and why

- **Packages by component, not by layer.** A component is the unit people reason about
  and test; a package per component makes its boundary visible in imports.
- **Song for the music, plan for the compiled file.** "Song file" meant the compiled
  file, which hid the most important boundary in the system.
- **No compatibility shims.** When the code was refactored into these components,
  names changed outright, with no aliases for the old ones: old names would only add
  code to delete later.
- **One practice at a time on each rig, and a simulated rig for each practice.** A real
  board plays one practice at a time; another asked for meanwhile is refused
  (PRACTICE_BUSY) or takes it over ([why](../architecture.md#where-it-runs)). Until
  2026-12-24 the simulated rig was one too, and one visitor's Start stopped another's
  song, and the check after a deploy. A simulated rig costs little to start (about 10 ms
  and 16 MB) but keeps a tenth of a processor busy even when it plays nothing, so there is
  one per practice, not per visitor, and none while nobody plays.
- **The Orchestrator keeps two profiles.** Lite lets a rig plan a MIDI file alone. A
  shared kernel was tried, to write the planning rules once: build the C++ core as a
  Python extension and let Orchestrator Full call it for what Lite covers. A pybind11
  extension of Lite's planning (the MIDI reader and `plan_song`, about 40 lines of
  binding) built in 7 s into a 335 KB module. On the example and 60 random duets its
  plans were identical to Full's (61 of 61), at 0.3 ms per file against Full's 3.9 ms.
  But Full does more than Lite (any number of parts and instruments, song JSON in,
  ensembles), so it could hand Lite only the duo case and would keep its own rules for
  the rest: the rules would still be written twice. And the Hub would stop being pure
  Python: every install and CI run would need a C++ toolchain. The conformance suite
  already holds the two equal at little cost, so Lite and Full stay separate
  implementations. Revisit if the planning rules start changing often, or if Full's
  general rules move to C++.

## Out of scope

- A MIDI keyboard plugged into the rig (MIDI in on the rig's board), which would let the
  rig's player hear the pianist and run wait mode without a server.
- Rig-to-rig clock sync for ensembles without a server.
- A Lite profile of the Conductor or the Teacher.
