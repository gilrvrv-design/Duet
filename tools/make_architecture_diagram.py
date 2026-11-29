"""Draw the system architecture diagram: the Hub's components, the rig's components and
hardware, and the people and services around them.

    python tools/make_architecture_diagram.py

Writes docs/images/system-architecture.svg. The layout is drawn by hand here, so edit this
file, not the SVG, when a component or a link changes.
"""

from __future__ import annotations

from html import escape
from pathlib import Path

OUT = Path(__file__).resolve().parents[1] / "docs" / "images" / "system-architecture.svg"

W, H = 1280, 990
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
        '<rect x="280" y="56" width="720" height="456" rx="14" fill="#f8fafc" stroke="#1d4ed8" '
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
    box(310, 200, 190, 66, "Orchestrator Full", ("cast · check · repair", "write the plan"))
    box(545, 200, 190, 66, "Repertoire", ("songs and their versions",), cyl=True)
    box(780, 200, 190, 66, "Songwriter", ("request · recording", "MIDI → song"))
    box(310, 340, 190, 66, "Listener", ("hears the pianist", "MIDI keys · microphone"))
    box(545, 340, 190, 66, "Conductor", ("play · wait · follow", "link: gateway, clock sync"))
    box(780, 340, 190, 66, "Teacher", ("grade · skill model", "next lesson"))
    add(
        '<rect x="780" y="438" width="190" height="60" rx="6" fill="#ffffff" stroke="#94a3b8" '
        'stroke-dasharray="4 3"/>'
    )
    text(875, 460, "Shared vocabulary", 12, "bold", "#334155")
    text(875, 478, "music · instruments · protocol", 11, fill="#475569")
    text(875, 492, "record · clock", 11, fill="#475569")

    arrow([(780, 233), (737, 233)], "song", (758, 225))
    arrow([(545, 233), (502, 233)], "song", (523, 225))
    arrow([(405, 266), (405, 302), (640, 302), (640, 338)], "plan", (520, 297))
    arrow([(500, 373), (543, 373)], "notes", (521, 365))
    arrow([(735, 373), (778, 373)], "record", (757, 365))
    arrow([(875, 340), (875, 268)], "next lesson", (884, 308), anchor="start")

    # Around the Hub
    box(40, 98, 200, 50, "Phone or web app", "", EXT)
    arrow([(240, 123), (308, 123)], "HTTPS", (274, 115))
    box(1040, 200, 200, 66, "Claude API", ("composition", "(cloud, optional)"), CLOUD)
    arrow([(970, 233), (1038, 233)], "HTTPS", (1004, 225))

    # The rig
    add(
        '<rect x="280" y="580" width="720" height="330" rx="14" fill="#f7fef9" stroke="#15803d" '
        'stroke-width="2"/>'
    )
    text(298, 604, "Rig", 15, "bold", "#14532d", "start")
    text(330, 604, "ESP32 · C++ core duet_core (firmware/)", 12, fill="#475569", anchor="start")
    box(310, 620, 190, 66, "Instruments", ("sound and guide, within", "the hardware's limits"), RIG)
    box(545, 620, 190, 66, "Player", ("plays a plan on", "the rig's clock"), RIG)
    box(
        780,
        620,
        190,
        66,
        "Rig panel",
        ("the page · device API /api", "plan files in, play, stop"),
        RIG,
    )
    box(545, 720, 190, 66, "Setlist", ("8 plans, kept in flash",), RIG, cyl=True)
    box(
        780,
        720,
        190,
        66,
        "Orchestrator Lite",
        ("optional: plans a MIDI", "file with no Hub"),
        RIG,
        dashed=True,
    )

    # The link
    arrow([(640, 406), (640, 618)], both=True)
    text(652, 538, "protocol 6 · WebSocket on the LAN or USB serial", 12, "bold", "#111", "start")
    text(
        652,
        555,
        "timed commands · plan uploads · clock sync · state",
        11.5,
        fill="#374151",
        anchor="start",
    )

    arrow([(545, 653), (502, 653)])
    arrow([(780, 653), (737, 653)], "play", (758, 645))
    arrow([(875, 686), (875, 718)], "MIDI file", (884, 707), anchor="start")
    arrow([(780, 753), (737, 753)], "plan", (758, 745))
    arrow([(640, 720), (640, 688)], "plays", (632, 708), anchor="end")

    hw = [
        ("LED strip", "over the piano keys"),
        ("Stepper + belt", "moves the carriage"),
        ("Solenoid", "strikes the bottles"),
        ("Home sensor", "finds position 0"),
    ]
    xs = [310, 480, 650, 820]
    add('<path d="M405,686 L405,810" fill="none" stroke="#6b7280" stroke-width="1.6"/>')
    add('<path d="M385,810 L895,810" fill="none" stroke="#6b7280" stroke-width="1.6"/>')
    for x, (t, s) in zip(xs, hw, strict=True):
        add(
            f'<path d="M{x + 75},810 L{x + 75},832" fill="none" stroke="#6b7280" stroke-width="1.6"/>'
        )
        box(x, 832, 150, 56, t, s, HW)

    # Around the rig
    box(1040, 620, 200, 66, "Browser on the LAN", ("the rig's own page", "(no Hub needed)"), EXT)
    arrow([(1040, 653), (972, 653)], "HTTP", (1006, 645))
    box(40, 832, 200, 56, "Pianist", ("plays the piano", "following the lights"), EXT)
    arrow([(310, 860), (242, 860)], "light guide", (276, 852))
    arrow(
        [(140, 832), (140, 373), (308, 373)],
        ["MIDI keys", "or microphone"],
        (150, 600),
        anchor="start",
    )

    # Legend
    y = 936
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
        970,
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
