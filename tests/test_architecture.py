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
    "melody": set(),  # notes in, their tune out: numbers, and nothing of Duet's
    "listener": {"music", "instruments"},
    "orchestrator": {"music", "instruments", "melody"},
    "songwriter": {"music", "instruments", "melody", "orchestrator"},
    "repertoire": {"music", "melody", "orchestrator"},
    "conductor": {"music", "instruments", "listener", "orchestrator"},
    "teacher": {"music", "instruments", "melody", "orchestrator", "repertoire", "songwriter"},
    # The simulated rig plays a MIDI file as the rig's own planner does (songwriter's MIDI
    # reader), and waits for a simulated pianist (listener).
    "rig_sim": {"music", "instruments", "listener", "orchestrator", "conductor", "songwriter"},
    "studio": None,  # the outside interfaces may use every component
}


def imported_components(path: Path, package: Path = PACKAGE) -> set[str]:
    """The components and shared modules the module at ``path`` (in ``package``, the
    duet package) imports, however written: ``import duet.x``, ``from duet.x import``,
    ``from duet import x``, or relative (``from ..x import``)."""
    here = list(path.parent.relative_to(package).parts)
    found = set()
    for node in ast.walk(ast.parse(path.read_text())):
        if isinstance(node, ast.Import):
            found.update(a.name.split(".")[1] for a in node.names if a.name.startswith("duet."))
            continue
        if not isinstance(node, ast.ImportFrom):
            continue
        named = node.module.split(".") if node.module else []
        if node.level:  # relative: from the module's own package, up
            target = here[: len(here) - node.level + 1] + named
        elif named[:1] == ["duet"]:
            target = named[1:]
        else:
            continue  # not duet's
        found.update(target[:1] or [alias.name for alias in node.names])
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


def test_every_way_of_importing_a_component_is_seen(tmp_path):
    (tmp_path / "orchestrator").mkdir()
    module = tmp_path / "orchestrator" / "m.py"
    module.write_text(
        "import duet.conductor.live\n"
        "from duet import teacher\n"
        "from duet.listener.listening import x\n"
        "from ..songwriter import y\n"
        "from .. import repertoire\n"
        "from . import z\n"
        "from duet.errors import Problem\n"
        "import numpy\n"
    )
    assert imported_components(module, tmp_path) == {
        "conductor", "teacher", "listener", "songwriter", "repertoire", "orchestrator",
    }  # fmt: skip


FITS_A_RIG = {"repair_robot", "repair_bots", "repair", "for_the_rig", "on_the_keys", "reachability"}


def test_the_songwriter_leaves_the_rig_s_limits_to_the_orchestrator():
    """A song is written for the instruments; what one rig cannot do, how fast its
    carriage is, is fitted as it plays, so nothing the songwriter has calls that."""
    for path in (PACKAGE / "songwriter").rglob("*.py"):
        named = {
            getattr(node, "attr", None) or getattr(node, "id", None) or getattr(node, "name", None)
            for node in ast.walk(ast.parse(path.read_text()))
            if isinstance(node, ast.Attribute | ast.Name | ast.alias)
        }
        assert not named & FITS_A_RIG, path.name
