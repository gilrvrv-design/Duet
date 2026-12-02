"""The system's components and the firmware's objects, described once: the architecture
diagrams draw them (tools/make_architecture_diagram.py), the System check page maps a
scenario onto the components (duet.studio.system_check), and the Firmware lab page shows
which objects a change touches.
"""

from __future__ import annotations

from dataclasses import dataclass
from pathlib import PurePosixPath

from duet.protocol import PROTOCOL


@dataclass(frozen=True)
class Component:
    """One of the system's components: ``key`` names it in code, ``name`` on the pages,
    ``what`` (a line or two) in the diagram, which titles it ``drawn`` where that differs
    from ``name``."""

    key: str
    name: str
    what: tuple[str, ...]
    drawn: str = ""

    @property
    def title(self) -> str:
        return self.drawn or self.name


# What a song goes through, from the stored song to the grade, in the order the pages
# lay them out.
COMPONENTS: tuple[Component, ...] = (
    Component("repertoire", "Repertoire", ("songs and their versions",)),
    Component(
        "orchestrator",
        "Orchestrator",
        ("cast · check · repair", "write the plan"),
        drawn="Orchestrator Full",
    ),
    Component("conductor", "Conductor", ("play · wait · follow", "link: gateway, clock sync")),
    Component("listener", "Listener", ("hears the pianist", "MIDI · microphone · page keys")),
    Component(
        "link",
        "Conductor link",
        (
            f"protocol {PROTOCOL} · WebSocket on the LAN or USB serial",
            "timed commands · plan uploads · clock sync · state",
        ),
    ),
    Component("rig", "Rig core", ("ESP32 · duet_core, in C++ (firmware/)",)),
    Component("teacher", "Teacher", ("grade · skill model", "next lesson")),
)
COMPONENT = {c.key: c for c in COMPONENTS}


@dataclass(frozen=True)
class FirmwareObject:
    """A class (or function) of the firmware, the file under firmware/ that defines it,
    and the part of the firmware it belongs to (a key of ``FIRMWARE_PARTS``)."""

    name: str
    path: str
    part: str

    @property
    def file(self) -> str:
        return PurePosixPath(self.path).name

    @property
    def in_core(self) -> bool:
        """In the core (firmware/lib/duet_core/src), the same on every board."""
        return self.path.startswith(CORE_DIR)


CORE_DIR = "lib/duet_core/src/"
FIRMWARE_PARTS = {  # the parts, in the order the firmware drawing lays them out
    "links": "Links in",
    "songs": "Songs",
    "scheduler": "Scheduler",
    "values": "Values",
    "instruments": "Instruments",
    "hardware": "Hardware",
    "stores": "Answers and storage",
}
FIRMWARE_OBJECTS: tuple[FirmwareObject, ...] = tuple(
    FirmwareObject(name, path if "/" in path else CORE_DIR + path, part)  # the core's by name
    for name, path, part in (
        ("LineReader", "duet_line_reader.hpp", "links"),
        ("Panel", "duet_panel.hpp", "links"),
        ("Player", "duet_player.hpp", "songs"),
        ("Orchestrator", "duet_panel.hpp", "songs"),
        ("OrchestratorLite", "duet_orchestrator_lite.hpp", "songs"),
        ("read_midi", "duet_midi.hpp", "songs"),
        ("plan_song", "duet_plan.hpp", "songs"),
        ("CarriageInstrument", "duet_instrument_table.hpp", "songs"),
        ("Instruments", "duet_instruments.hpp", "scheduler"),
        ("CommandQueue", "duet_queue.hpp", "scheduler"),
        ("AckLog", "duet_acks.hpp", "scheduler"),
        ("Command", "duet_protocol.hpp", "values"),
        ("Channels", "duet_channels.hpp", "values"),
        ("Config", "duet_config.hpp", "values"),
        ("Identity", "duet_protocol.hpp", "values"),
        ("Settings", "duet_settings.hpp", "values"),
        ("MidiScore", "duet_midi.hpp", "values"),
        ("Instrument", "duet_instrument.hpp", "instruments"),
        ("CarriageStriker", "duet_carriage_striker.hpp", "instruments"),
        ("LedStrip", "duet_led_strip.hpp", "instruments"),
        ("MidiOut", "duet_midi_out.hpp", "instruments"),
        ("CarriageHal", "duet_hal.hpp", "hardware"),
        ("LedStripHal", "duet_hal.hpp", "hardware"),
        ("MidiOutHal", "duet_hal.hpp", "hardware"),
        ("Hal", "duet_hal.hpp", "hardware"),
        ("Esp32Hal", "src/main.cpp", "hardware"),
        ("SimHal", "duet_sim_hal.hpp", "hardware"),
        ("ReportingHal", "duet_report_hal.hpp", "hardware"),
        ("Sink", "duet_instruments.hpp", "stores"),
        ("Link", "src/main.cpp", "stores"),
        ("SerialSink", "src/main_qemu.cpp", "stores"),
        ("SocketSink", "host/duet_device.cpp", "stores"),
        ("Print", "test/native/duet_core_cli.cpp", "stores"),
        ("Setlist", "duet_setlist.hpp", "stores"),
        ("FlashSetlist", "src/flash_setlist.h", "stores"),
        ("MemorySetlist", "duet_setlist.hpp", "stores"),
        ("SettingsStore", "duet_settings.hpp", "stores"),
        ("NvsSettingsStore", "src/nvs_settings.h", "stores"),
        ("MemorySettingsStore", "duet_settings.hpp", "stores"),
    )
)
# Where each is defined, under firmware/ (a test checks that each file defines it).
FIRMWARE_FILES = {o.name: o.path for o in FIRMWARE_OBJECTS}
