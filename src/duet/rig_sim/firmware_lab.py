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

import io
import os
import re
import shutil
import subprocess
import tarfile
import tempfile
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import asdict, dataclass, field
from pathlib import Path

from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile, robot_profile
from duet.listener.listening import SimulatedPianist
from duet.music.song import Song, load_song
from duet.rig_sim.firmware import FirmwareFailed, contained, replay
from duet.rig_sim.play import SOURCE_LABELS, Source, play
from duet.rig_sim.view import compared_views

CORE = Path("lib/duet_core/src")
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}\.(cpp|hpp)")
MAX_FILES = 32
MAX_FILE_BYTES = 512 * 1024
BUILD_TIMEOUT_S = 900
RUN_TIMEOUT_S = 300
FUZZ_CASES = 2000
TAIL_CHARS = 6000  # of what a step printed, kept for the report
DEFAULT_SONG = Path("examples/rain-on-the-bottles.json")  # in the checkout
DEFAULT_CARRIAGE = 12_000  # 150 mm from home: homing takes its time, and is seen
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
    no place for a new .cpp), UTF-8 text, and not too many or too large. None: the core
    as it is."""
    if len(files) > MAX_FILES:
        raise LabError(f"{len(files)} files; at most {MAX_FILES}")
    known = set(core_files(firmware))
    for name, data in files.items():
        if not NAME.fullmatch(name):
            raise LabError(f"{name!r}: a core file name, such as duet_carriage_striker.cpp")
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
    checks: list[dict] = field(default_factory=list)  # firmware.differences, from the model
    views: list[dict] = field(default_factory=list)  # for view.page: the core's runs
    against: str | None = None  # the git ref the change is compared with
    changes: list[dict] = field(default_factory=list)  # firmware.differences, from it

    @property
    def ok(self) -> bool:
        passed = self.steps and all(s.ok for s in self.steps)
        return bool(passed and self.checks and all(c["ok"] for c in self.checks))

    def summary(self) -> dict:
        """Everything but the views, as JSON."""
        return {
            "ok": self.ok,
            "steps": [asdict(s) for s in self.steps],
            "checks": self.checks,
            "against": self.against,
            "changes": self.changes,
        }

    def text(self) -> str:
        lines = [f"{'ok' if s.ok else 'FAILED'}  {s.name} ({s.seconds:.1f} s)" for s in self.steps]
        for s in self.steps:
            if not s.ok:
                lines += ["", f"--- {s.name} ---", s.output.rstrip()]
        lines += ["", "Against the Hub's model:"]
        lines += [
            f"  {'ok' if c['ok'] else 'DIFFERENT'}  {c['what']}: {c['detail']}" for c in self.checks
        ]
        if self.against:
            changed = [c for c in self.changes if not c["ok"]]
            lines += ["", f"What changed since {self.against}: {len(changed) or 'nothing'}"]
            lines += [f"  CHANGED  {c['what']}: {c['detail']}" for c in changed]
        return "\n".join(lines)


@dataclass(frozen=True)
class Trial:
    """What the changed core plays, and how; every part has a default."""

    song: Song | None = None  # None: DEFAULT_SONG
    source: Source = "hub"  # with the Hub, or without it (play.SOURCES)
    mode: str = "play"  # "wait": a simulated pianist is waited for (with the Hub only)
    carriage: int = DEFAULT_CARRIAGE  # steps from home, before it is homed
    robot: RobotProfile = field(default_factory=robot_profile)
    keyboard: KeyboardProfile = field(default_factory=keyboard_profile)

    def the_song(self) -> Song:
        return self.song or load_song(firmware_dir().parent / DEFAULT_SONG)


def try_firmware(
    files: Mapping[str, bytes],
    trials: Sequence[Trial] = (Trial(),),
    progress: Progress = lambda stage, fraction: None,
    core_name: str = "the edited firmware core",
    against: str | None = None,
) -> LabReport:
    """The core with ``files`` (name -> contents; none: the core as it is in this
    checkout, edits included) in place of its own: built once, tested, fuzzed, and
    playing each of the ``trials`` against the Hub's simulated rig (say, with the Hub and
    without it); its views call the core ``core_name``. With ``against`` (a git ref, such
    as ``HEAD``), the firmware at that commit plays the same performances too, and what
    changed is reported."""
    firmware = firmware_dir()
    check_files(files, firmware)
    report = LabReport(against=against)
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
        before = None
        if against:
            progress(f"build at {against}", None)
            before = _build_at(against, firmware, Path(scratch) / "before", report)
            if before is None:
                return report
        progress("performance", len(stages) / (len(stages) + 1))
        for trial in trials:
            named = len(trials) > 1  # say which, when there are several
            _performance(report, build / "duet_core_cli", trial, named, core_name, before)
    for view in report.views:  # the page shows how the build and tests went, too
        view["steps"] = [asdict(s) for s in report.steps]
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


def _build_at(ref: str, firmware: Path, scratch: Path, report: LabReport) -> Path | None:
    """The core's command line tool as it was at git ``ref``: its path, or None (and a
    failed step) if that cannot be built."""
    start = time.monotonic()
    scratch.mkdir(parents=True)
    repo = firmware.parent
    archive = subprocess.run(
        ["git", "-C", str(repo), "archive", ref, "firmware"], capture_output=True, check=False
    )
    if archive.returncode != 0:
        output = archive.stderr.decode(errors="replace")
        report.steps.append(Step(f"build at {ref}", False, output, time.monotonic() - start))
        return None
    with tarfile.open(fileobj=io.BytesIO(archive.stdout)) as tar:
        tar.extractall(scratch, filter="data")
    step = _step(
        f"build at {ref}", ["make", "-s", "build/duet_core_cli"], BUILD_TIMEOUT_S,
        scratch / "firmware",
    )  # fmt: skip
    report.steps.append(step)
    return scratch / "firmware/build/duet_core_cli" if step.ok else None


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


def _performance(
    report: LabReport, cli: Path, trial: Trial, named: bool, core_name: str, before: Path | None
) -> None:
    start = time.monotonic()
    step = f"performance, {SOURCE_LABELS[trial.source]}" if named else "performance"
    keys = SimulatedPianist(reaction_s=0.3) if trial.mode == "wait" else None
    played = play(
        trial.source,
        trial.the_song(),
        trial.robot,
        trial.keyboard,
        keys=keys,
        mode=trial.mode,
        carriage=trial.carriage,
    )
    try:
        core = replay(played.rig, trial.carriage, cli, played.inputs, played.midi)
        then = before and replay(played.rig, trial.carriage, before, played.inputs, played.midi)
    except FirmwareFailed as exc:
        report.steps.append(Step(step, False, str(exc)[-TAIL_CHARS:], time.monotonic() - start))
        return
    report.steps.append(Step(step, True, "", time.monotonic() - start))
    checks, views = compared_views(
        played.rig,
        core,
        played.perf,
        played.score,
        trial.keyboard,
        trial.mode,
        core_name,
        trial.source,
        (report.against, then) if then else None,
    )

    def named_after(items: list[dict]) -> list[dict]:
        label = SOURCE_LABELS[trial.source]
        return [{**c, "what": f"{label}: {c['what']}"} for c in items] if named else items

    report.checks += named_after(checks)
    if then:
        report.changes += named_after(views[0]["changes"]["items"])
    report.views += views


@dataclass(frozen=True)
class Example:
    """A ready-made change to try: one edit to one of the core's files, made to the
    current version, so it never goes stale; and what should catch it."""

    what: str
    caught_by: str
    file: str = ""
    old: str = ""
    new: str = ""


EXAMPLES: dict[str, Example] = {
    "as-is": Example("the core as it is", "nothing: every step passes"),
    "faster-homing": Example(
        "homing at 6000 steps/s instead of 4000",
        "a unit test, and the comparison: homing and the carriage",
        "duet_config.hpp",
        "homing_speed_steps_s = 4000;",
        "homing_speed_steps_s = 6000;",
    ),
    "strikes-held-longer": Example(
        "the solenoid held on twice as long as asked",
        "the comparison: solenoid pulses",
        "duet_carriage_striker.cpp",
        "  pulse_end_us_ = now_us + pulse;",
        "  pulse_end_us_ = now_us + 2 * pulse;",
    ),
    "no-duty-limit": Example(
        "the solenoid's duty limit taken out",
        "the unit tests (the fuzzer's rules do not: they count what was refused)",
        "duet_carriage_striker.cpp",
        "  if (!duty_allows(pulse, now_us)) {",
        "  if (false && !duty_allows(pulse, now_us)) {",
    ),
    "queue-overflow": Example(
        "a full command queue no longer refuses one more",
        "the address sanitizer, in the unit tests",
        "duet_queue.hpp",
        "    if (size_ == N) return false;",
        "    if (size_ > N) return false;",
    ),
    "last-led-refused": Example(
        "an off-by-one: a frame that ends on the strip's last LED is refused",
        "a unit test, and the comparison: the count-in's frames are refused",
        "duet_led_strip.hpp",
        "c.first <= strip.count - c.count",
        "c.first < strip.count - c.count",
    ),
}


def example_files(name: str) -> dict[str, bytes]:
    """The files of ``EXAMPLES[name]``: the current file with its edit made."""
    if name not in EXAMPLES:
        raise LabError(f"no example {name!r}: one of {', '.join(EXAMPLES)}")
    example = EXAMPLES[name]
    if not example.file:
        return {}
    text = (firmware_dir() / CORE / example.file).read_text(encoding="utf-8")
    if text.count(example.old) != 1:
        raise LabError(f"example {name}: {example.file} no longer has {example.old!r} once")
    return {example.file: text.replace(example.old, example.new).encode()}
