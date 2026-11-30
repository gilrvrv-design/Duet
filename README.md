# Duet

Back end for **Duet**: you describe a song (or hand it an audio file), the system writes it as a duet,
a robot plays one part on eight tuned glass bottles, and you play the other on a piano by following a strip of lights.

## Documentation

| Read this | When you want to |
|---|---|
| [Web page](site/) ([xylophonebot.com](https://xylophonebot.com/)) | see what Duet is, with photos of the rig and the build video |
| [Architecture](docs/architecture.md) | understand how the code fits together, with diagrams |
| [Components](docs/design/components.md) | see the components (songwriter, orchestrator, conductor, player...) and their contracts |
| [Device protocol](docs/device-protocol.md) | know exactly what the Hub and the rig say to each other |
| [Device API](docs/device-api.md) | use the rig's own page and HTTP API |
| [Rig guide](docs/rig-guide.md) | wire, flash, test, calibrate and troubleshoot the rig |
| [Functional spec](docs/backend-functional-spec.md) | see what the back end must do, and what is built |
| [Firmware README](firmware/README.md) | build the firmware and its native tests, or try your own firmware code in the firmware lab |
| [Development tools](#development-tools) | run and test everything without the rig: simulators, emulators, stand-ins |

## Try it end to end, without hardware

One command runs the Hub and a rig together: the rig is the firmware's own C++ core,
built as a PC program on simulated hardware, and the Hub plays on it exactly as it plays
on the ESP32. Open the server in a browser, on a computer or a phone: pick a song (or add
one from a MIDI file, or ask the Songwriter), choose Listen, Wait for me or Follow me,
and play the piano part on the page while the rig plays the bottles. The page draws the
rig as it reports what its hardware does, and the Teacher says how it went.

- **GitHub Codespaces** (nothing to install): on the repository's page, press Code,
  Codespaces, Create codespace. It builds everything and opens the page (port 8000).
  To write new songs, add an `ANTHROPIC_API_KEY` Codespaces secret first.
- **Fly.io** (a public site that sleeps when nobody plays; `fly.toml`), set up from a
  browser, a phone's included: at fly.io, launch an app from this GitHub repository's
  `main` branch and turn on deploy on push; each push then redeploys. To write new songs, add the app secret
  `ANTHROPIC_API_KEY` (the app's Secrets page).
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
Microphone input (playing a real piano near the phone) is planned, not built yet.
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

## Command line

Check whether the robot can play a song, and see the pianist's level:

```bash
duet check examples/rain-on-the-bottles.json
```

Perform it on the simulated rig:

```bash
duet play examples/rain-on-the-bottles.json --sim
```

Practise in wait mode: the robot pauses at each of your notes until you play it, then grades you.
Use `--midi-in "<port name>"` with a MIDI keyboard; without it a simulated pianist plays:

```bash
duet play examples/rain-on-the-bottles.json --sim --wait
```

Or in follow mode, where the robot keeps your tempo (here a simulated pianist plays 10% slower than written):

```bash
duet play examples/rain-on-the-bottles.json --sim --follow --stretch 1.1
```

With an acoustic piano, add `--mic` (`make install` installs it; on Linux it also needs PortAudio, `apt install libportaudio2`); the listener ignores the bottles:

```bash
duet play examples/rain-on-the-bottles.json --sim --wait --mic
```

On the rig, the same modes work with `--device` in place of `--sim` (Ctrl-C stops it, and
the rig goes quiet):

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 --wait --midi-in "<port name>"
```

A rig plugged into this computer over USB is `--device serial:///dev/cu.usbserial-0001`
(Mac; `serial:///dev/ttyUSB0` on Linux, `serial://COM3` on Windows). One ESP32 plays the
bottles and lights the piano; if the piano is too far from the xylophone for the strip's
data wire, its lights can have a board of their own, used only while the Hub plays:
`--lights serial:///dev/<port>` ([rig guide](docs/rig-guide.md#optional-a-second-board-for-the-pianos-lights)).

Play one part alone: `--only robot` for the bottles solo, `--only pianist` to practise
your part with the light guide (and grading, in wait or follow mode):

```bash
duet play examples/rain-on-the-bottles.json --sim --only pianist --wait
```

Play without a PC: store a plan in the rig's setlist once, then press its play button. The
Hub plans the song at upload time; the ESP32 homes and plays it on its own:

```bash
duet upload examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765 --slot 0
```

Or write a plan file, and load it from the rig's own page (`http://duet-rig-1.local`, "Load
a plan file"), with no Hub or server running:

```bash
duet plan examples/rain-on-the-bottles.json -o rain.plan
```

Make a variation: `slower`, `faster`, `easier` and `swap` are instant; anything else ("in a minor key") asks Claude to edit the duet:

```bash
duet vary examples/rain-on-the-bottles.json easier rain-easier.json
```

A digital piano can be played by a bot too: set a part's `"performer": "bot"` on `piano-88`
and the device sends that part to the piano over MIDI (the rig's MIDI FeatherWing), while the
carriage plays the bottles.

Play a multi-track MIDI file as an ensemble: each line goes to the instrument that fits it best
(bottles, a robot glockenspiel and the pianist here):

```bash
duet ensemble trio.mid --robots bottles-v1,glock-v1 --pianist C2-C5 --sim
```

Teach me this song: lesson steps from a recording, from the easiest part slowly up to your target level:

```bash
duet teach my-song.m4a --target 3 --out lesson
```

Jam in call and response: you play a two-bar phrase, the robot answers with a variation of it
(`--midi-in` or `--mic` for a real piano; without them a simulated pianist plays):

```bash
duet jam --turns 4 --tempo 90
```

Save a performance record while you play (`duet play ... --record take.json`), and grade it
later:

```bash
duet grade take.json
```

Or grade a MIDI recording of the pianist part against the song:

```bash
duet grade examples/rain-on-the-bottles.json my-take.mid
```

Make an unplayable song playable, or convert between song JSON and MIDI:

```bash
duet repair song.mid song-fixed.json
```

```bash
duet convert examples/rain-on-the-bottles.json rain.mid
```

Turn a recording (humming, a single instrument, or a song) into MIDI and a playable duet:

```bash
duet transcribe hum.m4a hum.mid --duet hum-duet.json --difficulty 1
```

Calibrate the rig: play the sweep on the rig while recording it with a microphone, then measure the recording.
Every other command accepts the result with `--robot calibrated.yaml`, given before the
command (`duet --robot calibrated.yaml play song.json --sim`):

```bash
duet sweep sweep.json
```

```bash
duet calibrate sweep-recording.wav --out calibrated.yaml
```

Line up the LED strip with the keys: `duet calibrate-lights --device <link>` lights every C
([rig guide](docs/rig-guide.md#the-led-strip-over-the-keys)).

Compose a duet from a text request with Claude (needs Anthropic credentials; set `DUET_MODEL` to change the model):

```bash
duet compose "a gentle lullaby in 3/4" lullaby.mid --difficulty 1 --bars 8
```

Measure composition quality (calls Claude for every case, so it costs money; `--limit` runs fewer).
Save a run as the baseline, then gate prompt or model changes against it:

```bash
duet eval --out evals/baseline.json
```

```bash
duet eval --baseline evals/baseline.json
```

## API

```bash
make serve
```

It serves the songs in `examples/`. Set `DUET_DB=duet.db` to keep data in SQLite (default: in memory). Then open http://127.0.0.1:8000/docs. Main endpoints: `/v1/songs`, `/v1/songs/import`, `/v1/compositions`,
`/v1/transcriptions`, `/v1/transcriptions/{tid}/arrangements` and `/v1/performances`
(grades a performance record).

The [firmware lab](firmware/README.md#firmware-lab-try-your-own-firmware-code) builds,
tests and plays your own changes to the rig's firmware, from `duet firmware-test` or the
server's `/v1/firmware-lab` page. For the rig's page to use the server, see the
[device API](docs/device-api.md#servers).

## Optional full-mix transcription

Separating full songs into instruments uses Demucs and Basic Pitch, which bring large ML frameworks:

```bash
uv pip install demucs basic-pitch
```

`make install` keeps the environment exactly as `uv.lock` says, so it removes them again:
install them after it.

Without them, songs are transcribed with the melody route and a warning.

## Development tools

Everything can be run and tested without the rig. The
[test setup](docs/images/test-setup.svg) shows what stands in for what.

**A rig without hardware.** Each speaks protocol 6, so the Hub drives it like a real rig.

| Tool | What it is | Run it |
|---|---|---|
| Simulated rig | Python physics model of the carriage, striker and home sensor, with the firmware's safety rules and fault codes; it can be heard (`--audio`), watched as an animated page (`--view`), and replayed on the firmware's C++ core (`--firmware`) ([more](docs/backend-functional-spec.md#91-digital-twin)) | `duet device-sim`; `duet play song.json --sim --audio duet.wav`; `duet play song.json --sim --wait --carriage 12000 --view duet.html`; replay it on the firmware's own core with `--firmware firmware/build/duet_core_cli` (after `make -C firmware build/duet_core_cli`) |
| Native device | The C++ firmware core as a Linux program: the rig's page, device API and serial link over TCP; built with and without Orchestrator Lite | `make -C firmware device` |
| QEMU | The real ESP32 image on Espressif's emulator, driven by the Hub ([firmware/QEMU.md](firmware/QEMU.md)) | `make qemu-test` |
| Wokwi | The real firmware on a virtual board with the stepper, solenoid, sensor and LEDs wired ([firmware/WOKWI.md](firmware/WOKWI.md)) | Wokwi for VS Code |

**Stand-ins for people and services.** `SimulatedPianist`, `TempoPianist` and
`PhrasePianist` (`duet.listener.listening`) play the pianist's part: with set timing errors,
with tempo drift (follow mode), and in phrases (call and response). A fake Claude client
and a fake stem separator keep the tests off the network and off the GPU.

**Checks between the two languages.** The conformance suite (`tests/conformance/`) checks
that the rig's C++ core gives the Hub's answers
([Orchestrator Full and Lite](docs/architecture.md#orchestrator-full-and-lite)); the core's
own tests and fuzzer are in the [firmware README](firmware/README.md#build).

**Build and documentation tools.**

| Tool | What it does |
|---|---|
| `firmware/tools/embed_web.py` | Compresses the rig's page into the firmware |
| `firmware/tools/embed_instruments.py` (`make -C firmware instruments`) | Compiles the Hub's instrument files into the firmware; a test fails while it is out of date |
| `tools/make_doc_images.py` | Draws the LED-strip and rig-layout figures from the instrument files |
| `tools/make_architecture_diagram.py` | Draws the system architecture and test setup diagrams |

A test fails while a generated figure (`led-strip`, `rig-layout`, `system-architecture`,
`test-setup`) differs from what its tool draws. The others (`strike-timeline`,
`wire-timeline` and the `wiring` diagrams) are drawn by hand.

**Coverage.** `make coverage` reports which lines and branches the tests run: the Hub
with pytest-cov (`build/coverage/python/index.html`), the firmware core with gcov through
gcovr, from its own tests and the fuzzer (`firmware/build/coverage/index.html`).

**Property tests.** `tests/test_properties.py` uses Hypothesis to check what must hold for
every song, not just the examples: repair always ends playable, "easier" always lowers
the level, songs survive JSON and MIDI, every timed message survives the wire, and a
repaired song plays on the simulated rig with no fault and every note on time. A
failure is shrunk to its smallest example.

CI (`.github/workflows/ci.yml`) runs `make check` and compiles the firmware for every
board.
