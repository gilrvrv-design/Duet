# Testing

How Duet is run and tested without the rig, for anyone changing the code. How the
parts fit together is in the [architecture](architecture.md).

## How it is tested

```mermaid
flowchart TB
    unit["Unit tests<br/>pitch, kinematics, repair, grading...<br/>import rules (test_architecture.py)"]
    prop["Property tests (Hypothesis)<br/>repair always ends playable, 'easier' lowers the level,<br/>songs survive JSON and MIDI, a repaired song plays without a fault"]
    sim["Simulated rig<br/>Python physics, checks every strike"]
    socket["Real socket<br/>simulated device on a WebSocket,<br/>offset and drifting clock"]
    contract["Conformance suite<br/>tests/conformance/: Lite equals Full,<br/>firmware core equals the Python sim"]
    native["Native firmware tests<br/>make -C firmware test, in a second"]
    loop["Full loop: the Hub and the core in real time<br/>on the native device, then on QEMU<br/>(the real ESP32 image; firmware/QEMU.md)"]
    wokwi["Wokwi<br/>the full firmware with Wi-Fi and parts"]
    hw["Hardware in the loop<br/>(not yet)"]

    unit --> prop --> sim --> socket --> contract --> loop --> wokwi --> hw
    native --> contract
```

`make check` runs lint, every Python test (including the web app's browser tests against
the native device) and the native firmware tests. `make quick` runs lint
and every test but those that compile C++ (the firmware lab and its sandbox, marked
`builds`); `make changed`, while working and as the staging gate, only those a change can
affect. Both run the tests on every core (pytest-xdist): each test has its own rig,
server and ports, so none waits for another. The few that judge the rig's timing in real
time (marked `timing`) run afterwards, alone (`make changed-timing`, `make timing-tests`):
beside the others, a busy processor made the simulated rig strike a few milliseconds
late. The staging gate and the full check give them a runner of their own, beside the
others.

`make changed` runs lint and only the tests a change can affect, against `BASE` (by
default `origin/staging`), for a quick check while working. `tools/changed_tests.py`
picks them: a changed test, the tests that import a changed test helper, the tests that
import a changed module or one that imports it (the app, which wires every route in, stops
that; where only some of a module's names changed, only what imports those names counts),
the tests of a changed route (they ask for its paths), the tests that drive the firmware
for a firmware change, and for any file that is not Python (a doc, an example song, a
pinned output) the tests whose code names it, a folder above it or a pattern it matches
(not a comment), and those importing a test helper's name whose code does. A change to the build or the test helpers runs everything.
The staging gate installs only what the picked tests need (`--needs`): the browser for
those that drive one, and a system package (ffmpeg, the sandbox's tools) for those a
change to the code that uses it would pick. Downloads are kept between runs in one cache
that holds what every test needs (`--all --needs`), so no run's mix finds it short; the
firmware built for the tests is kept too (the firmware while its sources are the same). The full
check runs beside the staging deploy; main takes only a commit that passed it.

**Pinned outputs.** Some functions' whole output on real inputs is kept, so that a change
meant to keep their behaviour (a refactoring) is seen to keep it: the command line's
parser, the system check's hardware checks on recorded runs
(`tests/data/system-check-runs.json`), the rig's views and the firmware comparisons, the
sandbox's command line, the simulated device's replies, the firmware lab's performance
and its upload route, and the repair's timing fix. `tests/pinned.py` keeps them as JSON
in `tests/data/pinned/`. For a change meant to alter some of them,
`DUET_REPIN=<name>[,<name>]` writes only the named pins afresh and prints what changed in
each (`pytest -s` shows it), so each repin is read before it is committed; CI refuses it.
The firmware's tests pin theirs in `test_core.cpp`: whole plans, every route of
the device API, and the instruments' answer to every kind of message.

### What stands in for what

![Testing without the hardware](images/test-setup.svg)

In every test the Hub runs its real code; only what is around it is replaced. The
[development tools](#development-tools) list the stand-ins and how to run them.

## Development tools

Everything can be run and tested without the rig. The
[test setup](images/test-setup.svg) shows what stands in for what.

**A rig without hardware.** Each speaks protocol 9, so the Hub drives it like a real rig.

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
gcovr, from its own tests and the fuzzer (`firmware/build/coverage/index.html`). The
tests marked `timing` run apart, alone and not measured (`make timing-tests`):
measuring slows the Hub and the simulated rig by a few milliseconds. The full check
(`ci.yml`) runs the Hub's tests on three runners side by side (`make coverage-tests
SHARD=i/3`, a third of the test files each; the `timing` ones on a fourth) and combines
the three's measures (`coverage combine`, `make coverage-report`). The files are shared
out by how long each took in a full check (`tests/durations.json`, from the runners'
`test-times-*` artifacts by `tools/test_times.py`; a file not measured yet counts its
tests at the seconds a test takes on the whole); the gate leaves out the files that
only compile C++. Every run
gives each core the next test waiting (`--dist worksteal`), so a long test left for last
does not hold the run while the other cores sit idle.

**Property tests.** `tests/test_properties.py` uses Hypothesis to check what must hold for
every song, not just the examples: repair always ends playable, "easier" always lowers
the level, songs survive JSON and MIDI, every timed message survives the wire, and a
repaired song plays on the simulated rig with no fault and every note on time. A
failure is shrunk to its smallest example.

**System check.** The server's System check page (`/v1/system-check`) tries the deployed
system end to end on its own rig, the firmware's core on simulated hardware: the stored
example song, played as a practice in each mode, with a scripted pianist on time, early,
late, with a wrong note and changing tempo, whose keys reach the conductor as the play
page's do; then a second practice refused, and a stop mid-song. Each scenario compares
the rig's hardware reports with what the Hub planned and sent (bottles, strike times,
lights over the keys, the carriage, MIDI out, faults, refusals) and checks the grade or
the wait it should give. The scenarios are defined once (`duet.studio.system_check`);
`tests/test_system_check.py` runs its quick ones (`QUICK`) against a local Hub and rig.

CI (`.github/workflows/ci.yml`) runs `make check`, with the tests run once, with
coverage, and compiles the firmware for every board. It runs before `main` deploys
(`production.yml`) and on pull requests; a push to `staging` runs the affected tests instead
(`staging.yml`), so no push runs the tests twice.
