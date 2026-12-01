"""The firmware core's objects, for the firmware lab's page: each class and the file it is
in (duet.studio.architecture, as the firmware diagram draws them), and the file each of
the lab's examples changes, so the page can mark the objects a change touches."""

from __future__ import annotations

from fastapi import APIRouter

from duet.rig_sim.firmware_lab import EXAMPLES
from duet.studio.architecture import FIRMWARE_OBJECTS, FIRMWARE_PARTS

router = APIRouter()


@router.get("/v1/firmware-lab/objects")
def firmware_objects():
    """The core's objects by part (``name``, ``file``), and each example's changed files."""
    core = [o for o in FIRMWARE_OBJECTS if o.in_core]
    return {
        "parts": [
            {
                "name": name,
                "objects": [{"name": o.name, "file": o.file} for o in core if o.part == key],
            }
            for key, name in FIRMWARE_PARTS.items()
            if any(o.part == key for o in core)
        ],
        "examples": {name: [e.file] if e.file else [] for name, e in EXAMPLES.items()},
    }
