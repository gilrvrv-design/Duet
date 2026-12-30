"""RigEars: the board with the microphone as key input (duet.listener.rig_ears)."""

from dataclasses import dataclass, field

from duet.conductor.perform import VirtualClock
from duet.listener.rig_ears import RigEars
from duet.protocol import MICROPHONE, Bottle, Expect, Heard, Listen, Message
from duet.record import PlayedNote


@dataclass
class Board:
    """A board with a microphone on channel 3, through its gateway: ``hear`` sends what it
    heard to the listeners; ``when_waited``, what it hears once it acked an expect;
    ``looking_back``, what it finds just before one, told ahead of the ack."""

    channels: dict = field(default_factory=lambda: {MICROPHONE: 3})
    mic_rate: int = 22050
    sent: list[Message] = field(default_factory=list)
    when_waited: list[Heard] = field(default_factory=list)
    looking_back: list[Heard] = field(default_factory=list)
    _listeners: list = field(default_factory=list)
    _coming: list[Heard] = field(default_factory=list)  # heard after its ack, not yet sent

    def send(self, msg: Message) -> None:
        self.sent.append(msg)

    def wait_acked(self) -> None:
        if isinstance(self.sent[-1], Expect):
            self.hear(*self.looking_back)
            self._coming = list(self.when_waited)

    def arrive(self) -> None:
        """What it heard since its ack reaches the Hub."""
        self.hear(*self._coming)
        self._coming = []

    def on_received(self, listener) -> None:
        self._listeners.append(listener)

    def hear(self, *heard: Heard) -> None:
        for h in heard:
            for listener in self._listeners:
                listener(h, h.t_us)


@dataclass
class Waiting(VirtualClock):
    """A virtual clock: while the Hub sleeps, the board's messages arrive."""

    board: Board = field(default_factory=Board)

    def sleep_until(self, t_us: int) -> None:
        self.board.arrive()
        super().sleep_until(t_us)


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
    assert ears.wait_for(frozenset({60, 64}), 1_000, Waiting(board=board)) == 2_100
    assert board.sent[1] == Expect(ch=3, t_us=1_000, pitches=(60, 64))
    assert ears.played == [PlayedNote(2_000, 60), PlayedNote(2_100, 64)]
    board.hear(Heard(ch=3, t_us=2_030, pitch=60, vel=90))  # named, after
    board.hear(Heard(ch=3, t_us=5_000_000, pitch=67, vel=70))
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


def test_a_note_the_last_wait_heard_late_does_not_answer_the_next():
    board = Board(when_waited=[Heard(ch=3, t_us=3_000, pitch=60, vel=0, expected=True)])
    ears = RigEars(board)
    board.hear(Heard(ch=3, t_us=2_000, pitch=60, vel=0, expected=True))  # the last wait's
    assert ears.wait_for(frozenset({60}), 1_000, Waiting(board=board)) == 3_000


def test_a_key_the_board_finds_looking_back_answers_the_wait_though_told_before_the_ack():
    """Pressed just before the board was told to listen for it: the board tells of it once
    only, so it must not be lost."""
    found = Heard(ch=3, t_us=1_200, pitch=60, vel=0, expected=True)
    ears = RigEars(Board(looking_back=[found]))
    ears.listen_for(frozenset({60}), 1_000)
    assert ears.pressed(frozenset({60}), 1_000, VirtualClock()) == 1_200


def test_the_board_listens_for_the_next_note_from_its_early_light_before_the_wait():
    """Told what the next wait is for (``listen_for``), the board listens from then, so a
    key pressed long before the wait answers it; the wait does not ask again."""
    board = Board(when_waited=[Heard(ch=3, t_us=1_200, pitch=60, vel=0, expected=True)])
    ears = RigEars(board)
    ears.listen_for(frozenset({60}), 1_000)
    board.arrive()  # heard while the bottles still played
    assert ears.wait_for(frozenset({60}), 1_000, Waiting(board=board)) == 1_200
    assert board.sent[1:] == [Expect(ch=3, t_us=1_000, pitches=(60,))]


def test_each_way_of_hearing_has_its_own_keys():
    from duet.listener.keyboard import KeyboardSound
    from duet.listener.rig_ears import HEARING, keys_heard, with_learned
    from duet.music.pitch import HEARD_RANGE, PIANO_RANGE, WAITED_RANGE

    assert keys_heard("basic-pitch") == keys_heard("basic-pitch", waited=True) == PIANO_RANGE
    for typical in ("hub-typical", "hub"):  # as a typical piano: C2..C7
        assert keys_heard(typical) == (36, 96)
    learned = KeyboardSound({28: None, 60: None})  # and each learned key, wherever it is
    assert with_learned(keys_heard("hub"), learned) == (28, 96)
    assert with_learned(keys_heard("hub"), None) == (36, 96)
    assert set(HEARING) == {"rig", "hub", "hub-typical", "basic-pitch"}
    assert keys_heard("rig") == HEARD_RANGE  # as its firmware names them
    assert keys_heard("rig", waited=True) == WAITED_RANGE
