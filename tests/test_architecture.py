"""The components' boundaries (docs/design/components.md), checked on the imports.

Each package is a component, plus two shared ones (music, instruments) and a few shared
modules at the top (the Hub clock, errors, progress, the protocol). A component may import
only what this table allows, so the music flows one way: songwriter -> orchestrator ->
conductor -> teacher, with the listener feeding the conductor."""

import ast
from pathlib import Path

from helpers import ROOT

PACKAGE = ROOT / "src" / "duet"
SHARED_MODULES = {"__init__", "clock", "errors", "progress", "protocol"}

ALLOWED = {
    "music": set(),
    "instruments": {"music"},
    "listener": {"music", "instruments"},
    "orchestrator": {"music", "instruments"},
    "songwriter": {"music", "instruments", "listener", "orchestrator"},
    "repertoire": {"music", "orchestrator"},
    # teacher: live practices grade themselves until the performance record (step B4)
    "conductor": {"music", "instruments", "listener", "orchestrator", "songwriter", "teacher"},
    "teacher": {"music", "instruments", "listener", "repertoire", "songwriter"},
    "rig_sim": {"music", "instruments", "orchestrator", "conductor"},
    "studio": None,  # the outside interfaces may use every component
}


def imported_components(path: Path) -> set[str]:
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.ImportFrom) and node.module and node.module.startswith("duet."):
            found.add(node.module.split(".")[1])
        elif isinstance(node, ast.ImportFrom) and node.module == "duet":
            found.update(alias.name for alias in node.names)
    return found - SHARED_MODULES


def test_every_package_is_a_known_component():
    packages = {p.name for p in PACKAGE.iterdir() if (p / "__init__.py").exists()}
    modules = {p.stem for p in PACKAGE.glob("*.py")}
    assert packages == set(ALLOWED)
    assert modules == SHARED_MODULES


def test_components_import_only_what_they_may():
    wrong = []
    for component, allowed in ALLOWED.items():
        if allowed is None:
            continue
        for path in (PACKAGE / component).rglob("*.py"):
            for other in imported_components(path) - allowed - {component}:
                wrong.append(f"{path.relative_to(PACKAGE)} imports duet.{other}")
    assert wrong == []
