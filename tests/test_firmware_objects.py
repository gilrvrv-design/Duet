"""The firmware's objects, described once (duet.studio.architecture): the firmware
diagram draws them, and the firmware lab's page outlines those a change touches."""

import pytest
from fastapi.testclient import TestClient
from playwright.sync_api import expect

from duet.rig_sim.firmware_lab import EXAMPLES, core_files
from duet.studio.api import create_app
from duet.studio.api.codecs import new_store
from duet.studio.architecture import FIRMWARE_OBJECTS, FIRMWARE_PARTS
from test_web_servers import LibraryServer


def test_the_lab_is_told_the_core_s_objects_and_what_each_example_changes():
    objects = TestClient(create_app(store=new_store())).get("/v1/firmware-lab/objects").json()
    assert [p["name"] for p in objects["parts"]] == list(FIRMWARE_PARTS.values())
    listed = {o["name"]: o["file"] for p in objects["parts"] for o in p["objects"]}
    assert listed == {o.name: o.file for o in FIRMWARE_OBJECTS if o.in_core}
    assert set(listed.values()) <= set(core_files())  # each one a file the lab can replace
    assert objects["examples"] == {n: [e.file] if e.file else [] for n, e in EXAMPLES.items()}
    assert {o.part for o in FIRMWARE_OBJECTS} <= set(FIRMWARE_PARTS)


@pytest.fixture(scope="module")
def hub():
    server = LibraryServer()
    yield server.url
    server.stop()


@pytest.mark.parametrize(
    "example, outlined",
    [
        ("strikes-held-longer", {"CarriageStriker"}),  # duet_carriage_striker.cpp: its .hpp's
        ("faster-homing", {"Config"}),  # duet_config.hpp
        ("as-is", set()),
    ],
)
def test_the_lab_outlines_the_objects_an_example_changes(hub, browser, example, outlined):
    page = browser.new_page(viewport={"width": 390, "height": 844})
    try:
        page.goto(f"{hub}/v1/firmware-lab")
        page.locator("#example").select_option(example)
        boxes = page.locator("#objects li[data-object]")
        expect(boxes).to_have_count(sum(o.in_core for o in FIRMWARE_OBJECTS))
        changed = page.locator("#objects li.changed")
        expect(changed).to_have_count(len(outlined))
        assert set(changed.evaluate_all("all => all.map((b) => b.dataset.object)")) == outlined
        expect(page.locator("#objects li.same")).to_have_count(
            boxes.count() - len(outlined) if outlined else 0
        )
        if outlined:
            expect(changed.first).to_contain_text(EXAMPLES[example].file.split(".")[0])
            expect(page.locator("#objects-note")).to_contain_text(EXAMPLES[example].file)
        expect(page.get_by_role("link", name="Firmware diagram →").first).to_have_attribute(
            "href", "/v1/architecture#firmware"
        )
    finally:
        page.close()
