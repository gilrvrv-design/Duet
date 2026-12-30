"""Draw the architecture diagrams, by hand-placed layout:

- docs/images/system-architecture.svg: the Hub's components (the Songwriter with its four
  parts and the services they call), the rig's components and its two instruments with
  their hardware, and the people and services around them;
- docs/images/test-setup.svg: what stands in for the rig, the pianist, the cloud and the
  browser when the Hub is tested without the hardware;
- docs/images/firmware-objects.svg: the rig firmware's objects, what each does, the
  interfaces they work through, and what implements each on the ESP32, in the simulator
  and on a PC.

    python tools/make_architecture_diagram.py

Edit this file, not the SVGs, when a link or a stand-in changes; the system's components
and the firmware's objects with their files are described in duet.studio.architecture,
which the System check and Firmware lab pages draw from too.
"""

from __future__ import annotations

import argparse
from html import escape
from pathlib import Path

from duet.protocol import PROTOCOL
from duet.studio.architecture import COMPONENT, CORE_DIR, FIRMWARE_FILES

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


def component(x, y, key, **how):
    """One of the system's components (duet.studio.architecture), in a box of its own."""
    c = COMPONENT[key]
    box(x, y, 190, 66, c.title, c.what, **how)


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


def arrow(points, label=None, at=None, both=False, head=True, color="#334155", anchor="middle",
          dashed=False):  # fmt: skip
    d = " ".join(f"{'M' if i == 0 else 'L'}{x},{y}" for i, (x, y) in enumerate(points))
    ends = (' marker-end="url(#a)"' if head else "") + (' marker-start="url(#a)"' if both else "")
    dash = ' stroke-dasharray="5 4"' if dashed else ""
    add(f'<path d="{d}" fill="none" stroke="{color}" stroke-width="1.6"{dash}{ends}/>')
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
        1126,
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
    text(
        372,
        80,
        "laptop, Raspberry Pi or the cloud (Fly) · Python (src/duet)",
        12,
        fill="#475569",
        anchor="start",
    )
    box(
        310,
        96,
        660,
        42,
        "Studio API",
        "REST API /v1 · the play page · duet command line · jobs: it calls the components below",
    )
    # In the order a song goes through: a recording is transcribed, its notes read,
    # its melody found, then arranged for both players; a request is composed from nothing.
    group(780, 144, 190, 274, "Songwriter", "", HUB)
    box(792, 168, 166, 38, "Transcribe", "a recording → MIDI")
    box(792, 218, 166, 38, "Read notes", "MIDI → notes, beats, players")
    box(792, 268, 166, 50, "Melody", ("which notes are the melody", "model: melodyline"))
    box(792, 328, 166, 38, "Arrange", "a duet: ChatGPT, or rules")
    box(792, 372, 166, 38, "Compose", "a new song: ChatGPT")
    for y in (206, 256):
        arrow([(875, y), (875, y + 11)])
    arrow([(875, 318), (875, 327)])
    # Two repertoires: the server's songs, and in the browser those a person adds.
    box(545, 172, 190, 66, "Repertoire: server", COMPONENT["repertoire"].what, cyl=True)
    box(545, 262, 190, 66, "Repertoire: browser", "songs added on this device", EXT, cyl=True)
    component(310, 229, "orchestrator")
    component(310, 432, "listener")
    component(545, 432, "conductor")
    component(780, 432, "teacher")
    add(
        '<rect x="310" y="508" width="318" height="36" rx="6" fill="#ffffff" stroke="#94a3b8" '
        'stroke-dasharray="4 3"/>'
    )
    text(469, 523, "Shared vocabulary", 12, "bold", "#334155")
    text(469, 538, "music · instruments · protocol · record · clock", 11, fill="#475569")

    for y, into in ((205, 248), (295, 276)):
        arrow([(780, y), (737, y)], "song", (758, y - 8))
        arrow([(545, y), (523, y), (523, into), (502, into)])
    text(523, 194, "song", 11.5, fill="#1f2937", halo=True)
    arrow([(405, 295), (405, 374), (640, 374), (640, 430)], "plan", (520, 369))
    arrow([(500, 465), (543, 465)], "notes", (521, 457))
    arrow([(735, 458), (778, 458)], "record", (757, 452))
    arrow([(780, 472), (737, 472)], ["live", "grades"], (757, 488))
    arrow([(875, 432), (875, 419)], "next lesson (API)", (884, 430), anchor="start",
          dashed=True)  # fmt: skip

    # Around the Hub
    box(40, 94, 180, 60, "Phone or browser", "the Play page", EXT)
    arrow([(220, 112), (308, 112)], "HTTPS", (250, 104))
    arrow([(308, 130), (222, 130)], ["live:", "the rig"], (250, 150))
    arrow([(180, 148), (180, 450), (308, 450)], ["page keys, or a", "MIDI keyboard"], (188, 290),
          anchor="start")  # fmt: skip
    box(
        1040,
        154,
        200,
        60,
        "Transcription service",
        ("SheetSage2: tune, metre, beats", "(Fly, private network)"),
        CLOUD,
    )
    arrow([(958, 187), (1038, 187)], "recording", (1008, 179))
    box(
        1040,
        318,
        200,
        88,
        "ChatGPT (OpenAI API)",
        ("arranging, composing", "(cloud)"),
        CLOUD,
    )
    arrow([(958, 347), (1038, 347)], "HTTPS", (1017, 339))
    arrow([(958, 391), (1038, 391)], "HTTPS", (1017, 383))

    # The rig
    add(
        '<rect x="280" y="612" width="720" height="432" rx="14" fill="#f7fef9" stroke="#15803d" '
        'stroke-width="2"/>'
    )
    rig = COMPONENT["rig"]
    add(
        f'<text x="298" y="636" font-size="15" font-weight="bold" fill="#14532d" '
        f'xml:space="preserve">{escape(rig.title)}<tspan font-size="12" font-weight="normal" '
        f'fill="#475569">  {escape(rig.what[0])}</tspan></text>'
    )
    text(
        990,
        1038,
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
    arrow([(640, 498), (640, 650)], both=True)
    link = COMPONENT["link"]
    text(652, 561, link.title, 12.5, "bold", "#111", "start")
    for i, line in enumerate(link.what):
        text(652, 578 + 17 * i, line, 12 - 0.5 * i, fill="#111" if i == 0 else "#374151",
             anchor="start")  # fmt: skip

    arrow([(780, 685), (737, 685)], "play", (758, 677))
    # plan files kept on the rig: loaded on its panel, or sent over the link
    arrow([(780, 706), (757, 706), (757, 768), (737, 768)], "plan file", (757, 738))
    arrow([(640, 643), (527, 643), (527, 785), (543, 785)], ["plan", "upload"], (520, 742),
          anchor="end")  # fmt: skip
    arrow([(875, 718), (875, 750)], "MIDI file", (884, 739), anchor="start")
    arrow([(780, 800), (737, 800)], "plan", (758, 797))
    arrow([(640, 752), (640, 720)], "plays", (632, 740), anchor="end")

    # The instruments, each with its hardware
    arrow([(545, 685), (405, 685), (405, 852)], ["timed", "commands"], (415, 760), anchor="start")
    arrow([(405, 834), (757, 834), (757, 852)])
    group(310, 854, 190, 170, "Piano", "instrument piano-88", RIG, "played by the pianist")
    box(322, 900, 166, 52, "Microphone", "its notes heard on the rig", HW)
    box(322, 960, 166, 52, "LED strip", "lights the next keys", HW)
    group(545, 854, 425, 170, "Xylophone", "instrument bottles-v1", RIG, "played by the bot")
    for (x, y), (t, s) in zip(
        ((557, 900), (762, 900), (557, 960), (762, 960)),
        (
            ("Stepper + belt", "moves the carriage"),
            ("Solenoid", "strikes a bottle"),
            ("Home sensor", "finds position 0"),
            ("Distance sensor", "finds the bottles"),
        ),
        strict=True,
    ):
        box(x, y, 196, 52, t, s, HW)

    # Around the rig
    box(1040, 652, 200, 66, "Browser on the LAN", ("the rig's own page", "(no Hub needed)"), EXT)
    arrow([(1040, 685), (972, 685)], "HTTP", (1006, 677))
    box(40, 958, 200, 56, "Pianist", ("plays the piano", "following the lights"), EXT)
    arrow([(322, 986), (242, 986)], "light guide", (276, 978))
    arrow([(140, 958), (140, 465), (308, 465)], "MIDI keys", (150, 650), anchor="start")
    arrow([(322, 926), (262, 926), (262, 480), (308, 480)], ["notes heard on the rig,", "or its sound"],
          (270, 586), anchor="start")  # fmt: skip

    # Legend
    y = 1072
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
        1104,
        "Every command is sent ahead of time with an absolute time, so a note is not late "
        "for a short delay on the network.",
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
    box(935, 192, 300, 48, "Scripted ChatGPT", "canned answers, no network")
    box(935, 248, 300, 48, "Fake stem separator", "audio without a GPU")
    arrow([(918, 255), (812, 255)], "answers", (865, 247))

    text(
        640,
        410,
        f"Instead of the rig: protocol {PROTOCOL}, so the Hub cannot tell them apart",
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
        ("Real rig", ("ESP32, motors, LEDs:", "tried by hand"), True),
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


def interface(x, y, w, name, role, methods, impls, namew, across=0):
    """An interface the core needs, its methods, and the classes that implement it, in
    rows of ``across`` (all side by side when 0; 1 stacks them in a narrow column)."""
    across = across or len(impls)
    inner = IMPL_H * -(-len(impls) // across) + 8
    top = klass(x, y, w, name, role, methods, IFACE, "interface", namew, inner, dashed=True)
    gap = 10
    each = (w - 24 - gap * (across - 1)) / across
    for i, (impl, what, c) in enumerate(impls):
        row, at = divmod(i, across)
        bx, by = x + 12 + at * (each + gap), top + 4 + row * IMPL_H
        box(bx, by, each, IMPL_H - 6, impl, what, c, code=file_of(impl))
    return y + klass_height(methods, inner)


def firmware_objects() -> str:
    width, height = W, 4000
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
    box(L, 84, 380, 48, "The Hub", "on the home network, the site the rig dials, or USB", EXT)
    box(450, 84, 170, 48, "Buttons", "play / next · e-stop", EXT)
    box(R, 84, CW, 48, "A browser or phone", "the device API, over HTTP", EXT)

    y2 = 166
    reader_end = y2 + klass_height([1])
    klass(L, y2, 330, "LineReader", "Cuts the serial link's bytes into lines",
          [("feed(c, target, now)", "a byte in; whole lines on")], namew=150)  # fmt: skip
    panel = [("handle(method, path, body, caller, now)", "answers one device API request"),
             ("begin_upload · upload_data · end_upload", "takes a file (song or MIDI) in parts"),
             ("install_orchestrator(o)", "lets MIDI uploads be planned here"),
             ("set_network · set_link · set_dial", "its network, how a Hub reaches it, the dial")]  # fmt: skip
    klass(R, y2, CW, "Panel",
          "Serves the device's web API: songs, settings, Wi-Fi, the piano; checks the PIN",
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
              ("delete_plan(slot)", "removes a stored song"),
              ("calibrate_lights(piano)", "the calibration lights, while nothing plays")]  # fmt: skip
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
                   ("set_piano · calibrate_lights(piano)", "the saved piano · the LedStrip's"),
                   ("hear: listen · expect · bottle", "the Hub's commands for the Microphone"),
                   ("install_ears(ears)", "a board with a microphone wired: Hearing"),
                   ("heard · sound (HeardSink, SoundSink)", "what the Microphone gives, to the Hub"),
                   ("ack(seq, status) · answered(seq)", "answers; a repeat gets the same answer"),
                   ("fault · report · halt (Reporter)", "an instrument tells the Hub; stops the rig")]  # fmt: skip
    queue = [("push(cmd)", "adds one; false when full"),
             ("top() · pop()", "the next one due"),
             ("clear()", "forgets them all")]  # fmt: skip
    acks = [("record(seq, status)", "keeps the answer given"),
            ("find(seq)", "the answer, if it was given"),
            ("forget()", "a new Hub: its seqs start again")]  # fmt: skip
    mic = [("listen(on, sound, channel)", "the ears name the notes, or the Hub hears"),
           ("expect(pitches, n, since_us)", "wait mode: the notes waited for"),
           ("bottle_struck · bottle_sounds", "the bottles, not taken for the pianist"),
           ("poll()", "reads the samples: to the ears, or as sound"),
           ("install_ears(ears)", "where a microphone is wired")]  # fmt: skip
    inner = klass_height(queue) + klass_height(acks) + klass_height(mic) + 30
    top = klass(L, y4, CW, "Instruments",
                "The scheduler: the clock, the queue, the e-stop and the watchdog",
                instruments, kind="the rig's scheduler", namew=250, inner=inner)  # fmt: skip
    klass(L + 12, top + 4, CW - 24, "CommandQueue", "Timed commands, the earliest first",
          queue, namew=170)  # fmt: skip
    klass(L + 12, top + 14 + klass_height(queue), CW - 24, "AckLog",
          "The answers last given: a repeated command gets the same one", acks, namew=170)  # fmt: skip
    mic_y = top + 24 + klass_height(queue) + klass_height(acks)
    klass(L + 12, mic_y, CW - 24, "Microphone",
          "Not an instrument: it plays nothing, it hears (listen, expect, bottle)", mic,
          namew=230)  # fmt: skip
    inst_end = y4 + klass_height(instruments, inner)

    values = [("Command", "one parsed message: move_at, strike_at, light_at, …"),
              ("Channels", "the rig, the LED strip, MIDI out"),
              ("Config", "timings and limits"),
              ("Identity", "who the device is: the hello"),
              ("Settings", "the Wi-Fi, the PIN, the site to dial and its key, the piano"),
              ("PianoSetup", "the piano's keys and the LED strip over them (/api/piano)"),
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

    # The rig's ears, which a board with a microphone installs in the Microphone
    hearing = [("start() · stop()", "takes its work space (100 KB) · gives it back"),
               ("feed(samples, n, first_us, out)", "each note heard, to a HeardSink"),
               ("expect(pitches, n, since_us, out)", "wait mode: hears chords too"),
               ("bottle_struck · bottle_sounds", "the bottles ringing, known")]  # fmt: skip
    hy = max(values_end + 30, mic_y)
    klass(R, hy, CW, "Hearing", "The rig's ears: names the notes the pianist plays (with duet_fft)",
          hearing, kind="optional", namew=250)  # fmt: skip
    arrow([(L + CW - 12, mic_y + 30), (R, mic_y + 30)] if hy == mic_y else
          [(L + CW - 12, mic_y + 30), (640, mic_y + 30), (640, hy + 30), (R, hy + 30)])  # fmt: skip
    right_end = hy + klass_height(hearing)

    # The instruments: one class each, behind one interface, each on its own hardware
    y5 = max(inst_end, right_end) + 50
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
                ("fault OFF_BOTTLE", "no bottle seen: no strike"),
                ("poll(now)", "ends a strike's pulse"),
                ("check(now)", "homing, stalls, the bottle sensor"),
                ("busy()", "is the carriage moving"),
                ("quiet() · distrust()", "stops · home again first")]  # fmt: skip
    strip = [("refuses(frame, strip)", "a frame off the strip"),
             ("run: light_at", "lights a key, by its strip"),
             ("quiet()", "the keys stay lit"),
             ("cancel()", "every key off"),
             ("calibrate(piano)", "each C red, middle C white")]  # fmt: skip
    midi = [("run: note_at", "a note on, or off"),
            ("busy()", "is a note sounding"),
            ("quiet() · cancel()", "All Notes Off")]  # fmt: skip
    players = [("CarriageStriker", "The xylophone: moves to a bottle, strikes it; homes", carriage),
               ("LedStrip", "The piano's guide: lights the keys (PianoSetup)", strip),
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

    # One interface for each instrument's hardware, and the microphone's: four across,
    # each under the instrument that drives it
    y6 = inst_row_end + 50
    hals = [("CarriageHal", "The stepper, home sensor, solenoid, bottle sensor", 365, 180,
             [("move_to · stop · is_moving", "the stepper motor"),
              ("position · set_position", "its step count"),
              ("home_sensor()", "at the motor end"),
              ("solenoid(on)", "the striker"),
              ("distance_reading(mm)", "the bottle sensor, if any")]),
            ("LedStripHal", "The LED strip", 265, 140, [("led_fill · led_show", "a frame"),
                                                         ("led_clear()", "every LED off")]),
            ("MidiOutHal", "The MIDI out port", 250, 140, [("midi(status, d1, d2)", "one message")]),
            ("MicrophoneHal", "Read by the Microphone, in Instruments", 284, 150,
             [("mic_start · mic_stop", "while listening"),
              ("mic_read(out, max, …)", "the samples heard")])]  # fmt: skip
    x, spans = L, []  # each interface's left, right and bottom
    for name, role, w, namew, methods in hals:
        klass(x, y6, w, name, role, methods, IFACE, "interface", namew, dashed=True)
        spans.append((x, x + w, y6 + klass_height(methods)))
        x += w + 12
    hal_end = max(bottom for _, _, bottom in spans)
    for cx, bottom, (a, b, _) in zip(cols, bottoms, spans, strict=False):
        ax = (max(cx, a) + min(cx + col, b)) / 2  # where the instrument and its interface meet
        arrow([(ax, bottom), (ax, y6)], "drives", (ax + 6, y6 - 14), anchor="start")
    y7 = hal_end + 44
    board_end = interface(L, y7, full, "Hal",
                          "A board's hardware: all four, in one object; the ESP32's from the "
                          "parts its build chooses",
                          [("CarriageHal + LedStripHal + MidiOutHal + MicrophoneHal",
                            "what each board implements")],
                          [("Esp32Hal", "NeoPixel strip, MIDI out (UART), over a carriage part",
                            ESP),
                           ("Esp32Carriage", "FastAccelStepper; a VL53L1X bottle sensor, if fitted",
                            ESP),
                           ("Esp32Microphone", "the SP805E's own microphone, on an ADC pin", ESP),
                           ("NoCarriage", "the piano board's carriage part: none", ESP),
                           ("SimHal", "modelled motion and a pianist; records all it does", SIM),
                           ("ReportingHal", "a SimHal that prints what it does: QEMU, PC",
                            SIM)], 380, across=3)  # fmt: skip
    for a, b, bottom in spans:
        arrow([((a + b) / 2, bottom), ((a + b) / 2, y7)])

    # What else the core needs
    y8 = board_end + 50
    sink = [("send(json)", "one line to the Hub"),
            ("send_sound(json)", "the microphone's sound")]  # fmt: skip
    setlist = [("begin · append · finish", "writes a song"),
               ("abort()", "the old one stays"),
               ("open(slot) · next(buf)", "reads it back"),
               ("has · title · remove", "what is stored")]  # fmt: skip
    settings = [("load()", "the saved settings"),
                ("save(settings)", "keeps them")]  # fmt: skip
    ends = [
        interface(cols[0], y8, col, "Sink", "Where Instruments and the Player answer", sink, [
            ("Link", "WebSocket (home Hub, or the site dialed); serial", ESP),
            ("SerialSink", "the QEMU build's serial port", ESP),
            ("SocketSink", "the PC rig's socket", SIM),
            ("Print", "what the simulator reads", SIM)], 150, across=1),
        interface(cols[1], y8, col, "Setlist", "The Player keeps songs here", setlist, [
            ("FlashSetlist", "flash (LittleFS)", ESP),
            ("MemorySetlist", "in memory", SIM)], 165, across=1),
        interface(cols[2], y8, col, "SettingsStore", "The Panel keeps the Settings here",
                  settings, [("NvsSettingsStore", "the ESP32's NVS", ESP),
                             ("MemorySettingsStore", "in memory", SIM)], 150, across=1),
    ]  # fmt: skip

    # The calls between them
    arrow([(175, 132), (175, y2)], "serial", (181, y2 - 14), anchor="start")
    arrow([(395, 132), (395, y3)], "WebSocket", (389, y3 - 14), anchor="end")  # either way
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

    # The rest of the core: for the LED strip and the planner, and for two of the builds
    y85 = max(ends) + 50
    text(L, y85, "Also in the core: for the LED strip and the planner, and for two builds", 14,
         "bold", "#111", "start")  # fmt: skip
    helpers = [
        ("Keys", "Which LEDs light each key: the planner, calibration",
         [("span(midi) · lit(midi)", "a key's LEDs · is it lit"),
          ("total()", "the strip's LEDs")], 165),
        ("NetworkWatch", "Keeps the ESP32 on its Wi-Fi, or opens setup",
         [("poll(now_ms, connected, …)", "Rejoin, OpenSetup, Rejoined")], 190),
        ("XylophoneDemo", "The demo build's xylophone, through a CarriageStriker",
         [("toggle(now)", "homes, then plays; or stops"),
          ("home_only(now)", "stops, then homes"),
          ("poll(now)", "every loop")], 130),
    ]  # fmt: skip
    for x, (name, role, methods, namew) in zip(cols, helpers, strict=True):
        klass(x, y85 + 14, col, name, role, methods, namew=namew)
    helpers_end = y85 + 14 + max(klass_height(m) for _, _, m, _ in helpers)

    # Who builds them
    y9 = helpers_end + 44
    text(40, y9, "Who builds these objects and wires them together", 14, "bold", "#111", "start")
    for i, (name, what, c) in enumerate([
        ("src/main.cpp", "the ESP32 rig: Wi-Fi (NetworkWatch), the dial, web server", ESP),
        ("src/main.cpp on boards/sp805e", "the piano board: no carriage, its own microphone",
         ESP),
        ("src/main_demo.cpp", "the xylophone demo alone (XylophoneDemo): no Hub", ESP),
        ("src/main_qemu.cpp", "the ESP32 build in the QEMU emulator (CI)", ESP),
        ("host/duet_device.cpp", "the rig as a PC program: the Hub's full-loop tests", SIM),
        ("test/native/duet_core_cli.cpp", "replays a run, or hears a recording", SIM),
    ]):  # fmt: skip
        row, at = divmod(i, 3)
        box(L + at * 406, y9 + 14 + row * 64, 388, 54, name, what, c)
    notes = ["Each but the demo builds Instruments and a Player on its own Hal, Sink and "
             "Setlist, and installs Hearing where a microphone is (the piano board, QEMU, PC);",
             "the ESP32 and the PC rig add a Panel (with a SettingsStore) and, optionally, "
             "OrchestratorLite. The demo builds a XylophoneDemo on an Esp32Carriage.",
             "Files: the core's are in firmware/lib/duet_core/src/ (shown by name); "
             "the rest are under firmware/."]  # fmt: skip
    for i, note in enumerate(notes):
        text(W / 2, y9 + 164 + i * 22, note, 12.5, fill="#475569")
    end = y9 + 164 + 22 * len(notes)
    for i, part in enumerate(out[:4]):  # the frame, cut to what was drawn
        out[i] = part.replace(f"0 0 {width} {height}", f"0 0 {width} {end}").replace(
            f'height="{height}"', f'height="{end}"'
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
