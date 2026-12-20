"""RigEars: the board with the microphone as key input (duet.listener.rig_ears)."""

from dataclasses import dataclass, field

from duet.conductor.perform import VirtualClock
from duet.listener.rig_ears import RigEars
from duet.protocol import MICROPHONE, Bottle, Expect, Heard, Listen, Message
from duet.record import PlayedNote


@dataclass
class Board:
    """A board with a microphone on channel 3; what it hears is put in ``heard``."""

    channels: dict = field(default_factory=lambda: {MICROPHONE: 3})
    heard: list[Heard] = field(default_factory=list)
    sent: list[Message] = field(default_factory=list)
    when_waited: list[Heard] = field(default_factory=list)  # heard once an expect is sent

    def send(self, msg: Message) -> None:
        self.sent.append(msg)
        if isinstance(msg, Expect):
            self.heard += self.when_waited


def test_it_listens_from_the_start_until_closed():
    board = Board()
    ears = RigEars(board)
    ears.close()
    assert board.sent == [Listen(ch=3, on=True), Listen(ch=3, on=False)]


def test_the_board_is_told_of_bottles_it_does_not_strike():
    apart, together = Board(), Board()
    RigEars(apart).robot_strike(1_500_000, 72)
    RigEars(together, strikes_itself=True).robot_strike(1_500_000, 72)
    assert apart.sent[1:] == [Bottle(ch=3, t_us=1_500_000, pitch=72)]
    assert together.sent[1:] == []


def test_wait_mode_waits_for_every_note_and_names_it_when_the_name_comes():
    board = Board(
        when_waited=[
            Heard(ch=3, t_us=900, pitch=60, vel=0, expected=True),  # too early
            Heard(ch=3, t_us=2_000, pitch=60, vel=0, expected=True),
            Heard(ch=3, t_us=2_100, pitch=64, vel=0, expected=True),
        ]
    )
    ears = RigEars(board)
    assert ears.wait_for(frozenset({60, 64}), 1_000, VirtualClock()) == 2_100
    assert board.sent[1] == Expect(ch=3, t_us=1_000, pitches=(60, 64))
    assert ears.played == [PlayedNote(2_000, 60), PlayedNote(2_100, 64)]
    board.heard.append(Heard(ch=3, t_us=2_030, pitch=60, vel=90))  # named, after
    board.heard.append(Heard(ch=3, t_us=5_000_000, pitch=67, vel=70))
    assert [n.pitch for n in ears.poll(VirtualClock())] == [60, 67]
    assert ears.played == [
        PlayedNote(2_030, 60, 90),
        PlayedNote(2_100, 64),
        PlayedNote(5_000_000, 67, 70),
    ]


def test_wait_mode_gives_up_after_its_timeout():
    clock = VirtualClock(t_us=10_000)
    ears = RigEars(Board(), timeout_s=0.5)
    assert ears.wait_for(frozenset({60}), 0, clock) == 510_000
    assert ears.played == []
