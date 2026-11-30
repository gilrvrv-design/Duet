"""Draw docs/images/firmware-files.svg: how the firmware's C++ files use each other, read
from their #include lines.

    python tools/make_firmware_map.py

A box is a file (a .hpp and its .cpp are one box); an arrow is an #include, from the file
that uses to the file used. An include that another path already implies is left out,
so each arrow is a direct use that matters. The rows are the code's layers: a file sits
below the files that use it. The colours say where the code runs: the core runs in the
simulator and on the ESP32; the ESP32's own code only on the board.

Every file needs a line in ROLES, with its row and its job; the tool stops if one is
missing or stale, or if a file sits above one it uses. Edit ROLES, not the SVG.
"""

from __future__ import annotations

import argparse
import re
from html import escape
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
FIRMWARE = ROOT / "firmware"
IMAGES = ROOT / "docs" / "images"
# made at build time (build/gen), not in the tree: by the generator whose includes they get
GENERATED = {"web_assets.h": FIRMWARE / "tools/embed_web.py"}
TESTS = {"test_core.cpp", "fuzz_core.cpp"}  # they use the whole core: told, not drawn

# file -> (its row, from the programs at the top to the core's foundations; its job)
ROLES = {
    # programs
    "main.cpp": (0, "the ESP32 firmware"),
    "main_qemu.cpp": (0, "the ESP32 build CI runs in QEMU"),
    "duet_device": (0, "the rig as a program on a PC"),
    "http_server.hpp": (0, "its small HTTP server"),
    "duet_core_cli": (0, "replays a run: the simulator"),
    # the ESP32's own code
    "board.h": (2, "pins and features, per board"),
    "rig.h": (2, "this rig: id, strip, channels"),
    "identity.h": (1, "the hello: who the device is"),
    "rig_orchestrator.h": (1, "Orchestrator Lite for this rig"),
    "serial_link.h": (1, "lines over USB serial"),
    "flash_setlist.h": (1, "songs kept in flash"),
    "nvs_settings.h": (1, "settings kept in NVS"),
    "wokwi.h": (1, "changes for the Wokwi simulator"),
    "web_assets.h": (1, "the web app, gzipped"),
    # the core
    "duet_orchestrator_lite": (3, "plans a MIDI file on the rig"),
    "duet_panel": (3, "the device API: songs, settings"),
    "duet_player": (4, "plays songs; the play button"),
    "duet_plan": (4, "a MIDI file to a plan, as the Hub"),
    "duet_line_reader": (3, "a line in, to the instruments"),
    "duet_instruments": (5, "carriage, striker, LEDs, safety"),
    "duet_queue": (6, "commands waiting for their time"),
    "duet_protocol": (6, "the Hub's messages, in and out"),
    "duet_json": (7, "a small JSON reader and writer"),
    "duet_midi": (5, "the MIDI file reader"),
    "duet_settings": (4, "Wi-Fi and PIN settings"),
    "duet_setlist": (5, "where songs are kept"),
    "duet_hal": (7, "the hardware, as an interface"),
    "duet_sim_hal": (4, "simulated hardware"),
    "duet_report_hal": (3, "simulated hardware that reports"),
    "duet_acks": (7, "the answers to commands"),
    "duet_config": (7, "timings and limits"),
    "duet_features": (7, "what a board has"),
    "duet_channels": (7, "the channels: rig, LEDs, MIDI"),
    "duet_instrument_table": (7, "the instrument table's types"),
    "duet_instrument_data": (7, "the instruments, from profiles"),
    "duet_pymath": (7, "Python's float arithmetic"),
    "duet_network_watch": (4, "when to rejoin the Wi-Fi"),
    "duet_web": (4, "serves the web app"),
}

# (title, fill, stroke, ink)
CORE = ("the core: runs in the simulator and on the ESP32", "#dcfce7", "#15803d", "#14532d")
ESP32 = ("the ESP32's own code: only on the board", "#ffedd5", "#c2410c", "#7c2d12")
PROGRAM = ("programs: the firmware, and the tools on a PC", "#dbeafe", "#1d4ed8", "#1e3a8a")

BOX_W, BOX_H, GAP_X, ROW_H, MARGIN, TOP = 196, 46, 14, 92, 24, 96


def sources() -> dict[str, Path]:
    """Every C++ file of the firmware, by name."""
    folders = ["lib/duet_core/src", "src", "host", "test/native", "boards/esp32-classic"]
    files = {}
    for folder in folders:
        for path in sorted((FIRMWARE / folder).iterdir()):
            if path.suffix in {".cpp", ".hpp", ".h"} and path.name not in TESTS:
                files[path.name] = path
    return files


def node(name: str) -> str:
    """A .hpp and its .cpp are one box."""
    stem, suffix = name.rsplit(".", 1)
    return stem if suffix in {"hpp", "cpp"} and stem.startswith("duet_") else name


def graph() -> tuple[dict[str, set[str]], dict[str, list[Path]]]:
    """What each box includes, and its files."""
    files = sources()
    uses: dict[str, set[str]] = {node(n): set() for n in [*files, *GENERATED]}
    where: dict[str, list[Path]] = {}
    for name, path in files.items():
        where.setdefault(node(name), []).append(path)
    for name, path in [*files.items(), *GENERATED.items()]:
        for used in re.findall(r'#include "([^"]+)"', path.read_text(encoding="utf-8")):
            target = node(Path(used).name)
            if target != node(name):
                uses[node(name)].add(target)
    missing, stale = set(uses) - set(ROLES), set(ROLES) - set(uses)
    if missing or stale:
        raise SystemExit(f"ROLES is out of date: add {sorted(missing)}, remove {sorted(stale)}")
    return uses, where


def reach(uses: dict[str, set[str]], start: str) -> set[str]:
    seen, todo = set(), list(uses[start])
    while todo:
        n = todo.pop()
        if n not in seen:
            seen.add(n)
            todo += uses[n]
    return seen


def direct(uses: dict[str, set[str]]) -> dict[str, set[str]]:
    """The includes no other path implies (the transitive reduction)."""
    return {
        a: {b for b in bs if not any(b in reach(uses, c) for c in bs - {b})}
        for a, bs in uses.items()
    }


def group(name: str, where: dict[str, list[Path]]) -> tuple[str, str, str, str]:
    folder = where[name][0].parent.relative_to(FIRMWARE) if name in where else None
    if folder == Path("lib/duet_core/src"):
        return CORE
    if folder in {Path("host"), Path("test/native")} or name.endswith(".cpp"):
        return PROGRAM
    return ESP32  # src/, the boards, and the build's web_assets.h


def label(name: str, where: dict[str, list[Path]]) -> str:
    if name not in where or "." in name:
        return name
    return name + "/".join(sorted({p.suffix for p in where[name]}, reverse=True))


def rows(uses: dict[str, set[str]]) -> list[list[str]]:
    """The files by their row in ROLES, each row ordered to keep the arrows short."""
    tier = {n: ROLES[n][0] for n in uses}
    upward = [(a, b) for a, bs in uses.items() for b in bs if tier[b] < tier[a]]
    if upward:
        raise SystemExit(f"ROLES puts a file above one it uses: {sorted(upward)}")
    lines = [sorted(n for n in uses if tier[n] == k) for k in range(max(tier.values()) + 1)]
    users = {n: {a for a, bs in uses.items() if n in bs} for n in uses}
    for _ in range(6):  # sweep down then up, placing each file near the files it touches
        for order in (range(1, len(lines)), range(len(lines) - 2, -1, -1)):
            for r in order:
                x = {n: i - len(line) / 2 for line in lines for i, n in enumerate(line)}

                def pull(n: str, x=x) -> float:
                    near = [x[m] for m in users[n] | uses[n]]
                    return sum(near) / len(near) if near else x[n]

                lines[r].sort(key=pull)
    return lines


def draw() -> str:
    uses, where = graph()
    arrows = direct(uses)
    lines = rows(uses)
    widest = max(map(len, lines))
    width = 2 * MARGIN + widest * BOX_W + (widest - 1) * GAP_X
    height = TOP + len(lines) * ROW_H + 24
    at = {}
    for r, line in enumerate(lines):
        span = len(line) * BOX_W + (len(line) - 1) * GAP_X
        x0 = (width - span) / 2
        for i, n in enumerate(line):
            at[n] = (x0 + i * (BOX_W + GAP_X), TOP + r * ROW_H)
    out = [
        f'<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 {width:.0f} {height}" '
        f'width="{width:.0f}" height="{height}" font-family="Helvetica, Arial, sans-serif">',
        '<defs><marker id="head" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" '
        'markerHeight="7" orient="auto-start-reverse"><path d="M0,0 L10,5 L0,10 z" '
        'fill="#64748b"/></marker></defs>',
        f'<rect width="{width:.0f}" height="{height}" fill="#ffffff"/>',
        f'<text x="{MARGIN}" y="34" font-size="20" font-weight="bold" fill="#0f172a">'
        "The firmware's C++ files: who uses whom</text>",
        f'<text x="{MARGIN}" y="56" font-size="12.5" fill="#475569">An arrow is an #include, '
        "from the file that uses to the file used (one implied by another path is left out). "
        "A .hpp and its .cpp are one box; a dashed box is made by the build.</text>",
        f'<text x="{MARGIN}" y="{height - 14}" font-size="12.5" fill="#475569">Not drawn: '
        "test/native/test_core.cpp (the core's unit tests) and fuzz_core.cpp (its fuzzer), "
        "which use the whole core.</text>",
    ]
    lx = MARGIN
    for title, fill, stroke, _ in (CORE, ESP32, PROGRAM):
        out.append(
            f'<rect x="{lx}" y="68" width="14" height="14" rx="3" fill="{fill}" stroke="{stroke}"/>'
        )
        out.append(
            f'<text x="{lx + 20}" y="80" font-size="12.5" fill="#334155">{escape(title)}</text>'
        )
        lx += 30 + 7.0 * len(title)
    for a in sorted(arrows):
        ax, ay = at[a]
        for b in sorted(arrows[a]):
            bx, by = at[b]
            x1, y1, x2, y2 = ax + BOX_W / 2, ay + BOX_H, bx + BOX_W / 2, by
            if by <= ay:  # same row (a wrapped layer): go round underneath
                x1, y1, y2 = ax + BOX_W / 2, ay + BOX_H, by + BOX_H
                path = f"M{x1:.0f},{y1} C{x1:.0f},{y1 + 30} {x2:.0f},{y2 + 30} {x2:.0f},{y2 + 2}"
            else:
                mid = (y1 + y2) / 2
                path = f"M{x1:.0f},{y1} C{x1:.0f},{mid:.0f} {x2:.0f},{mid:.0f} {x2:.0f},{y2 - 2}"
            out.append(
                f'<path d="{path}" fill="none" stroke="#94a3b8" stroke-width="1.2" '
                'stroke-opacity="0.8" marker-end="url(#head)"/>'
            )
    for n, (x, y) in sorted(at.items()):
        _, fill, stroke, ink = group(n, where)
        dash = ' stroke-dasharray="5 3"' if n in GENERATED or n == "duet_instrument_data" else ""
        out.append(
            f'<rect x="{x:.0f}" y="{y}" width="{BOX_W}" height="{BOX_H}" rx="7" fill="{fill}" '
            f'stroke="{stroke}" stroke-width="1.4"{dash}/>'
        )
        out.append(
            f'<text x="{x + BOX_W / 2:.0f}" y="{y + 19}" text-anchor="middle" font-size="12" '
            f'font-weight="bold" fill="{ink}">{escape(label(n, where))}</text>'
        )
        out.append(
            f'<text x="{x + BOX_W / 2:.0f}" y="{y + 35}" text-anchor="middle" font-size="10.5" '
            f'fill="{ink}">{escape(ROLES[n][1])}</text>'
        )
    out.append("</svg>")
    return "\n".join(out) + "\n"


def main() -> None:
    argparse.ArgumentParser(description=__doc__.splitlines()[0]).parse_args()
    path = IMAGES / "firmware-files.svg"
    path.write_text(draw(), encoding="utf-8")
    print(f"wrote {path}")


if __name__ == "__main__":
    main()
