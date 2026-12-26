# Duet

Back end for **Duet**: you describe a song (or hand it an audio file), the system writes it as a duet,
a robot plays one part on eight tuned glass bottles, and you play the other on a piano by following a strip of lights.

## Documentation

| Read this | When you want to |
|---|---|
| [Web page](https://xylophonebot.com/) ([its source](https://github.com/gilrvrv-design/xylophonebot)) | see what Duet is, with photos of the rig and the build video |
| [Architecture](docs/architecture.md) | understand how the code fits together, with diagrams |
| [How the Hub works](docs/internals.md) | follow a song through check, repair, plan, the conductor, jobs and time |
| [Modules](docs/modules.md) | find which package or file does what, and the extension points |
| [Command line](docs/cli.md) | run the `duet` commands and the server's API |
| [Components](docs/design/components.md) | see the components (songwriter, orchestrator, conductor, player...) and their contracts |
| [Configuration](docs/configuration.md) | see every setting, with its default: the Hub's, the tests' and the firmware's boards and build flags |
| [Device protocol](docs/device-protocol.md) | know exactly what the Hub and the rig say to each other |
| [Device API](docs/device-api.md) | use the rig's own page and HTTP API |
| [Rig guide](docs/rig-guide.md) | wire, flash, test, calibrate and troubleshoot the rig |
| [Functional spec](docs/backend-functional-spec.md) | see what the back end must do, and what is built |
| [Play page spec](docs/play-page-functional-spec.md) | see what the Play page must do, and the flows a person takes through it |
| [Firmware README](firmware/README.md) | build the firmware and its native tests, or try your own firmware code in the firmware lab |
| [QEMU](firmware/QEMU.md) | run the real ESP32 image on an emulator, driven by the Hub |
| [Wokwi](firmware/WOKWI.md) | run the real firmware on a virtual board |
| [KeyGlow Dock](hardware/keyglow-dock/README.md) | print and assemble the casing under the portable keyboard that holds the piano rig's electronics |
| [ESP32 first](docs/design/esp-first.md) | see why the ESP32 is the product, with instruments as data and many boards |
| [Basic Pitch](docs/design/basic-pitch.md) | see how a note model compares with the present listeners |
| [Testing](docs/testing.md) | see how it is tested, and run everything without the rig: simulators, emulators, stand-ins |

## Try it end to end, without hardware

One command runs the Hub and a rig together: the rig is the firmware's own C++ core,
built as a PC program on simulated hardware, and the Hub plays on it exactly as it plays
on the ESP32. Open the server in a browser, on a computer or a phone: pick a song (or add
one from a MIDI file or a recording, or ask the Songwriter), choose Listen, Wait or Follow,
and play the piano part on the page while the rig plays the bottles. The page draws the
rig as it reports what its hardware does, and the Teacher says how it went.

- **GitHub Codespaces** (nothing to install): on the repository's page, press Code,
  Codespaces, Create codespace. It builds everything and opens the page (port 8000).
  To write new songs, add a `CHATGPT_Midi_Converter` (OpenAI) or `ANTHROPIC_API_KEY`
  Codespaces secret first.
- **Fly.io** (https://duet-p8mykg.fly.dev, `fly.toml`; it sleeps when nobody uses it).
  Each push to `main` deploys (the app's GitHub connection on fly.io). To write new
  songs ("Describe a song"), add the app secret `CHATGPT_Midi_Converter` (OpenAI), or
  `ANTHROPIC_API_KEY` (the app's Secrets page on fly.io).
  Recordings are transcribed by a second app, started only for them
  ([the transcription service on Fly](docs/cli.md#the-transcription-service-on-fly)).
- **Docker** (any other host that runs a container):

  ```bash
  docker build -t duet . && docker run -p 8000:8000 -e ANTHROPIC_API_KEY duet
  ```

- **From a checkout**, after `make install`:

  ```bash
  python tools/serve_with_rig.py
  ```

One person plays at a time, by design: a second is told the rig is busy until the first
practice ends ([why](docs/architecture.md#where-it-runs)).
An acoustic piano is heard through the rig's microphone (`duet play --mic`).
The page's piano sound is the Salamander Grand Piano by Alexander Holm
([CC BY 3.0](https://creativecommons.org/licenses/by/3.0/)), as trimmed for
[KeyGlow](https://github.com/gilrvrv-design/KeyGlow).

## Setup

Needs Python 3.12+, [uv](https://docs.astral.sh/uv/) and FFmpeg (for MP3, M4A and video files).

```bash
make install
```

This installs exactly the versions pinned in `uv.lock`. After changing dependencies in
`pyproject.toml`, run `uv lock` and commit the new lockfile.

```bash
source .venv/bin/activate
```

The browser tests of the rig's web app need Chromium once:

```bash
playwright install chromium
```

```bash
make check
```

To use a Chromium that is already installed, set `DUET_CHROMIUM` to its path.

Recordings to MIDI need SheetSage2, an optional extra, or the transcription service
([SheetSage2: audio to MIDI](docs/cli.md#sheetsage2-audio-to-midi); its weights are
CC BY-NC 4.0, non-commercial).

## Command line

The `duet` commands, the server and its API are in the [command line](docs/cli.md) guide.
