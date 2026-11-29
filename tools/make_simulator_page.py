"""The simulator page with its firmware editor, as published for the phone.

    python tools/make_simulator_page.py OUT_DIR [--edits DIR]

Writes OUT_DIR/index.html (the page: page(views, editor=True)), OUT_DIR/firmware.json
(the rig's C++ files, as on this checkout, for the editor) and OUT_DIR/result.json (the
page's results/latest document). With --edits (the page's `edits` documents, one JSON
file each, as the artifact database tool saves them), the firmware core is built with
those edits in the firmware lab and the simulator plays it: with the Hub, from a stored
plan and planned on the rig, each beside the Hub's model. Edits to ESP32-only files are
kept and listed but cannot be built here. If the build fails, the page plays the Hub's
model, and the result says why.
"""

from __future__ import annotations

import argparse
import datetime
import json
import subprocess
from pathlib import Path

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import SimulatedPianist
from duet.music.song import load_song
from duet.rig_sim.firmware_lab import (
    CORE,
    DEFAULT_CARRIAGE,
    DEFAULT_SONG,
    Trial,
    core_files,
    firmware_dir,
    try_firmware,
)
from duet.rig_sim.play import piano_part, play
from duet.rig_sim.view import page, view_data

ROOT = Path(__file__).resolve().parents[1]
REPO_URL = "https://github.com/gilrvrv-design/Duet"
TRIALS = [Trial(source="hub", mode="wait"), Trial(source="stored"), Trial(source="rig")]


def firmware_files() -> dict:
    """The C++ the editor shows: the core (built and played here), and the ESP32 code with
    the rig's board, whose pins match the wiring (built only for the real board)."""
    firmware = firmware_dir()

    def git(*args: str) -> str:
        done = subprocess.run(["git", "-C", str(ROOT), *args], capture_output=True, text=True)
        return done.stdout.strip()

    files = [
        {"path": str(p.relative_to(ROOT)), "name": p.name, "group": group,
         "generated": p.read_text().startswith("// Generated"), "text": p.read_text()}
        for group, folder, suffixes in [("core", firmware / CORE, (".cpp", ".hpp")),
                                        ("board", firmware / "boards/esp32-classic", (".h",)),
                                        ("board", firmware / "src", (".cpp", ".h"))]
        for p in sorted(folder.iterdir())
        if p.suffix in suffixes
    ]  # fmt: skip
    branch, commit = git("rev-parse", "--abbrev-ref", "HEAD"), git("rev-parse", "--short", "HEAD")
    return {"branch": branch, "commit": commit, "repo": REPO_URL, "files": files}


def saved_edits(folder: Path | None) -> dict[str, str]:
    """name -> text, from the page's edits documents (the body, or {"data": body})."""
    edits = {}
    for path in sorted(folder.rglob("*.json")) if folder else []:
        doc = json.loads(path.read_text())
        body = doc.get("data", doc)
        edits[path.name.removesuffix(".json")] = body["text"]
    return edits


def model_views() -> list[dict]:
    """The Hub's model alone, played the three ways: what the page shows when there is
    no build of the firmware to play."""
    song, robot, keyboard = (
        load_song(firmware_dir().parent / DEFAULT_SONG),
        robot_profile(),
        keyboard_profile(),
    )
    views = []
    for trial in TRIALS:
        keys = SimulatedPianist(reaction_s=0.3) if trial.mode == "wait" else None
        played = play(
            trial.source,
            song,
            robot,
            keyboard,
            keys=keys,
            mode=trial.mode,
            carriage=DEFAULT_CARRIAGE,
        )
        piano = piano_part(played.perf)[0]
        views.append(
            view_data(
                played.rig,
                played.perf,
                played.score,
                keyboard,
                trial.mode,
                piano,
                source=trial.source,
            )
        )
    return views  # fmt: skip


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("out", type=Path)
    parser.add_argument("--edits", type=Path, help="the page's saved edits (JSON documents)")
    args = parser.parse_args()
    args.out.mkdir(parents=True, exist_ok=True)

    edits = saved_edits(args.edits)
    core = set(core_files())
    built = {name: text.encode() for name, text in edits.items() if name in core}
    board_only = sorted(set(edits) - core)
    name = "your firmware core" if built else "the ESP32 firmware core"
    against = "HEAD" if built else None  # what the edits change, against the branch
    report = try_firmware(built, TRIALS, lambda stage, _: print(f"{stage}..."), name, against)
    views = report.views or model_views()

    failed = [s.name for s in report.steps if not s.ok] + [
        c["what"] for c in report.checks if not c["ok"]
    ]
    summary = (
        "built, tested, and every way it plays agrees with the model"
        if report.ok
        else "failed: " + ", ".join(failed)
    )
    if board_only:
        summary += f" (ESP32-only, not built here: {', '.join(board_only)})"
    steps = [
        {
            "name": s.name,
            "ok": s.ok,
            "detail": f"{s.seconds:.1f} s",
            "output": "" if s.ok else s.output,
        }
        for s in report.steps
    ]
    result = {
        "at": datetime.datetime.now(datetime.UTC).isoformat(), "ok": report.ok, "summary": summary,
        "files": sorted(built), "board_only": board_only, "steps": steps, "checks": report.checks,
    }  # fmt: skip

    (args.out / "index.html").write_text(page(views, editor=True), encoding="utf-8")
    (args.out / "firmware.json").write_text(
        json.dumps(firmware_files(), ensure_ascii=False), encoding="utf-8"
    )
    (args.out / "result.json").write_text(json.dumps(result), encoding="utf-8")
    print(report.text())
    print(summary)


if __name__ == "__main__":
    main()
