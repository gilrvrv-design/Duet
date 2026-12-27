"""Recording the script (duet.listener.recording): a page plays it, and the boards' microphone
is kept with what sounded when."""

from __future__ import annotations

import queue
from contextlib import ExitStack
from dataclasses import dataclass, field

from duet.conductor.boards import BoardLinks, key_spans, show_keys
from duet.conductor.microphone import Listening
from duet.conductor.stopping import StoppableClock
from duet.conductor.watcher import NOBODY, Watcher
from duet.listener.mic import POLL_US
from duet.listener.recording import SCRIPT, Tape
from duet.listener.rig_ears import rig_sound

RECORD_MAX_S = 240.0  # a recording of the script is at most this long: its sound kept small


@dataclass(frozen=True)
class Mark:
    """What the page did while it records: lit the script's step ``step``, put the keys
    out (``dark``), sounded a bottle on ``bottle``, or came to the script's end (``done``);
    ``hub_us``: when the Hub heard of it."""

    hub_us: int
    step: int | None = None
    dark: bool = False
    bottle: int | None = None
    done: bool = False


# the most marks the script makes: each step lit and put out, its bottles, and its end
MOST_MARKS = sum(2 + len(step.bottles) for step in SCRIPT) + 1


class Marks:
    """The page's marks as they come (from its stream), for the recording to take: no
    more than the script makes (a page sending more is not playing it)."""

    def __init__(self) -> None:
        self._marks: queue.SimpleQueue[Mark] = queue.SimpleQueue()
        self._count = 0

    def put(self, mark: Mark) -> None:
        if self._count < MOST_MARKS:
            self._count += 1
            self._marks.put(mark)

    def take(self) -> list[Mark]:
        """The marks since the last take, in order."""
        taken = []
        while not self._marks.empty():
            taken.append(self._marks.get())
        return taken


def record_live(
    links: BoardLinks,
    marks: Marks,
    *,
    clock: StoppableClock,
    watcher: Watcher = NOBODY,
) -> tuple[str, Tape]:
    """Keep the sound of the microphone a practice on the same boards hears the pianist
    with, as the page plays the script: each step it lights (``marks``) lit on the board's
    strip and kept with when it showed, each bottle it sounds kept with when the Hub heard
    of it, until the page says the script is done or RECORD_MAX_S of sound is kept. The
    device id of the board whose microphone it is, and the sound with its labels.
    ``watcher`` is told which microphone it is, once it listens; stopped through
    ``clock``, which raises. The lights go out at the end."""
    with ExitStack() as devices:
        played = links.connected(devices, watcher)
        board = played.listening
        sound = devices.enter_context(rig_sound(board))
        watcher.listening(Listening(board, "hub"))
        tape, lit = Tape(sound.rate, RECORD_MAX_S), ()
        try:
            while not tape.full:
                clock.sleep_until(clock.now_us() + POLL_US)
                tape.add(*sound.read())
                for mark in marks.take():
                    if mark.done:
                        return board.hello.device_id, tape
                    if mark.bottle is not None:
                        tape.struck(mark.bottle, mark.hub_us)
                    elif mark.dark:
                        show_keys(played.lighting, (), lit, clock)
                        lit = ()
                    else:
                        spans = key_spans(played.lighting, SCRIPT[mark.step].pitches)
                        tape.lit(mark.step, show_keys(played.lighting, spans, lit, clock))
                        lit = spans
        finally:
            played.silence()
    return board.hello.device_id, tape


@dataclass
class Take:
    """A recording of the script, as a practice makes it: whether the page sounds bottles,
    the bottles' robot, the page's marks as they come and, once done, the board whose
    microphone it is and the sound with its labels (until it is forgotten)."""

    with_bottles: bool
    robot: str
    marks: Marks = field(default_factory=Marks)
    device_id: str | None = None
    tape: Tape | None = None

    def forget(self) -> None:
        """Its sound: large, and someone's room."""
        self.tape = None
