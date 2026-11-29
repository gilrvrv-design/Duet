"""Draw the system architecture diagram: the Hub's components (the Songwriter with its
three sources), the rig's components and its two instruments with their hardware, and the
people and services around them.

    python tools/make_architecture_diagram.py

Writes docs/images/system-architecture.svg. The layout is drawn by hand here, so edit this
file, not the SVG, when a component or a link changes.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "images" / "system-architecture.svg"

W, H = 1280, 1066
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


def box(x, y, w, h, title, sub=(), c=HUB, dashed=False, cyl=False):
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
    top = y + h / 2 - (len(lines) * 15) / 2 + 4 + (9 if cyl else 0)
    text(x + w / 2, top, title, 14, "bold", ink)
    for i, s in enumerate(lines):
        text(x + w / 2, top + 17 + i * 15, s, 11.5, fill="#374151")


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


def diagram() -> str:
    out.clear()
    add(
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {W} {H}" '
        'font-family="Helvetica, Arial, sans-serif" font-size="13">'
    )
    add(
        "<title>Duet system architecture: the Hub's components, the rig's components and "
        "hardware, and the people and services around them</title>"
    )
    add(
        '<defs><marker id="a" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
        'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
        'fill="#334155"/></marker></defs>'
    )
    add(f'<rect width="{W}" height="{H}" fill="#ffffff"/>')
    text(W / 2, 32, "Duet system architecture", 19, "bold", "#111")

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
        "REST API /v1 · duet command line · background jobs: it calls the components below",
    )
    group(780, 172, 190, 180, "Songwriter", "", HUB)
    box(792, 202, 166, 42, "Compose", "a request, with Claude")
    box(792, 250, 166, 42, "Transcribe", "a recording → notes")
    box(792, 298, 166, 42, "Import", "a MIDI file or song JSON")
    box(545, 229, 190, 66, "Repertoire", ("songs and their versions",), cyl=True)
    box(310, 229, 190, 66, "Orchestrator Full", ("cast · check · repair", "write the plan"))
    box(310, 392, 190, 66, "Listener", ("hears the pianist", "MIDI keys · microphone"))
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
    box(40, 98, 200, 50, "Phone or web app", "", EXT)
    arrow([(240, 123), (308, 123)], "HTTPS", (274, 115))
    box(1040, 192, 200, 62, "Claude API", ("composition", "(cloud, optional)"), CLOUD)
    arrow([(958, 223), (1038, 223)], "HTTPS", (1004, 215))

    # The rig
    add(
        '<rect x="280" y="612" width="720" height="372" rx="14" fill="#f7fef9" stroke="#15803d" '
        'stroke-width="2"/>'
    )
    text(298, 636, "Rig", 15, "bold", "#14532d", "start")
    text(330, 636, "ESP32 · C++ core duet_core (firmware/)", 12, fill="#475569", anchor="start")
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
    add("</svg>")
    return "\n".join(out) + "\n"


def main() -> None:
    OUT.write_text(diagram(), encoding="utf-8")
    print(f"wrote {OUT}")


if __name__ == "__main__":
    main()
