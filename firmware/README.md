# Duet rig firmware (ESP32)

One ESP32 drives the robot (stepper carriage, solenoid striker, homing sensor) and the
pianist's LED strip (spec §5.10, §5.3, §5.4). It can also play the plans in its setlist on
its own. The names follow [components](../docs/design/components.md): the rig runs the
**player**, the **instruments**, the **setlist**, the **rig panel** and, optionally,
**Orchestrator Lite**.

## Layout

| Path | What it is | Tested here |
|---|---|---|
| `lib/duet_core/` | The core, plain C++17, no Arduino, no board: the protocol and the time-ordered command queue; `Player` (`duet_player`: uploads, play and stop); `Instruments` (`duet_instruments`: the scheduler: the queue, acks, the e-stop and the watchdog), with one class per instrument behind `Instrument` (`duet_instrument.hpp`): `CarriageStriker` (`duet_carriage_striker`: homing, moves, strikes, the duty limit), `LedStrip` (`duet_led_strip.hpp`) and `MidiOut` (`duet_midi_out.hpp`), each on its own part of `Hal` (`duet_hal.hpp`); `Setlist` and `MemorySetlist` (`duet_setlist.hpp`); `Panel` (`duet_panel`: the device API); Orchestrator Lite (`duet_plan`, `duet_midi`, `OrchestratorLite` in `duet_orchestrator_lite`, the instrument table `duet_instrument_table.hpp`) | `make test`, the conformance suite (`tests/conformance/`) and the full loop |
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

Every board has the core: the player, the instruments and their safety rules, the serial
link, and the setlist (in RAM without flash storage). The device names its board and
features in `hello` (docs/device-protocol.md); the Hub and the app decide from those. The feature list lives
in `lib/duet_core/src/duet_features.hpp` and, for the Hub, `duet.conductor.link.features`;
a conformance test keeps them in step.

**Adding a board:** a `boards/<name>/board.h` with `BOARD`, `FEATURES` and the pins, and
a `[env:<name>]` in `platformio.ini` that adds `-Iboards/<name>`. Declare only features
the code has; add the board to the CI matrix (`.github/workflows/ci.yml`).

## What the firmware guarantees

- Timed commands run in time order on the device's own clock; the Hub converts times.
- A strike only fires when the carriage has arrived where the last move sent it.
- Moves outside `0..travel_steps` are refused; nothing moves before homing.
- Solenoid on-time stays under 20% of any 10 s window.
- If the Hub is silent for 1 s while the carriage moves, it stops and asks to re-home.
  The Hub's gateway sends a heartbeat every 250 ms, so this only fires when the link is lost.
- Emergency stop (button or message) latches until power is cycled.
- A plan from the setlist plays through the same queue and rules, from home.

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

A board (needs [PlatformIO](https://platformio.org)). On first boot it opens the Wi-Fi
network `Duet-setup`; join it from a phone to choose the rig's Wi-Fi (docs/rig-guide.md).
Add `-lite` to the environment (`esp32-classic-lite`) to install the optional
Orchestrator Lite, which plans MIDI files on the rig (docs/device-api.md):

```bash
cd firmware && pio run -e esp32-classic -t upload
```

The rig's page is then at `http://duet-rig-1.local` (docs/device-api.md). On the Hub:

```bash
duet play examples/rain-on-the-bottles.json --device ws://duet-rig-1.local:8765
```
