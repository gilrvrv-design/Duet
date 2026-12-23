"""How well the listeners hear a recording of the script (duet.listener.recording): its
sound replayed through the Hub's listeners as a practice hears the rig's microphone
(``MicKeys``: ``ExpectedNotes`` waiting for each lit step's keys, as in wait mode, and
``MicListener`` naming every note, as in the other modes), told of each bottle as a
practice tells them, with and without the keyboard's learned sound; or through any other
ears that give what they heard (``Heard``: the rig's own, duet.rig_sim.firmware_ears).

Each lit key is heard, missed or heard as another note, and how long the listener took to
say so; each bottle is taken for the pianist or not; and any note named in the silence is
the room's noise taken for the pianist (``Score``).

The page tells the Hub of each bottle as it sounds it, so its time includes the way to the
Hub and back, not the computer speaker's delay; where the bottles' onsets in the sound say
the speaker was late, they are moved there (``bottle_times``).
"""

from __future__ import annotations

from dataclasses import dataclass, field, replace
from statistics import median

import numpy as np

from duet.instruments.profile import RobotProfile, robot_profile
from duet.listener.keyboard import KeyboardSound
from duet.listener.mic import MicKeys, MicListener
from duet.listener.recording import SCRIPT, Played, Recording, Struck
from duet.music.pitch import midi_to_name

BLOCK = 512  # samples a block, as the rig's sound comes
BEFORE_BOTTLE_S, AFTER_BOTTLE_S = 0.08, 0.25  # a note named this close to a bottle: maybe it
ONSET_SEARCH_S = (-0.3, 0.8)  # a bottle's onset is looked for this far around its stamp
# Each look at a bottle's note: long enough to tell it from its neighbouring semitones
ONSET_FRAME_S, ONSET_HOP_S = 0.064, 0.005
ONSET_APART = 4  # a rise is from the look this many hops before
ONSET_IN_LOOK = (
    0.64  # a note gains most with its start this far into the later look (of struck bottles)
)
ONSET_RISE = 10.0  # a bottle's note this much louder (power) than just before: its onset
ONSET_OWN = 3.0  # and gaining this much more than its neighbouring semitones: not a key's attack
SEMITONE = 2 ** (1 / 12)
SPEAKER_DELAY_S = 0.01  # a delay under this is no delay
ONSET_AGREES_S = 0.05  # a bottle's own onset this close to the delay found: taken as its time


@dataclass(frozen=True)
class Report:
    """A note a listener heard for the pianist: when it was played (s from the sound's
    start), and when the listener said so (None: not known)."""

    t_s: float
    pitch: int
    told_s: float | None = None


@dataclass
class Heard:
    """What a listener heard in a recording: every note it named, and, for each step
    (index in ``played``), the step's keys it heard waited for."""

    named: list[Report] = field(default_factory=list)
    waited: dict[int, dict[int, Report]] = field(default_factory=dict)


@dataclass(frozen=True)
class KeyResult:
    """One lit key: "heard", "missed" or "other" (heard as ``heard_as``); how long the
    listener took to say so (ms); and whether it was heard at a bottle's moment, when it
    may have been the bottle."""

    step: int
    pitch: int
    result: str
    heard_as: tuple[int, ...] = ()
    after_ms: float | None = None
    at_bottle: bool = False


@dataclass(frozen=True)
class BottleResult:
    """One bottle: its pitch, time, the case it tries, and the notes taken for the
    pianist at it (none: it was not)."""

    pitch: int
    at_s: float
    case: str
    taken_as: tuple[int, ...] = ()


@dataclass(frozen=True)
class Score:
    """How one listener heard one recording: each key lit, each bottle, the notes named
    in the silence."""

    ears: str
    keys: tuple[KeyResult, ...]
    bottles: tuple[BottleResult, ...]
    in_silence: tuple[int, ...]

    def totals(self) -> dict:
        """Keys heard, missed and heard as another; the median time to say so (ms);
        bottles taken; notes named in the silence."""
        times = [k.after_ms for k in self.keys if k.after_ms is not None]
        return {
            "keys": len(self.keys),
            "heard": sum(k.result == "heard" for k in self.keys),
            "missed": sum(k.result == "missed" for k in self.keys),
            "other": sum(k.result == "other" for k in self.keys),
            "median_ms": round(median(times)) if times else None,
            "bottles": len(self.bottles),
            "bottles_taken": sum(bool(b.taken_as) for b in self.bottles),
            "in_silence": len(self.in_silence),
        }


# The sound, as the Hub's listeners hear it -----------------------------------------------


def hub_heard(recording: Recording, keyboard: KeyboardSound | None = None) -> Heard:
    """The recording's sound replayed through the Hub's listeners (``MicKeys``), in blocks
    as the rig's sound comes: the keys of each step are waited for from when it lit (as
    wait mode waits), every note is named (as the other modes name them), and the
    listeners know each bottle. They judge a strike by its time alone, so being told of
    every one at the start is as a practice tells them, ahead of each. ``keyboard``: the
    keyboard's own sound, as learned."""
    robot = robot_profile(recording.robot)
    sound = Blocks(recording.sound.astype(np.float32) / 32768, recording.rate)
    keys = MicKeys(MicListener(recording.rate, robot=robot, keyboard=keyboard), sound)
    for b in recording.bottles:
        keys.robot_strike(round(b.at_s * 1e6), b.pitch)
    heard, at, steps = Heard(), None, list(enumerate(recording.played))
    while sound.left:
        while steps and steps[0][1].from_s <= sound.at_s:
            at, step = steps.pop(0)
            keys.listen_for(step.pitches, round(step.from_s * 1e6))
            heard.waited[at] = {}
        named = keys.poll(clock=None)
        heard.named += [Report(n.t_us / 1e6, n.pitch, sound.at_s) for n in named]
        if at is not None:
            for pitch, t_us in keys.expected.heard.items():
                heard.waited[at].setdefault(pitch, Report(t_us / 1e6, pitch, sound.at_s))
    return heard


class Blocks:
    """A recording's sound as the rig's comes: ``read()`` gives the next block, and when
    it starts; ``at_s``: how far it has been read."""

    def __init__(self, samples: np.ndarray, rate: int) -> None:
        self.samples, self.rate, self._at = samples, rate, 0

    @property
    def left(self) -> bool:
        return self._at < self.samples.size

    @property
    def at_s(self) -> float:
        return self._at / self.rate

    def read(self) -> tuple[np.ndarray, int]:
        start, self._at = self._at, min(self.samples.size, self._at + BLOCK)
        return self.samples[start : self._at], round(start / self.rate * 1e6)


# When the bottles sounded ----------------------------------------------------------------


@dataclass(frozen=True)
class BottleTimes:
    """The bottles' times in the sound, and how they were found: the speaker's delay
    (s; None: no onset found), from how many of the bottles' onsets, and whether the
    times were moved by it."""

    bottles: tuple[Struck, ...]
    delay_s: float | None
    onsets: int
    moved: bool


def bottle_times(recording: Recording) -> BottleTimes:
    """Each bottle's time in the sound: as the Hub stamped it, or, where the bottles'
    onsets say the speaker was late (by their median), at its own onset where that agrees,
    else at its stamp plus the delay. A bottle on the note of a key lit then (or an octave
    from it) is not looked for: the key's own onset would be taken for it."""
    robot = robot_profile(recording.robot)
    onsets = [None if on_a_lit_note(b) else onset_s(recording, robot, b) for b in recording.bottles]
    found = [o - b.at_s for o, b in zip(onsets, recording.bottles, strict=True) if o is not None]
    delay = median(found) if found else None
    if delay is None or abs(delay) < SPEAKER_DELAY_S:
        return BottleTimes(recording.bottles, delay, len(found), moved=False)
    moved = tuple(
        replace(b, at_s=o if o is not None and abs(o - b.at_s - delay) <= ONSET_AGREES_S
                else b.at_s + delay)
        for o, b in zip(onsets, recording.bottles, strict=True)
    )  # fmt: skip
    return BottleTimes(moved, delay, len(found), moved=True)


def on_a_lit_note(bottle: Struck) -> bool:
    """Whether ``bottle`` sounds a note of a key lit then, or one an octave from it."""
    lit = () if bottle.step is None else SCRIPT[bottle.step].pitches
    return any(p % 12 == bottle.pitch % 12 for p in lit)


def onset_s(recording: Recording, robot: RobotProfile, bottle: Struck) -> float | None:
    """When ``bottle``'s note starts in the sound, near its stamp: where its fundamental
    gains most, if it grows ``ONSET_RISE`` times there and gains ``ONSET_OWN`` times what
    its neighbouring semitones gain (a key's attack, which is broad, raises them too);
    else None."""
    rate = recording.rate
    hz = robot.notes[robot.bottle_index(bottle.pitch)].hz
    lo = max(0, round((bottle.at_s + ONSET_SEARCH_S[0]) * rate))
    hi = min(recording.sound.size, round((bottle.at_s + ONSET_SEARCH_S[1]) * rate))
    n, hop = round(ONSET_FRAME_S * rate), round(ONSET_HOP_S * rate)
    audio = recording.sound[lo:hi].astype(np.float64) / 32768
    if audio.size < n + (ONSET_APART + 1) * hop:
        return None
    own, up, down = (powers(audio, f, n, hop, rate) for f in (hz, hz * SEMITONE, hz / SEMITONE))
    before, after = own[:-ONSET_APART], own[ONSET_APART:]
    gain = after - before
    neighbours = np.maximum(gain_of(up), gain_of(down))
    onset = np.where((after >= ONSET_RISE * before) & (gain >= ONSET_OWN * neighbours), gain, 0)
    best = int(np.argmax(onset))
    if onset[best] <= 0:
        return None
    return (lo + best * hop + ONSET_IN_LOOK * n) / rate


def powers(audio: np.ndarray, hz: float, n: int, hop: int, rate: int) -> np.ndarray:
    """The power at ``hz`` in each look of ``n`` samples, every ``hop``."""
    wave = np.exp(-2j * np.pi * hz * np.arange(n) / rate) * np.hanning(n)
    return np.array(
        [abs(np.dot(audio[i : i + n], wave)) ** 2 for i in range(0, audio.size - n, hop)]
    )


def gain_of(power: np.ndarray) -> np.ndarray:
    """How much ``power`` gained at each look, from the look ``ONSET_APART`` before."""
    return power[ONSET_APART:] - power[:-ONSET_APART]


# Scoring ---------------------------------------------------------------------------------


def score(
    ears: str, recording: Recording, heard: Heard, bottles: tuple[Struck, ...], waiting: bool
) -> Score:
    """How ``heard`` (by ``ears``) did on the recording: ``waiting``, from the keys of each
    step it heard waited for; else from the notes it named (in each step's window, at the
    bottles' moments, in the silence)."""
    near = bottle_moments(bottles)
    keys: list[KeyResult] = []
    taken: dict[int, list[int]] = {i: [] for i in range(len(bottles))}
    in_silence: list[int] = []
    for index, step in enumerate(recording.played):
        window = [r for r in heard.named if step.from_s <= r.t_s < step.to_s]
        if not step.pitches:  # waiting, nothing is waited for in the silence
            in_silence += [] if waiting else [r.pitch for r in window if near(r.t_s) is None]
            continue
        if waiting:
            reports = list(heard.waited.get(index, {}).values())
            keys += waited_keys(index, step, heard.waited.get(index, {}), near)
        else:
            reports = window
            keys += named_keys(index, step, window, near)
        for r in reports:
            b = near(r.t_s)
            if b is not None and taken_for_pianist(r, step, reports, bottles[b], waiting):
                taken[b].append(r.pitch)
    results = tuple(
        BottleResult(b.pitch, b.at_s, cue_case(b), tuple(taken[i])) for i, b in enumerate(bottles)
    )
    return Score(ears, tuple(keys), results, tuple(in_silence))


def bottle_moments(bottles: tuple[Struck, ...]):
    """For a time (s): the index of the bottle it is at the moment of, else None."""

    def near(t_s: float) -> int | None:
        for i, b in enumerate(bottles):
            if b.at_s - BEFORE_BOTTLE_S <= t_s <= b.at_s + AFTER_BOTTLE_S:
                return i
        return None

    return near


def named_keys(index: int, step: Played, window: list[Report], near) -> list[KeyResult]:
    """Each of the step's keys, from the notes named in its window: the first naming it,
    else the others named there (not at a bottle's moment), else missed."""
    others = tuple(r.pitch for r in window if r.pitch not in step.pitches and near(r.t_s) is None)
    results = []
    for pitch in step.pitches:
        first = next((r for r in window if r.pitch == pitch), None)
        if first is not None:
            results.append(_heard(index, pitch, first, near))
        else:
            results.append(KeyResult(index, pitch, "other" if others else "missed", others))
    return results


def waited_keys(index: int, step: Played, waited: dict[int, Report], near) -> list[KeyResult]:
    """Each of the step's keys, as the listener waiting for them heard them."""
    return [
        _heard(index, p, waited[p], near) if p in waited else KeyResult(index, p, "missed")
        for p in step.pitches
    ]


def _heard(index: int, pitch: int, report: Report, near) -> KeyResult:
    after = None if report.told_s is None else round((report.told_s - report.t_s) * 1000, 1)
    return KeyResult(index, pitch, "heard", after_ms=after, at_bottle=near(report.t_s) is not None)


def taken_for_pianist(
    report: Report, step: Played, reports: list[Report], bottle: Struck, waiting: bool
) -> bool:
    """Whether ``report``, at ``bottle``'s moment, is the bottle taken for the pianist:
    named, a note not lit or a lit one named again; waited for, a lit key on the
    bottle's note (the pianist may have played it then too)."""
    if waiting:
        return report.pitch % 12 == bottle.pitch % 12
    if report.pitch not in step.pitches:
        return True
    return next(r for r in reports if r.pitch == report.pitch) is not report


def cue_case(bottle: Struck) -> str:
    """The case ``bottle`` tries, as the script says it."""
    if bottle.step is None:
        return "before the first key"
    cues = [c for c in SCRIPT[bottle.step].bottles if c.pitch == bottle.pitch]
    return cues[0].case if cues else "not in the script"


# The check -------------------------------------------------------------------------------


@dataclass(frozen=True)
class Check:
    """A recording checked: the bottles' times found, and each listener's score."""

    recording: Recording
    times: BottleTimes
    scores: tuple[Score, ...]


def check(recording: Recording, others: dict[str, Heard] | None = None) -> Check:
    """The recording through the Hub's listeners, waiting (ExpectedNotes) and naming
    (MicListener), each as a typical piano and (if the recording has it) by the keyboard's
    learned sound; and ``others``: what other ears heard (by name) in it, scored the same
    two ways."""
    times = bottle_times(recording)
    scores = []
    keyboards: dict[str, KeyboardSound | None] = {"typical piano": None}
    if recording.keyboard is not None:
        keyboards["learned keyboard"] = recording.keyboard
    timed = replace(recording, bottles=times.bottles)
    for name, keyboard in keyboards.items():
        heard = hub_heard(timed, keyboard)
        scores += both_ways(f"{{}} ({name})", timed, heard, times.bottles)
    for name, heard in (others or {}).items():
        scores += both_ways(f"{name}, {{}}", timed, heard, times.bottles)
    return Check(recording, times, tuple(scores))


def both_ways(ears: str, recording: Recording, heard: Heard, bottles) -> list[Score]:
    """``heard``'s score waiting for the keys, and naming the notes (``ears``, a format
    with a place for which)."""
    return [
        score(ears.format("wait mode"), recording, heard, bottles, waiting=True),
        score(ears.format("naming"), recording, heard, bottles, waiting=False),
    ]


def report_text(done: Check) -> str:
    """The check in words: the recording, how the bottles were timed, then each
    listener's keys, bottles and totals."""
    r = done.recording
    keys = sum(len(p.pitches) for p in r.played)
    lines = [
        f"Recording: keys{' with bottles' if r.with_bottles else ' only'}, {r.seconds:.1f} s at "
        f"{r.rate} Hz, {len(r.played)} steps ({keys} keys lit), {len(r.bottles)} bottles; "
        f"rig {r.device_id}, commit {r.commit or 'unknown'}",
        "Learned keyboard: "
        + (
            f"{len(r.keyboard.keys)} key(s) learned, heard by it below"
            if r.keyboard
            else "none in the recording"
        ),
        times_text(done.times),
    ]
    for s in done.scores:
        lines += ["", f"{s.ears}:"]
        lines.append("  " + " · ".join(key_text(k) for k in s.keys))
        for b in s.bottles:
            if b.taken_as:
                taken = ", ".join(midi_to_name(p) for p in b.taken_as)
                bottle = f"bottle {midi_to_name(b.pitch)} at {b.at_s:.2f} s ({b.case})"
                lines.append(f"  {bottle} taken for {taken}")
        if s.in_silence:
            lines.append("  in the silence: " + ", ".join(midi_to_name(p) for p in s.in_silence))
        t = s.totals()
        lines.append(
            f"  totals: {t['heard']} of {t['keys']} keys heard, {t['missed']} missed, "
            f"{t['other']} heard as another note; {median_text(t['median_ms'])}; "
            f"{t['bottles_taken']} of {t['bottles']} bottles taken for the pianist; "
            f"{t['in_silence']} notes named in the silence"
        )
    return "\n".join(lines)


def median_text(ms: int | None) -> str:
    return "none heard" if ms is None else f"heard in {ms} ms (median)"


def times_text(times: BottleTimes) -> str:
    if not times.bottles:
        return "Bottle times: no bottles"
    if times.delay_s is None:
        return "Bottle times: as the Hub stamped them (no bottle's onset found in the sound)"
    found = f"{round(times.delay_s * 1000)} ms, from {times.onsets} of {len(times.bottles)} onsets"
    if not times.moved:
        return f"Bottle times: as the Hub stamped them (the speaker's delay {found})"
    return f"Bottle times: moved by the speaker's delay ({found}), each to its onset where found"


def key_text(k: KeyResult) -> str:
    name = midi_to_name(k.pitch)
    if k.result == "missed":
        return f"{name} missed"
    if k.result == "other":
        return f"{name} heard as {'+'.join(midi_to_name(p) for p in k.heard_as)}"
    after = "" if k.after_ms is None else f" {k.after_ms:g} ms"
    return f"{name} heard{after}{' (at a bottle)' if k.at_bottle else ''}"
