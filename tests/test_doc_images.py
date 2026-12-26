"""The documentation's figures are what the drawing tools make of the current code."""

import importlib.util
import re

import pytest

from helpers import ROOT

TOOLS = ROOT / "tools"
IMAGES = ROOT / "docs" / "images"


def tool(name: str):
    spec = importlib.util.spec_from_file_location(name, TOOLS / f"{name}.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


@pytest.mark.parametrize(
    "image, draw",
    [
        ("led-strip.svg", lambda: tool("make_doc_images").led_strip()),
        ("rig-layout.svg", lambda: tool("make_doc_images").rig_layout()),
        (
            "system-architecture.svg",
            lambda: tool("make_architecture_diagram").system_architecture(),
        ),
        ("test-setup.svg", lambda: tool("make_architecture_diagram").test_setup()),
        ("firmware-objects.svg", lambda: tool("make_architecture_diagram").firmware_objects()),
    ],
)
def test_a_figure_is_up_to_date(image, draw):
    assert (IMAGES / image).read_text(encoding="utf-8") == draw(), (
        f"docs/images/{image} is stale: re-run the tool in tools/"
    )


def test_the_module_table_names_every_module():
    """docs/modules.md has each package's modules, so none is added unsaid."""
    table = (ROOT / "docs" / "modules.md").read_text(encoding="utf-8")
    named = set(re.findall(r"`([a-z_0-9]+)`", table))
    modules = {
        path.stem
        for package in ("", "*/", "conductor/link/")
        for path in (ROOT / "src" / "duet").glob(f"{package}*.py")
        if not path.stem.startswith("__")
    }
    assert not modules - named


def test_the_firmware_drawing_names_the_file_of_each_class():
    drawing = tool("make_architecture_diagram")
    for name, path in drawing.FIRMWARE_FILES.items():
        source = (ROOT / "firmware" / path).read_text(encoding="utf-8")
        defined = rf"\b(class|struct)\s+{name}\b|^\w[\w:<>&* ]*\b{name}\("
        assert re.search(defined, source, re.M), f"{name} is not defined in {path}"
