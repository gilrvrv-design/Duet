"""Conformance: Orchestrator Lite is a strict subset of Orchestrator Full
(docs/design/components.md, "Lite and Full").

Lite's limits: a MIDI file, two parts (a bot on the rig's built-in carriage instrument, a
pianist on its built-in keyboard), the rig's channels. Within them Lite (duet_plan.cpp,
on the rig, no server) makes the same plan as Full (read_midi, then repair_bots and
plan_file), command by command, to the last bit of every float, and refuses what Full
refuses. A pianist's key off the keyboard is beyond them: Full fits it onto the keys,
Lite refuses it."""

import json
import random
import subprocess
import sys

import pytest
from test_midi_reader import CASES, meta, midi, notes, signature, tempo

from duet.instruments.profile import keyboard_profile, robot_profile
from duet.music.song import Duo
from duet.orchestrator.feasibility import robot_strikes, strike_gaps
from duet.orchestrator.performers import in_use, repair_bots
from duet.orchestrator.planfile import MAX_LINES, RIG, PlanError, plan_file
from duet.songwriter.midi_io import read_midi
from helpers import ROOT
from pinned import pinned
from test_repair import timing_fixed

FIRMWARE = ROOT / "firmware"
REPAIR_FAILED = "repair left violations"  # the Hub's AssertionError: a bug either side


def device(cli, data: bytes, tmp_path, instrument: str) -> list[dict] | dict:
    path = tmp_path / "upload.mid"
    path.write_bytes(data)
    out = subprocess.run(
        [str(cli), "--plan", str(path), instrument], capture_output=True, text=True
    )
    lines = [json.loads(line) for line in out.stdout.splitlines()]
    if out.returncode:
        (refusal,) = lines
        if refusal["error"].startswith(REPAIR_FAILED):  # the device says which violation
            return {"error": REPAIR_FAILED}
        return refusal
    return lines


def repaired(data: bytes, instrument: str):
    score = read_midi(data, duo=Duo(bot_instrument=instrument))[0]
    robot, keyboard = robot_profile(instrument), keyboard_profile()
    return repair_bots(score, in_use(robot, keyboard)), robot, keyboard


def hub(data: bytes, instrument: str) -> list[dict] | dict:
    """What `duet plan` and the server make of the file for the rig."""
    try:
        result, robot, keyboard = repaired(data, instrument)
        song = plan_file(result.song, robot, keyboard, RIG)
    except AssertionError as exc:
        assert str(exc).startswith(REPAIR_FAILED)
        return {"error": REPAIR_FAILED}
    except PlanError as exc:
        return {"error": str(exc)}
    return [json.loads(m.to_json()) for m in song.commands]


def track(name: str, *spec, channel=0):
    return [meta(0, "track_name", name=name), *notes(*spec, channel=channel)]


def run(start: int, step: int, pitches, length: int | None = None, vel: int = 90):
    """Notes every ``step`` ticks from ``start``, each ``length`` long (default: legato)."""
    length = length or step
    return [(start + i * step, start + i * step + length, p, vel) for i, p in enumerate(pitches)]


SCALE = [72, 74, 76, 77, 79, 81, 83, 84]  # the bottles, low to high
LEAPS = [72, 84] * 12  # end to end of the carriage
ACCOMPANIMENT = track("pianist", *run(0, 480, [48, 52, 55, 60] * 4))


def random_duet(seed: int) -> bytes:
    """A bot part that is often too fast, too wide or too dense, over a playable piano."""
    rng = random.Random(seed)
    beats, unit = rng.choice([(2, 2), (3, 4), (4, 4), (6, 8), (7, 8)])
    step = rng.choice([30, 60, 120, 240])
    bot, start = [], 0
    for _ in range(rng.randint(5, 80)):
        start += rng.choice([0, step, step, 2 * step, 3 * step])
        bot.append(
            (start, start + rng.randrange(1, 4 * step), rng.randint(55, 100), rng.randint(1, 127))
        )
    human = [
        (rng.randrange(0, start + 1), 0, rng.randint(21, 108), 60)
        for _ in range(rng.randint(0, 40))
    ]
    human = [(s, s + rng.randrange(1, 960), p, v) for s, _, p, v in human]
    return midi(
        [signature(beats, unit), tempo(rng.uniform(40, 220))],
        track("robot", *bot),
        track("pianist", *human, channel=1),
        ticks_per_beat=rng.choice([96, 480, 1000]),
    )


# The device plans on the shipped carriage (its instrument table is compiled in from the
# profile), so the cases that claim a repair (a shift, a tempo retry) are built on its
# limits, with notes much closer together than it can move them, so small changes to the
# limits leave the claims standing; test_the_cases_cover_what_they_claim says if not.
LITE_CASES = {
    # At 30 bpm, 1875 beats is over an hour: the player could not store the last line.
    "over-an-hour": midi(
        [tempo(30)], track("robot", (0, 480, 72, 80), (900_000, 900_480, 74, 80)), ACCOMPANIMENT
    ),
    "playable-scale": midi([tempo(90)], track("robot", *run(0, 480, SCALE)), ACCOMPANIMENT),
    "out-of-range-bot-notes": midi(
        [tempo(80)],
        track("robot", *run(0, 480, [40, 61, 66, 71, 90, 100, 127, 0])),  # folds both ways
        ACCOMPANIMENT,
    ),
    "bot-chords": midi(
        [tempo(70)],
        track("robot", *[(t, t + 480, p, 80) for t in (0, 960, 1920) for p in (72, 76, 79)]),
        ACCOMPANIMENT,
    ),
    # Pairs of neighbouring bottles an eighth of a beat apart: each second note moves later.
    "near-pairs-shift": midi(
        [tempo(120)],
        track(
            "robot",
            *[
                (t, t + 60, p, 80)
                for i, t in enumerate(range(0, 6720, 960))
                for t, p in ((t, SCALE[i % 7]), (t + 60, SCALE[i % 7 + 1]))
            ],
        ),
        ACCOMPANIMENT,
    ),
    "faster-leaps-drop": midi([tempo(150)], track("robot", *run(0, 20, LEAPS)), ACCOMPANIMENT),
    # Too many drops, so the Hub tries a slower tempo: here it plays the scale at 69 bpm.
    "tempo-retry": midi(
        [tempo(120)], track("robot", *run(0, 60, SCALE + SCALE[-2::-1])), ACCOMPANIMENT
    ),
    "tempo-retry-to-the-slowest": midi(
        [tempo(300)], track("robot", *run(0, 40, [72, 84, 76, 83] * 10)), ACCOMPANIMENT
    ),
    # Even 40 bpm drops as many: the tempo stays.
    "tempo-retry-no-better": midi(
        [tempo(200)], track("robot", *run(0, 15, LEAPS * 2)), ACCOMPANIMENT
    ),
    "duty-limit": midi(
        [tempo(120)], track("robot", *run(0, 120, [79] * 160, length=60, vel=127)), ACCOMPANIMENT
    ),
    "keyboard-edges": midi(
        [tempo(100)],
        track("robot", *run(0, 480, SCALE)),
        track(
            "pianist",
            (0, 480, 21, 70),
            (480, 960, 22, 70),
            (960, 1440, 107, 70),
            (1440, 1920, 108, 70),
            (1440, 1920, 21, 70),
            channel=1,
        ),
    ),
    "key-below-the-keyboard": midi(
        [tempo(100)], track("robot", *run(0, 480, SCALE)), track("pianist", (480, 960, 20, 70))
    ),
    "key-above-the-keyboard": midi(
        [tempo(100)],
        track("robot", *run(0, 480, SCALE)),
        track("pianist", (960, 1200, 109, 70), (480, 960, 127, 70)),  # the first in time counts
    ),
    # A gap that is the travel time give or take float noise: repair and check must agree
    # it is enough (they once disagreed, and repair failed). C6 to C5 reaches top speed,
    # so its time is a round number of seconds, as is the gap.
    "gap-a-hair-short": midi(
        [tempo(120)], track("robot", (0, 406, 84, 80), (406, 900, 72, 80)), ticks_per_beat=1000
    ),
    "only-the-pianist": midi(track("pianist", *run(0, 240, [60, 64, 67, 72]))),
    "only-the-bot": midi(track("robot", *run(0, 240, SCALE))),
    "too-many-commands": midi(
        [tempo(200)], track("pianist", *run(0, 120, [60 + i % 24 for i in range(1001)]))
    ),
    "six-eight-count-in": midi(
        [signature(6, 8), tempo(66)], track("robot", *run(0, 240, SCALE)), ACCOMPANIMENT
    ),
    **{f"random-duet-{seed}": random_duet(seed) for seed in range(60)},
}
ALL = {**CASES, **LITE_CASES}
# Beyond Lite's limits: a pianist's key off the keyboard, which Full fits onto it
# (fitted_to_keys) and Lite refuses, naming the first in time.
OFF_THE_KEYS = {
    "key-below-the-keyboard": "key 20 is not on the keyboard",
    "key-above-the-keyboard": "key 127 is not on the keyboard",
}
WITHIN_LITE = {name: data for name, data in ALL.items() if name not in OFF_THE_KEYS}


@pytest.mark.parametrize("data", WITHIN_LITE.values(), ids=WITHIN_LITE.keys())
def test_device_and_hub_plan_the_same_song(data, firmware_cli, tmp_path):
    assert device(firmware_cli, data, tmp_path, "bottles-v1") == hub(data, "bottles-v1")


@pytest.mark.parametrize("name", OFF_THE_KEYS)
def test_a_key_off_the_keyboard_is_fitted_by_the_hub_and_refused_by_lite(
    name, firmware_cli, tmp_path
):
    assert device(firmware_cli, ALL[name], tmp_path, "bottles-v1") == {"error": OFF_THE_KEYS[name]}
    lights = [c for c in hub(ALL[name], "bottles-v1") if c["type"] == "led_frame_at"]
    assert lights  # the pianist's note, on the keys


@pytest.mark.parametrize(
    "name", ["example", "near-pairs-shift", "tempo-retry", "duty-limit", "random-duet-3"]
)
def test_the_same_on_another_carriage_instrument(name, firmware_cli, tmp_path):
    data = ALL[name]
    assert device(firmware_cli, data, tmp_path, "glock-v1") == hub(data, "glock-v1")


def changes(name: str) -> set[str]:
    return {c.kind for c in repaired(ALL[name], "bottles-v1")[0].changes}


def test_the_cases_cover_what_they_claim():
    assert changes("playable-scale") == set()
    assert "fold" in changes("out-of-range-bot-notes")
    assert changes("bot-chords") == {"drop"}
    assert changes("near-pairs-shift") == {"shift"}
    assert changes("faster-leaps-drop") == {"drop", "shift"}
    assert "tempo" in changes("tempo-retry")
    assert repaired(ALL["tempo-retry"], "bottles-v1")[0].song.meta.tempo_bpm == 69
    slowest = repaired(ALL["tempo-retry-to-the-slowest"], "bottles-v1")[0].song.meta.tempo_bpm
    assert slowest == 40.0
    no_better = repaired(ALL["tempo-retry-no-better"], "bottles-v1")[0]
    assert no_better.count("drop") > 0.2 * 48 and no_better.count("tempo") == 0
    duty = repaired(ALL["duty-limit"], "bottles-v1")[0].changes
    assert duty and all(c.detail.endswith("duty cycle") for c in duty)
    edges = hub(ALL["keyboard-edges"], "bottles-v1")
    firsts = {(c["first"], c["count"]) for c in edges if c["type"] == "led_frame_at"}
    assert {(0, 3), (173, 3)} <= firsts  # A0 and C8: the strip's 176 LEDs end at 175
    bottles = robot_profile("bottles-v1")
    strikes, _ = robot_strikes(read_midi(ALL["gap-a-hair-short"])[0], bottles, part="robot")
    (hair,) = strike_gaps(strikes, bottles)
    assert hair.gap_s < hair.needed_s and hair.gap_s == pytest.approx(hair.needed_s, abs=1e-15)
    assert [c["type"] for c in hub(ALL["gap-a-hair-short"], "bottles-v1")].count("strike_at") == 2
    assert f"at most {MAX_LINES}" in hub(ALL["too-many-commands"], "bottles-v1")["error"]
    kinds = [changes(f"random-duet-{seed}") for seed in range(60)]
    assert all(any(k in c for c in kinds) for k in ("fold", "shift", "drop", "tempo"))


def test_the_firmware_has_the_instruments_the_hub_has(tmp_path):
    """The planner's instrument data is generated from the Hub's instrument files and
    committed; it must not fall behind them (make -C firmware instruments)."""
    fresh = tmp_path / "duet_instrument_data.hpp"
    subprocess.run(
        [sys.executable, str(FIRMWARE / "tools" / "embed_instruments.py"),
         str(ROOT / "src" / "duet" / "instruments" / "profiles"), str(fresh)],
        check=True,
    )  # fmt: skip
    committed = FIRMWARE / "lib" / "duet_core" / "src" / "duet_instrument_data.hpp"
    assert committed.read_text() == fresh.read_text(), "run: make -C firmware instruments"


# The cases the fixed timing is pinned on: every one written for a reason, and a spread
# of the random duets.
PINNED_CASES = [name for name in ALL if not name.startswith("random-duet-")]
PINNED_CASES += [f"random-duet-{seed}" for seed in range(0, 60, 6)]


def test_the_hub_s_fixed_timing_is_as_pinned():
    """The Hub's _fix_timing, as the rig plans it (both carriages): the device must
    agree with it (above), and it with what it gave before."""
    fixed = {}
    for name in PINNED_CASES:
        for instrument in ("bottles-v1", "glock-v1"):
            score = read_midi(ALL[name], duo=Duo(bot_instrument=instrument))[0]
            fixed[f"{name}, {instrument}"] = timing_fixed(score, robot_profile(instrument), "robot")
    now, then = pinned("fixed-timing-midi", fixed)
    assert now == then
