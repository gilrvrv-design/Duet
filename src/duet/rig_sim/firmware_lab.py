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

Every build and every program runs in the sandbox (``sandbox``, by way of
``firmware.contained``): not as this server's user, with no network, nothing of the
machine but the toolchain and the tree it builds, and limits on time, memory, processes,
disk and output. Without a sandbox here (no bubblewrap or user namespaces), nothing is
built.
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
from duet.music.song import REFERENCE_SONG, Song, example
from duet.orchestrator.fitting import for_the_rig
from duet.rig_sim import sandbox
from duet.rig_sim.firmware import FirmwareFailed, contained, replay
from duet.rig_sim.play import DEFAULT_SOURCE, SOURCE_LABELS, Played, Source, play
from duet.rig_sim.sandbox import MB, Limits, View
from duet.rig_sim.view import compared_views

CORE = Path("lib/duet_core/src")
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}\.(cpp|hpp)")
MAX_FILES = 32
MAX_FILE_BYTES = 512 * 1024
# The build: the compiler's address space limited (two at a time: -j2); its scratch
# space, /tmp in the sandbox, holds the tree's copy, the compiler's temporary files and
# the programs (about 10 MB).
BUILD_JOBS = 2
BUILD_LIMITS = Limits(wall_s=600, cpu_s=600, address_space_bytes=768 * MB, scratch_bytes=192 * MB)
# The core's tests and fuzzer: built with AddressSanitizer, which needs terabytes of
# address space; its allocator's limits instead (sandbox.Limits.sanitizer_memory_mb).
RUN_LIMITS = Limits(wall_s=300, cpu_s=300, address_space_bytes=None)
LAB_JOB_LIMIT_S = 1800  # a lab job, all its steps (the job runner's limit)
WORK = "/tmp/firmware"  # where the sandbox builds
PROGRAMS = ["test_core", "fuzz_core", "duet_core_cli"]
FUZZ_CASES = 2000
TAIL_CHARS = 6000  # of what a step printed, kept for the report
DEFAULT_CARRIAGE = 12_000  # 150 mm from home: homing takes its time, and is seen
# What the native builds need, copied from the firmware tree (not its build outputs).
TREE = ["Makefile", "lib/duet_core/src", "src", "test/native"]

Progress = Callable[[str, float | None], None]


def reference_song() -> Song:
    """The song a trial plays unless it is given one: the checkout's example of it."""
    return example(firmware_dir().parent / "examples", REFERENCE_SONG)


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
    # each trial played: its source and label, its step, whether it agreed, and its checks
    trials: list[dict] = field(default_factory=list)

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
            "trials": self.trials,
        }

    def text(self) -> str:
        lines = [f"{'ok' if s.ok else 'FAILED'}  {s.name} ({s.seconds:.1f} s)" for s in self.steps]
        for s in self.steps:
            if not s.ok:
                lines += ["", f"--- {s.name} ---", s.output.rstrip()]
        lines += ["", "Against the Hub's model:", *compared(self.checks, "  ")]
        if self.against:
            changed = [c for c in self.changes if not c["ok"]]
            lines += ["", f"What changed since {self.against}: {len(changed) or 'nothing'}"]
            lines += [f"  CHANGED  {c['what']}: {c['detail']}" for c in changed]
        return "\n".join(lines)


def compared(checks: list[dict], indent: str = "") -> list[str]:
    """``firmware.differences`` as lines of text: what agrees, and what does not."""
    return [
        f"{indent}{'ok' if c['ok'] else 'DIFFERENT'}  {c['what']}: {c['detail']}" for c in checks
    ]


@dataclass(frozen=True)
class Trial:
    """What the changed core plays, and how; every part has a default."""

    song: Song | None = None  # None: the reference song
    source: Source = DEFAULT_SOURCE  # with the Hub, or without it (play.SOURCES)
    mode: str = "play"  # "wait": a simulated pianist is waited for (with the Hub only)
    carriage: int = DEFAULT_CARRIAGE  # steps from home, before it is homed
    robot: RobotProfile = field(default_factory=robot_profile)
    keyboard: KeyboardProfile = field(default_factory=keyboard_profile)

    def the_song(self) -> Song:
        """The song played, fitted to the rig as every way of playing one fits it."""
        return for_the_rig(self.song or reference_song(), self.robot, self.keyboard)[0].song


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
    why = sandbox.unavailable()
    if why:
        raise LabError(f"this machine cannot sandbox the code it builds: {why}")
    report = LabReport(against=against)
    with tempfile.TemporaryDirectory(prefix="duet-firmware-") as scratch:
        Path(scratch).chmod(0o755)  # the sandbox's user reads the tree, and is not ours
        tree = _tree(firmware, files, Path(scratch) / "firmware")
        built = _shared(Path(scratch) / "built")
        progress("build", 0.0)
        report.steps.append(_build("build", tree, built, PROGRAMS))
        if not report.steps[-1].ok:
            return report  # nothing to run
        runs = [
            ("unit tests", ["/built/test_core"]),
            ("fuzzer", ["/built/fuzz_core", str(FUZZ_CASES), *_regressions(tree)]),
        ]
        view = View(read={"/built": built, "/in/firmware": tree})
        for i, (name, command) in enumerate(runs, start=1):
            progress(name, i / (len(runs) + 2))
            report.steps.append(_step(name, command, view, RUN_LIMITS))
        before = None
        if against:
            progress(f"build at {against}", None)
            before = _build_at(against, firmware, Path(scratch) / "before", report)
            if before is None:
                return report
        progress("performance", (len(runs) + 1) / (len(runs) + 2))
        for trial in trials:
            named = len(trials) > 1  # say which, when there are several
            _performance(report, built / "duet_core_cli", trial, named, core_name, before)
    for view in report.views:  # the page shows how the build and tests went, too
        view["steps"] = [asdict(s) for s in report.steps]
    return report


def _tree(firmware: Path, files: Mapping[str, bytes], tree: Path) -> Path:
    """What the build needs of the firmware tree, with ``files`` in place of the core's,
    readable by the sandbox's user."""
    for part in TREE:
        source = firmware / part
        if source.is_dir():
            shutil.copytree(source, tree / part, ignore=shutil.ignore_patterns("__pycache__"))
        else:
            (tree / part).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(source, tree / part)
    for name, data in files.items():
        (tree / CORE / name).write_bytes(data)
    _readable(tree)
    return tree


def _readable(tree: Path) -> None:
    for path in [tree, *tree.rglob("*")]:
        path.chmod(path.stat().st_mode | (0o555 if path.is_dir() else 0o444))


def _shared(path: Path) -> Path:
    """A directory the sandbox's user can write its programs to, and this one delete."""
    path.mkdir()
    path.chmod(0o777)
    return path


def _build(name: str, tree: Path, built: Path, programs: list[str]) -> Step:
    """``programs`` built in the sandbox, from a copy of ``tree`` in its own scratch
    space, and copied to ``built``."""
    targets = " ".join(f"build/{p}" for p in programs)
    script = (
        f"cp -R /in/firmware {WORK} && cd {WORK} && make -s -j{BUILD_JOBS} {targets}"
        f" && cp {targets} /built/"
    )
    view = View(read={"/in/firmware": tree}, write={"/built": built})
    return _step(name, ["sh", "-c", script], view, BUILD_LIMITS)


def _build_at(ref: str, firmware: Path, scratch: Path, report: LabReport) -> Path | None:
    """The core's command line tool as it was at git ``ref``: its path, or None (and a
    failed step) if that cannot be built."""
    start = time.monotonic()
    scratch.mkdir(parents=True)
    scratch.chmod(0o755)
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
    _readable(scratch / "firmware")
    built = _shared(scratch / "built")
    step = _build(f"build at {ref}", scratch / "firmware", built, ["duet_core_cli"])
    report.steps.append(step)
    return built / "duet_core_cli" if step.ok else None


def _regressions(tree: Path) -> list[str]:
    """The fuzzer's regression inputs, as the sandbox sees them."""
    found = sorted((tree / "test/native/fuzz-regressions").iterdir())
    return [f"/in/firmware/test/native/fuzz-regressions/{p.name}" for p in found]


def _step(name: str, command: list[str], view: View, limits: Limits) -> Step:
    start = time.monotonic()
    try:
        status, out, err = contained(command, view=view, limits=limits)
        ok, output = status == 0, (out + err)
    except FirmwareFailed as exc:
        ok, output = False, str(exc)
    for prefix in (f"{WORK}/", "/in/firmware/", "/built/"):  # paths as in the repository
        output = output.replace(prefix, "build/" if prefix == "/built/" else "")
    return Step(name, ok, output[-TAIL_CHARS:], time.monotonic() - start)


def _performance(
    report: LabReport, cli: Path, trial: Trial, named: bool, core_name: str, before: Path | None
) -> None:
    """``trial`` played on the Hub's simulated rig and replayed on the core at ``cli``
    (and on the core ``before`` the change, if built), into ``report``: its step, its
    trial, the checks (``named``: each said with its way of playing) and its view."""
    start = time.monotonic()
    step = f"performance, {SOURCE_LABELS[trial.source]}" if named else "performance"
    played = _played(trial)
    try:
        rig, inputs, midi = played.rig, played.inputs, played.midi
        core = replay(rig, trial.carriage, cli, inputs, midi, sandboxed=True)
        then = before and replay(rig, trial.carriage, before, inputs, midi, sandboxed=True)
    except FirmwareFailed as exc:
        report.steps.append(Step(step, False, str(exc)[-TAIL_CHARS:], time.monotonic() - start))
        report.trials.append(_trial(trial, step, False, []))
        return
    against = (report.against, then) if then else None
    checks, views = compared_views(
        played.rig, core, played.perf, played.score, trial.keyboard, trial.mode, core_name,
        trial.source, against,
    )  # fmt: skip
    output = "\n".join(compared(checks))  # what the step printed: its comparison
    report.steps.append(Step(step, True, output, time.monotonic() - start))
    report.trials.append(_trial(trial, step, all(c["ok"] for c in checks), checks))
    report.checks += _named_after(trial, checks, named)
    if then:
        changes = views[0]["changes"]["items"]
        report.changes += _named_after(trial, changes, named)
    report.views += views


def _played(trial: Trial) -> Played:
    """``trial``'s song played on the Hub's simulated rig its way; in wait mode, with a
    simulated pianist."""
    keys = SimulatedPianist(reaction_s=0.3) if trial.mode == "wait" else None
    return play(
        trial.source,
        trial.the_song(),
        trial.robot,
        trial.keyboard,
        keys=keys,
        mode=trial.mode,
        carriage=trial.carriage,
    )


def _named_after(trial: Trial, items: list[dict], named: bool) -> list[dict]:
    """Checks, each said with ``trial``'s way of playing if ``named`` (one of several
    trials)."""
    if not named:
        return items
    label = SOURCE_LABELS[trial.source]
    return [{**c, "what": f"{label}: {c['what']}"} for c in items]


def _trial(trial: Trial, step: str, ok: bool, checks: list[dict]) -> dict:
    """A trial in the report: how it played, its step, and its checks (not named after it)."""
    label = SOURCE_LABELS[trial.source]
    return {"source": trial.source, "label": label, "step": step, "ok": ok, "checks": checks}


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
        "a unit test, and the comparison of a stored plan: the count-in's frames are refused",
        "duet_led_strip.hpp",
        "c.first <= piano_.leds - c.count",
        "c.first < piano_.leds - c.count",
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
