"""The tests a change can affect, for the staging gate (``make changed``; the full suite
runs beside it), and a quicker look before staging (``--named``, ``make precheck``).

A change is the files that differ from ``base`` (committed or not). A test is affected
when it changed, or imports a Hub module that changed or that imports one that did (the
import graph, transitively). Where the module was there before, only the names whose
definitions changed count: a module importing others of its names is not affected. A
page file (HTML, JS) counts as a change to the modules that read it, a firmware file as a
change to the tests that drive the firmware, any file that is not Python (a doc, an
example song, a pinned output) to the tests whose code, or whose helpers' code, names it
or a folder above it, and a tool (tools/smoke.py) to the tests that import it by name.
A change to the build itself (Makefile, pyproject.toml, the test helpers, this selector,
the workflows) affects everything.

    python tools/changed_tests.py [base] [--shard i/n]   # test files, one a line; "tests": all
    python tools/changed_tests.py [base] --named         # the quick look (make precheck)

A base that is not a known commit selects everything. ``--shard i/n`` gives the i-th of n
shares, file by file (everything as its files), for runners side by side, by the
files' times as the full check measured them (tests/durations.json).
``--needs`` prints instead what those tests need installed (``needs``), on one line;
``--all`` takes every test, whatever changed.
"""

from __future__ import annotations

import ast
import fnmatch
import functools
import json
import re
import subprocess
import sys
from collections.abc import Iterable
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SRC = ROOT / "src"
TESTS = ROOT / "tests"
DURATIONS = TESTS / "durations.json"  # each test file's seconds (tools/test_times.py)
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


def definitions(source: str) -> dict[str, ast.stmt]:
    """Each top-level name and the statement that defines it; the other statements
    (imports, the docstring) under ""."""
    found: dict[str, ast.stmt] = {}
    for node in ast.parse(source).body:
        if isinstance(node, (ast.FunctionDef, ast.AsyncFunctionDef, ast.ClassDef)):
            found[node.name] = node
        elif isinstance(node, (ast.Assign, ast.AnnAssign)):
            targets = node.targets if isinstance(node, ast.Assign) else [node.target]
            for name in (n.id for t in targets for n in ast.walk(t) if isinstance(n, ast.Name)):
                found[name] = node
        else:
            found[""] = ast.Module([*getattr(found.get(""), "body", []), node], [])
    return found


def changed_names(old: str, new: str) -> set[str] | None:
    """The top-level names whose definitions differ between two versions of a module, with
    the names defined from them; None when more than names changed: its imports, or a
    decorated definition (a decorator can register it elsewhere, as the CLI's commands)."""
    before, after = definitions(old), definitions(new)
    dump = lambda d, n: ast.dump(d[n]) if n in d else None  # noqa: E731
    if dump(before, "") != dump(after, ""):
        return None
    changed = {n for n in before.keys() | after.keys() if dump(before, n) != dump(after, n)}
    if any(getattr(d.get(n), "decorator_list", None) for d in (before, after) for n in changed):
        return None
    return defined_from(after, changed)


def defined_from(found: dict[str, ast.stmt], names: set[str]) -> set[str]:
    """``names`` and the names among ``found`` (``definitions``) defined from them,
    transitively."""
    uses = {n: {x.id for x in ast.walk(s) if isinstance(x, ast.Name)} for n, s in found.items()}
    names = set(names)
    while grown := {n for n, used in uses.items() if used & names} - names:
        names |= grown
    return names


def uses_names(path: Path, module: str, names: set[str]) -> bool:
    """Whether a file imports any of ``names`` from ``module``, or the module itself."""
    package, _, last = module.rpartition(".")
    wanted = {(module, n) for n in names | {"*"}} | {(package, last)}
    for node in ast.walk(ast.parse(path.read_text(), str(path))):
        if isinstance(node, ast.Import) and any(a.name == module for a in node.names):
            return True
        if (
            isinstance(node, ast.ImportFrom)
            and {(node.module, a.name) for a in node.names} & wanted
        ):
            return True
    return False


def name_changes(base: str, changed: set[str]) -> dict[str, set[str]]:
    """The changed Hub modules that were there at ``base`` and changed only in names: each
    with the names that changed."""
    found = {}
    for f in (f for f in changed if f.startswith("src/") and f.endswith(".py")):
        old = subprocess.run(
            ["git", "show", f"{base}:{f}"], cwd=ROOT, capture_output=True, text=True
        )
        if old.returncode == 0 and (ROOT / f).exists():
            names = changed_names(old.stdout, (ROOT / f).read_text())
            if names is not None:
                found[module_of(ROOT / f)] = names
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


def named_paths(path: Path) -> set[str]:
    """The paths a file's code names (``paths_in``)."""
    return paths_in(ast.parse(path.read_text(), str(path)))


def paths_in(tree: ast.AST) -> set[str]:
    """The paths code names: its strings (not its docstrings), and the paths it joins with
    "/" (ROOT / "docs" / "a.md" names docs/a.md, not the docs folder alone)."""
    docstrings = {id(n.value) for n in ast.walk(tree) if isinstance(n, ast.Expr)}
    joined, parts_of = set(), set()
    for node in ast.walk(tree):
        if (
            isinstance(node, ast.BinOp)
            and isinstance(node.op, ast.Div)
            and id(node) not in parts_of
        ):
            parts, side = [], node
            while isinstance(side, ast.BinOp) and isinstance(side.op, ast.Div):
                parts_of.add(id(side.left))
                parts.insert(0, side.right)
                side = side.left
            words = [
                p.value
                for p in [side, *parts]
                if isinstance(p, ast.Constant) and isinstance(p.value, str)
            ]
            parts_of |= {id(p) for p in parts}
            joined.add("/".join(words))
    alone = {
        n.value
        for n in ast.walk(tree)
        if isinstance(n, ast.Constant)
        and isinstance(n.value, str)
        and id(n) not in docstrings
        and id(n) not in parts_of
    }
    return {p.strip("/") for p in joined | alone if p.strip("/")}


def is_glob(path: str) -> bool:
    """Whether ``path`` is a pattern for files of a kind ("*.md"), not any path ("*")."""
    return "*" in path and "." in path.rsplit("/", 1)[-1]


def reads(path: str, named: set[str]) -> bool:
    """Whether any of ``named`` paths is ``path``, ends it, holds it or matches it."""
    return any(
        path == p
        or path.endswith("/" + p)
        or p.endswith("/" + path)
        or path.startswith(p + "/")
        or (is_glob(p) and fnmatch.fnmatch(path, p))
        for p in named
    )


def asked_for(script: Path) -> tuple[str, ...]:
    """How a page's module asks for ``script`` (duet.studio.api.pages): one pages share by
    its name (``shared_scripts("calls")``), a page's own by its folder
    (``own_scripts("play", ...)``); none for another kind of file."""
    if script.suffix != ".js":
        return ()
    shared = script.parent.name == "api"
    return (f'"{script.stem}"' if shared else f'own_scripts("{script.parent.name}"',)


def reading(sources: dict[str, Path], words: tuple[str, ...]) -> set[str]:
    """The modules whose text names any of ``words``."""
    return {m for m, p in sources.items() if any(w in p.read_text() for w in words)}


def mentioning(files: Iterable[Path], words: Iterable[str]) -> set[Path]:
    """The files whose text names any of ``words``."""
    words = list(words)
    return {f for f in files if any(w in f.read_text() for w in words)}


def reading_names(helper: Path, files: set[str]) -> tuple[bool, set[str]]:
    """Whether a test helper's code outside its definitions names any of ``files`` (so all
    it gives may depend on them), and the names it defines from code that does (helpers.py's
    EXAMPLE, examples/rain-on-the-bottles.json, and what uses it)."""
    found = definitions(helper.read_text())
    named = {n for n, s in found.items() if any(reads(f, paths_in(s)) for f in files)}
    return "" in named, defined_from(found, named - {""})


def imports_from(path: Path, module: str) -> bool:
    """Whether a file imports ``module`` or anything from it."""
    return any(
        isinstance(node, ast.ImportFrom)
        and node.module == module
        or isinstance(node, ast.Import)
        and any(a.name == module for a in node.names)
        for node in ast.walk(ast.parse(path.read_text(), str(path)))
    )


def data_tests(files: set[str], tests: list[Path]) -> set[Path]:
    """The tests that read any of ``files`` (data, docs, songs: what is not Python): those
    whose code names one, a folder above it or a pattern it matches, and those that import
    from a test helper what is defined from such code (anything, when its code that runs
    on loading names one)."""
    chosen = {t for t in tests if any(reads(f, named_paths(t)) for f in files)}
    for helper in (p for p in TESTS.rglob("*.py") if not p.name.startswith("test_")):
        on_load, names = reading_names(helper, files)
        if on_load:
            chosen |= {t for t in tests if imports_from(t, helper.stem)}
        elif names:
            chosen |= {t for t in tests if uses_names(t, helper.stem, names)}
    return chosen


def tests_for(changed: set[str], names: dict[str, set[str]] | None = None) -> list[str]:
    """The test files ``changed`` can affect, or ["tests"] for all of them; ``names``: the
    changed modules that changed only in these names (``name_changes``)."""
    names = names or {}
    if changed & EVERYTHING or any(f.startswith(BUILD) for f in changed):
        return ["tests"]
    sources = {module_of(p): p for p in SRC.rglob("*.py")}
    graph = {m: imports(p) for m, p in sources.items()}
    tests = list(TESTS.rglob("test_*.py"))
    touched = {module_of(ROOT / f) for f in changed if f.startswith("src/") and f.endswith(".py")}
    # a page or data file: the modules that read it, by its name, or a page's script
    # (asked_for); else those that read files from its package (an instrument profile:
    # resources.files("duet.instruments.profiles"))
    for f in (Path(f) for f in changed if f.startswith("src/") and not f.endswith(".py")):
        readers = reading(sources, (f.name, *asked_for(f)))
        touched |= readers or reading(sources, (f'"{module_of(ROOT / f.parent / "__init__.py")}"',))
    # a module changed only in names: the modules and tests that import those names
    touched -= names.keys()
    touched |= {m for m, p in sources.items() for n, ns in names.items() if uses_names(p, n, ns)}
    modules = affected_modules(touched, graph)
    chosen = {t for t in tests if imports(t) & modules}
    chosen |= {t for t in tests for n, ns in names.items() if uses_names(t, n, ns)}
    chosen |= route_tests(modules | names.keys(), sources, tests)
    changed_tests = {ROOT / f for f in changed if f.startswith("tests/") and f.endswith(".py")}
    chosen |= {t for t in changed_tests if t.name.startswith("test_")}
    # a test helper (native_device.py, or a test file others import): the tests importing it,
    # and a tool (tools/smoke.py): the tests importing it by its name
    tools = {Path(f).stem for f in changed if f.startswith("tools/") and f.endswith(".py")}
    helpers = {t.stem for t in changed_tests} | tools
    chosen |= {t for t in tests if any(imports(t, h) for h in helpers)}
    if any(f.startswith("firmware/") for f in changed):
        chosen |= mentioning(tests, FIRMWARE_TESTS)
    chosen |= data_tests({f for f in changed if not f.endswith(".py")}, tests)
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


@functools.cache
def measured() -> dict[str, float]:
    """Each test file's seconds, as the full check last measured them (tools/test_times.py)."""
    return json.loads(DURATIONS.read_text())


def tests_in(test: str) -> int:
    """How many tests a file defines (at least one)."""
    return max(1, len(re.findall(r"^(?:async )?def test_", (ROOT / test).read_text(), re.M)))


@functools.cache
def seconds_a_test() -> float:
    """The measured seconds a test takes, on the whole."""
    files = [f for f in measured() if (ROOT / f).exists()]
    return sum(measured()[f] for f in files) / sum(map(tests_in, files))


def weight(test: str) -> float:
    """How long a test file is likely to take: its seconds as measured, or, for a file not
    measured yet, its number of tests times the seconds a test takes on the whole."""
    return measured()[test] if test in measured() else tests_in(test) * seconds_a_test()


def compiles(test: str) -> bool:
    """Whether a test file's tests all compile C++ (marked ``builds`` as a whole), which
    the gate leaves out."""
    return "pytestmark = pytest.mark.builds" in (ROOT / test).read_text()


def shard(tests: list[str], index: int, count: int, builds: bool = True) -> list[str]:
    """The ``index``-th of ``count`` shares of ``tests`` (["tests"]: every test file), file
    by file, so that runners can run them side by side: the heaviest files first, each to
    the lightest share so far, so the shares end near together. Without ``builds``, as the
    gate runs them: without the files that only compile C++."""
    every = sorted(str(f.relative_to(ROOT)) for f in TESTS.rglob("test_*.py"))
    files = [t for t in (every if tests == ["tests"] else tests) if builds or not compiles(t)]
    shares: list[list[str]] = [[] for _ in range(count)]
    loads = [0.0] * count
    for test in sorted(files, key=lambda t: (-weight(t), t)):
        lightest = loads.index(min(loads))
        shares[lightest].append(test)
        loads[lightest] += weight(test)
    return sorted(shares[index])


def named_tests(changed: set[str]) -> list[str]:
    """A quick look before staging, not what a change can affect: the changed test files,
    those named after a changed Hub file or its folder (src/duet/conductor/live.py:
    test_live_api.py; studio/cli/rig.py: test_cli.py too), or, if there is none, those that
    import it, but those that drive a browser."""
    tests = list(TESTS.rglob("test_*.py"))
    chosen = {t for t in tests if str(t.relative_to(ROOT)) in changed}
    for file in (ROOT / f for f in changed if f.startswith("src/")):
        named = {t for t in tests if f"_{file.stem}_" in f"{t.stem}_"}
        named |= {t for t in tests if t.stem == f"test_{file.parent.name}"}
        chosen |= named or {t for t in tests if module_of(file) in imports(t)}
    return sorted(str(t.relative_to(ROOT)) for t in chosen - mentioning(chosen, ("playwright",)))


def main(base: str, part: str, every: bool = False) -> list[str]:
    """The tests to run: those a change since ``base`` can affect (all, if ``base`` is not
    known), or with ``every`` all of them, as the full check runs them (the C++ builds
    too); the ``part`` ("i/n") of them."""
    changed = changed_files(base) if known(base) and not every else None
    tests = tests_for(changed, name_changes(base, changed)) if changed is not None else ["tests"]
    index, count = map(int, part.split("/"))
    return tests if count == 1 else shard(tests, index, count, builds=every)


if __name__ == "__main__":
    args = sys.argv[1:]
    part = args.pop(args.index("--shard") + 1) if "--shard" in args else "0/1"
    wanted = "--needs" in args
    every = "--all" in args  # every test, whatever changed: what a cache must hold
    look = "--named" in args  # the quick look before staging (make precheck)
    args = [a for a in args if a not in ("--shard", "--needs", "--all", "--named")]
    base = args[0] if args else "origin/staging"
    tests = named_tests(changed_files(base)) if look else main(base, part, every)
    print(" ".join(needs(tests)) if wanted else "\n".join(tests))
