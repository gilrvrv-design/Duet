# Testing

How Duet is run and tested without the rig, for anyone changing the code. How the
parts fit together is in the [architecture](architecture.md).

## Development tools

Everything can be run and tested without the rig. The
[test setup](images/test-setup.svg) shows what stands in for what.

**A rig without hardware.** Each speaks protocol 6, so the Hub drives it like a real rig.

| Tool | What it is | Run it |
|---|---|---|
| Simulated rig | Python physics model of the carriage, striker and home sensor, with the firmware's safety rules and fault codes; it can be heard (`--audio`), watched as an animated page (`--view`), and replayed on the firmware's C++ core (`--firmware`) ([more](backend-functional-spec.md#91-digital-twin)) | `duet device-sim`; `duet play song.json --sim --audio duet.wav`; `duet play song.json --sim --wait --carriage 12000 --view duet.html`; replay it on the firmware's own core with `--firmware firmware/build/duet_core_cli` (after `make -C firmware build/duet_core_cli`) |
| Native device | The C++ firmware core as a Linux program: the rig's page, device API and serial link over TCP; built with and without Orchestrator Lite | `make -C firmware device` |
| QEMU | The real ESP32 image on Espressif's emulator, driven by the Hub ([firmware/QEMU.md](../firmware/QEMU.md)) | `make qemu-test` |
| Wokwi | The real firmware on a virtual board with the stepper, solenoid, sensor and LEDs wired ([firmware/WOKWI.md](../firmware/WOKWI.md)) | Wokwi for VS Code |

**Stand-ins for people and services.** `SimulatedPianist`, `TempoPianist` and
`PhrasePianist` (`duet.listener.listening`) play the pianist's part: with set timing errors,
with tempo drift (follow mode), and in phrases (call and response). A fake Claude client
and a fake stem separator keep the tests off the network and off the GPU.

**Checks between the two languages.** The conformance suite (`tests/conformance/`) checks
that the rig's C++ core gives the Hub's answers
([Orchestrator Full and Lite](architecture.md#orchestrator-full-and-lite)); the core's
own tests and fuzzer are in the [firmware README](../firmware/README.md#build).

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
