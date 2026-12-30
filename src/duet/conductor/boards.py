"""The boards a performance plays on, once connected: the rig and, for a piano with its own
LED strip, that board; lighting keys on them, parking the carriage, and silence."""

from __future__ import annotations

import contextlib
from collections.abc import Iterable
from contextlib import ExitStack
from dataclasses import dataclass

from duet.clock import Clock
from duet.conductor.link.gateway import DeviceFault, DeviceGateway, DeviceMismatch
from duet.conductor.link.limits import as_it_says
from duet.conductor.perform import LOOKAHEAD_US, Routes, lights_apart, one_rig, send_to
from duet.conductor.watcher import Watcher
from duet.instruments.kinematics import move_time_s
from duet.instruments.lights import led_count
from duet.instruments.profile import RobotProfile, keyboard_profile
from duet.music.pitch import midi_to_name
from duet.music.song import Song
from duet.orchestrator.performers import Instruments, people, piano_under
from duet.orchestrator.timelines import HOME_STEPS
from duet.protocol import Light, LightAt, MoveAt


@dataclass(frozen=True)
class BoardLinks:
    """The boards to connect: the rig's link, its carriage instrument, and the link of the
    piano's own board that lights the keys (None: the rig lights them)."""

    rig: str
    robot: RobotProfile
    lights: str | None = None
    measured: bool = False  # robot's numbers were measured: they stand whatever the rig says

    def connected(self, devices: ExitStack, watcher: Watcher) -> Boards:
        """The boards, connected until ``devices`` closes; ``watcher`` is told of each as
        it connects."""
        rig = devices.enter_context(DeviceGateway(self.rig, profile=self.robot))
        watcher.connected(rig)
        if not self.lights:
            return Boards(rig)
        lights = devices.enter_context(DeviceGateway(self.lights))  # its carriage unused
        watcher.connected(lights)
        return Boards(rig, lights)

    def check_fitted(self, rig: DeviceGateway) -> None:
        """Refuses to play a song fitted to other numbers than ``rig``, connected, gives for
        its carriage."""
        if not self.measured and as_it_says(self.robot, rig.carriage) != self.robot:
            raise DeviceMismatch(
                "the rig's carriage has other numbers than the song was fitted to: start again, "
                "and it is fitted to them"
            )


@dataclass(frozen=True)
class Boards:
    """The boards a practice plays on: the rig, and the piano's own board that lights the
    keys (None: the rig lights them)."""

    rig: DeviceGateway
    lights: DeviceGateway | None = None

    @property
    def all(self) -> list[DeviceGateway]:
        """Every board, the rig first."""
        return [self.rig] if self.lights is None else [self.rig, self.lights]

    @property
    def lighting(self) -> DeviceGateway:
        """The board whose strip lights the keys."""
        return self.rig if self.lights is None else self.lights

    def routes(self, score: Song, instruments: Instruments) -> Routes:
        """Which board plays each part of ``score``."""
        if self.lights is None:
            return one_rig(score, self.all)
        return lights_apart(score, self.rig, self.lights, instruments)

    def check_lights(self, score: Song, instruments: Instruments) -> None:
        """Refuse a strip shorter than the profile's, on a board that takes only LED frames
        and does not say how its strip is set up: which keys it lights cannot be told."""
        strip, needed = self.lighting.strip, led_count(keyboard_profile())
        if not people(score, instruments) or strip is None or strip.lights or strip.says_setup:
            return
        if strip.count < needed:
            raise DeviceMismatch(
                f"device {self.lighting.hello.device_id}: the lights need {needed} LEDs; its "
                f"strip has {strip.count}, and it does not say how it is set up"
            )

    @property
    def listening(self) -> DeviceGateway:
        """The board whose microphone hears the pianist: the piano's, else the rig's."""
        for gateway in reversed(self.all):
            if gateway.mic_rate:
                return gateway
        names = ", ".join(g.hello.device_id for g in self.all)
        raise DeviceMismatch(f"no microphone wired to hear the pianist on {names}")

    def silence(self) -> None:
        """Each board clears what it has queued and goes quiet, its lights off; one that has
        failed already must not keep the others playing."""
        for gateway in self.all:
            with contextlib.suppress(DeviceFault, TimeoutError, ConnectionError):
                gateway.stop()


def park(rig: DeviceGateway, robot: RobotProfile, clock: Clock, at_steps: int) -> None:
    """Drive the carriage home at full speed once the song is over: the next practice's
    homing, which creeps toward the sensor, then starts beside it, not across the rail.
    Connected until it is there: a rig its Hub has left stops a moving carriage."""
    kin = robot.kinematics
    start = clock.now_us() + LOOKAHEAD_US
    send_to(rig, MoveAt(start, HOME_STEPS, kin.v_max_mm_s, kin.a_max_mm_s2))
    rig.wait_acked()
    clock.sleep_until(start + round(move_time_s(at_steps, HOME_STEPS, kin) * 1_000_000))


def light_key(board: DeviceGateway, pitch: int, clock: Clock) -> None:
    """Light the key ``pitch`` on ``board``'s strip, as a key to play now is lit; a key
    the strip does not reach, or a board with no strip, stays dark. Its piano is as the
    board is set up; a key off it is refused."""
    keys = keys_on(board, (pitch,))
    if keys:  # else nothing is sent
        show_keys(board, keys, (), clock)


def keys_on(board: DeviceGateway, pitches: Iterable[int]) -> tuple[int, ...]:
    """The keys ``pitches``, to light on ``board``'s strip (none for a board with no
    strip). Its piano is as the board is set up; a key off it is refused."""
    piano = piano_under(board.strip, keyboard_profile())
    for pitch in pitches:
        if not piano.contains(pitch):
            keys = f"{midi_to_name(piano.low)}-{midi_to_name(piano.high)}"
            raise DeviceMismatch(f"{midi_to_name(pitch)} is not on the piano's keys ({keys})")
    return () if board.strip is None else tuple(pitches)


def show_keys(
    board: DeviceGateway, lit: tuple[int, ...], dark: tuple[int, ...], clock: Clock
) -> int:
    """Light the keys ``lit`` as keys to play now and put out ``dark``, at one moment: when
    it shows, on the Hub's clock (now, if nothing is sent)."""
    if not lit and not dark:
        return clock.now_us()
    t_us = clock.now_us() + LOOKAHEAD_US
    for on, keys in ((False, dark), (True, lit)):
        for key in keys:
            send_to(board, LightAt(t_us, Light.PLAY, on, key))
    board.wait_acked()
    return t_us
