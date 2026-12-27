"""The microphone that hears the pianist: whose it is, and where the notes are found in its
sound (duet.listener.rig_ears: on the board, or on the Hub in one of its ways)."""

from __future__ import annotations

import queue
from contextlib import ExitStack
from dataclasses import dataclass

from duet.conductor.boards import Boards
from duet.conductor.link.dialed import is_dialed
from duet.conductor.link.gateway import DeviceGateway
from duet.instruments.profile import RobotProfile
from duet.listener.keyboard import Keyboards
from duet.listener.listening import KeyInput
from duet.listener.rig_ears import Hearing, hearings, keys_heard, rig_keys
from duet.protocol import SIMULATED_BOARDS
from duet.record import Mode

PAGE = "page"  # in a board's link's place: the microphone of the device the page is open on

# Virtual bottles as a page strikes them: when the Hub heard of each, and its pitch.
Strikes = queue.SimpleQueue[tuple[int, int]]


@dataclass(frozen=True)
class Listening:
    """The microphone that hears the pianist: the board it is on (None: it is the page's),
    and where its sound is heard (``heard_where``)."""

    board: DeviceGateway | None
    heard_on: Hearing

    @property
    def link(self) -> str:
        return PAGE if self.board is None else self.board.url


@dataclass(frozen=True)
class Microphone:
    """How the boards' microphone is to hear the pianist: where ``hearing`` says, and on
    the Hub by the piano's own sound where ``keyboards`` has it learned for that board,
    unless ``hearing`` is "hub-typical"."""

    hearing: Hearing
    keyboards: Keyboards | None = None

    def on(self, played: Boards) -> Listening:
        """Which microphone it is on the boards ``played``."""
        board = played.listening
        return Listening(board, heard_where(board.url, self.hearing))

    def keys(
        self, devices: ExitStack, played: Boards, robot: RobotProfile, *, page_bottles: bool = False
    ) -> KeyInput:
        """The pianist, as heard, open until ``devices`` closes. ``page_bottles``: the
        bottles are a page's virtual ones, whatever the rig is: it does not strike them
        itself."""
        mic = self.on(played)
        by_its_sound = self.keyboards is not None and mic.heard_on == "hub"
        return devices.enter_context(
            rig_keys(
                mic.board,
                robot,
                mic.heard_on,
                strikes_itself=mic.board is played.rig and not page_bottles,
                keyboard=self.keyboards.sound(mic.board.hello.device_id) if by_its_sound else None,
                virtual_bottles=page_bottles or played.rig.hello.board in SIMULATED_BOARDS,
            )
        )


def needs_ears(mode: Mode) -> bool:
    """Whether a practice in ``mode`` listens to the pianist: wait and follow modes do;
    play mode plays in time, whoever plays along."""
    return mode != "play"


def heard_in(mode: Mode, hearing: Hearing) -> tuple[int, int]:
    """The lowest and highest keys a microphone heard by ``hearing`` hears in ``mode``
    (``keys_heard``): a rig's own ears more where they are told which to wait for than
    where they name whatever is played."""
    return keys_heard(hearing, waited=mode == "wait")


def heard_where(link: str, hearing: Hearing) -> Hearing:
    """Where the pianist is heard in the sound of the microphone on the board at ``link``:
    on the Hub for a board that dialed in, not on it, else where ``hearing`` says. A board
    dials a server over TLS, whose memory leaves its ears none (firmware duet_hearing: "not
    enough memory to listen"); its dialed WebSocket carries the sound instead. A page's own
    microphone (``PAGE``) has no rig, nor a piano whose sound is learned."""
    if link == PAGE:
        return hearing if hearing == "basic-pitch" else "hub-typical"
    return "hub" if is_dialed(link) and hearing == "rig" else hearing


def ways_to_hear(link: str) -> list[Hearing]:
    """The ways this server can hear the microphone of the board at ``link``: those
    installed, less the ears of a board that dialed in (``heard_where``)."""
    return [h for h in hearings() if heard_where(link, h) == h]
