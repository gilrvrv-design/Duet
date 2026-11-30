# Duet rig firmware (ESP32)

One ESP32 drives the robot (stepper carriage, solenoid striker, homing sensor) and the
pianist's LED strip (spec §5.10, §5.3, §5.4). It can also play the plans in its setlist on
its own. The names follow [components](../docs/design/components.md): the rig runs the
**player**, the **instruments**, the **setlist**, the **rig panel** and, optionally,
**Orchestrator Lite**.

## Layout

| Path | What it is | Tested here |
|---|---|---|
| `lib/duet_core/` | The core, plain C++17, no Arduino, no board: the player, the instruments, the setlist, the rig panel and Orchestrator Lite ([which file is which](../docs/architecture.md#firmware-firmwarelibduet_coresrc)) | `make test`, the conformance suite (`tests/conformance/`) and the full loop |
| `boards/<board>/board.h` | One folder per board: pins, the board's name, the features it compiles in | every board builds (`pio run`), also in CI |
| `src/rig.h` | The rig, whatever board drives it: identity, LED strip, home sensor, port | — |
| `src/flash_setlist.h` | `FlashSetlist`: the setlist in flash (LittleFS) | compiled for every hardware board |
| `src/rig_orchestrator.h` | Installs Orchestrator Lite for the rig's own instruments, when built with `DUET_ORCHESTRATOR_LITE` | the `-lite` boards and the native device |
| `src/main.cpp` | Board glue: FastAccelStepper, NeoPixel, WebSocket server, mDNS, serial, the flash setlist, buttons | compiled for every hardware board |
| `src/main_qemu.cpp` | The core in Espressif's QEMU emulator, with stubbed hardware (QEMU.md) | compiled; run by the full loop when QEMU is installed |
| `host/duet_device.cpp` | The core as a Linux process, with stubbed hardware: the full-loop tests' device. Built twice: `build/duet_device` (with Orchestrator Lite) and `build/duet_device_basic` (without) | the full loop, in `make check` |
| `test/native/` | Unit tests, and `duet_core_cli` for the conformance suite | `make test` |

The objects these files make, what each does, and the interfaces through which the same
core runs on the ESP32, in the simulator and on a PC:

![The rig firmware's objects](../docs/images/firmware-objects.svg)

## Boards

| Board (`pio run -e …`) | Hardware | Features |
|---|---|---|
| `esp32-classic` | ESP32 DevKitC, 4 MB flash: the rig as wired in the rig guide | wifi, flash, play_button, estop_button, web |
| `esp32-classic-lite` | `esp32-classic` with Orchestrator Lite (`DUET_ORCHESTRATOR_LITE`) | as `esp32-classic`, and orchestrator-lite |
| `esp32-bench` | `esp32-classic` with no emergency stop button wired yet (`DUET_NO_ESTOP_BUTTON`): the floating pin is left alone | wifi, flash, play_button, web |
| `esp32-lights` | `esp32-bench` named `duet-lights-1`: a second board that only lights the piano | as `esp32-bench` |
| `esp32-s3` | ESP32-S3-DevKitC-1 N16R8: 16 MB flash, 8 MB PSRAM (pins in the rig guide) | wifi, flash, play_button, estop_button, web |
| `esp32-s3-lite` | `esp32-s3` with Orchestrator Lite | as `esp32-s3`, and orchestrator-lite |
| `wokwi` | `esp32-classic` in the Wokwi simulator (WOKWI.md) | as `esp32-classic` |
| `qemu` | Espressif's QEMU emulator (QEMU.md) | none beyond the core |
| native (`make -C firmware device`) | a Linux process, for tests | play_button (`press` on stdin), web; orchestrator-lite in `duet_device`, not in `duet_device_basic` |

`esp32-classic` and the boards built from it use the `huge_app` flash layout: a 3 MB
program (the web app is compiled in), 896 KB for the setlist, no over-the-air updates.
`esp32-s3` uses `default_16MB`: 6.25 MB of program twice and 3.4 MB of storage, room for
everything planned, USB MIDI in included.

Every board has the core: the player, the instruments and their safety rules, the serial
link, and the setlist (in RAM without flash storage). The device names its board and
features in `hello` ([device protocol](../docs/device-protocol.md)); the Hub and the app decide from those. The feature list lives
in `lib/duet_core/src/duet_features.hpp` and, for the Hub, `duet.conductor.link.features`;
a conformance test keeps them in step.

**Adding a board:** a `boards/<name>/board.h` with `BOARD`, `FEATURES` and the pins, and
a `[env:<name>]` in `platformio.ini` that adds `-Iboards/<name>`. Declare only features
the code has; add the board to the CI matrix (`.github/workflows/ci.yml`).

## What the firmware guarantees

The rig keeps its safety rules whatever the Hub sends:
[safety rules](../docs/device-protocol.md#safety-rules-the-device-keeps-on-its-own).

## Build

Native tests (any machine with g++):

```bash
make -C firmware test
```

Every native build (the tests, `duet_core_cli`, the native device) runs under
AddressSanitizer and UndefinedBehaviorSanitizer, so a memory error or undefined behaviour
in the core fails the test that hit it. `make -C firmware test SANITIZE=` builds without
them.

`make test` also fuzzes the core (`test/native/fuzz_core.cpp`): protocol messages,
device API requests, plan files, MIDI files and settings, mutated from valid ones, 2000
seeded cases on each (`FUZZ_CASES=`). Besides not crashing, the rig must keep its safety
rules: strike only when homed and at rest, stay within its travel, never strike after
an e-stop, never overflow its queue. `make -C firmware fuzz` runs the same targets under
libFuzzer for `FUZZ_SECONDS` (default 60); it needs clang with its runtime libraries
(`libclang-rt-18-dev` on Ubuntu).

A board (needs [PlatformIO](https://platformio.org)); then set up its Wi-Fi
([rig guide](../docs/rig-guide.md#flashing-the-firmware)). Add `-lite` to the environment
(`esp32-classic-lite`) to install the optional Orchestrator Lite, which plans MIDI files
on the rig ([device API](../docs/device-api.md#orchestrator-lite)):

```bash
cd firmware && pio run -e esp32-classic -t upload
```

The rig's page is then at `http://duet-rig-1.local` ([device API](../docs/device-api.md)). On the Hub:

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765
```

## Firmware lab: try your own firmware code

Change any of the firmware core's files (`firmware/lib/duet_core/src`) and test them
without a board. The lab builds them in a scratch copy of the firmware, as `make -C
firmware test` does (warnings are errors, AddressSanitizer and UndefinedBehaviorSanitizer).
Then it runs the core's unit tests and its fuzzer, and plays a song on your core. Every
message the Hub sends is replayed on it at the moment it arrived, compared with the Hub's
model of the rig, and shown in the animated view. It is the way to test a change to the
rig's code without the rig.

From the command line (every argument has a default: with none, the core as it is plays
Rain on the Bottles):

```bash
duet firmware-test my/duet_carriage_striker.cpp --wait --view lab.html
duet firmware-test --example faster-homing
```

The ready-made examples, each one edit to the current core, and what catches it:
`as-is` (nothing to catch), `faster-homing` (a unit test, and the comparison of homing
and the carriage), `strikes-held-longer` (the comparison of solenoid pulses),
`no-duty-limit` (the unit tests), `queue-overflow` (AddressSanitizer, in the unit tests)
and `last-led-refused` (a unit test, and the comparison).

`--against` (default `HEAD`) also builds the firmware as it is at that git commit, plays
the same songs on it, and lists what your change changed: "What changed since HEAD:
CHANGED homing ...". The view draws your core's carriage, with the one before the change
as a faint dashed outline. `--against none` compares with the Hub's model alone.

With or without a server (`--source`, for `duet play --sim` too):

- `hub`: the Hub streams the song live, and can wait for or follow the pianist;
- `stored`: the Hub stored its plan on the rig earlier; with no server, the play
  button plays it from the rig's memory;
- `rig`: no server at all; the rig's own planner (Orchestrator Lite) plans a MIDI file,
  and the button plays it.

In each, the firmware core and the Hub's model of the rig are compared, and agree.

From the browser, upload the files at http://127.0.0.1:8000/v1/firmware-lab. The lab
builds and runs the uploaded code with the server's rights, so it is off unless the
server is started with it, on a machine and for people you trust (`DUET_FIRMWARE` points
it at another checkout's `firmware/`):

```bash
DUET_FIRMWARE_LAB=1 make serve
```

The API behind the page: `POST /v1/firmware-tests` (the files, `song_id`, `mode`,
`carriage`; a job), `GET /v1/firmware-tests/{id}` and `/view`, and
`GET /v1/firmware-lab/files/{name}` for the core's current version of a file.

`python tools/make_simulator_page.py OUT_DIR [--edits DIR]` builds the simulator page with
an editor for the core's files under it: the core built with the edits in the lab, and
played with the Hub, from a stored plan and planned on the rig, each beside the Hub's
model. Published as an artifact, its edits are kept in the page and run by Claude, who
rebuilds and republishes it; served by the Studio server (planned), it will run them
itself.
