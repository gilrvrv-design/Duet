# Configuration

Every setting the Hub, the command line, the tests and the firmware read, with its default.
How to run each part is in the [README](../README.md), the [command line](cli.md) guide
and the [rig guide](rig-guide.md).

## The Hub and the command line

Environment variables. Unset means the default.

| Setting | Default | What it does |
| --- | --- | --- |
| `ANTHROPIC_API_KEY` | none | Claude credentials, to compose new songs when `CHATGPT_Midi_Converter` is not set. With neither, composing says it needs a key; the stored songs still play. |
| `DUET_MODEL` | `claude-opus-5-5` | The Claude model that composes (`duet compose --model` overrides it). |
| `DUET_DB` | in memory | A SQLite file that keeps songs, jobs and practices across restarts, e.g. `duet.db`. |
| `DUET_EXAMPLES` | none (`make serve` sets `examples`) | A folder of songs offered as featured on start. |
| `DUET_PROTECTED_MELODIES` | the built-in list alone | A YAML file of more melodies the copyright guard refuses, e.g. from a licensed catalogue. |
| `DUET_READ_ONLY` | off | `1`: no route stores what it is sent; songs are still read and practised (the live site). |
| `DUET_IDLE_STOP_S` | never | Seconds with no request, job or practice after which the server stops (the live site: `600`). |
| `DUET_DEVICE_ORIGINS` | `.local` names, `localhost` and private addresses | A regular expression for the origins of rigs' own pages allowed to call the API (CORS). |
| `DUET_RIG_LINK` | none | A rig this server plays on, which its pages offer: `tcp://host:port` or `ws://host:port`. |
| `DUET_RIG_PROGRAM` | none | Without `DUET_RIG_LINK`: the simulated rig as a PC program (`firmware/build/duet_device`), which the server starts for each practice and stops after it. `tools/serve_with_rig.py` sets it. |
| `DUET_RIGS` | 4 | How many of those play at once, at most; past it a practice is refused (`PRACTICE_BUSY`). |
| `DUET_RIG_PROFILE` | the duo's bot | That rig's carriage instrument. |
| `DUET_RIG_KEYS` | none | The rigs that may dial this server, and their keys: `<device id>=<key>`, comma-separated (docs/device-api.md, "Dialing a server"). A rig that dialed in is played as `rig://<device id>`, with its key. |
| `DUET_CARRIAGE_SPEED` | `limited` | `unlimited`: songs are planned as if the carriage moved between bottles in no time, so no song is slowed or thinned for the motor; the real carriage then arrives late on fast leaps. The striker's limits still hold. Read once, as the site or a `duet` command starts. The live site sets it for now. |
| `DUET_HEARING` | `rig` | Where the pianist is heard in the rig's microphone sound: `rig` (on the board), `hub` (the rig sends the sound and the Hub hears it, each key by its own sound where learned), `hub-typical` (as `hub`, but every key as a typical piano's) or `basic-pitch` (as `hub`, heard by [Basic Pitch](design/basic-pitch.md), on trial). `duet play --hearing` overrides it. |
| `CHATGPT_Midi_Converter` | none | The OpenAI API key with which ChatGPT arranges MIDI files (`split=chatgpt`) and composes (the Play page's "Describe a song", `POST /v1/compositions`), before Claude. Without it, those files are arranged by the rules, and the import says so. |
| `DUET_CHATGPT_MODEL` | `gpt-5.5` | The OpenAI model that arranges and composes. |
| `DUET_CHATGPT_PER_HOUR` | `100` | Arrangements by ChatGPT an hour, at most; past it, the rules arrange. Each one costs up to three API calls. |
| `DUET_COMPOSE_PER_HOUR` | `20` | Compositions an hour, at most, by whichever composer: past it, composing says so. Each one costs up to three API calls on the Play page, four by the API. |
| `DUET_LAB_PER_HOUR` | `20` | The arrange lab's tries by ChatGPT an hour, at most: a budget of their own, so tries never use up MIDI import's. |
| `DUET_TRANSCRIBER_URL` | SheetSage2 on this machine | A transcription service that turns recordings into MIDI, e.g. `http://127.0.0.1:8080`. |
| `DUET_FIRMWARE_LAB` | off | `1`: firmware code may be uploaded, built and run here, in its sandbox. |
| `DUET_FIRMWARE` | this checkout's `firmware/` | The firmware sources the lab builds. |
| `DUET_COMMIT` | the commit the image was built from | The commit the status bar shows. |

Example, a Hub that keeps its data and plays on a rig in QEMU:

```bash
DUET_DB=duet.db DUET_RIG_LINK=tcp://127.0.0.1:5555 make serve
```

### Where the pianist is heard

The microphone is on the rig: the piano's SP805E board, or the rig's own board when it has
one. `DUET_HEARING=rig` runs the pitch detection on that board, which sends only the notes
it hears. `DUET_HEARING=hub` moves it back to the Hub: the board sends its sound (about
60 KB/s), and the Hub hears it with the same method. The second is for a board too busy to
listen; it needs the Wi-Fi link, since a serial port is too slow for the sound.
A board that dialed the server (`rig://`) is always heard on the Hub: its encrypted link
leaves its ears too little memory (it refuses: "not enough memory to listen").
A keyboard learned on the Microphone page is used only where the Hub hears
([how](internals.md#hearing-the-pianist)).

## Tests only

| Setting | What it does |
| --- | --- |
| `DUET_QEMU` | The `qemu-system-xtensa` the QEMU loop tests run (default: the one on `PATH`; unset and missing, those tests are skipped). |
| `DUET_CHROMIUM` | A Chromium for the browser tests instead of Playwright's own, e.g. `/opt/pw-browsers/chromium`. |

## The firmware

Each board is a PlatformIO environment in `firmware/platformio.ini`
(`pio run -e <env> -t upload`); its pins are in `firmware/boards/<board>/board.h`.

| Environment | Board |
| --- | --- |
| `esp32-classic` | ESP32 DevKitC, the rig as wired in the rig guide. |
| `esp32-bench` | The bench: the same board, no emergency stop button, full steps, the distance sensor. |
| `xylophone-demo` | The bench's xylophone alone, playing a built-in sequence. No Wi-Fi, no Hub. |
| `esp32-lights` | A light board: an ESP32 with only the LED strip. |
| `piano-sp805e` | The piano's BTF-LIGHTING SP805E: the LED strip on IO16 and the microphone on IO36. No carriage. |
| `esp32-s3` | ESP32-S3-DevKitC-1 N16R8. |
| `esp32-classic-lite`, `esp32-s3-lite` | Those boards with the Orchestrator Lite. |
| `wokwi`, `qemu` | The firmware in the Wokwi simulator and in QEMU. |

The environments set these build flags; a new board combines them the same way.

| Flag | What it does |
| --- | --- |
| `DUET_DEVICE_ID="..."` | The board's name, also its `.local` name (default `duet-rig-1`). |
| `DUET_MICROPHONE` | The board has a microphone and hears the pianist (`hearing` setting above). |
| `DUET_NO_CARRIAGE` | The board has no carriage: no motor, home sensor or striker. |
| `DUET_BOTTLE_SENSOR` | The carriage has the VL53L1X distance sensor. |
| `DUET_NO_ESTOP_BUTTON` | No emergency stop button is wired. |
| `DUET_DRIVER_MICROSTEPS=N` | The stepper driver's microsteps (its MS switches); default 16. |
| `DUET_ORCHESTRATOR_LITE` | MIDI files are planned on the rig, with no server (about 150 KB of RAM while planning). |
| `DUET_WOKWI` | Wokwi's Wi-Fi and a virtual home sensor. |
