"""tools/smoke.py: the check a deploy job runs on the site it deployed."""

import sys

import httpx
import pytest

import native_device
from duet.studio.api.context import ServerRig
from helpers import ROOT
from test_web_servers import LibraryServer

sys.path.insert(0, str(ROOT / "tools"))
import smoke  # noqa: E402


@pytest.fixture(scope="module")
def site():
    rig = native_device.start()
    server = LibraryServer(rig=ServerRig(rig.serial_url, "bottles-v1"))
    yield server.url
    server.stop()
    rig.stop()


def test_a_site_running_the_commit_passes(site, capsys):
    commit = httpx.get(f"{site}/v1/deployed").json()["commit"]
    assert smoke.main(site, commit) == 0
    assert capsys.readouterr().out == "deployed: ok\ncheck: ok\n"


def test_a_site_running_another_commit_fails_before_the_check(site, capsys):
    assert smoke.main(site, "not-this-one") == 1
    assert capsys.readouterr().out.startswith("deployed: runs ")
