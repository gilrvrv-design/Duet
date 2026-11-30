"""The documentation's figures are what the drawing tools make of the current code."""

import importlib.util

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
