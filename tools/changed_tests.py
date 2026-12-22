"""The tests a change can affect: the quick local check while working (``make changed``);
and the staging gate; the full suite runs beside the staging deploy.

A change is the files that differ from ``base`` (committed or not). A test is affected
when it changed, or imports a Hub module that changed or that imports one that did (the
import graph, transitively). A page file (HTML, JS) counts as a change to the modules that
read it, a firmware file as a change to the tests that drive the firmware, a doc to the
tests that read the docs, and a tool (tools/smoke.py) to the tests that import it by name.
A change to the build itself (Makefile, pyproject.toml, the test helpers, this selector,
the workflows) affects everything.

    python tools/changed_tests.py [base] [--shard i/n]   # test files, one a line; "tests": all

A base that is not a known commit selects everything. ``--shard i/n`` gives the i-th of n
shares, file by file (everything as its files), for runners side by side.
``--needs`` prints instead what those tests need installed (``needs``), on one line;
``--all`` takes every test, whatever changed.
"""

from __future__ import annotations

import ast
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TESTS = ROOT / "tests"
# The build: how tests are picked, installed and run (the selector, the workflows and the
# setup they share) is checked by running them all.
EVERYTHING = {
    "Makefile",
    "pyproject.toml",
    "uv.lock",
    "tests/conftest.py",
    "tests/helpers.py",
    "tools/changed_tests.py",
}
BUILD = ".github/"
# What a change outside the Hub's Python touches, by where it is.
FIRMWARE_TESTS = ("firmware", "duet_core_cli", "duet_device", "qemu")
# The app wires every route in, so reaching it would select every test that starts a Hub.
# A change stops there; the tests of a route are those that ask for its paths or are named
# after it.
APP = "duet.studio.api.app"
DOC_TESTS = ("docs/", "README.md")


def changed_files(base: str) -> set[str]:
    """The files that differ from ``base``: committed since, staged or not, and new."""
    git = lambda *args: subprocess.run(  # noqa: E731
        ["git", *args], cwd=ROOT, capture_output=True, text=True, check=True
    ).stdout.split()
    return (
        set(git("diff", "--name-only", f"{base}...HEAD"))
        | set(git("diff", "--name-only", "HEAD"))
        | set(git("ls-files", "--others", "--exclude-standard"))
    )


def module_of(path: Path) -> str:
    """``src/duet/a/b.py`` → ``duet.a.b``; a package's ``__init__.py`` is the package."""
    parts = path.relative_to(SRC).with_suffix("").parts
    return ".".join(parts[:-1] if parts[-1] == "__init__" else parts)


def imports(path: Path, prefix: str = "duet") -> set[str]:
    """The modules a file imports from the top-level ``prefix`` (the Hub's, by default),
    and the packages above them."""
    found = set()
    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        names = []
        if isinstance(node, ast.Import):
            names = [a.name for a in node.names]
        elif isinstance(node, ast.ImportFrom) and node.module:
            names = [node.module] + [f"{node.module}.{a.name}" for a in node.names]
        for name in names:
            if name.split(".")[0] == prefix:
                parts = name.split(".")
                found |= {".".join(parts[:i]) for i in range(1, len(parts) + 1)}
    return found


def affected_modules(changed: set[str], graph: dict[str, set[str]]) -> set[str]:
    """The changed modules and every module that imports one of them, transitively."""
    affected, todo = set(changed), list(changed)
    while todo:
        module = todo.pop()
        for importer, imported in graph.items():
            if module in imported and importer not in affected and importer != APP:
                affected.add(importer)
                todo.append(importer)
    return affected


def route_tests(modules: set[str], sources: dict[str, Path], tests: list[Path]) -> set[Path]:
    """The tests of the routes among ``modules``: those that ask for one of a route's paths,
    or are named after its module."""
    routes = [m for m in modules if ".routes." in m]
    paths = {p for m in routes for p in re.findall(r'"(/v1/[^"{]+)', sources[m].read_text())}
    names = {m.rsplit(".", 1)[1] for m in routes}
    return mentioning(tests, paths) | {t for t in tests if any(n in t.stem for n in names)}


def reading(sources: dict[str, Path], words: tuple[str, ...]) -> set[str]:
    """The modules whose text names any of ``words``."""
    return {m for m, p in sources.items() if any(w in p.read_text() for w in words)}


def mentioning(files: Iterable[Path], words: Iterable[str]) -> set[Path]:
    """The files whose text names any of ``words``."""
    words = list(words)
    return {f for f in files if any(w in f.read_text() for w in words)}


def tests_for(changed: set[str]) -> list[str]:
    """The test files ``changed`` can affect, or ["tests"] for all of them."""
    if changed & EVERYTHING or any(f.startswith(BUILD) for f in changed):
        return ["tests"]
    sources = {module_of(p): p for p in SRC.rglob("*.py")}
    graph = {m: imports(p) for m, p in sources.items()}
    tests = list(TESTS.rglob("test_*.py"))
    touched = {module_of(ROOT / f) for f in changed if f.startswith("src/") and f.endswith(".py")}
    # a page or data file: the modules that read it, by its name, or a script in a folder
    # of its own (play/*.js) by the path that reads it (/ "play" /); else those that read
    # files from its package (an instrument profile: resources.files("duet.instruments.profiles"))
    for f in (Path(f) for f in changed if f.startswith("src/") and not f.endswith(".py")):
        readers = reading(sources, (f.name, f'"{f.parent.name}" /'))
        touched |= readers or reading(sources, (f'"{module_of(ROOT / f.parent / "__init__.py")}"',))
    modules = affected_modules(touched, graph)
    chosen = {t for t in tests if imports(t) & modules} | route_tests(modules, sources, tests)
    changed_tests = {ROOT / f for f in changed if f.startswith("tests/") and f.endswith(".py")}
    chosen |= {t for t in changed_tests if t.name.startswith("test_")}
    # a test helper (native_device.py, or a test file others import): the tests importing it,
    # and a tool (tools/smoke.py): the tests importing it by its name
    tools = {Path(f).stem for f in changed if f.startswith("tools/") and f.endswith(".py")}
    helpers = {t.stem for t in changed_tests} | tools
    chosen |= {t for t in tests if any(imports(t, h) for h in helpers)}
    if any(f.startswith("firmware/") for f in changed):
        chosen |= mentioning(tests, FIRMWARE_TESTS)
    if any(f.startswith(DOC_TESTS) for f in changed):
        chosen |= mentioning(tests, DOC_TESTS)
    return sorted(str(t.relative_to(ROOT)) for t in chosen if t.exists())


# What the system must have beyond the Hub's own packages, by the code that uses it: a
# test needs it when a change to that code would select the test (ffmpeg reads
# recordings other than WAV and FLAC; the firmware lab's sandbox runs in user namespaces).
SYSTEM = {
    "src/duet/songwriter/audio/io.py": ("ffmpeg",),
    "src/duet/rig_sim/sandbox.py": ("bubblewrap", "uidmap"),
}
BROWSER = "chromium"  # for the tests that drive one (Playwright's)


def needs(tests: list[str]) -> list[str]:
    """What ``tests`` (["tests"]: all of them) need installed: system packages, and the
    browser if any drives one."""
    every = tests == ["tests"]
    files = sorted(str(p.relative_to(ROOT)) for p in TESTS.glob("test_*.py")) if every else tests
    wanted = {n for src, ns in SYSTEM.items() if set(files) & set(tests_for({src})) for n in ns}
    if mentioning((ROOT / f for f in files), ("playwright",)):
        wanted.add(BROWSER)
    return sorted(wanted)


def known(base: str) -> bool:
    """Whether ``base`` names a commit here (a first push, or a site that did not say what
    it runs, has none)."""
    found = subprocess.run(
        ["git", "cat-file", "-e", f"{base}^{{commit}}"], cwd=ROOT, capture_output=True
    )
    return bool(base) and found.returncode == 0


def shard(tests: list[str], index: int, count: int) -> list[str]:
    """The ``index``-th of ``count`` near-equal shares of ``tests`` (["tests"]: every test
    file), file by file, so that runners can run them side by side."""
    files = sorted(str(f.relative_to(ROOT)) for f in TESTS.rglob("test_*.py"))
    return (files if tests == ["tests"] else tests)[index::count]


def main(base: str, part: str) -> list[str]:
    """The tests to run: those a change since ``base`` can affect (all, if ``base`` is not
    known), the ``part`` ("i/n") of them."""
    tests = tests_for(changed_files(base)) if known(base) else ["tests"]
    index, count = map(int, part.split("/"))
    return tests if count == 1 else shard(tests, index, count)


if __name__ == "__main__":
    args = sys.argv[1:]
    part = args.pop(args.index("--shard") + 1) if "--shard" in args else "0/1"
    wanted = "--needs" in args
    every = "--all" in args  # every test, whatever changed: what a cache must hold
    args = [a for a in args if a not in ("--shard", "--needs", "--all")]
    tests = ["tests"] if every else main(args[0] if args else "origin/staging", part)
    print(" ".join(needs(tests)) if wanted else "\n".join(tests))
