"""Conformance (spec §9.5): the rig's player and instruments (the firmware core) and the
Hub's simulated rig agree on what a performance does, and on the constants both sides
share. Builds the native firmware CLI, feeds it the Hub's real command stream, and
compares its strikes with the simulator's."""

import json
import re
import subprocess

import pytest

from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.instruments.profile import VIRTUAL_XYLOPHONE, keyboard_profile, robot_profile
from duet.music.song import load_song
from duet.orchestrator.performers import in_use
from duet.orchestrator.repair import repair_robot
from duet.protocol import (
    BOTTLES_SETUP_SSID,
    JOIN_TIMEOUT_MS,
    RIG_CHANNELS,
    RIG_LEDS,
    SETUP_SSID,
    Home,
    MoveAt,
    StrikeAt,
)
from duet.rig_sim.rig import SimulatedRig
from duet.rig_sim.server import SimulatedDevice
from helpers import EXAMPLE, ROOT, bottles_on_a_carriage, make_song

BOTTLES = robot_profile()


class Recorder:
    """A device with the rig's channels that keeps what it is sent."""

    channels = RIG_CHANNELS
    leds = RIG_LEDS

    def __init__(self):
        self.messages = []

    def send(self, msg):
        self.messages.append(msg)

    def wait_ready(self, timeout_s):
        """Nothing to home: ready at once."""


def hub_messages(score, bottles=BOTTLES):
    recorder = Recorder()
    perform(
        score,
        one_rig(score, [recorder]),
        VirtualClock(5_000_000),
        instruments=in_use(bottles, keyboard_profile()),
    )
    return recorder.messages


def run_firmware(cli, messages, *args) -> str:
    """Run the firmware core on messages. Args: lookahead_us, heartbeat_us."""
    lines = "\n".join(m.to_json() for m in messages)
    return subprocess.run(
        [str(cli), *args], input=lines, capture_output=True, text=True, check=True
    ).stdout


def playable(robot=(), pianist=(), tempo=100, bottles=BOTTLES):
    return repair_robot(make_song(robot, pianist, tempo), bottles, part="robot").song


@pytest.mark.parametrize(
    "score",
    [
        load_song(EXAMPLE),
        # Big jumps, made playable by repair (it slows the tempo).
        playable(
            robot=[(1, 1, 0.5, "C5"), (1, 2, 0.5, "D5"), (1, 3, 0.5, "C6"), (2, 1, 0.5, "C5")],
            pianist=[(1, 1, 4, "C4")],
        ),
    ],
    ids=["example", "jumps"],
)
def test_firmware_and_hub_agree(score, firmware_cli):
    robot = BOTTLES
    messages = hub_messages(score)
    events = [json.loads(line) for line in run_firmware(firmware_cli, messages).splitlines()]
    rig = SimulatedRig(robot)
    for m in messages:
        rig.send(m)
    rig.run()

    assert [e for e in events if e["event"] == "fault"] == [] and rig.faults == []
    strikes = [e for e in events if e["event"] == "strike"]
    by_steps = {b.steps: b.midi for b in robot.notes}
    assert [by_steps[s["position"]] for s in strikes] == [s.pitch for s in rig.sounds]
    latency = round(robot.striker.latency_ms * 1000)
    for fw, hub in zip(strikes, rig.sounds, strict=True):
        assert abs((fw["t_us"] + latency) - hub.t_us) <= 100  # firmware ticks every 50 us
    assert len([e for e in events if e["event"] in ("led", "clear")]) == len(rig.led_frames)
    assert events[-1]["event"] == "stats" and events[-1]["late"] == 0


def test_firmware_refuses_a_strike_before_arrival(firmware_cli):
    messages = [
        Home(),
        MoveAt(1_000_000, 16880, 500, 5000, seq=1, ch=0),
        StrikeAt(1_100_000, 20000, seq=2, ch=0),
    ]
    assert "NOT_ARRIVED" in run_firmware(firmware_cli, messages)


def test_firmware_and_model_refuse_a_move_while_the_solenoid_strikes(firmware_cli):
    robot = BOTTLES
    first, second = (b.steps for b in robot.notes[:2])
    messages = [Home(), MoveAt(500_000, first, 500, 5000, seq=1, ch=0),
                StrikeAt(1_000_000, 20000, seq=2, ch=0),
                MoveAt(1_010_000, second, 500, 5000, seq=3, ch=0)]  # fmt: skip
    assert "STRIKING" in run_firmware(firmware_cli, messages)
    rig = SimulatedRig(robot)
    for msg in messages:
        rig.send(msg, at_us=0)
    rig.run(until_us=2_000_000)
    assert rig.fault_codes == ["STRIKING"]
    assert [m.to_steps for m in rig.moves] == [first]  # the move to the second never began


def test_heartbeats_keep_the_watchdog_quiet(firmware_cli):
    """Why the gateway sends heartbeats: without them, long moves trip the watchdog. On a
    carriage at 150 mm/s, C5 to C6 takes longer than the watchdog's second (the move_at
    commands carry its limits, and the firmware moves as they say)."""
    crawling = bottles_on_a_carriage(150, 5000)
    leaps = [(1, 1, 0.5, "C5"), (1, 3, 0.5, "C6"), (2, 3, 0.5, "C5")]
    messages = hub_messages(playable(leaps, tempo=40, bottles=crawling), crawling)
    assert "WATCHDOG" in run_firmware(firmware_cli, messages, "500000", "0")
    assert "WATCHDOG" not in run_firmware(firmware_cli, messages, "500000", "250000")


def firmware_channels(cli) -> list:
    from duet.protocol import parse_message

    out = subprocess.run([str(cli), "--channels"], capture_output=True, text=True, check=True)
    return [parse_message(line) for line in out.stdout.splitlines()]


def test_firmware_and_simulator_describe_the_same_channels(firmware_cli):
    """The rig's channels (RIG_CHANNELS in firmware/src/rig.h) are the simulators'."""
    simulated = SimulatedDevice().greeting()[1:]
    assert [(c.ch, c.kind, c.count) for c in firmware_channels(firmware_cli)] == [
        (c.ch, c.kind, c.count) for c in simulated
    ]
    assert {c.kind: c.ch for c in simulated} == RIG_CHANNELS


def test_firmware_limits_match_the_profile(firmware_cli):
    """The firmware's compiled-in limits (duet_config.hpp) and the profile the Hub plans
    with (bottles-v1.yaml) describe the same rig."""
    from duet.conductor.link.limits import FIRMWARE_MAX_PULSE_US, DeviceLimits, mismatches

    limits = DeviceLimits.from_channel(firmware_channels(firmware_cli)[0])
    assert mismatches(limits, BOTTLES) == []
    assert limits.max_pulse_us == FIRMWARE_MAX_PULSE_US
    # the virtual xylophone asks for the fastest moves the firmware takes, on the same rig
    virtual = robot_profile(VIRTUAL_XYLOPHONE)
    config = (ROOT / "firmware/lib/duet_core/src/duet_config.hpp").read_text()
    fastest = {n: float(v) for n, v in re.findall(r"float (max_\w+) = ([\d.]+)f;", config)}
    assert mismatches(limits, virtual) == []
    assert virtual.kinematics.v_max_mm_s == fastest["max_speed_mm_s"]
    assert virtual.kinematics.a_max_mm_s2 == fastest["max_accel_mm_s2"]
    # A glockenspiel profile allows a higher duty limit than this firmware enforces.
    assert any("duty_limit" in m for m in mismatches(limits, robot_profile("glock-v1")))


def test_firmware_and_hub_agree_on_the_constants_the_hub_mirrors(firmware_cli):
    """Every firmware number the Hub keeps a copy of, checked rather than trusted."""
    from duet.conductor.link.gateway import HEARTBEAT_EVERY_S
    from duet.conductor.link.limits import (
        HOMING_ACCEL_STEPS_S2,
        HOMING_SPEED_STEPS_S,
        HOMING_TIMEOUT_US,
        MAX_LEDS,
        STRIKE_HISTORY,
        WHITE_KEY_MM,
    )
    from duet.orchestrator.planfile import MAX_LINES, MAX_PLAN_US, SLOTS
    from duet.protocol import MAX_MESSAGE_BYTES, PROTOCOL, TITLE_BYTES
    from duet.rig_sim.play import PLAY_LEAD_US, PLAY_LOOKAHEAD_US

    out = subprocess.run(
        [str(firmware_cli), "--constants"], capture_output=True, text=True, check=True
    ).stdout
    firmware = json.loads(out)
    assert firmware == {
        "protocol": PROTOCOL,
        "max_message": MAX_MESSAGE_BYTES,
        "max_title": TITLE_BYTES,
        "setlist_slots": SLOTS,
        "max_plan_lines": MAX_LINES,
        "max_plan_us": MAX_PLAN_US,
        "duty_slots": STRIKE_HISTORY,
        "watchdog_us": firmware["watchdog_us"],
        "homing_speed_steps_s": HOMING_SPEED_STEPS_S,
        "homing_accel_steps_s2": HOMING_ACCEL_STEPS_S2,
        "homing_timeout_us": HOMING_TIMEOUT_US,
        "play_lead_us": PLAY_LEAD_US,
        "play_lookahead_us": PLAY_LOOKAHEAD_US,
        "max_leds": MAX_LEDS,
        "white_key_mm": list(WHITE_KEY_MM),
    }
    # The Hub's heartbeats keep the watchdog quiet with room for three to be lost.
    assert firmware["watchdog_us"] >= HEARTBEAT_EVERY_S * 4 * 1_000_000


def test_firmware_and_hub_know_the_same_features(firmware_cli):
    from duet.conductor.link.features import KNOWN

    out = subprocess.run(
        [str(firmware_cli), "--features"], capture_output=True, text=True, check=True
    ).stdout
    assert tuple(out.split()) == KNOWN


def fault_codes(output: str) -> list[str]:
    codes = []
    for line in output.splitlines():
        event = json.loads(line)
        if event["event"] == "fault" and event["message"]["type"] == "fault":
            codes.append(event["message"]["code"])
    return codes


@pytest.mark.parametrize(
    "messages",
    [
        [MoveAt(1_000_000, 6400, 500, 5000, seq=1, ch=0)],  # no home
        [Home(), MoveAt(1_000_000, 99_999, 500, 5000, seq=1, ch=0)],  # beyond travel
        [
            Home(),
            MoveAt(1_000_000, 16880, 500, 5000, seq=1, ch=0),
            StrikeAt(1_100_000, 20000, seq=2, ch=0),
        ],
        [Home()] + [StrikeAt(1_000_000 + i * 10_000, 5000, seq=i + 1, ch=0) for i in range(1000)],
        [Home()] + [StrikeAt(1_000_000 + i * 100_000, 50_000, seq=i + 1, ch=0) for i in range(60)],
    ],
    ids=["not-homed", "soft-limit", "not-arrived", "short-pulse-duty", "long-pulse-duty"],
)
def test_firmware_and_simulator_refuse_the_same_things(messages, firmware_cli):
    rig = SimulatedRig(BOTTLES)
    for m in messages:
        rig.send(m)
    rig.run()
    firmware = fault_codes(run_firmware(firmware_cli, messages))
    hub = [c for c in rig.fault_codes if c != "OFF_BOTTLE"]  # this firmware has no distance sensor
    assert firmware == hub and firmware  # each stream breaks a rule


def test_the_setup_network_is_the_one_the_firmware_opens():
    """The pages' Wi-Fi help names the network a board opens, and when (SETUP_SSID and
    JOIN_TIMEOUT_MS in firmware/src/rig.h)."""
    rig = (ROOT / "firmware" / "src" / "rig.h").read_text()
    assert re.search(r'define DUET_SETUP_SSID "([^"]*)"', rig).group(1) == SETUP_SSID
    boards = (ROOT / "firmware" / "platformio.ini").read_text()
    assert re.findall(r'-DDUET_SETUP_SSID="([^"]*)"', boards) == [BOTTLES_SETUP_SSID]
    assert int(re.search(r"\bJOIN_TIMEOUT_MS = (\d+)", rig).group(1)) == JOIN_TIMEOUT_MS


@pytest.mark.parametrize(
    "piano",
    [
        {"strip_key": 48, "nudge_mm": 3.5, "leds": 120, "leds_per_m": 96, "white_key_mm": 20},
        # a 25-key keyboard, its strip's first LED at its right end (the board's top keys
        # are its own last: the Hub's must be too)
        {
            "low": 48,
            "high": 72,
            "strip_key": 48,
            "leds": 101,
            "leds_per_m": 332,
            "white_key_mm": 19.5,
            "reversed": True,
        },
    ],
)
def test_a_board_with_narrower_keys_and_the_hub_light_the_same_leds(device, piano):
    """A piano with narrower white keys set up on the native device's page: the Hub,
    reading its LED strip's channel as a practice does, lights each key with the LEDs the
    board gives it (POST /api/piano/keys)."""
    from duet.instruments.lights import led_span
    from duet.instruments.profile import KeyboardProfile, keyboard_profile
    from duet.orchestrator.performers import strip_over
    from duet.protocol import LED_STRIP, parse_message

    assert device.api("POST", "/api/piano", piano) == (200, {"ok": True, "restart": True})
    channels = device.api("GET", "/api/info")[1]["channels"]
    strip = parse_message(next(c for c in channels if c["kind"] == LED_STRIP))
    low, high = piano.get("low", 21), piano.get("high", 108)
    assert (strip.white_key_mm, strip.low, strip.high) == (piano["white_key_mm"], low, high)
    keyboard = KeyboardProfile(strip_over(keyboard_profile().instrument, strip))
    board = device.api("POST", "/api/piano/keys", "")[1]
    hub = [list(led_span(m, keyboard) or (0, 0)) for m in range(low, high + 1)]
    assert board["low"] == low and [k if k[1] else [0, 0] for k in board["keys"]] == hub
    assert sum(k[1] > 0 for k in board["keys"]) > 14  # most keys are under the strip
