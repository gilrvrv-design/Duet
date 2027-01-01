"""The practices a server runs (docs/device-api.md, "Practice"): a page asks for one, and
the server drives the rig over its link and listens to the pianist through an input on its
own machine (a MIDI keyboard), the rig's microphone, or the keys of a web page."""

from __future__ import annotations

import queue
import threading
import uuid
from collections.abc import Callable, Iterator, Mapping
from contextlib import AbstractContextManager, ExitStack, contextmanager, nullcontext

from duet.clock import later
from duet.conductor.boards import BoardLinks
from duet.conductor.link.limits import as_it_says
from duet.conductor.live import LEARN_S, learn_live, listen_live, listen_page, play_live
from duet.conductor.microphone import Microphone, needs_ears
from duet.conductor.practice import Grader, InputFailed, Practice
from duet.conductor.recording import Take, record_live
from duet.conductor.rigs import Greeting, PageDevice, Place, Rig
from duet.errors import Problem
from duet.instruments.profile import KeyboardProfile, RobotProfile, robot_profile
from duet.instruments.reachability import Reachability
from duet.listener.keyboard import Keyboards, MemoryKeyboards
from duet.listener.listening import KeyInput, VirtualPianist, midi_keys
from duet.listener.rig_ears import Hearing, PageSound, hearing_setting, hearings
from duet.music.pitch import midi_to_name
from duet.music.song import Song
from duet.orchestrator.performers import Instruments
from duet.record import Mode

KEPT_RECORDING_S = 3600.0  # a recording's sound, to be downloaded: then forgotten
KEPT_ENDED = 20  # practices that ended are kept, the latest, for the pages that followed them
TAKE_OVER_S = 10.0  # a stopped practice ends within this; if not, the next is refused

BROWSER = "Browser"  # a web page's keys (Practice.browser): asked for by the page that has them
RIG_MIC = "Rig microphone"  # the microphone on the rig, heard where DUET_HEARING says
PAGE_MIC = "Page microphone"  # the microphone of the device a page is open on
VIRTUAL = "Virtual pianist"  # the Hub plays the pianist's part, heard like a person's keys
LISTENING = "Listening"  # the title of a practice that only listens (Practices.listen)
LEARNING = "Learning"  # the title of one that learns a key (Practices.learn), and the key
RECORDING = "Recording keys"  # the title of one that records the script (Practices.record)

# name -> opens it; it closes when the practice ends
KeyInputs = Mapping[str, Callable[[RobotProfile], AbstractContextManager[KeyInput]]]


def machine_inputs() -> KeyInputs:
    """What this machine can hear the pianist with: each MIDI input port. There may be
    none. (The microphone is on the rig: RIG_MIC.)"""
    inputs: dict[str, Callable[[RobotProfile], AbstractContextManager[KeyInput]]] = {}
    try:
        import mido

        names = mido.get_input_names()
    except ImportError:  # no MIDI backend installed
        names = []
    for name in names:
        inputs[f"MIDI: {name}"] = lambda _robot, name=name: midi_keys(name)
    return inputs


class Practices:
    """The server's practices: as many at a time in each place as it takes (``Place``), one
    on each board."""

    def __init__(
        self,
        inputs: KeyInputs,
        hearing: Hearing | None = None,
        grader: Grader | None = None,
        keyboards: Keyboards | None = None,
    ) -> None:
        self.inputs = inputs  # this machine's: offered to every page, with RIG_MIC
        self.grader = grader  # grades the pianist as they play (None: not graded live)
        # the pianos' own sound, as learned (Practices.learn), which the Hub hears them by
        self.keyboards = MemoryKeyboards() if keyboards is None else keyboards
        self.learn_s = LEARN_S  # how long a key to learn is listened for
        self.hearing = hearing_setting() if hearing is None else hearing  # where RIG_MIC is heard
        self._lock = threading.Lock()  # held only briefly: never while the rig is asked
        self._all: dict[str, Practice] = {}
        self._threads: dict[str, threading.Thread] = {}  # by practice id
        self._ended: list[Practice] = []  # of those, the ones that ended, in that order
        # A board takes one Hub at a time: one greeting at a time, and a practice connects
        # once the greeting asked before it began has ended.
        self._greeting: set[str] = set()  # the links being asked
        self._greeted = threading.Condition(self._lock)
        # what each rig said of its carriage when last connected, by its link and the
        # profile it was connected as
        self._carriages: dict[tuple[str, str], Reachability | None] = {}

    @property
    def for_rigs(self) -> list[str]:
        """The inputs a rig's own page may ask for: this machine's and the rig's
        microphone (refused by a rig with none wired)."""
        return [*self.inputs, RIG_MIC]

    @property
    def offered(self) -> list[str]:
        """Every input a practice can hear the pianist with: those, a page's keys (asked
        for by the Hub's page that has them), and the virtual pianist."""
        return [*self.for_rigs, BROWSER, VIRTUAL]

    @property
    def busy(self) -> bool:
        """A practice is playing."""
        with self._lock:
            return bool(self._playing())

    def busy_on(self, place: Place) -> bool:
        """A practice is playing at ``place``, which the next would have to stop."""
        with self._lock:
            return place.exclusive and bool(self._playing(place))

    def _playing(self, place: Place | None = None) -> list[Practice]:
        """The practices that play, at ``place`` (None: anywhere)."""
        return [
            p
            for p in self._all.values()
            if not p.over and (place is None or place.link in {at.link for at in p.places})
        ]

    def start(
        self,
        score: Song,
        rig: Rig,
        robot: RobotProfile,
        instruments: Instruments,
        mode: Mode,
        input_name: str | None,
        take_over: bool = False,
        lights: str | None = None,
        show_next: bool = False,
        hearing: Hearing | None = None,
        piano: KeyboardProfile | None = None,
    ) -> Practice:
        """Start a practice; refused while another plays on its boards, unless
        ``take_over``: then that one is stopped first, and this one starts once it has
        ended. ``show_next``: the lights show the pianist's next keys too; ``hearing``: how
        the rig's microphone is heard, instead of the server's own way; ``piano``: the
        site's piano of a size the pianist plays on the screen (``play_live``)."""
        self._check_input(input_name, mode)
        microphone = Microphone(self._hearing(hearing), self.keyboards)
        practice = Practice(
            _new_id(), score.meta.title, mode, rig, input_name, lights, grader=self.grader
        )

        def play(links: BoardLinks) -> None:
            with self._ears(practice, robot, microphone) as ears:
                perf = play_live(
                    score, links, instruments, mode=mode, ears=ears, clock=practice.clock,
                    show_next=show_next, watcher=practice, piano=piano,
                )  # fmt: skip
                practice.record = perf.record(practice.title, mode)

        return self._begin(practice, robot, play, take_over)

    def _check_input(self, name: str | None, mode: Mode) -> None:
        """Refuses an input not offered here, and none in a mode that listens."""
        offered = ", ".join(self.offered)
        if name is not None and name not in self.offered:
            raise Problem("LIVE_INVALID", f"no input {name!r} here (offered: {offered})")
        if name is None and needs_ears(mode):
            raise Problem(
                "LIVE_INVALID",
                f"{mode} mode listens to the pianist: it needs an input (offered: {offered})",
            )

    def _hearing(self, asked: Hearing | None) -> Hearing:
        """How the rig's microphone is heard: as ``asked``, else the server's own way;
        refused if it is not installed."""
        if asked is not None and asked not in hearings():
            raise Problem("LIVE_INVALID", f"{asked} hearing is not installed on this server")
        return asked or self.hearing

    @contextmanager
    def _ears(
        self, practice: Practice, robot: RobotProfile, microphone: Microphone
    ) -> Iterator[KeyInput | Microphone | None]:
        """What ``practice`` hears the pianist with, while this is open: its input, open,
        or the ``microphone`` (which opens on the rig); None: nothing."""
        if practice.input is None:
            yield None
        elif practice.input == RIG_MIC:
            yield microphone
        else:
            with ExitStack() as opened:
                try:
                    keys = opened.enter_context(self._input(practice, robot))
                except Exception as exc:  # MIDI and audio backends raise their own kinds
                    raise InputFailed(f"could not open {practice.input}: {exc}") from exc
                yield keys

    def _input(self, practice: Practice, robot: RobotProfile) -> AbstractContextManager[KeyInput]:
        """The key input ``practice`` hears the pianist with, to open."""
        if practice.input == BROWSER:
            return practice.browser.keys()
        if practice.input == VIRTUAL:
            return nullcontext(VirtualPianist())
        return self.inputs[practice.input](robot)

    def listen(
        self,
        rig: Rig,
        robot: RobotProfile,
        lights: str | None = None,
        hearing: Hearing | None = None,
    ) -> Practice:
        """Hear the pianist through the microphone a practice on these boards would hear
        them with, and log each note heard, until stopped (``listen_live``); refused while
        a practice plays, as one is while this listens. ``hearing``: as ``start`` takes it."""
        ears = Microphone(self._hearing(hearing), self.keyboards)
        practice = Practice(_new_id(), LISTENING, None, rig, RIG_MIC, lights)
        practice.bottles = queue.SimpleQueue()

        def listen(links: BoardLinks) -> None:
            listen_live(
                links, ears, clock=practice.clock, bottles=practice.bottles, watcher=practice
            )

        return self._begin(practice, robot, listen)

    def listen_page(self, robot: RobotProfile, hearing: Hearing | None = None) -> Practice:
        """As ``listen``, through the microphone of the device the page is open on, whose
        sound the page sends (``Practice.sound``). Its virtual bottles are ``robot``'s."""
        heard = self._hearing(hearing)
        practice = Practice(_new_id(), LISTENING, None, PageDevice(), PAGE_MIC)
        practice.bottles, practice.sound = queue.SimpleQueue(), PageSound()

        def listen(_: BoardLinks) -> None:
            practice.state = "playing"  # there is no board to connect
            listen_page(
                practice.sound, robot, heard, clock=practice.clock, bottles=practice.bottles,
                watcher=practice,
            )  # fmt: skip

        return self._begin(practice, robot, listen)

    def learn(
        self, rig: Rig, robot: RobotProfile, pitch: int, lights: str | None = None
    ) -> Practice:
        """Learn how the key ``pitch`` sounds on the piano the microphone a practice on
        these boards would hear: light it, hear its press (``learn_live``), keep it in
        ``keyboards`` for that microphone's board, and log it (``PracticeLog.learned``);
        refused while a practice plays, as one is while this listens."""
        title = f"{LEARNING} {midi_to_name(pitch)}"
        practice = Practice(_new_id(), title, None, rig, RIG_MIC, lights)

        def learn(links: BoardLinks) -> None:
            device_id, key = learn_live(
                links, pitch, clock=practice.clock, watcher=practice, listen_s=self.learn_s
            )
            if key is not None:
                self.keyboards.learned(device_id, pitch, key)
            practice.log.learned(pitch, device_id, key)

        return self._begin(practice, robot, learn)

    def record(
        self, rig: Rig, robot: RobotProfile, with_bottles: bool, lights: str | None = None
    ) -> Practice:
        """Record the script as the page plays it, through the microphone a practice on
        these boards would hear the pianist with (``record_live``): the sound and its
        labels kept in memory (``Practice.take``), the last recording's only, for
        KEPT_RECORDING_S; refused while
        a practice plays, as one is while this records."""
        title = RECORDING + (" with bottles" if with_bottles else "")
        practice = Practice(_new_id(), title, None, rig, RIG_MIC, lights)
        # the page's virtual bottles are the script's, whatever the rig's carriage
        take = practice.take = Take(with_bottles, robot_profile().id)

        def record(links: BoardLinks) -> None:
            take.device_id, take.tape = record_live(
                links, take.marks, clock=practice.clock, watcher=practice
            )
            self._drop_tapes_but(practice)
            later(KEPT_RECORDING_S, take.forget)

        return self._begin(practice, robot, record)

    def _drop_tapes_but(self, latest: Practice) -> None:
        """A recording's sound is large: one is kept."""
        with self._lock:
            others = [p for p in self._all.values() if p is not latest]
        for other in others:
            if other.take is not None:
                other.take.forget()

    def _begin(
        self,
        practice: Practice,
        robot: RobotProfile,
        work: Callable[[BoardLinks], None],
        take_over: bool = False,
    ) -> Practice:
        """Run ``practice`` on its own thread: ``work`` on its boards, their carriage
        ``robot``. Refused where its places take no practice more; with ``take_over``, what
        plays on them is stopped first."""

        def on_its_boards() -> None:
            with practice.place.opened() as link:
                try:
                    work(BoardLinks(link, robot, practice.lights))
                finally:
                    for rig in practice.gateways[:1]:  # none: it did not connect
                        self._keep_carriage(practice.place, robot, rig.said)

        def run() -> None:
            self._after_greeting(practice)
            try:
                practice.to_its_end(on_its_boards)
            finally:  # failed, too: what went wrong inside is raised on
                self._keep_latest(practice)

        self._make_room(practice.places, take_over)
        thread = threading.Thread(target=run, name=f"practice-{practice.id}", daemon=True)
        with self._lock:
            for place in practice.places:
                self._refuse_past(place)
            self._all[practice.id] = practice
            self._threads[practice.id] = thread
            thread.start()
        return practice

    def _keep_latest(self, ended: Practice) -> None:
        """Forget the practices that ended but the latest KEPT_ENDED, now that ``ended``
        has: each holds its whole log. The one with the last recording's sound stays."""
        with self._lock:
            self._ended.append(ended)
            for old in self._ended[:-KEPT_ENDED]:
                if old.take is None or old.take.tape is None:
                    self._ended.remove(old)
                    del self._all[old.id], self._threads[old.id]

    def _make_room(self, places: list[Place], take_over: bool) -> None:
        """Wait where ``places`` take no practice more for those told to stop to end, each
        up to TAKE_OVER_S; with ``take_over``, what plays on a board is told to first."""
        with self._lock:
            on = [
                p
                for at in places
                if self._refusal(at) is not None
                for p in self._playing(at)
                if p.clock.stopped or (take_over and at.exclusive)
            ]
            # each once, on however many of them
            ending = {p.id: (p, self._threads[p.id]) for p in on}.values()
        for practice, _ in ending:
            practice.stop()
        for _, thread in ending:
            thread.join(TAKE_OVER_S)

    def _refuse_past(self, place: Place) -> None:
        """Refuses a practice more where ``place`` takes none."""
        refusal = self._refusal(place)
        if refusal is not None:
            raise Problem("PRACTICE_BUSY", refusal)

    def _refusal(self, place: Place) -> str | None:
        return place.refusal([p.title for p in self._playing(place)])

    def greet(self, rig: Rig, robot: RobotProfile | None) -> Greeting:
        """Who ``rig`` says it is (``Rig.greeting``). A board is asked only while no practice
        plays on it: one started meanwhile starts at once, and connects once the board has
        answered. What it says of its carriage is kept (``carriage_on``)."""
        greeting = self._greeting_of(rig, robot)
        if robot is not None:
            self._keep_carriage(rig, robot, greeting[1].said)
        return greeting

    def _keep_carriage(self, rig: Place, robot: RobotProfile, said: Reachability | None) -> None:
        self._carriages[rig.link, robot.id] = said

    def carriage_on(self, rig: Rig, robot: RobotProfile) -> RobotProfile:
        """``robot`` with the notes and times ``rig`` said it has when last connected as it;
        as its profile has them for a rig that gave none, or was not connected yet."""
        return as_it_says(robot, self._carriages.get((rig.link, robot.id)))

    def _greeting_of(self, rig: Rig, robot: RobotProfile | None) -> Greeting:
        if not rig.exclusive:
            return rig.greeting(robot)
        with self._lock:
            self._greeted.wait_for(lambda: rig.link not in self._greeting)
            self._refuse_past(rig)
            self._greeting.add(rig.link)
        try:
            return rig.greeting(robot)
        finally:
            with self._lock:
                self._greeting.discard(rig.link)
                self._greeted.notify_all()

    def _after_greeting(self, practice: Practice) -> None:
        """Once the greetings its boards were asked before the practice began have ended."""
        links = {place.link for place in practice.places}
        with self._lock:
            self._greeted.wait_for(lambda: not self._greeting & links)

    def get(self, practice_id: str) -> Practice:
        return self._all[practice_id]

    def stop(self, practice_id: str) -> Practice:
        """Stop a practice, even while its rig is homing."""
        practice = self._all[practice_id]
        practice.stop()
        return practice

    def shutdown(self) -> None:
        with self._lock:
            started, threads = list(self._all.values()), list(self._threads.values())
        for practice in started:
            practice.stop()
        for thread in threads:
            thread.join(timeout=10)


def _new_id() -> str:
    return uuid.uuid4().hex[:12]
