"""One practice: what it plays on, what it hears, its log and grades, and how it ended."""

from __future__ import annotations

import threading
from collections.abc import Callable
from dataclasses import dataclass, field

from duet.conductor.link.gateway import DeviceFault, DeviceGateway, DeviceMismatch, Interrupted
from duet.conductor.link.reports import rig_report
from duet.conductor.microphone import Listening, Strikes
from duet.conductor.perform import Performance, Timing
from duet.conductor.practice_log import PracticeLog
from duet.conductor.recording import Take
from duet.conductor.rigs import LinkedRig, Place
from duet.conductor.stopping import StoppableClock, Stopped
from duet.conductor.watcher import Watcher
from duet.listener.listening import BrowserKeyboard, KeyInput
from duet.listener.rig_ears import PageSound
from duet.music.song import Song
from duet.orchestrator.performers import KeysFit
from duet.protocol import Message, Sound
from duet.record import Mode, PlayedNote, Record

GRADE_ALL = 2**62  # a time after every note: the end of a practice, when all are graded
OVERHEAR_S = 0.01  # how often the keys an input heard are looked at, while a practice plays

# Grades the pianist as they play: the performance (its due times), what was heard, the
# mode, and the time now -> each note whose window has closed (its index in
# ``Performance.planned`` -> hit, early, late, wrong or missed), and the time until which
# only a key or a note more can settle another (None: only they can). The teacher's,
# given by the studio: the conductor does not grade.
Grader = Callable[[Performance, list[PlayedNote], Mode, int], tuple[dict[int, str], float | None]]


class InputFailed(Exception):
    """What was to hear the pianist did not open."""


@dataclass
class Practice(Watcher):
    """One practice, as the page sees it: it follows its own performance (Watcher), and
    keeps its log (PracticeLog), the keys it overhears, and its grades as the pianist
    plays."""

    id: str
    title: str
    mode: Mode | None  # None: nothing is played, the pianist is only listened to
    place: Place  # where it plays: a rig, or the device a page is open on
    input: str | None = None  # how the pianist is heard (None: not listened to)
    lights: str | None = None  # the piano's own board, which shows the pianist's lights
    state: str = "connecting"  # then "playing"; at the end "done", "stopped" or "failed"
    # Why it stopped or failed; once done, the studio fills it with the teacher's summary.
    detail: str = ""
    record: Record | None = None  # when done: the performance record, for the teacher
    take: Take | None = None  # a recording of the script: its marks, then its sound
    bottles: Strikes | None = None  # while only listened to: the page's virtual bottles
    sound: PageSound | None = None  # the page's own microphone's, where that is what hears
    clock: StoppableClock = field(default_factory=StoppableClock, repr=False)
    gateways: list[DeviceGateway] = field(default_factory=list, repr=False)  # once connected
    grader: Grader | None = field(default=None, repr=False)

    def __post_init__(self) -> None:
        self.log = PracticeLog(self.clock.now_us())
        self.browser = BrowserKeyboard(self.clock)  # the keys of the page that follows it
        self._overhearing: threading.Thread | None = None  # while the pianist is listened to
        self._all_heard = threading.Event()
        self._perf: Performance | None = None  # once planned
        self._graded: dict[int, str] = {}  # each note's grade as last logged
        self._as_played: tuple[Song, list[KeysFit]] | None = None  # the song, once fitted

    def hub_us(self, at_ms: float) -> int:
        """The Hub's clock at ``at_ms`` from the practice's start (as its log counts)."""
        return self.log.hub_us(at_ms)

    def reported(self, line: str, to_hub: Callable[[int], int]) -> None:
        """A line the rig wrote: a hardware report is logged; ``to_hub`` reads the rig's
        clock on the Hub's."""
        report = rig_report(line)
        if report is not None:
            self.log.rig(report, to_hub(report["t_us"]), self.clock.now_us())

    def hearing(self, keys: KeyInput) -> None:
        """Log each key ``keys`` hears, every OVERHEAR_S, until ``overheard``."""
        self._overhearing = threading.Thread(
            target=self._overhear, args=(keys,), name=f"keys-{self.id}", daemon=True
        )
        self._overhearing.start()

    def _overhear(self, keys: KeyInput) -> None:
        heard, graded_on, settles_by = 0, None, None
        while True:
            done = self._all_heard.wait(OVERHEAR_S)  # read first: then one last look
            played = list(keys.played)
            for note in played[heard:]:
                self.log.heard(note)
            heard = len(played)
            now_us = GRADE_ALL if done else self.clock.now_us()
            # Graded again only when it can tell more: a key more, a due time known or moved
            # (wait mode moves a note's to when the rig began to wait), or a window closed.
            known = (heard, None if self._perf is None else dict(self._perf.due_us))
            if done or known != graded_on or (settles_by is not None and now_us > settles_by):
                graded_on, settles_by = known, self._grade(played, now_us)
            if done:
                return

    def _grade(self, played: list[PlayedNote], now_us: int) -> float | None:
        """Log each of the pianist's notes graded by ``now_us``, and again where a key that
        came late (a page's says when it was pressed) changes its grade; until when no other
        can be settled without a key or a note more (None: none can)."""
        if self.grader is None or self._perf is None:  # nobody grades; not yet planned
            return None
        grades, settles_by = self.grader(self._perf, played, self.mode, now_us)
        for note, result in sorted(grades.items()):
            if self._graded.get(note) != result:
                self._graded[note] = result
                self.log.graded(note, result)
        return settles_by

    def connected(self, gateway: DeviceGateway) -> None:
        gateway.on_console(lambda line: self.reported(line, gateway.sync.to_hub))
        gateway.on_sent(self.told)
        gateway.on_received(self.answered)
        self.gateways.append(gateway)
        if self.clock.stopped:  # stopped while it connected
            gateway.interrupt()
        self.state = "playing"

    def listening(self, mic: Listening) -> None:
        self.log.listening(mic)

    def overheard(self) -> None:
        """Stop overhearing the pianist, once every key heard so far is logged: before the
        practice ends, so that a page following it hears of every key."""
        if self._overhearing is not None:  # the pianist was listened to
            self._all_heard.set()
            self._overhearing.join()

    def told(self, msg: Message, hub_us: int) -> None:
        self.log.sent(msg, hub_us)

    def answered(self, msg: Message, hub_us: int) -> None:
        if isinstance(msg, Sound):  # the microphone's sound, many a second: the Hub hears it
            return
        self.log.reply(msg, hub_us)

    def fitted(self, score: Song, fit: list[KeysFit]) -> None:
        self._as_played = score, fit

    def planned(self, perf: Performance) -> None:
        self._perf = perf  # graded from now on
        self.log.planned(perf, *self._as_played)

    def timed(self, timing: Timing) -> None:
        self.log.timing(timing)

    def board(self, link: str | None) -> str:
        """The board at ``link``, as a failure names it: the piano rig (``lights``), or
        else the bottle rig. None: the bottle rig."""
        if link is not None and link == self.lights:
            return f"the piano rig at {link}"
        return self.place.name

    @property
    def link(self) -> str:
        """The rig it is on, as a page names it."""
        return self.place.link

    @property
    def places(self) -> list[Place]:
        """Everywhere it is: its rig, and the piano's own board."""
        return [self.place] if self.lights is None else [self.place, LinkedRig(self.lights)]

    def stop(self) -> None:
        """End it now, even while its rig is homing."""
        self.clock.stop()
        for gateway in self.gateways:
            gateway.interrupt()

    def to_its_end(self, work: Callable[[], None]) -> None:
        """Do ``work``, which plays it, and say how it ended: its state and why."""
        try:
            work()
        except (Stopped, Interrupted):
            ending = "stopped", "stopped before the end"
        except InputFailed as exc:
            ending = "failed", str(exc)
        except DeviceFault as exc:  # the rig, or the piano's board, said no
            ending = "failed", f"{self.board(exc.link)}: {exc}"
        except (OSError, ConnectionError, TimeoutError, DeviceMismatch) as exc:
            # The rig is the outside world: it may be off, busy with another Hub, or say no.
            ending = "failed", f"{self.board(self.link)}: {exc}"
        except BaseException as exc:  # a bug: say so, and still free the server for the next
            self.overheard()
            self.state, self.detail = "failed", f"internal error: {exc!r}"
            raise
        else:
            ending = "done", ""
        self.overheard()  # every key in the log before it ends
        self.state, self.detail = ending

    @property
    def rig(self) -> list[dict]:
        """What the rig's hardware did, in order."""
        return [entry["rig"] for entry in self.log if "rig" in entry]

    @property
    def over(self) -> bool:
        return self.state in ("done", "stopped", "failed")

    def view(self) -> dict:
        keep = ("id", "title", "mode", "link", "lights", "state", "detail")
        return {k: getattr(self, k) for k in keep}
