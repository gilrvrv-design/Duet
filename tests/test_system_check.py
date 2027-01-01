"""The system check (duet.studio.system_check), as the page runs it: the Hub's server and
the firmware as a PC program, each scenario a practice on that rig, through the API. CI
runs the quick ones (QUICK); the page runs them all."""

import ast
import json
import re
from dataclasses import replace
from datetime import UTC, datetime
from types import SimpleNamespace

import httpx
import pytest
from playwright.sync_api import expect
from websockets.sync.client import connect

import native_device
from duet import __version__
from duet.conductor.rigs import LinkedRig
from duet.instruments.lights import led_span
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.fitting import for_the_rig
from duet.orchestrator.performers import piano_under
from duet.orchestrator.plan import PlannedNote
from duet.protocol import PIANO_STRIP, PROTOCOL, TIMED, Fault, Light, LightAt, parse_message
from duet.rig_sim.firmware import check
from duet.studio import release
from duet.studio.api.context import ServerRig
from duet.studio.architecture import COMPONENTS
from duet.studio.system_check.components import CHECKED, IN_A_SCENARIO
from duet.studio.system_check.hardware import due, hardware_checks, struck_and_planned, unlit
from duet.studio.system_check.run import Run
from duet.studio.system_check.running import planned_for
from duet.studio.system_check.scenarios import QUICK, SCENARIOS
from helpers import EXAMPLE, ROOT
from pinned import pinned
from test_web_servers import LibraryServer

TOLD = re.compile(r"^(\S+) · (\w+)=(waiting|now|passed|failed) · (.*)$", re.S)  # components.stage
KEYS = [c.key for c in COMPONENTS]


@pytest.fixture(scope="module")
def hub():
    rig = native_device.start()
    server = LibraryServer(rig=ServerRig(LinkedRig(rig.serial_url), "bottles-v1"))
    yield server.url
    server.stop()
    rig.stop()


def run(hub: str, *names: str) -> tuple[dict, dict[str, list[str]]]:
    """The check of ``names``, followed on its stream as the page follows it: the run, and
    the states the stream told of each component, in order."""
    job = httpx.post(f"{hub}/v1/system-checks", json={"scenarios": list(names)})
    assert job.status_code == 202, job.text
    told, ended = {key: [] for key in KEYS}, None
    with connect(f"ws{hub.removeprefix('http')}{job.json()['links']['stream']}") as stream:
        while ended is None:
            data = json.loads(stream.recv(timeout=150))
            if said := TOLD.match(data.get("event", {}).get("stage", "")):
                told[said[2]].append(said[3])
            ended = data.get("job")
    assert ended["state"] == "succeeded", ended
    return ended["result"], told


def test_the_quick_scenarios_are_scenarios():
    assert set(QUICK) <= {s.name for s in SCENARIOS}


def test_every_check_tests_a_component():
    """Each check the package makes (with ``check`` or ``_same``, by its name) says which
    component it tests; and the page can say what each component does in a scenario."""
    made = {
        call.args[0].value
        for module in (ROOT / "src/duet/studio/system_check").glob("*.py")
        for call in ast.walk(ast.parse(module.read_text()))
        if isinstance(call, ast.Call)
        and getattr(call.func, "id", None) in ("check", "_same")
        and isinstance(call.args[0], ast.Constant)
    }
    assert made == set(CHECKED), "a check with no component, or a component for no check"
    assert set(CHECKED.values()) <= set(KEYS)
    assert set(IN_A_SCENARIO) == set(KEYS)


@pytest.mark.timeout(150)
@pytest.mark.timing
@pytest.mark.parametrize("name", QUICK)
def test_each_scenario_passes_on_the_rig(hub, name):
    checked, told = run(hub, name)
    result = checked["results"][0]
    failed = [f"{c['what']}: {c['detail']}" for c in result["checks"] if not c["ok"]]
    assert result["verdict"] == "passed", failed
    assert {"ended", "bottles struck", "strike times", "LED frames", "faults", "accepted"} <= {
        c["what"] for c in result["checks"]
    }
    listed = httpx.get(f"{hub}/v1/system-checks").json()[0]  # the newest first, kept
    assert listed["id"] == checked["id"] and listed["passed"] == 1
    assert httpx.get(f"{hub}/v1/system-checks/{checked['id']}").json() == checked

    # the stream told each component's part as the scenario went, and how it settled
    for key in ("orchestrator", "conductor", "link", "rig"):
        assert told[key][0] == "now" and told[key][-1] == "passed", (key, told[key])
    settled = {key: c["state"] for key, c in result["components"].items()}
    assert {key: states[-1] for key, states in told.items()} == settled
    assert settled["repertoire"] == "passed" and "failed" not in settled.values()


def test_what_is_deployed(hub):
    """What every page's status bar shows, and the system check."""
    deployed = httpx.get(f"{hub}/v1/deployed").json()
    assert deployed["rig"]["answers"] is True and deployed["protocol"] == PROTOCOL
    assert deployed["version"] == __version__ and deployed["commit"] == release.commit()
    assert re.fullmatch(r"[0-9a-f]{40}", deployed["commit"])  # this checkout's
    assert deployed["built"] is None  # not an image
    assert datetime.fromisoformat(deployed["started"]) <= datetime.now(UTC)
    plan = httpx.get(f"{hub}/v1/system-check/scenarios").json()
    assert [s["name"] for s in plan["scenarios"]] == [s.name for s in SCENARIOS]
    assert plan["song"] and [c["key"] for c in plan["components"]] == KEYS


@pytest.mark.timeout(150)
def test_the_page_draws_the_system_as_a_scenario_goes(hub, browser, monkeypatch):
    """On the page, a component is "now" while it does its part, then passed; a failed
    check (here, made to fail) turns the component it tests red, saying what it found."""

    def late(run):
        return [
            check("strike times", False, "21 ms late") if c["what"] == "strike times" else c
            for c in hardware_checks(run)
        ]

    monkeypatch.setattr("duet.studio.system_check.running.hardware_checks", late)
    page = browser.new_page(viewport={"width": 390, "height": 844})
    try:
        page.goto(f"{hub}/v1/system-check?scenarios=listen")
        box = lambda key: page.locator(f'#map li[data-part="{key}"]')  # noqa: E731
        expect(box("teacher")).to_have_attribute("data-state", "waiting")
        expect(box("teacher")).to_contain_text("grades at the end")
        page.get_by_role("button", name="Run the check").click()
        expect(box("conductor")).to_have_attribute("data-state", "now", timeout=20_000)
        expect(box("rig")).to_have_attribute("data-state", "now")
        expect(page.locator("#map-caption")).to_have_text("The system, as Listen goes through it")
        watch = page.get_by_role("link", name="Open the watch page")  # the stage, on its own
        expect(watch).to_have_attribute("href", re.compile(r"^/\?watch=\w+&song="))
        expect(box("conductor")).to_have_attribute("data-state", "passed", timeout=60_000)
        expect(box("rig")).to_have_attribute("data-state", "failed")
        expect(box("rig")).to_contain_text("strike times: 21 ms late")
        expect(box("rig")).to_have_css("border-top-color", "rgb(198, 47, 47)")  # --bad
        expect(box("teacher")).to_have_attribute("data-state", "passed")
        expect(page.locator("#verdict")).to_have_text("1 of 1 scenarios failed")
    finally:
        page.close()


def test_a_person_playing_is_not_interrupted(hub):
    rig = httpx.get(f"{hub}/v1/live/rig").json()
    song = httpx.get(f"{hub}/v1/songs").json()[0]["id"]
    body = {"song_id": song, "link": rig["link"], "profile": rig["profile"], "mode": "play"}
    playing = httpx.post(f"{hub}/v1/live", json=body).json()
    try:
        refused = httpx.post(f"{hub}/v1/system-checks", json={})
        assert refused.status_code == 409 and refused.json()["code"] == "PRACTICE_BUSY"
        busy = httpx.get(f"{hub}/v1/deployed").json()["rig"]
        assert busy["answers"] is None and busy["detail"].startswith("busy")
        assert httpx.get(f"{hub}/v1/live/{playing['id']}").json()["state"] != "stopped"
    finally:
        httpx.post(f"{hub}/v1/live/{playing['id']}/stop")
    assert httpx.post(f"{hub}/v1/system-checks", json={"scenarios": ["nope"]}).status_code == 422


# What the hardware did in each scenario, recorded on the firmware as a PC program: what
# hardware_checks reads of a run (the gateway's greeting, faults, refusals and messages
# sent, the rig's reports, the plan's notes).
RECORDED = json.loads((ROOT / "tests/data/system-check-runs.json").read_text())


LATENCY_US = 12_000  # the recorded rig's, from a strike until its bottle sounds


def recorded_run(r: dict) -> Run:
    """A run as hardware_checks sees it, from its recording."""
    gateway = SimpleNamespace(
        hello=SimpleNamespace(**r["hello"]),
        faults=[parse_message(json.dumps(f)) for f in r["faults"]],
        errors=r["errors"],
        sent=[(t, parse_message(m)) for t, m in r["sent"]],
        strip=None,
    )
    planned = [PlannedNote("", who, t, 0, pitch) for t, pitch, who in r["planned"]]
    return Run(
        None,
        SimpleNamespace(gateways=[gateway], rig=r["rig"]),
        SimpleNamespace(planned=planned),
        robot_profile(r["robot"]),
    )


def test_the_lights_are_checked_by_the_strip_the_rig_is_set_up_with():
    """A key's light, on a rig whose piano is under another strip than the default's."""
    strip = PIANO_STRIP
    first, count = led_span(60, piano_under(strip, keyboard_profile()))
    light = LightAt(1_000, Light.PLAY, True, 60, ch=1)
    shown = {"kind": "led", "t_us": 1_000, "first": first, "count": count, "rgb": [255] * 3}
    run = recorded_run({**RECORDED[0], "faults": [], "errors": [],
                        "sent": [(0, light.to_json())], "planned": [], "rig": [shown]})  # fmt: skip
    run.practice.gateways[0].strip = strip
    (frames,) = [c for c in hardware_checks(run) if c["what"] == "LED frames"]
    assert frames["ok"], frames
    assert unlit(run, [60]) == []


def test_the_plan_checked_is_on_the_keys_of_the_rig_s_piano():
    """A rig with a small piano plays the song moved onto its keys: the lights are checked
    over those."""
    small = replace(PIANO_STRIP, low=72, high=96, strip_key=72)
    practice = SimpleNamespace(gateways=[SimpleNamespace(strip=small)])
    repaired, instruments = for_the_rig(load_song(EXAMPLE), robot_profile())
    keys = {
        n.pitch
        for n in planned_for(repaired.song, instruments, practice).planned
        if n.performer == "human"
    }
    assert keys and all(72 <= k <= 96 for k in keys)


def gone_wrong(r: dict) -> dict[str, dict]:
    """A recorded run, with each thing the checks look for gone wrong in turn."""
    rig = r["rig"]
    first_strike = next(i for i, x in enumerate(rig) if x["kind"] == "strike")
    late = {**rig[first_strike], "t_us": rig[first_strike]["t_us"] + 6_000}
    return {
        "a fault and a refusal": {
            **r,
            "faults": [json.loads(Fault(code="HOMING_TIMEOUT", detail="x").to_json())],
            "errors": ["queue full", "no such channel"],
        },
        "a strike missed": {**r, "rig": rig[:first_strike] + rig[first_strike + 1 :]},
        "a strike late": {
            **r,
            "rig": [late if i == first_strike else x for i, x in enumerate(rig)],
        },
        "never homed": {
            **r,
            "rig": [x for x in rig if not (x["kind"] == "position" and x["steps"] == 0)],
        },
        "no key lit": {
            **r,
            "rig": [x for x in rig if not (x["kind"] == "led" and x["rgb"] == [255] * 3)],
        },
    }


def test_the_hardware_checks_are_as_pinned():
    runs = {r["scenario"]: r for r in RECORDED}
    runs |= {f"listen, {what}": r for what, r in gone_wrong(runs["listen"]).items()}
    checked = {name: hardware_checks(recorded_run(r)) for name, r in runs.items()}
    now, then = pinned("hardware-checks", checked)
    assert now == then


def test_commands_are_due_at_their_time_or_on_arrival_until_a_stop():
    played = recorded_run(RECORDED[0])
    stop = played.sent[len(played.sent) // 2][0] + 1  # with that command on its way
    times = [t for t, _ in due(played.sent, stop, LATENCY_US)]
    assert times == sorted(times) and times[-1] < stop
    assert len(times) < sum(isinstance(m, TIMED) and at < stop for at, m in played.sent)
    late = recorded_run(RECORDED[0])
    at, first = next((at, m) for at, m in late.sent if isinstance(m, TIMED))
    late.practice.gateways[0].sent.insert(0, (first.t_us + 7, first))  # arrived after its time
    assert (first.t_us + 7, first) in due(late.sent, None, LATENCY_US)


def test_after_a_stop_only_the_strikes_it_got_to_were_planned():
    played = recorded_run(RECORDED[0])
    struck, planned = struck_and_planned(played, played.reports("strike"), None)
    assert struck == planned and len(planned) == 9
    stopped = recorded_run(next(r for r in RECORDED if r["scenario"] == "stop"))
    strikes = stopped.reports("strike")
    assert struck_and_planned(stopped, strikes, stopped.stopped_at) == (planned[:3], planned[:3])


def test_keys_unlit_are_those_never_lit_to_play_now():
    played = recorded_run(RECORDED[0])
    keys = [n.pitch for n in played.plan.planned if n.performer == "human"]
    assert unlit(played, keys) == []
    first = list(led_span(keys[0], played.keyboard))
    played.practice.rig = [
        r for r in played.practice.rig if r["kind"] != "led" or [r["first"], r["count"]] == first
    ]
    assert unlit(played, keys) == [k for k in keys if k != keys[0]]
