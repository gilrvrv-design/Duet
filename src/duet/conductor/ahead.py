"""Wait mode's ears: which of the pianist's notes have been played, also ahead of time."""

from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from duet.clock import Clock
from duet.listener.listening import KeyInput, Onset


class NotesHeard:
    """The pianist's notes, heard one after another as they are played, however early.

    A key is the next note's from when the key input says so (``KeyInput.counts_from``),
    after the key that answered the note before; the first note's, from now. Each note is
    listened for once the one before was heard (``KeyInput.listen_for``), also while the
    performance goes on (``hear_until``): played several notes ahead, each key is its
    note's. The performance takes the notes in turn (``take``).

    ``onsets``: each note's time and pitches; ``freed``: a note's time -> when the last note
    on its key ends as written; ``shifted``: such a time, on the clock as the performance
    has waited so far."""

    def __init__(
        self,
        keys: KeyInput,
        clock: Clock,
        onsets: Sequence[Onset],
        freed: Mapping[int, int],
        shifted: Callable[[int], int],
    ) -> None:
        self.keys, self.clock, self.freed, self.shifted = keys, clock, freed, shifted
        self._unheard = list(onsets)  # the first of them is the one listened for
        self._answered: Onset = (clock.now_us(), frozenset())  # the last note, when pressed
        self._since: int | None = None  # from when a key counts; None: not yet listened for
        self._ahead: list[tuple[int, int]] = []  # heard, not taken yet: (since, when)

    @property
    def counts_from(self) -> int:
        """From when a key is the next note's to take."""
        if self._ahead:
            return self._ahead[0][0]
        self._listen()
        return self._since

    def hear_until(self, until_us: int) -> None:
        """Until ``until_us``, hear the notes played."""
        self._listen()
        every_us = self.keys.asked_every_us
        while every_us is not None and self._unheard and self.clock.now_us() < until_us:
            _, pitches = self._unheard[0]
            pressed_us = self.keys.pressed(pitches, self._since, self.clock)
            if pressed_us is None:
                self.clock.sleep_until(min(until_us, self.clock.now_us() + every_us))
            else:
                self._heard(pressed_us)
                self._listen()
        self.clock.sleep_until(until_us)

    def take(self) -> int:
        """When the next note was played: waited for, if it was not yet. The one after is
        then listened for only once asked, when the wait has shifted its time."""
        if not self._ahead:
            _, pitches = self._unheard[0]
            self._heard(self.keys.wait_for(pitches, self._since, self.clock))
        _, pressed_us = self._ahead.pop(0)
        return pressed_us

    def _heard(self, pressed_us: int) -> None:
        """The note listened for was played at ``pressed_us``."""
        _, pitches = self._unheard.pop(0)
        self._ahead.append((self._since, pressed_us))
        self._answered, self._since = (pressed_us, pitches), None

    def _listen(self) -> None:
        """Have the keys listened for the next note, if they are not."""
        if self._since is None and self._unheard:
            t, pitches = self._unheard[0]
            freed_us = self.shifted(self.freed.get(t, 0))
            self._since = self.keys.counts_from(
                self._answered, (self.shifted(t), pitches), freed_us
            )
            self.keys.listen_for(pitches, self._since)
