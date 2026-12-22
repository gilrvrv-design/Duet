"""The command line the sandbox runs a command with (duet.rig_sim.sandbox), pinned for
each way it gets a user of its own: nothing is run or built here (test_firmware_sandbox
runs it)."""

import sys
from pathlib import Path

import pytest

from duet.rig_sim import sandbox
from duet.rig_sim.sandbox import Limits, View
from pinned import pinned

VIEW = View(read={"/in/firmware": Path("/x/tree")}, write={"/built": Path("/x/built")})
LIMITS = {"default": Limits(), "sanitized": Limits(address_space_bytes=None, cpu_s=7)}


@pytest.fixture
def root(tmp_path, monkeypatch):
    """A machine's / as the sandbox looks at it: ``bin`` a link into /usr (merged),
    ``lib`` a directory, ``lib64`` not there."""
    (tmp_path / "bin").symlink_to("usr/bin")
    (tmp_path / "lib").mkdir()
    monkeypatch.setattr(sandbox, "ROOT_LINKS", [str(tmp_path / n) for n in ("bin", "lib", "lib64")])
    return tmp_path


def as_user(monkeypatch, mode: str) -> None:
    """The sandbox's user found as ``mode`` finds it: root, a subordinate id, or none."""
    monkeypatch.setattr(sandbox, "_user", lambda: (mode, {"root": 100_000}.get(mode, 1234)))
    monkeypatch.setattr(sandbox, "_subordinate", lambda path: 200_000)


def test_the_sandbox_s_command_line_is_as_pinned(root, monkeypatch):
    wrapped = {}
    for mode in ("root", "subuid", "same"):
        as_user(monkeypatch, mode)
        for name, limits in LIMITS.items():
            argv = sandbox._wrapped(["/in/run", "--flag"], VIEW, limits, "/tmp/firmware")
            text = " ".join(argv).replace(str(root), "<root>").replace(sys.executable, "<python>")
            text = text.replace(str(Path(sandbox.__file__).parent), "<package>")
            wrapped[f"{mode}, {name}"] = text.split(" ")
    now, then = pinned("sandbox-command", wrapped)
    assert now == then
