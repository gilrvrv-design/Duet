"""Grading a performance (spec §5.6 FR-H4, FR-E4): each expected note hit, early, late,
wrong or missed."""

from __future__ import annotations

import statistics
from dataclasses import dataclass, replace

from duet.record import Expected, PlayedNote, Record

HIT_MS = 100
WINDOW_MS = 300
TOGETHER_MS = 50  # keys this close were played together: the right one among them is right


@dataclass(frozen=True)
class Grade:
    expected: Expected
    result: str  # hit, early, late, wrong, missed
    offset_ms: float | None = None
    played_pitch: int | None = None


@dataclass
class Report:
    grades: list[Grade]
    extras: list[PlayedNote]
    part: str | None = None  # the score part graded (grade_take); None for bare note lists

    def count(self, result: str) -> int:
        return sum(g.result == result for g in self.grades)

    @property
    def accuracy(self) -> float:
        """Share of notes with the right key at about the right time."""
        if not self.grades:
            return 1.0
        return sum(g.result in ("hit", "early", "late") for g in self.grades) / len(self.grades)

    @property
    def mean_offset_ms(self) -> float:
        offsets = [
            g.offset_ms for g in self.grades if g.offset_ms is not None and g.result != "wrong"
        ]
        return statistics.mean(offsets) if offsets else 0.0

    def hardest_bars(self, n: int = 2) -> list[int]:
        misses: dict[int, int] = {}
        for g in self.grades:
            if g.result in ("wrong", "missed"):
                misses[g.expected.bar] = misses.get(g.expected.bar, 0) + 1
        return [bar for bar, _ in sorted(misses.items(), key=lambda kv: (-kv[1], kv[0]))[:n]]

    def feedback(self) -> str:
        """Plain words for the pianist (FR-E4)."""
        total = len(self.grades)
        good = round(self.accuracy * total)
        lines = [f"The pianist played {good} of {total} notes right ({self.accuracy:.0%})."]
        hardest = self.hardest_bars()
        if hardest:
            bars = " and ".join(str(b) for b in hardest)
            lines.append(f"Hardest: bar {bars}, to practise slower.")
        offset = self.mean_offset_ms
        if abs(offset) >= 40:
            side = "late" if offset > 0 else "early"
            lines.append(f"The pianist tends to play {abs(offset):.0f} ms {side}.")
        if self.extras:
            lines.append(f"{len(self.extras)} extra note(s).")
        return " ".join(lines)


@dataclass(frozen=True)
class Strictness:
    """How near its due time a note counts: within ``hit_ms`` a hit (``early_hit_ms``
    before it, if given), within ``window_ms`` early or late, beyond it missed. With no
    window (wait mode: the music waits for the note) the note takes the first right key
    from when the rig took keys as its (``Expected.from_us``), however late it comes."""

    hit_ms: float = HIT_MS
    window_ms: float | None = WINDOW_MS
    early_hit_ms: float | None = None


ON_THE_BEAT = Strictness()


def strictness(mode: str, beat_us: int) -> Strictness:
    """How strictly ``mode`` times the pianist: play and follow mode on the note's due time
    (the song's beat; in follow mode the pianist's own, as followed); wait mode allows a
    beat's hesitation, then the bottles have waited too long; a key on the note's early
    light, sooner than ``HIT_MS`` before its cue (as in play mode), is early."""
    wait = Strictness(beat_us / 1000, None, early_hit_ms=HIT_MS)
    return wait if mode == "wait" else ON_THE_BEAT


def _match(played, exp: Expected, strict: Strictness) -> PlayedNote | None:
    """``exp``'s key among ``played`` (in time order): with a window, the nearest in it;
    without (wait mode), the first the rig took as the note's."""
    pool = [p for p in played if p.pitch == exp.pitch and _counts(p.t_us, exp, strict)]
    if not pool or strict.window_ms is None:
        return next(iter(pool), None)
    return min(pool, key=lambda p: abs(p.t_us - exp.t_us))


def grade(
    expected: list[Expected], played: list[PlayedNote], strict: Strictness = ON_THE_BEAT
) -> Report:
    """Grade each expected note, at its due time (spec FR-H4), in time order.

    Each note takes the nearest right key within the window (wait mode: the first from
    when the rig took keys as its), each key once. A wrong key
    played while the note was due (from ``hit_ms`` before it until its right key, or
    ``hit_ms`` after it with none; in wait mode, from ``hit_ms`` before a right key that
    came early) makes it wrong; else the right key makes it a hit, or
    early or late; with neither it is missed. A key played together with a right one is no
    wrong key (a microphone may hear a key's octave with it), but for a key of the same
    chord not played. Keys left over are extras."""
    notes = sorted(expected, key=lambda e: (e.t_us, e.pitch))
    unused = sorted(played, key=lambda p: p.t_us)
    matched: dict[int, PlayedNote] = {}
    for i, exp in enumerate(notes):
        match = _match(unused, exp, strict)
        if match is not None:
            matched[i] = match
            unused.remove(match)
    beside = {  # each key left -> when the notes whose right key it was played with are due
        p: {notes[i].t_us for i, m in matched.items() if _together(p, m)} for p in unused
    }
    grades = []
    for i, exp in enumerate(notes):
        match = matched.get(i)
        own_chord = {exp.t_us} if match is None else set()
        apart = [p for p in unused if beside[p] <= own_chord]
        wrong = _wrong_key(apart, exp, match, strict)
        if wrong is not None:
            unused.remove(wrong)
        grades.append(_graded(exp, match, wrong, strict))
    return Report(grades, unused)


def _counts(t_us: int, exp: Expected, strict: Strictness) -> bool:
    """Whether a key pressed at ``t_us`` may be ``exp``'s."""
    if strict.window_ms is None:  # wait mode: from when the rig took it as the note's
        return t_us >= (exp.t_us if exp.from_us is None else exp.from_us)
    return abs(t_us - exp.t_us) <= strict.window_ms * 1000


def _together(a: PlayedNote, b: PlayedNote) -> bool:
    return abs(a.t_us - b.t_us) <= TOGETHER_MS * 1000


def _wrong_key(unused, exp: Expected, match, strict: Strictness) -> PlayedNote | None:
    """The first wrong key (another pitch) played while ``exp`` was due, before its right
    key; or with no window (wait mode), as near before a right key that came early."""
    hit_us = strict.hit_ms * 1000
    until = exp.t_us + hit_us if match is None else match.t_us
    since = exp.t_us - hit_us
    if strict.window_ms is None and match is not None and match.t_us < exp.t_us:
        since = max(match.t_us - hit_us, exp.from_us)
    window = (p for p in unused if since <= p.t_us <= until)
    return next((p for p in window if p.pitch != exp.pitch), None)  # its own key is no wrong one


def _graded(exp: Expected, match, wrong, strict: Strictness) -> Grade:
    if wrong is not None:
        return Grade(exp, "wrong", (wrong.t_us - exp.t_us) / 1000, wrong.pitch)
    if match is None:
        return Grade(exp, "missed")
    offset = (match.t_us - exp.t_us) / 1000
    early_hit = strict.hit_ms if strict.early_hit_ms is None else strict.early_hit_ms
    result = "hit" if -early_hit <= offset <= strict.hit_ms else ("early" if offset < 0 else "late")
    return Grade(exp, result, offset, match.pitch)


def window_end_us(g: Grade, strict: Strictness) -> float | None:
    """When ``g``'s window closes: after it, no key changes it. None: it has no window
    (wait mode)."""
    return None if strict.window_ms is None else g.expected.t_us + strict.window_ms * 1000


def final(g: Grade, now_us: int, strict: Strictness) -> bool:
    """Whether ``g`` can no longer change by ``now_us``: its window has passed, or with no
    window (wait mode) a key has decided it."""
    end = window_end_us(g, strict)
    return g.result != "missed" if end is None else now_us > end


def grade_take(score, played: list[PlayedNote], part: str) -> Report:
    """Grade a recorded take of a human's ``part`` at the score's tempo. Recordings start
    at any moment, so the first played note is lined up with the first expected one."""
    from duet.music.timing import timed_events

    expected = [
        Expected(round(t.start_s * 1e6), t.event.pitch, t.event.bar)
        for t in timed_events(score, part)
    ]
    if played and expected:
        shift = expected[0].t_us - min(p.t_us for p in played)
        played = [PlayedNote(p.t_us + shift, p.pitch, p.velocity) for p in played]
    return replace(grade(expected, played), part=part)


def graded_for_good(
    notes: dict[Expected, int], played: list[PlayedNote], mode: str, beat_us: int, now_us: int
) -> tuple[dict[int, str], float | None]:
    """As the pianist plays: each of ``notes`` (-> its key) whose grade can no longer
    change by ``now_us``, graded as the end of the performance grades it; and when the
    first window of the others closes, until which only a key or a note more can settle
    one (None: no window closes, only keys and notes settle them)."""
    strict = strictness(mode, beat_us)
    report = grade(list(notes), played, strict)
    settled = {notes[g.expected]: g.result for g in report.grades if final(g, now_us, strict)}
    open_until = (window_end_us(g, strict) for g in report.grades if not final(g, now_us, strict))
    return settled, min((end for end in open_until if end is not None), default=None)


def summary(record: Record) -> str:
    """How it went, for the pianist: how long the bot waited or how it followed, and the
    grade of what was heard."""
    pace = {
        "play": f"played {record.sent} commands",
        "wait": f"waited {record.waited_us / 1e6:.1f} s for the pianist",
        "follow": f"followed the pianist: tempo now {100 / record.final_rate:.0f}% of written",
    }[record.mode]
    if not record.expected:  # nobody was heard
        return pace
    return f"{pace}\n{graded_record(record).feedback()}"


def graded_record(record: Record) -> Report:
    """``record``'s notes graded as its mode times them."""
    return grade(record.expected, record.played, strictness(record.mode, record.beat_us))
