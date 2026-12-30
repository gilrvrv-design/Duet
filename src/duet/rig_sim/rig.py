"""A simulated rig (spec §9.1 digital twin): runs device messages against the physics.

It does not trust the plan. It enforces the same safety rules as the firmware
(``firmware/lib/duet_core``) and reports the same fault codes, so the conformance test can
compare the two on bad command streams as well as good ones. It also knows where the
bottles are, which the firmware does not, so it can tell a strike that misses a bottle.

Time passes as messages arrive: a timed message waits in the queue for its time, and an
untimed one (home, e-stop) takes effect when it arrives, by the rig's clock, after what
was due before it. ``run()`` then plays what is left. It does not model the watchdog.

The carriage has a home sensor at the motor end, as the firmware expects: homing drives
the carriage toward it at the firmware's homing speed and acceleration and stops when it
triggers. A sensor that never triggers ends in HOMING_TIMEOUT, as on the rig.
"""

from __future__ import annotations

import math
from collections import deque
from dataclasses import dataclass, field
from typing import Protocol

import numpy as np

from duet.clock import Clock
from duet.conductor.link.gateway import DeviceFault
from duet.conductor.link.limits import (
    HOMING_ACCEL_STEPS_S2,
    HOMING_SPEED_STEPS_S,
    HOMING_TIMEOUT_US,
    STRIKE_HISTORY,
    DeviceLimits,
)
from duet.conductor.perform import VirtualClock
from duet.instruments.kinematics import move_time_s
from duet.instruments.lights import OFF, StripLights, led_count
from duet.instruments.profile import KeyboardProfile, RobotProfile, keyboard_profile
from duet.orchestrator.timelines import HOME_STEPS
from duet.protocol import (
    CHANNEL_KIND,
    RIG_CHANNELS,
    Estop,
    Home,
    LedFrameAt,
    LightAt,
    Message,
    MoveAt,
    NoteAt,
    StrikeAt,
)


@dataclass(frozen=True)
class Sound:
    t_us: int
    pitch: int


def trapezoid(distance: float, v_max: float, a_max: float, t):
    """A rest-to-rest move of ``distance`` (any unit, the speeds in the same): how far it
    has gone and how fast it goes at times ``t`` (s, an array) from its start. Up at
    ``a_max``, along at ``v_max`` if it gets there, then down: the profile the planner
    times moves with (instruments.kinematics)."""
    t = np.asarray(t, dtype=float)
    peak = min(v_max, math.sqrt(distance * a_max))
    ramp = peak / a_max
    total = 2 * ramp + max(0.0, distance - peak * ramp) / peak
    t = np.clip(t, 0.0, total)
    speed = np.minimum.reduce([a_max * t, np.full_like(t, peak), a_max * (total - t)])
    up = 0.5 * a_max * np.minimum(t, ramp) ** 2
    along = peak * np.clip(t - ramp, 0.0, total - 2 * ramp)
    down = np.clip(t - (total - ramp), 0.0, ramp)
    gone = up + along + peak * down - 0.5 * a_max * down**2
    return np.minimum(gone, distance), speed


@dataclass(frozen=True)
class Move:
    """The carriage travelling from one position to another."""

    start_us: int
    end_us: int  # travel only: the settle time after it is silent
    from_steps: int
    to_steps: int

    def motion(self, t_us, kin) -> tuple[np.ndarray, np.ndarray]:
        """Where the carriage is (steps) and how fast it goes (steps/s) at times ``t_us``
        (an array) during the move, on the profile's ``kin``ematics."""
        distance = abs(self.to_steps - self.from_steps) / kin.steps_per_mm
        t = (np.asarray(t_us, dtype=float) - self.start_us) / 1e6
        gone, speed = trapezoid(distance, kin.v_max_mm_s, kin.a_max_mm_s2, t)
        sign = 1 if self.to_steps >= self.from_steps else -1
        return self.from_steps + sign * gone * kin.steps_per_mm, speed * kin.steps_per_mm


@dataclass(frozen=True)
class Homing:
    """The carriage driving toward the home sensor, from ``from_steps``."""

    start_us: int
    end_us: int  # the sensor triggered, or the firmware gave up (HOMING_TIMEOUT)
    from_steps: int
    found: bool

    @property
    def reached_end_us(self) -> int:
        """When the carriage reached the motor end (where the sensor is, working or not)."""
        return self.start_us + homing_travel_us(self.from_steps)

    def motion(self, t_us) -> tuple[np.ndarray, np.ndarray]:
        """Where the carriage is (steps) and how fast it goes (steps/s) at times ``t_us``:
        up to homing speed, then along it, until it reaches the motor end."""
        t = np.clip((np.asarray(t_us, dtype=float) - self.start_us) / 1e6, 0.0, None)
        v, a = HOMING_SPEED_STEPS_S, HOMING_ACCEL_STEPS_S2
        ramp = v / a
        gone = np.where(t < ramp, 0.5 * a * t**2, 0.5 * a * ramp**2 + v * (t - ramp))
        speed = np.where(gone < self.from_steps, np.minimum(a * t, v), 0.0)
        return np.maximum(self.from_steps - gone, HOME_STEPS), speed


def homing_travel_us(steps: int) -> int:
    """Time to drive ``steps`` toward home from rest: up to homing speed, then along it,
    stopping at once when the sensor triggers (the firmware does not slow down)."""
    v, a = HOMING_SPEED_STEPS_S, HOMING_ACCEL_STEPS_S2
    ramp_steps = v * v / (2 * a)
    if steps <= ramp_steps:
        return round(math.sqrt(2 * steps / a) * 1_000_000)
    return round((v / a + (steps - ramp_steps) / v) * 1_000_000)


@dataclass(frozen=True)
class Strike:
    """The solenoid firing; its bottle sounds ``latency_ms`` later (a ``Sound``)."""

    t_us: int
    pulse_us: int


@dataclass(frozen=True)
class LedFrame:
    t_us: int
    first: int
    count: int
    rgb: tuple[int, int, int]


@dataclass(frozen=True)
class SimFault:
    t_us: int
    code: str  # the firmware's fault codes (OFF_BOTTLE: as with a distance sensor); WHILE_HOMING
    detail: str

    def __str__(self) -> str:
        return f"t={self.t_us}: {self.code}: {self.detail}"


class RigRecords(Protocol):
    """What a rig did in a performance, as the view and the sound need it: kept by the
    simulated rig, or read back from the firmware core (``rig_sim.firmware``)."""

    profile: RobotProfile
    wire: list[tuple[int, Message]]
    strikes: list[Strike]
    sounds: list[Sound]
    led_frames: list[LedFrame]
    notes: list[NoteAt]
    faults: list[SimFault]
    homings: list[Homing]
    moves: list[Move]

    @property
    def struck(self) -> list[tuple[Strike, Sound | None]]: ...

    def carriage_at(self, t_us) -> np.ndarray: ...


@dataclass
class SimulatedRig:
    """The rig: a carriage-striker on channel 0, an LED strip on 1 and MIDI out on 2, like
    RIG_CHANNELS in firmware/src/rig.h (the conformance test keeps them the same).

    ``clock`` is the rig's: share the conductor's, so that homing takes its time in the
    performance. ``position`` is where the carriage stands before it is first homed."""

    profile: RobotProfile
    limits: DeviceLimits | None = None  # default: what the profile says
    clock: Clock = field(default_factory=VirtualClock)
    home_sensor: bool = True  # False: it never triggers
    # under its LED strip; by default as the native board's piano setup (rig.h's PIANO)
    keyboard: KeyboardProfile = field(default_factory=keyboard_profile)
    homing_timeout_us: int = HOMING_TIMEOUT_US  # the firmware's Config, settable as there
    sounds: list[Sound] = field(default_factory=list)
    moves: list[Move] = field(default_factory=list)
    strikes: list[Strike] = field(default_factory=list)
    led_frames: list[LedFrame] = field(default_factory=list)
    notes: list[NoteAt] = field(default_factory=list)  # MIDI out, on and off
    faults: list[SimFault] = field(default_factory=list)
    homings: list[Homing] = field(default_factory=list)
    received: list[tuple[int, Message]] = field(default_factory=list)  # (due, message)
    wire: list[tuple[int, Message]] = field(default_factory=list)  # (arrived, message)
    position: int = HOME_STEPS
    target: int = HOME_STEPS
    arrives_us: int = 0
    homed: bool = False
    stopped: bool = False
    _strikes: deque = field(default_factory=lambda: deque(maxlen=STRIKE_HISTORY))

    def __post_init__(self) -> None:
        self.limits = self.limits or DeviceLimits.from_profile(self.profile)
        self._lights = StripLights(self.keyboard)

    @property
    def leds(self) -> int:
        """On its strip."""
        return led_count(self.keyboard)

    @property
    def fault_codes(self) -> list[str]:
        return [f.code for f in self.faults]

    @property
    def struck(self) -> list[tuple[Strike, Sound]]:
        """Each strike, and the sound it made (a strike away from a bottle is refused)."""
        return list(zip(self.strikes, self.sounds, strict=True))

    @property
    def channels(self) -> dict[str, int]:
        return dict(RIG_CHANNELS)

    def send(self, msg: Message, at_us: int | None = None) -> None:
        """A message arriving now (``at_us``, else the rig's clock)."""
        now = self.clock.now_us() if at_us is None else at_us
        self.wire.append((now, msg))
        kind = CHANNEL_KIND.get(type(msg))
        if kind is not None and msg.ch != RIG_CHANNELS[kind]:
            # The firmware refuses it ("no such channel"): a Hub bug, so say so loudly.
            raise ValueError(
                f"{msg.type} for channel {msg.ch}; this rig's {kind} is {RIG_CHANNELS[kind]}"
            )
        if isinstance(msg, LedFrameAt) and not 0 <= msg.first <= self.leds - msg.count:
            # The firmware refuses it ("LEDs outside the strip"): a Hub bug too.
            raise ValueError(f"LEDs {msg.first}+{msg.count}; this rig's strip has {self.leds}")
        if isinstance(msg, LightAt) and msg.key and not self.keyboard.contains(msg.key):
            raise ValueError(f"key {msg.key} is not on this rig's piano")  # refused as well
        if kind is not None:  # timed: it waits in the queue for its time
            self.received.append((msg.t_us, msg))
            return
        self.run(until_us=now)
        if isinstance(msg, Home | Estop):  # as the firmware's player: the Hub takes over,
            self.received = []  # so what is queued is dropped and the strip goes dark
            self._lights.all_out()
            self.led_frames.append(LedFrame(now, 0, self.leds, OFF))
        self._execute(now, msg)

    def run(self, until_us: int | None = None) -> None:
        """Execute what was due before ``until_us`` (everything, by default), in time
        order: the device's command queue."""
        due, later = [], []
        for r in self.received:
            (due if until_us is None or r[0] < until_us else later).append(r)
        self.received = later
        for t_us, msg in sorted(due, key=lambda r: (r[0], r[1].seq)):
            self._execute(t_us, msg)

    def carriage_at(self, t_us) -> np.ndarray:
        """Where the carriage was (steps) at times ``t_us`` (an array), from what it did
        (after ``run()``): each homing and move, on the same motion the audio is made
        from, and at rest in between."""
        t_us = np.asarray(t_us, dtype=float)
        trips = sorted([*self.homings, *self.moves], key=lambda trip: trip.start_us)
        kin = self.profile.kinematics
        steps = np.full(t_us.shape, float(trips[0].from_steps if trips else self.position))
        for trip in trips:
            on = t_us >= trip.start_us
            at = trip.motion(t_us[on]) if isinstance(trip, Homing) else trip.motion(t_us[on], kin)
            steps[on] = at[0]
        return steps

    def strip_at(self, t_us: int, leds: int) -> list[tuple[int, int, int]]:
        """What the strip of ``leds`` LEDs showed at ``t_us``: every frame due by then,
        in the order they were shown."""
        strip = [(0, 0, 0)] * leds
        for f in (f for f in self.led_frames if f.t_us <= t_us):
            strip[f.first : f.first + f.count] = [f.rgb] * min(f.count, leds - f.first)
        return strip

    def wait_ready(self, timeout_s: float) -> None:
        """Wait, on the rig's clock, until the last homing has ended; raise as the gateway
        does if it failed or takes longer than ``timeout_s``."""
        homing = self.homings[-1]
        deadline = homing.start_us + round(timeout_s * 1_000_000)
        self.clock.sleep_until(min(homing.end_us, deadline))
        if not homing.found and homing.end_us <= deadline:
            raise DeviceFault("HOMING_TIMEOUT: home sensor never triggered")
        if homing.end_us > deadline:
            raise TimeoutError("device did not report homed")

    def _fault(self, t_us: int, code: str, detail: str) -> None:
        self.faults.append(SimFault(t_us, code, detail))

    def _execute(self, t_us: int, msg: Message) -> None:
        if isinstance(msg, Estop):
            self.stopped = True  # latched, like the firmware
            return
        if self.stopped:
            return
        if isinstance(msg, Home):
            self.home(t_us)
        elif isinstance(msg, MoveAt | StrikeAt) and t_us < self.arrives_us and self._homing():
            # The firmware runs it late, once homed; here that is a Hub bug to report.
            self._fault(t_us, "WHILE_HOMING", f"{msg.type} due while the carriage was homing")
        elif isinstance(msg, MoveAt):
            self._move(msg)
        elif isinstance(msg, StrikeAt):
            self._strike(msg)
        elif isinstance(msg, LightAt):
            if frame := self._lights.frame(msg):
                self._show(frame)
        elif isinstance(msg, LedFrameAt):
            self._show(msg)
        elif isinstance(msg, NoteAt):  # no carriage, no homing needed
            self.notes.append(msg)

    def _show(self, msg: LedFrameAt) -> None:
        self.led_frames.append(LedFrame(msg.t_us, msg.first, msg.count, msg.rgb))

    def home(self, t_us: int) -> None:
        """Start homing at ``t_us``: on the Hub's home message, or when the rig starts a
        song from its memory (its play button)."""
        travel = homing_travel_us(self.position - HOME_STEPS)
        found = self.home_sensor and travel <= self.homing_timeout_us
        end = t_us + (travel if found else self.homing_timeout_us)
        self.homings.append(Homing(t_us, end, self.position, found))
        self.position = HOME_STEPS  # at the motor end, with the sensor or without it
        self.arrives_us = end
        self.homed = found
        if not found:
            self._fault(end, "HOMING_TIMEOUT", "home sensor never triggered")

    def _homing(self) -> bool:
        return bool(self.homings) and self.arrives_us == self.homings[-1].end_us

    def _move(self, msg: MoveAt) -> None:
        if not self.homed:
            return self._fault(msg.t_us, "NOT_HOMED", "move before homing")
        if not 0 <= msg.target_steps <= self.limits.travel_steps:
            return self._fault(msg.t_us, "SOFT_LIMIT", "target outside travel")
        if self.strikes and msg.t_us < self.strikes[-1].t_us + self.strikes[-1].pulse_us:
            return self._fault(msg.t_us, "STRIKING", "move while the solenoid strikes")
        if msg.t_us < self.arrives_us:
            self._fault(msg.t_us, "MOVE_OVERLAP", "move started before the last one ended")
        kin = self.profile.kinematics
        travel = move_time_s(self.position, msg.target_steps, kin)
        if travel:
            end = msg.t_us + round((travel - kin.settle_ms / 1000) * 1_000_000)
            self.moves.append(Move(msg.t_us, end, self.position, msg.target_steps))
        self.position = msg.target_steps
        self.arrives_us = msg.t_us + round(travel * 1_000_000)

    def _strike(self, msg: StrikeAt) -> None:
        if not self.homed:
            return self._fault(msg.t_us, "NOT_HOMED", "strike before homing")
        if msg.t_us < self.arrives_us:
            return self._fault(msg.t_us, "NOT_ARRIVED", "strike before the carriage arrived")
        pulse = min(msg.pulse_us, self.limits.max_pulse_us)
        if pulse <= 0:
            return None
        if not self._duty_allows(msg.t_us, pulse):
            return self._fault(msg.t_us, "DUTY_CYCLE", "solenoid duty limit reached")
        bottle = next((b for b in self.profile.notes if b.steps == self.position), None)
        if bottle is None:
            return self._fault(msg.t_us, "OFF_BOTTLE", "strike away from any bottle")
        self.strikes.append(Strike(msg.t_us, pulse))
        latency = round(self.profile.striker.latency_ms * 1000)
        self.sounds.append(Sound(msg.t_us + latency, bottle.midi))
        return None

    def _duty_allows(self, t_us: int, pulse_us: int) -> bool:
        """Same rule as CarriageStriker::duty_allows: on-time within the window, and refuse
        once the strike history is full of strikes still inside the window."""
        window = self.limits.duty_window_us
        if len(self._strikes) == STRIKE_HISTORY and t_us - self._strikes[0][0] < window:
            return False
        on = pulse_us + sum(p for t, p in self._strikes if t_us - t < window)
        if on > self.limits.duty_limit * window:
            return False
        self._strikes.append((t_us, pulse_us))
        return True
