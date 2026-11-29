"""Try changed firmware code (``duet firmware-test``, and uploads to the Studio server).

Some of the firmware core's files (firmware/lib/duet_core/src) are replaced by the
user's, in a scratch copy of the firmware tree; then, as ``make -C firmware test`` would:

1. build: the core's tests, its fuzzer and its command line tool, with the same compiler
   flags as always (warnings are errors; AddressSanitizer and UndefinedBehaviorSanitizer);
2. the core's own unit tests;
3. the fuzzer: its seeded cases, and every input that ever crashed it;
4. a performance: a song played by the Hub on its simulated rig, every message replayed
   on the changed core at the moment it arrived, and the two compared
   (``rig_sim.firmware``), with the animated view of both.

The code runs with the rights of whoever runs this, so only for code they trust; the
build and every program are stopped when they run too long (``firmware.contained``).
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
import time
from collections.abc import Callable, Mapping
from dataclasses import asdict, dataclass, field
from pathlib import Path

from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.music.song import Song
from duet.orchestrator.timelines import HOME_STEPS
from duet.rig_sim.firmware import FirmwareFailed, contained, replay
from duet.rig_sim.play import simulate
from duet.rig_sim.view import compared_views

CORE = Path("lib/duet_core/src")
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}\.(cpp|hpp)")
MAX_FILES = 32
MAX_FILE_BYTES = 512 * 1024
BUILD_TIMEOUT_S = 900
RUN_TIMEOUT_S = 300
FUZZ_CASES = 2000
TAIL_CHARS = 6000  # of what a step printed, kept for the report
# What the native builds need, copied from the firmware tree (not its build outputs).
TREE = ["Makefile", "lib/duet_core/src", "src", "test/native"]

Progress = Callable[[str, float | None], None]


class LabError(Exception):
    """The files cannot be tried: a name that is not one of the core's, say."""


def firmware_dir() -> Path:
    """The firmware sources: ``DUET_FIRMWARE``, else the checkout this package is in."""
    path = Path(os.environ.get("DUET_FIRMWARE") or Path(__file__).resolve().parents[3] / "firmware")
    if not (path / CORE).is_dir():
        raise LabError(
            f"no firmware sources at {path}: set DUET_FIRMWARE to a checkout's firmware/"
        )
    return path


def core_files(firmware: Path | None = None) -> list[str]:
    """The names of the core's files: the ones that can be replaced."""
    core = (firmware or firmware_dir()) / CORE
    return sorted(p.name for p in core.iterdir() if NAME.fullmatch(p.name))


def check_files(files: Mapping[str, bytes], firmware: Path) -> None:
    """Changed files must be the core's own (a new header may be added: the build has
    no place for a new .cpp), UTF-8 text, and not too many or too large."""
    if not files:
        raise LabError("no files: give at least one of the core's .cpp or .hpp files")
    if len(files) > MAX_FILES:
        raise LabError(f"{len(files)} files; at most {MAX_FILES}")
    known = set(core_files(firmware))
    for name, data in files.items():
        if not NAME.fullmatch(name):
            raise LabError(f"{name!r}: a core file name, such as duet_instruments.cpp")
        if name.endswith(".cpp") and name not in known:
            raise LabError(f"{name}: not one of the core's .cpp files ({', '.join(sorted(known))})")
        if len(data) > MAX_FILE_BYTES:
            raise LabError(f"{name}: larger than {MAX_FILE_BYTES // 1024} KB")
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            raise LabError(f"{name}: not UTF-8 text") from None


@dataclass
class Step:
    name: str
    ok: bool
    output: str  # its end, if long
    seconds: float


@dataclass
class LabReport:
    steps: list[Step] = field(default_factory=list)
    checks: list[dict] = field(default_factory=list)  # firmware.differences
    views: list[dict] = field(default_factory=list)  # for view.page: the core's, the model's

    @property
    def ok(self) -> bool:
        passed = self.steps and all(s.ok for s in self.steps)
        return bool(passed and self.checks and all(c["ok"] for c in self.checks))

    def summary(self) -> dict:
        """Everything but the views, as JSON."""
        return {"ok": self.ok, "steps": [asdict(s) for s in self.steps], "checks": self.checks}

    def text(self) -> str:
        lines = [f"{'ok' if s.ok else 'FAILED'}  {s.name} ({s.seconds:.1f} s)" for s in self.steps]
        for s in self.steps:
            if not s.ok:
                lines += ["", f"--- {s.name} ---", s.output.rstrip()]
        lines += [
            f"{'ok' if c['ok'] else 'DIFFERENT'}  {c['what']}: {c['detail']}" for c in self.checks
        ]
        return "\n".join(lines)


def try_firmware(
    files: Mapping[str, bytes],
    song: Song,
    robot: RobotProfile,
    keyboard: KeyboardProfile,
    *,
    keys=None,
    mode: str = "play",
    carriage: int = HOME_STEPS,
    progress: Progress = lambda stage, fraction: None,
) -> LabReport:
    """The core with ``files`` (name -> contents) in place of its own: built, tested,
    fuzzed, and playing ``song`` (``keys`` and ``mode`` as for ``perform``; the
    carriage at ``carriage`` before it is homed), against the Hub's simulated rig."""
    firmware = firmware_dir()
    check_files(files, firmware)
    report = LabReport()
    with tempfile.TemporaryDirectory(prefix="duet-firmware-") as scratch:
        tree = _tree(firmware, files, Path(scratch))
        build = tree / "build"
        stages = [
            (
                "build",
                ["make", "-s", "-j4", "build/test_core", "build/fuzz_core", "build/duet_core_cli"],
                BUILD_TIMEOUT_S,
            ),
            ("unit tests", [str(build / "test_core")], RUN_TIMEOUT_S),
            (
                "fuzzer",
                [str(build / "fuzz_core"), str(FUZZ_CASES), *_regressions(tree)],
                RUN_TIMEOUT_S,
            ),
        ]
        for i, (name, command, timeout_s) in enumerate(stages):
            progress(name, i / (len(stages) + 1))
            step = _step(name, command, timeout_s, tree)
            report.steps.append(step)
            if not step.ok and name == "build":
                return report  # nothing to run
        progress("performance", len(stages) / (len(stages) + 1))
        _performance(report, build / "duet_core_cli", song, robot, keyboard, keys, mode, carriage)
    return report


def _tree(firmware: Path, files: Mapping[str, bytes], scratch: Path) -> Path:
    tree = scratch / "firmware"
    for part in TREE:
        source = firmware / part
        if source.is_dir():
            shutil.copytree(source, tree / part, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            (tree / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, tree / part)
    for name, data in files.items():
        (tree / CORE / name).write_bytes(data)
    return tree


def _regressions(tree: Path) -> list[str]:
    return sorted(str(p) for p in (tree / "test/native/fuzz-regressions").iterdir())


def _step(name: str, command: list[str], timeout_s: float, cwd: Path) -> Step:
    start = time.monotonic()
    try:
        status, out, err = contained(command, timeout_s=timeout_s, cwd=cwd)
        ok, output = status == 0, (out + err)
    except FirmwareFailed as exc:
        ok, output = False, str(exc)
    output = output.replace(str(cwd) + "/", "")  # paths as in the repository
    return Step(name, ok, output[-TAIL_CHARS:], time.monotonic() - start)


def _performance(report, cli, song, robot, keyboard, keys, mode, carriage) -> None:
    start = time.monotonic()
    rig, perf = simulate(song, robot, keyboard, keys=keys, mode=mode, carriage=carriage)
    try:
        core = replay(rig, carriage, cli)
    except FirmwareFailed as exc:
        report.steps.append(
            Step("performance", False, str(exc)[-TAIL_CHARS:], time.monotonic() - start)
        )
        return
    report.steps.append(Step("performance", True, "", time.monotonic() - start))
    name = "your firmware core"
    report.checks, report.views = compared_views(rig, core, perf, song, keyboard, mode, name)
