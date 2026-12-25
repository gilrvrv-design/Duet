"""What a performance tells whoever follows it as it goes."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:  # what it is told of, defined by those that tell it
    from duet.conductor.link.gateway import DeviceGateway
    from duet.conductor.microphone import Listening
    from duet.conductor.perform import Performance, Timing
    from duet.listener.listening import KeyInput
    from duet.music.song import Song
    from duet.orchestrator.performers import KeysFit


class Watcher:
    """Follows a performance, told of each thing below as it comes; this one ignores it
    all. A subclass takes up what it needs."""

    def connected(self, gateway: DeviceGateway) -> None:
        """A board answered: the rig, or the piano's own."""

    def listening(self, mic: Listening) -> None:
        """A microphone listens to the pianist."""

    def hearing(self, keys: KeyInput) -> None:
        """The pianist is heard through ``keys``, until the performance ends."""

    def fitted(self, score: Song, fit: list[KeysFit]) -> None:
        """The song as it is played, and how it was fitted onto the piano's keys:
        before it is planned."""

    def planned(self, perf: Performance) -> None:
        """When it starts and its planned notes are known (``Performance.start_us``,
        ``Performance.planned``): before the count-in."""

    def timed(self, timing: Timing) -> None:
        """Where it is in the song changed: at the start, as wait mode waits for the
        pianist and goes on, as follow mode follows them."""


NOBODY = Watcher()  # nobody follows
