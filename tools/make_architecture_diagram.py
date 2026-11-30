"""Draw the architecture diagrams, by hand-placed layout:

- docs/images/system-architecture.svg: the Hub's components (the Songwriter with its three
  sources), the rig's components and its two instruments with their hardware, and the
  people and services around them;
- docs/images/test-setup.svg: what stands in for the rig, the pianist, the cloud and the
  browser when the Hub is tested without the hardware;
- docs/images/firmware-objects.svg: the rig firmware's objects, what each does, the
  interfaces they work through, and what implements each on the ESP32, in the simulator
  and on a PC.

    python tools/make_architecture_diagram.py

Edit this file, not the SVGs, when a component, a link or a stand-in changes.
"""

from __future__ import annotations

import argparse
from html import escape
from pathlib import Path

IMAGES = Path(__file__).resolve().parents[1] / "docs" / "images"

HUB = ("#dbeafe", "#1d4ed8", "#1e3a8a")
RIG = ("#dcfce7", "#15803d", "#14532d")
HW = ("#f3f4f6", "#6b7280", "#374151")
EXT = ("#ffffff", "#334155", "#0f172a")
CLOUD = ("#f3e8ff", "#7e22ce", "#581c87")
out: list[str] = []
add = out.append


def text(x, y, s, size=13, weight="normal", fill="#111", anchor="middle", halo=False):
    extra = ' stroke="#fff" stroke-width="4" paint-order="stroke"' if halo else ""
    add(
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" '
        f'font-weight="{weight}" fill="{fill}"{extra}>{escape(s)}</text>'
    )


def box(x, y, w, h, title, sub=(), c=HUB, dashed=False, cyl=False, code=None):
    fill, stroke, ink = c
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    if cyl:
        e = 9
        add(
            f'<path d="M{x},{y + e} a{w / 2},{e} 0 0,1 {w},0 v{h - 2 * e} a{w / 2},{e} 0 0,1 {-w},0 z" '
            f'fill="{fill}" stroke="{stroke}" stroke-width="1.5"{dash}/>'
        )
        add(
            f'<path d="M{x},{y + e} a{w / 2},{e} 0 0,0 {w},0" fill="none" stroke="{stroke}" '
            f'stroke-width="1.5"/>'
        )
    else:
        add(
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="8" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="1.5"{dash}/>'
        )
    lines = ([sub] if sub else []) if isinstance(sub, str) else [t for t in sub if t]
    rows = len(lines) + (code is not None)
    top = y + h / 2 - (rows * 15) / 2 + 4 + (9 if cyl else 0)
    text(x + w / 2, top, title, 14, "bold", ink)
    for i, s in enumerate(lines):
        text(x + w / 2, top + 17 + i * 15, s, 11.5, fill="#374151")
    if code is not None:  # a file name, under the rest
        add(
            f'<text x="{x + w / 2}" y="{top + 17 + len(lines) * 15}" text-anchor="middle" '
            f'font-size="10" fill="{ink}" font-family="Menlo, Consolas, monospace">'
            f"{escape(code)}</text>"
        )


def group(x, y, w, h, title, kind, c, played_by=""):
    """A component that holds others: its title at the top left, its parts inside."""
    stroke, ink = c[1], c[2]
    add(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="10" fill="#ffffff" '
        f'stroke="{stroke}" stroke-width="1.5"/>'
    )
    kind_span = (
        f'<tspan font-size="11.5" font-weight="normal" fill="#475569">  {escape(kind)}</tspan>'
        if kind
        else ""
    )
    add(
        f'<text x="{x + 12}" y="{y + 20}" font-size="14" font-weight="bold" fill="{ink}" '
        f'xml:space="preserve">{escape(title)}{kind_span}</text>'
    )
    if played_by:
        text(x + 12, y + 37, played_by, 11.5, fill="#374151", anchor="start")


def arrow(points, label=None, at=None, both=False, head=True, color="#334155", anchor="middle"):
    d = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(points))
    ends = (' marker-end="url(#a)"' if head else "") + (' marker-start="url(#a)"' if both else "")
    add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{ends}/>')
    if label:
        for i, s in enumerate(label if isinstance(label, list) else [label]):
            text(at[0], at[1] - 3 + i * 14, s, 11.5, fill="#1f2937", anchor=anchor, halo=True)


def start(width: int, height: int, heading: str, description: str) -> None:
    """A new drawing: its frame, arrowhead and heading."""
    out.clear()
    add(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width} {height}" '
        'font-family="Helvetica, Arial, sans-serif" font-size="13">'
    )
    add(f"<title>{escape(description)}</title>")
    add(
        '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
        'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
        'fill="#334155"/></marker></defs>'
    )
    add(f'<rect width="{width}" height="{height}" fill="#ffffff"/>')
    text(width / 2, 32, heading, 19, "bold", "#111")


def finish() -> str:
    add("</svg>")
    return "\n".join(out) + "\n"


W = 1280


def system_architecture() -> str:
    start(
        W,
        1066,
        "Duet system architecture",
        "Duet system architecture: the Hub's components, the rig's components and "
        "hardware, and the people and services around them",
    )

    # The Hub
    add(
        '<rect x="280" y="56" width="720" height="496" rx="14" fill="#f8fafc" stroke="#1d4ed8" '
        'stroke-width="2"/>'
    )
    text(298, 80, "Duet Hub", 15, "bold", "#1e3a8a", "start")
    text(372, 80, "laptop or Raspberry Pi · Python (src/duet)", 12, fill="#475569", anchor="start")
    box(
        310,
        96,
        660,
        54,
        "Studio API",
        "REST API /v1 · the play page · duet command line · jobs: it calls the components below",
    )
    group(780, 172, 190, 180, "Songwriter", "", HUB)
    box(792, 202, 166, 42, "Compose", "a request, with Claude")
    box(792, 250, 166, 42, "Transcribe", "a recording → notes")
    box(792, 298, 166, 42, "Import", "a MIDI file or song JSON")
    box(545, 229, 190, 66, "Repertoire", ("songs and their versions",), cyl=True)
    box(310, 229, 190, 66, "Orchestrator Full", ("cast · check · repair", "write the plan"))
    box(310, 392, 190, 66, "Listener", ("hears the pianist", "MIDI · microphone · page keys"))
    box(545, 392, 190, 66, "Conductor", ("play · wait · follow", "link: gateway, clock sync"))
    box(780, 392, 190, 66, "Teacher", ("grade · skill model", "next lesson"))
    add(
        '<rect x="780" y="476" width="190" height="60" rx="6" fill="#ffffff" stroke="#94a3b8" '
        'stroke-dasharray="4 3"/>'
    )
    text(875, 498, "Shared vocabulary", 12, "bold", "#334155")
    text(875, 516, "music · instruments · protocol", 11, fill="#475569")
    text(875, 530, "record · clock", 11, fill="#475569")

    arrow([(780, 262), (737, 262)], "song", (758, 254))
    arrow([(545, 262), (502, 262)], "song", (523, 254))
    arrow([(405, 295), (405, 340), (640, 340), (640, 390)], "plan", (520, 335))
    arrow([(500, 425), (543, 425)], "notes", (521, 417))
    arrow([(735, 425), (778, 425)], "record", (757, 417))
    arrow([(875, 392), (875, 354)], "next lesson", (884, 378), anchor="start")

    # Around the Hub
    box(40, 94, 180, 60, "Phone or browser", ("an app, or", "the Hub's play page"), EXT)
    arrow([(220, 112), (308, 112)], "HTTPS", (250, 104))
    arrow([(308, 138), (222, 138)], ["live:", "the rig"], (250, 158))
    arrow([(180, 148), (180, 410), (308, 410)], ["keys pressed", "on the page"], (188, 290),
          anchor="start")  # fmt: skip
    box(1040, 192, 200, 62, "Claude API", ("composition", "(cloud, optional)"), CLOUD)
    arrow([(958, 223), (1038, 223)], "HTTPS", (1004, 215))

    # The rig
    add(
        '<rect x="280" y="612" width="720" height="372" rx="14" fill="#f7fef9" stroke="#15803d" '
        'stroke-width="2"/>'
    )
    text(298, 636, "Rig", 15, "bold", "#14532d", "start")
    text(330, 636, "ESP32 · C++ core duet_core (firmware/)", 12, fill="#475569", anchor="start")
    text(
        990,
        978,
        "To try Duet without hardware, the same core runs as a PC program, simulated hardware",
        11.5,
        fill="#475569",
        anchor="end",
    )
    box(545, 652, 190, 66, "Player", ("plays a plan on", "the rig's clock"), RIG)
    box(
        780,
        652,
        190,
        66,
        "Rig panel",
        ("the page · device API /api", "plan files in, play, stop"),
        RIG,
    )
    box(545, 752, 190, 66, "Setlist", ("8 plans, kept in flash",), RIG, cyl=True)
    box(
        780,
        752,
        190,
        66,
        "Orchestrator Lite",
        ("optional: plans a MIDI", "file with no Hub"),
        RIG,
        dashed=True,
    )

    # The link
    arrow([(640, 458), (640, 650)], both=True)
    text(652, 578, "protocol 6 · WebSocket on the LAN or USB serial", 12, "bold", "#111", "start")
    text(
        652,
        595,
        "timed commands · plan uploads · clock sync · state",
        11.5,
        fill="#374151",
        anchor="start",
    )

    arrow([(780, 685), (737, 685)], "play", (758, 677))
    arrow([(875, 718), (875, 750)], "MIDI file", (884, 739), anchor="start")
    arrow([(780, 785), (737, 785)], "plan", (758, 777))
    arrow([(640, 752), (640, 720)], "plays", (632, 740), anchor="end")

    # The instruments, each with its hardware
    arrow([(545, 685), (405, 685), (405, 852)], ["timed", "commands"], (415, 760), anchor="start")
    arrow([(405, 834), (757, 834), (757, 852)])
    group(310, 854, 190, 110, "Piano", "instrument piano-88", RIG, "played by the pianist")
    box(322, 900, 166, 52, "LED strip", "lights the next keys", HW)
    group(545, 854, 425, 110, "Xylophone", "instrument bottles-v1", RIG, "played by the bot")
    for x, (t, s) in zip(
        (557, 694, 831),
        (
            ("Stepper + belt", "moves the carriage"),
            ("Solenoid", "strikes a bottle"),
            ("Home sensor", "finds position 0"),
        ),
        strict=True,
    ):
        box(x, 900, 127, 52, t, s, HW)

    # Around the rig
    box(1040, 652, 200, 66, "Browser on the LAN", ("the rig's own page", "(no Hub needed)"), EXT)
    arrow([(1040, 685), (972, 685)], "HTTP", (1006, 677))
    box(40, 892, 200, 56, "Pianist", ("plays the piano", "following the lights"), EXT)
    arrow([(322, 920), (242, 920)], "light guide", (276, 912))
    arrow(
        [(140, 892), (140, 425), (308, 425)],
        ["MIDI keys", "or microphone"],
        (150, 650),
        anchor="start",
    )

    # Legend
    y = 1012
    add(
        f'<line x1="40" y1="{y}" x2="80" y2="{y}" stroke="#334155" stroke-width="1.6" '
        'marker-end="url(#a)"/>'
    )
    text(88, y + 4, "data flow", 12, anchor="start", fill="#374151")
    for x, c, label in [
        (190, HUB, "Hub component"),
        (340, RIG, "rig component"),
        (490, HW, "hardware"),
        (610, EXT, "people and clients"),
        (780, CLOUD, "cloud service"),
    ]:
        add(
            f'<rect x="{x}" y="{y - 8}" width="22" height="16" rx="3" fill="{c[0]}" stroke="{c[1]}"/>'
        )
        text(x + 30, y + 4, label, 12, anchor="start", fill="#374151")
    add(
        f'<rect x="910" y="{y - 8}" width="22" height="16" rx="3" fill="#fff" stroke="#15803d" '
        'stroke-dasharray="4 3"/>'
    )
    text(940, y + 4, "optional (lite builds)", 12, anchor="start", fill="#374151")
    text(
        W / 2,
        1044,
        "Real-time timing never depends on the internet: the Hub and the rig talk on "
        "the local network, and every command carries an absolute time.",
        12,
        fill="#475569",
    )
    return finish()


def test_setup() -> str:
    start(
        W,
        740,
        "Testing without the hardware: what stands in for what",
        "Duet's test setup: the Hub's real code, with stand-ins for the rig, the pianist, "
        "the cloud and the browser",
    )
    text(
        W / 2,
        56,
        "The Hub runs its real code in every test; only what is around it is replaced.",
        13,
        fill="#475569",
    )
    add('<g transform="translate(0,-60)">')  # the layout below starts lower than it needs

    box(
        470,
        210,
        340,
        90,
        "Duet Hub",
        ("the real code: every component,", "the link and clock sync"),
    )

    group(30, 150, 330, 210, "Instead of the pianist", "listener.listening", EXT)
    box(45, 192, 300, 48, "SimulatedPianist", "set timing errors and slips")
    box(45, 248, 300, 48, "TempoPianist", "drifts in tempo: follow mode")
    box(45, 304, 300, 48, "PhrasePianist", "plays phrases: call and response")
    arrow([(360, 255), (468, 255)], "played notes", (414, 247))

    group(920, 150, 330, 154, "Instead of the cloud and models", "", CLOUD)
    box(935, 192, 300, 48, "Fake Claude client", "canned answers, no network")
    box(935, 248, 300, 48, "Fake stem separator", "audio without a GPU")
    arrow([(918, 255), (812, 255)], "answers", (865, 247))

    text(
        640,
        410,
        "Instead of the rig: protocol 6, so the Hub cannot tell them apart",
        14,
        "bold",
        "#14532d",
    )
    text(
        640,
        428,
        "from the fastest (left) to the closest to the real rig (right)",
        12,
        fill="#475569",
    )
    arrow([(640, 300), (640, 392)], both=True)
    rigs = [
        ("Simulated rig", ("Python physics and sound", "duet device-sim"), False),
        ("Native device", ("the C++ core on Linux", "make -C firmware device"), False),
        ("QEMU", ("the real ESP32 image", "make qemu-test"), False),
        ("Wokwi", ("the real firmware with", "virtual parts (WOKWI.md)"), False),
        ("Real rig", ("ESP32, motors, LEDs:", "not yet run"), True),
    ]
    add('<path d="M140,448 L1140,448" fill="none" stroke="#334155" stroke-width="1.6"/>')
    for i, (title, sub, dashed) in enumerate(rigs):
        x = 30 + i * 250
        arrow([(x + 110, 448), (x + 110, 466)])
        box(x, 468, 220, 70, title, sub, HW if dashed else RIG, dashed=dashed)

    box(
        30,
        620,
        470,
        76,
        "Conformance suite",
        (
            "tests/conformance/ with duet_core_cli: the C++ core's",
            "answers equal the Hub's and the simulated rig's",
        ),
        EXT,
    )
    arrow([(140, 620), (140, 540)])
    arrow([(390, 620), (390, 540)])
    box(
        530,
        620,
        340,
        76,
        "Browser tests",
        ("Playwright + Chromium drive the rig's page", "on the native device, and the Hub's app"),
        EXT,
    )
    arrow([(700, 620), (700, 580), (420, 580), (420, 540)])
    box(
        900,
        620,
        350,
        76,
        "Firmware unit tests",
        ("test/native/test_core.cpp:", "the C++ core on its own"),
        EXT,
    )
    add("</g>")

    text(
        W / 2,
        716,
        "make check runs the simulated rig, the native device and every check above; "
        "make qemu-test adds QEMU; Wokwi runs by hand.",
        12,
        fill="#475569",
    )
    return finish()


ESP = ("#ffedd5", "#c2410c", "#7c2d12")  # the ESP32's own code
SIM = ("#e0f2fe", "#0369a1", "#0c4a6e")  # the simulator, the tests and the PC builds
IFACE = ("#ffffff", "#15803d", "#14532d")  # an interface: what the core asks for
CORE_DIR = "lib/duet_core/src/"
# Where each class or function in the firmware drawing is defined, under firmware/ (the
# test checks that each file defines it). The core's files are shown by name alone.
FIRMWARE_FILES = {
    "LineReader": CORE_DIR + "duet_line_reader.hpp",
    "Panel": CORE_DIR + "duet_panel.hpp",
    "Orchestrator": CORE_DIR + "duet_panel.hpp",
    "OrchestratorLite": CORE_DIR + "duet_orchestrator_lite.hpp",
    "read_midi": CORE_DIR + "duet_midi.hpp",
    "plan_song": CORE_DIR + "duet_plan.hpp",
    "CarriageInstrument": CORE_DIR + "duet_instrument_table.hpp",
    "Player": CORE_DIR + "duet_player.hpp",
    "Instruments": CORE_DIR + "duet_instruments.hpp",
    "Instrument": CORE_DIR + "duet_instrument.hpp",
    "CarriageStriker": CORE_DIR + "duet_carriage_striker.hpp",
    "LedStrip": CORE_DIR + "duet_led_strip.hpp",
    "MidiOut": CORE_DIR + "duet_midi_out.hpp",
    "CarriageHal": CORE_DIR + "duet_hal.hpp",
    "LedStripHal": CORE_DIR + "duet_hal.hpp",
    "MidiOutHal": CORE_DIR + "duet_hal.hpp",
    "CommandQueue": CORE_DIR + "duet_queue.hpp",
    "AckLog": CORE_DIR + "duet_acks.hpp",
    "Command": CORE_DIR + "duet_protocol.hpp",
    "Channels": CORE_DIR + "duet_channels.hpp",
    "Config": CORE_DIR + "duet_config.hpp",
    "Identity": CORE_DIR + "duet_protocol.hpp",
    "Settings": CORE_DIR + "duet_settings.hpp",
    "MidiScore": CORE_DIR + "duet_midi.hpp",
    "Hal": CORE_DIR + "duet_hal.hpp",
    "Esp32Hal": "src/main.cpp",
    "SimHal": CORE_DIR + "duet_sim_hal.hpp",
    "ReportingHal": CORE_DIR + "duet_report_hal.hpp",
    "Sink": CORE_DIR + "duet_instruments.hpp",
    "Link": "src/main.cpp",
    "SerialSink": "src/main_qemu.cpp",
    "SocketSink": "host/duet_device.cpp",
    "Print": "test/native/duet_core_cli.cpp",
    "Setlist": CORE_DIR + "duet_setlist.hpp",
    "FlashSetlist": "src/flash_setlist.h",
    "MemorySetlist": CORE_DIR + "duet_setlist.hpp",
    "SettingsStore": CORE_DIR + "duet_settings.hpp",
    "NvsSettingsStore": "src/nvs_settings.h",
    "MemorySettingsStore": CORE_DIR + "duet_settings.hpp",
}


def file_of(name: str) -> str:
    """Where ``name`` is, as the drawing shows it: a .hpp with a .cpp beside it as both."""
    path = FIRMWARE_FILES[name].removeprefix(CORE_DIR)
    stem = path.removesuffix(".hpp")
    return f"{stem}.hpp/.cpp" if stem != path and _has_cpp(name) else path


def _has_cpp(name: str) -> bool:
    firmware = IMAGES.parents[1] / "firmware"
    return (firmware / FIRMWARE_FILES[name]).with_suffix(".cpp").exists()


def mono(x, y, s, size=11, fill="#475569", anchor="end"):
    add(
        f'<text x="{x}" y="{y}" text-anchor="{anchor}" font-size="{size}" fill="{fill}" '
        f'font-family="Menlo, Consolas, monospace">{escape(s)}</text>'
    )


ROW = 17  # a method's row in a class's table


def klass_height(methods, inner=0):
    """How tall ``klass`` draws a class with these methods and ``inner`` px of parts."""
    return 58 + ROW * len(methods) + inner + 8


def klass(x, y, w, name, role, methods, c=RIG, kind="", namew=200, inner=0, file=None,
          dashed=False):  # fmt: skip
    """A class: its name, file and role, then its methods as a table (call, what it does).
    Returns where its parts start (``inner`` px of them are left free at the bottom)."""
    fill, stroke, ink = c
    h = klass_height(methods, inner)
    dash = ' stroke-dasharray="6 4"' if dashed else ""
    add(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="9" fill="{fill}" '
        f'stroke="{stroke}" stroke-width="1.6"{dash}/>'
    )
    add(
        f'<text x="{x + 12}" y="{y + 21}" font-size="14.5" font-weight="bold" fill="{ink}" '
        f'xml:space="preserve">{escape(name)}<tspan font-size="11.5" font-weight="normal" '
        f'fill="#475569">  {escape(kind)}</tspan></text>'
    )
    mono(x + w - 12, y + 21, file or file_of(name))
    add(
        f'<text x="{x + 12}" y="{y + 39}" font-size="12" font-style="italic" '
        f'fill="#334155">{escape(role)}</text>'
    )
    if methods:
        add(
            f'<line x1="{x + 12}" y1="{y + 47}" x2="{x + w - 12}" y2="{y + 47}" '
            f'stroke="{stroke}" stroke-opacity="0.35"/>'
        )
    for i, (call, what) in enumerate(methods):
        row = y + 61 + ROW * i
        mono(x + 12, row, call, 11, ink, "start")
        text(x + 12 + namew, row, what, 11.5, fill="#1f2937", anchor="start")
    return y + 58 + ROW * len(methods)


IMPL_H = 58


def interface(x, y, w, name, role, methods, impls, namew, stack=False):
    """An interface the core needs, its methods, and the classes that implement it: side
    by side, or one under another (``stack``) in a narrow column."""
    inner = (IMPL_H * len(impls) if stack else IMPL_H) + 8
    top = klass(x, y, w, name, role, methods, IFACE, "interface", namew, inner, dashed=True)
    gap = 10
    each = w - 24 if stack else (w - 24 - gap * (len(impls) - 1)) / len(impls)
    for i, (impl, what, c) in enumerate(impls):
        bx, by = (x + 12, top + 4 + i * IMPL_H) if stack else (x + 12 + i * (each + gap), top + 4)
        box(bx, by, each, IMPL_H - 6, impl, what, c, code=file_of(impl))
    return y + klass_height(methods, inner)


def firmware_objects() -> str:
    width, height = W, 2900
    start(
        width,
        height,
        "The rig firmware: its objects and abstractions",
        "The rig firmware's objects: what each does and its methods, the interfaces they "
        "work through, and what implements each on the ESP32, in the simulator and on a PC",
    )
    legend = [(RIG, "the core: plain C++, the same on the ESP32 and in the simulator"),
              (IFACE, "an interface the core needs (dashed)"),
              (ESP, "the ESP32's implementation"), (SIM, "simulator, tests and PC")]  # fmt: skip
    lx = 40
    for (fill, stroke, _), label in legend:
        add(
            f'<rect x="{lx}" y="50" width="14" height="14" rx="3" fill="{fill}" stroke="{stroke}"/>'
        )
        text(lx + 20, 62, label, 12, fill="#334155", anchor="start")
        lx += 34 + 6.3 * len(label)
    L, R, CW = 40, 660, 580  # the two columns

    # Who talks to the rig
    box(L, 84, 380, 48, "The Hub", "JSON lines, over WebSocket or USB serial", EXT)
    box(450, 84, 170, 48, "Buttons", "play / next · e-stop", EXT)
    box(R, 84, CW, 48, "A browser or phone", "the device API, over HTTP", EXT)

    y2 = 166
    reader_end = y2 + klass_height([1])
    klass(L, y2, 330, "LineReader", "Cuts the serial link's bytes into lines",
          [("feed(c, target, now)", "a byte in; whole lines on")], namew=150)  # fmt: skip
    panel = [("handle(method, path, body, pin, now)", "answers one device API request"),
             ("begin_upload · upload_data · end_upload", "takes a file (song or MIDI) in parts"),
             ("install_orchestrator(o)", "lets MIDI uploads be planned here"),
             ("set_network · set_link", "its network, and how a Hub reaches it")]  # fmt: skip
    klass(R, y2, CW, "Panel", "Serves the device's web API: songs, settings, Wi-Fi; checks the PIN",
          panel, kind="the device API", namew=280)  # fmt: skip
    panel_end = y2 + klass_height(panel)

    # The songs, and planning on the rig
    y3 = max(reader_end, panel_end) + 44
    player = [("greet()", "says hello, lists the channels, to a new Hub"),
              ("on_message(line, now)", "stores, plays or stops a song, or passes it on"),
              ("poll(now)", "feeds the playing song's next command on time"),
              ("button(now)", "plays the next stored song, or stops"),
              ("request_play(slot, now)", "plays a stored song"),
              ("stop() · estop(now)", "stops; the e-stop latches until power-off"),
              ("begin_plan · plan_line · end_plan", "stores a song in the Setlist"),
              ("delete_plan(slot)", "removes a stored song")]  # fmt: skip
    klass(L, y3, CW, "Player", "Owns the songs: stores, plays, stops them (Idle → Homing → Playing)",
          player, kind="the songs", namew=240)  # fmt: skip
    player_end = y3 + klass_height(player)

    reader = [("read_midi(data, size, score, why)", "a MIDI file → a MidiScore")]
    planner = [("plan_song(score, robot, keyboard, …)", "a MidiScore → timed commands"),
               ("PlanSink::line(json)", "where each command goes, in time order")]  # fmt: skip
    tables = [("kCarriageInstruments", "the xylophone: notes, positions, speeds"),
              ("kKeyboardInstruments", "the piano: its range, its LED strip")]  # fmt: skip
    parts = [klass_height(m) for m in (reader, planner, tables)]
    lite_inner = sum(parts) + 10 * len(parts)
    lite = [("plan_midi(midi, title, slot)", "reads, plans, then stores via the Player")]
    orch = [("plan_midi(midi, title, slot)", "a MIDI file → a stored song")]
    lite_h = klass_height(lite, lite_inner)
    top = klass(R, y3, CW, "Orchestrator", "What turns a MIDI upload into a stored song", orch,
                IFACE, "interface", 230, lite_h + 12, dashed=True)  # fmt: skip
    py = klass(R + 12, top + 4, CW - 24, "OrchestratorLite",
               "The rig's own Orchestrator: plans with no server, as the Hub does",
               lite, kind="optional", namew=218, inner=lite_inner) + 4  # fmt: skip
    for (title, key, role, methods, file, namew), h in zip([
        ("MIDI reader", "read_midi", "Reads a standard MIDI file into notes, by part", reader,
         None, 236),
        ("Planner", "plan_song", "Plans a score as the Hub does: repairs, timing, LED cues",
         planner, None, 266),
        ("Instrument tables", "CarriageInstrument", "Generated from the Hub's profiles",
         tables, "duet_instrument_table.hpp, _data.hpp", 236),
    ], parts, strict=True):  # fmt: skip
        klass(R + 24, py, CW - 48, title, role, methods, namew=namew,
              file=file or file_of(key))  # fmt: skip
        py += h + 10
    orch_end = y3 + klass_height(orch, lite_h + 12)

    # The scheduler, and the values passed around
    y4 = player_end + 44
    instruments = [("on_message(json, now)", "parses a message, then on_command"),
                   ("on_command(cmd, now)", "answers it; queues a timed one, or acts now"),
                   ("poll(now)", "gives each due command to its instrument"),
                   ("submit(cmd) · accepts(cmd)", "queues a command its instrument can play"),
                   ("start_homing(now)", "the carriage homes; the queue is emptied"),
                   ("cancel() · estop()", "every instrument stops; the e-stop latches"),
                   ("keepalive(now)", "the Hub or the Player is there: no watchdog stop"),
                   ("ack(seq, status) · answered(seq)", "answers; a repeat gets the same answer"),
                   ("fault · report · halt (Reporter)", "an instrument tells the Hub; stops the rig")]  # fmt: skip
    queue = [("push(cmd)", "adds one; false when full"),
             ("top() · pop()", "the next one due"),
             ("clear()", "forgets them all")]  # fmt: skip
    acks = [("record(seq, status)", "keeps the answer given"),
            ("find(seq)", "the answer, if it was given"),
            ("forget()", "a new Hub: its seqs start again")]  # fmt: skip
    inner = klass_height(queue) + klass_height(acks) + 20
    top = klass(L, y4, CW, "Instruments",
                "The scheduler: the clock, the queue, the e-stop and the watchdog",
                instruments, kind="the rig's scheduler", namew=220, inner=inner)  # fmt: skip
    klass(L + 12, top + 4, CW - 24, "CommandQueue", "Timed commands, the earliest first",
          queue, namew=170)  # fmt: skip
    klass(L + 12, top + 14 + klass_height(queue), CW - 24, "AckLog",
          "The answers last given: a repeated command gets the same one", acks, namew=170)  # fmt: skip
    inst_end = y4 + klass_height(instruments, inner)

    values = [("Command", "one parsed message: move_at, strike_at, led_frame_at, …"),
              ("Channels", "the rig, the LED strip, MIDI out"),
              ("Config", "timings and limits"),
              ("Identity", "who the device is: the hello"),
              ("Settings", "the Wi-Fi network and the PIN"),
              ("MidiScore", "a MIDI file's notes, by part")]  # fmt: skip
    vy = max(orch_end + 44, y4)
    vh = 58 + 34 * len(values)
    add(
        f'<rect x="{R}" y="{vy}" width="{CW}" height="{vh}" rx="9" fill="{RIG[0]}" '
        f'stroke="{RIG[1]}" stroke-width="1.6"/>'
    )
    text(R + 12, vy + 21, "What they pass around", 14.5, "bold", RIG[2], "start")
    text(R + 12, vy + 39, "Plain values: no behaviour of their own", 12, fill="#334155",
         anchor="start")  # fmt: skip
    for i, (name, what) in enumerate(values):
        row = vy + 64 + 34 * i
        text(R + 12, row, name, 12.5, "bold", RIG[2], "start")
        mono(R + CW - 12, row, file_of(name))
        text(R + 12, row + 15, what, 11.5, fill="#1f2937", anchor="start")
    values_end = vy + vh

    # The instruments: one class each, behind one interface, each on its own hardware
    y5 = max(inst_end, values_end) + 50
    full = R + CW - L
    col = (full - 24 - 2 * 12) / 3
    shared = [("refuses(cmd, channel)", "why it cannot play a command: asked when it arrives"),
              ("run(cmd, now)", "plays a command whose time has come"),
              ("poll(now) · check(now)", "every loop: housekeeping · ready, or wait (homing)"),
              ("busy() · at_rest()", "moving or sounding (the watchdog guards it) · nothing to do"),
              ("quiet() · cancel()", "stop at once · a stopped song: nothing of it left showing"),
              ("distrust()", "after a fault: forget what may be wrong")]  # fmt: skip
    carriage = [("start_homing(now)", "drives to the home sensor"),
                ("run: move_at", "moves, within the rail"),
                ("run: strike_at", "strikes, once arrived"),
                ("poll(now)", "ends a strike's pulse"),
                ("check(now)", "homing; a stall halts the rig"),
                ("busy()", "is the carriage moving"),
                ("quiet() · distrust()", "stops · home again first")]  # fmt: skip
    strip = [("refuses(frame, strip)", "a frame off the strip"),
             ("run: led_frame_at", "lights the keys"),
             ("quiet()", "the keys stay lit"),
             ("cancel()", "every key off")]  # fmt: skip
    midi = [("run: note_at", "a note on, or off"),
            ("busy()", "is a note sounding"),
            ("quiet() · cancel()", "All Notes Off")]  # fmt: skip
    players = [("CarriageStriker", "The xylophone: moves to a bottle, strikes it; homes", carriage),
               ("LedStrip", "The piano's guide: lights the keys to play next", strip),
               ("MidiOut", "The bot's piano: notes on a digital piano", midi)]  # fmt: skip
    tallest = max(klass_height(m) for _, _, m in players)
    top = klass(L, y5, full, "Instrument",
                "What every instrument does for the scheduler: it runs its own commands and "
                "keeps its own hardware safe", shared, IFACE, "interface", 300, tallest + 8,
                dashed=True)  # fmt: skip
    cols = [L + 12 + i * (col + 12) for i in range(3)]
    bottoms = [klass(x, top + 4, col, name, role, methods, namew=150) + 8
               for x, (name, role, methods) in zip(cols, players, strict=True)]  # fmt: skip
    inst_row_end = y5 + klass_height(shared, tallest + 8)

    y6 = inst_row_end + 50
    hals = [("CarriageHal", "The stepper, the home sensor, the solenoid",
             [("move_to · stop · is_moving", "the stepper motor"),
              ("position · set_position", "its step count"),
              ("home_sensor()", "at the motor end"),
              ("solenoid(on)", "the striker")]),
            ("LedStripHal", "The LED strip", [("led_fill · led_show", "a frame"),
                                               ("led_clear()", "every LED off")]),
            ("MidiOutHal", "The MIDI out port", [("midi(status, d1, d2)", "one message")])]  # fmt: skip
    hal_end = 0
    for x, bottom, (name, role, methods) in zip(cols, bottoms, hals, strict=True):
        klass(x, y6, col, name, role, methods, IFACE, "interface", 195, dashed=True)
        hal_end = max(hal_end, y6 + klass_height(methods))
        arrow([(x + col / 2, bottom), (x + col / 2, y6)], "drives", (x + col / 2 + 6, y6 - 14),
              anchor="start")  # fmt: skip
    y7 = hal_end + 44
    board_end = interface(L, y7, full, "Hal", "A board's hardware: all three, in one object",
                          [("CarriageHal + LedStripHal + MidiOutHal", "what each board implements")],
                          [("Esp32Hal", "FastAccelStepper, NeoPixel strip, MIDI out on a UART", ESP),
                           ("SimHal", "modelled motion; records every strike, frame and note",
                            SIM),
                           ("ReportingHal", "a SimHal that prints what it does: QEMU, PC",
                            SIM)], 300)  # fmt: skip
    for x in cols:
        arrow([(x + col / 2, hal_end), (x + col / 2, y7)])

    # What else the core needs
    y8 = board_end + 50
    sink = [("send(json)", "one line to the Hub")]
    setlist = [("begin · append · finish", "writes a song"),
               ("abort()", "the old one stays"),
               ("open(slot) · next(buf)", "reads it back"),
               ("has · title · remove", "what is stored")]  # fmt: skip
    settings = [("load()", "the saved settings"),
                ("save(settings)", "keeps them")]  # fmt: skip
    ends = [
        interface(cols[0], y8, col, "Sink", "Where Instruments and the Player answer", sink, [
            ("Link", "WebSocket and serial", ESP),
            ("SerialSink", "the QEMU build's serial port", ESP),
            ("SocketSink", "the PC rig's socket", SIM),
            ("Print", "what the simulator reads", SIM)], 150, stack=True),
        interface(cols[1], y8, col, "Setlist", "The Player keeps songs here", setlist, [
            ("FlashSetlist", "flash (LittleFS)", ESP),
            ("MemorySetlist", "in memory", SIM)], 165, stack=True),
        interface(cols[2], y8, col, "SettingsStore", "The Panel keeps Wi-Fi and the PIN here",
                  settings, [("NvsSettingsStore", "the ESP32's NVS", ESP),
                             ("MemorySettingsStore", "in memory", SIM)], 150, stack=True),
    ]  # fmt: skip

    # The calls between them
    arrow([(175, 132), (175, y2)], "serial", (181, y2 - 14), anchor="start")
    arrow([(395, 132), (395, y3)], "WebSocket", (389, y3 - 14), anchor="end")
    arrow([(175, reader_end), (175, y3)], "on_message(line)", (180, y3 - 14), anchor="start")
    arrow([(535, 132), (535, y3)], ["button()", "estop()"], (541, y3 - 28), anchor="start")
    arrow([(950, 132), (950, y2)])
    arrow([(R, y2 + 40), (590, y2 + 40), (590, y3)], ["store, play,", "delete songs"],
          (596, y3 - 28), anchor="start")  # fmt: skip
    arrow([(950, panel_end), (950, y3)], "a MIDI upload", (956, y3 - 12), anchor="start")
    arrow([(R, y3 + 70), (L + CW, y3 + 70)])
    arrow([(330, player_end), (330, y4)], "on_command · submit · poll · …", (336, y4 - 14),
          anchor="start")  # fmt: skip
    arrow([(330, inst_end), (330, y5)], "run(cmd) when due · poll · quiet", (336, y5 - 14),
          anchor="start")  # fmt: skip

    # Who builds them
    y9 = max(ends) + 44
    text(40, y9, "Who builds these objects and wires them together", 14, "bold", "#111", "start")
    for i, (name, what, c) in enumerate([
        ("src/main.cpp", "the ESP32: also Wi-Fi (NetworkWatch), web server", ESP),
        ("src/main_qemu.cpp", "the ESP32 build in the QEMU emulator (CI)", ESP),
        ("host/duet_device.cpp", "the rig as a PC program: the Hub's full-loop tests", SIM),
        ("test/native/duet_core_cli.cpp", "replays a run: what the simulator plays", SIM),
    ]):  # fmt: skip
        box(32 + i * 308, y9 + 14, 296, 54, name, what, c)
    text(W / 2, y9 + 100, "Each builds Instruments and a Player on its own Hal, Sink and Setlist; "
         "the ESP32 and the PC rig add a Panel (with a SettingsStore) and, optionally, "
         "OrchestratorLite.", 12.5, fill="#475569")  # fmt: skip
    text(W / 2, y9 + 122, "Files: the core's are in firmware/lib/duet_core/src/ (shown by name); "
         "the rest are under firmware/.", 12.5, fill="#475569")  # fmt: skip
    for i, part in enumerate(out[:4]):  # the frame, cut to what was drawn
        out[i] = part.replace(f"0 0 {width} {height}", f"0 0 {width} {y9 + 140}").replace(
            f'height="{height}"', f'height="{y9 + 140}"'
        )
    return finish()


DIAGRAMS = {
    "system-architecture.svg": system_architecture,
    "test-setup.svg": test_setup,
    "firmware-objects.svg": firmware_objects,
}


def main() -> None:
    argparse.ArgumentParser(
        description=__doc__.splitlines()[0]
    ).parse_args()  # --help, nothing else
    for name, draw in DIAGRAMS.items():
        (IMAGES / name).write_text(draw(), encoding="utf-8")
        print(f"wrote {IMAGES / name}")


if __name__ == "__main__":
    main()
