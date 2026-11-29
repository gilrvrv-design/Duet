"""The components' boundaries (docs/design/components.md), checked on the imports.

Each package is a component, plus two shared ones (music, instruments) and a few shared
modules at the top: the Hub clock, errors, progress, and the contracts between components
(the protocol, the performance record). A component may import only the components
whose contracts it consumes, as this table lists them: exactly the imports the code has,
so a new dependency between components is a decision, made here."""

import ast
from pathlib import Path

from helpers import ROOT

PACKAGE = ROOT / "src" / "duet"
SHARED_MODULES = {"__init__", "clock", "errors", "progress", "protocol", "record"}

ALLOWED = {
    "music": set(),
    "instruments": {"music"},
    "listener": {"music", "instruments"},
    "orchestrator": {"music", "instruments"},
    "songwriter": {"music", "instruments", "orchestrator"},
    "repertoire": {"music", "orchestrator"},
    "conductor": {"music", "instruments", "listener", "orchestrator", "songwriter"},
    "teacher": {"music", "instruments", "repertoire", "songwriter"},
    # The simulated rig plays a MIDI file as the rig's own planner does (songwriter's MIDI
    # reader), and waits for a simulated pianist (listener).
    "rig_sim": {"music", "instruments", "listener", "orchestrator", "conductor", "songwriter"},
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
