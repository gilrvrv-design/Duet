"""A live performance on real boards (docs/design/esp-first.md, step 6): the Hub plays a duet
on the rig while it listens to the pianist, only listens, or learns a key, and can be
stopped at any moment.

Modes: "play" (the bot plays in time, the pianist heard or not), "wait" (the bot waits for
each of the pianist's notes) and "follow" (the bot keeps the pianist's tempo). Every wait
goes through the clock, so a ``StoppableClock`` stops it cleanly; the rig is then told to
stop, which clears what it has queued (protocol 5).
"""

from __future__ import annotations

from contextlib import ExitStack
from typing import NoReturn

from duet.conductor.boards import BoardLinks, Boards, light_key, park
from duet.conductor.link.gateway import Interrupted
from duet.conductor.microphone import (
    PAGE,
    Listening,
    Microphone,
    Strikes,
    heard_in,
    heard_where,
    needs_ears,
)
from duet.conductor.perform import Performance, perform
from duet.conductor.stopping import StoppableClock, Stopped
from duet.conductor.watcher import NOBODY, Watcher
from duet.instruments.profile import KeyboardProfile, RobotProfile
from duet.listener.keyboard import KeyLearner, KeySound
from duet.listener.listening import KeyInput
from duet.listener.mic import POLL_US
from duet.listener.rig_ears import Hearing, PageSound, keys_in, rig_sound
from duet.music.song import Song
from duet.orchestrator.fitting import on_the_keys
from duet.orchestrator.performers import Instruments
from duet.record import Mode

RING_OUT_US = 1_000_000  # after the last command is sent, the last notes still sound
LEARN_S = 6.0  # how long a key to learn is listened for, from when it lights


def play_live(
    score: Song,
    links: BoardLinks,
    instruments: Instruments,
    *,
    mode: Mode,
    ears: KeyInput | Microphone | None,
    clock: StoppableClock,
    show_next: bool = False,
    watcher: Watcher = NOBODY,
    piano: KeyboardProfile | None = None,
) -> Performance:
    """Play ``score`` on the boards at ``links`` in ``mode``, hearing the pianist through
    ``ears``: a key input, or the microphone on the boards (None: not heard, which only
    play mode allows). With ``show_next``, the lights show the pianist's next keys too.
    Each person's part is fitted onto the keys of the board's piano, those a microphone
    hears if one listens, those of the site's ``piano`` of a size if one is played on the
    screen (``fitted_to_keys``). ``watcher`` follows it. Stopped through
    ``clock``, or by Ctrl-C, it stops every device too and raises."""
    if needs_ears(mode) and ears is None:
        raise ValueError(
            f"{mode} mode listens to the pianist: a key input, or the rig's microphone"
        )
    by_microphone = isinstance(ears, Microphone)
    if ears is not None and not by_microphone:
        watcher.hearing(ears)  # from now, while the boards connect too
    with ExitStack() as devices:
        played = links.connected(devices, watcher)
        links.check_fitted(played.rig)
        played.check_lights(score, instruments)
        routes = played.routes(score, instruments)
        # the board's piano may be smaller than the song, and what a microphone hears is
        heard = heard_in(mode, ears.on(played).heard_on) if by_microphone else None
        strip = played.lighting.strip
        score, instruments, fit = on_the_keys(score, instruments, strip, heard, piano)
        watcher.fitted(score, fit)
        keys = _opened(devices, ears, played, links.robot, watcher) if by_microphone else ears
        try:
            perf = perform(
                score, routes, clock, instruments=instruments, keys=keys, mode=mode,
                show_next=show_next, watcher=watcher,
            )  # fmt: skip
            for gateway in played.all:
                gateway.wait_acked()
            clock.sleep_until(clock.now_us() + RING_OUT_US)
            # the rig's one carriage, unless the song is the piano's alone (not homed)
            for at_steps in perf.end_steps.values():
                park(played.rig, links.robot, clock, at_steps)
                perf.sent += 1  # the park: one more command the rig was sent
        except (Stopped, Interrupted, KeyboardInterrupt):
            played.silence()
            raise
    return perf


def _opened(
    devices: ExitStack,
    ears: Microphone,
    played: Boards,
    robot: RobotProfile,
    watcher: Watcher,
    *,
    page_bottles: bool = False,
) -> KeyInput:
    """The pianist, as the microphone on the boards ``played`` hears them, open until
    ``devices`` closes; ``watcher`` is told which it is, and of the keys."""
    keys = ears.keys(devices, played, robot, page_bottles=page_bottles)
    watcher.listening(ears.on(played))
    watcher.hearing(keys)
    return keys


def listen_live(
    links: BoardLinks,
    ears: Microphone,
    *,
    clock: StoppableClock,
    bottles: Strikes,
    watcher: Watcher = NOBODY,
) -> NoReturn:
    """Hear the pianist through the microphone a practice on the same boards hears them
    with (``play_live``'s), naming each note as play and follow modes do (none is
    expected: only wait mode tells the microphone what to wait for), until stopped
    through ``clock``, which raises. The rig plays nothing. ``bottles``: each virtual
    bottle the page strikes meanwhile, which the microphone is told of as a practice tells
    it of the rig's, so that it is not taken for the pianist."""
    with ExitStack() as devices:
        played = links.connected(devices, watcher)
        keys = _opened(devices, ears, played, links.robot, watcher, page_bottles=True)
        _hear(keys, bottles, clock)


def listen_page(
    sound: PageSound,
    robot: RobotProfile,
    hearing: Hearing,
    *,
    clock: StoppableClock,
    bottles: Strikes,
    watcher: Watcher = NOBODY,
) -> NoReturn:
    """Hear the pianist in ``sound``, a page's own microphone, as ``listen_live`` does
    through a rig's: no rig is there. The page strikes ``bottles`` (``robot``'s)."""
    heard_on = heard_where(PAGE, hearing)
    with keys_in(sound, robot, heard_on, virtual_bottles=True) as keys:
        watcher.listening(Listening(None, heard_on))
        watcher.hearing(keys)
        _hear(keys, bottles, clock)


def _hear(keys: KeyInput, bottles: Strikes, clock: StoppableClock) -> NoReturn:
    """Hear the pianist until stopped, told of each of ``bottles`` as it is struck."""
    while True:
        while not bottles.empty():
            keys.robot_strike(*bottles.get())
        keys.poll(clock)
        clock.sleep_until(keys.next_event_us(clock))


def learn_live(
    links: BoardLinks,
    pitch: int,
    *,
    clock: StoppableClock,
    watcher: Watcher = NOBODY,
    listen_s: float = LEARN_S,
) -> tuple[str, KeySound | None]:
    """Light the key ``pitch`` and listen for its press, through the microphone a
    practice on the same boards hears the pianist with, for at most ``listen_s``: the
    device id of the board whose microphone it is, and how the key sounded (None: no
    press of it was heard). Its sound is heard on the Hub, wherever a practice hears it:
    only the Hub learns a key. ``watcher`` is told which microphone it is, once it
    listens; stopped through ``clock``, which raises. The light goes out at the end."""
    with ExitStack() as devices:
        played = links.connected(devices, watcher)
        board = played.listening
        sound = devices.enter_context(rig_sound(board))
        watcher.listening(Listening(board, "hub"))
        try:
            light_key(played.lighting, pitch, clock)
            learner = KeyLearner(sound.rate, pitch)
            until_us, key = clock.now_us() + round(listen_s * 1e6), None
            while key is None and clock.now_us() < until_us:
                clock.sleep_until(clock.now_us() + POLL_US)
                key = learner.feed(*sound.read())
        finally:
            played.silence()
    return board.hello.device_id, key
