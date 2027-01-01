"""The plan: every part's timed messages, built from a song for the instruments
(spec FR-S6). Times count from bar 1 beat 1 at 0; :meth:`Plan.at` moves them."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, replace

from duet.music.song import PerformerKind, Song
from duet.music.timing import timed_events
from duet.orchestrator import midi_bot
from duet.orchestrator.performers import NO_OVERRIDES, Bot, Instruments, performers
from duet.orchestrator.timelines import (
    COUNT_IN_BARS,
    CarriageTimeline,
    LightCue,
    carriage_timeline,
    light_plan,
)
from duet.protocol import LightAt, Message, ReadyAt, RingAt, message_time_us


@dataclass(frozen=True)
class PlannedNote:
    part: str
    performer: PerformerKind
    t_us: int
    dur_us: int  # as written: a bottle rings on, but the score holds the note this long
    pitch: int
    bar: int = 0


def human_onsets(planned: list[PlannedNote]) -> list[tuple[int, list[int]]]:
    """The people's onsets among ``planned``, in time order: (its t_us, the keys played
    at it, as planned)."""
    keys: dict[int, list[int]] = {}
    for n in planned:
        if n.performer == "human":
            keys.setdefault(n.t_us, []).append(n.pitch)
    return sorted(keys.items())


@dataclass(frozen=True)
class Plan:
    """Everything a performance sends, in the order the devices are to act on it, and which
    part each message is for."""

    messages: list[Message]
    part_of: dict[int, str]  # message seq -> part
    planned: list[PlannedNote]
    timelines: dict[str, CarriageTimeline]  # bot part -> its carriage timeline
    # A message that lights a key as a note is played (a "next key" light comes on) ->
    # that note's start: wait mode sends it as soon as the note is heard.
    lit_since: dict[int, int]
    # Wait mode by microphone: an onset of the people's (its time) with a note on a key
    # played before -> when that note before ends as written (``_keys_free``).
    keys_free: dict[int, int]

    def at(self, start_us: int) -> Plan:
        """The same plan with bar 1 beat 1 at ``start_us`` (it was built for 0)."""
        return Plan(
            [replace(m, t_us=message_time_us(m) + start_us) for m in self.messages],
            self.part_of,
            [replace(n, t_us=n.t_us + start_us) for n in self.planned],
            self.timelines,
            {seq: t + start_us for seq, t in self.lit_since.items()},
            {t + start_us: free + start_us for t, free in self.keys_free.items()},
        )


@dataclass(frozen=True)
class _Tagged:
    """A message on its way into a plan."""

    part: str
    message: Message
    acts_us: int  # when the device is to act on it: a bottle is struck before it sounds
    lit_since: int | None = None


def build_plan(
    score: Song,
    *,
    instruments: Instruments = NO_OVERRIDES,
    start_on: Mapping[str, int] | None = None,
    count_in: bool = True,
    show_next: bool = False,
    finish: bool = True,
    stored: bool = False,
) -> Plan:
    """Every part's messages: each bot part's bottles, each human part's light
    cues (the first human part's lights also count everyone in; with ``finish``, the last
    one's glow once the song has ended; with ``show_next``, each lights the next keys
    too; ``stored``: as the rig's own planner plans a song, to play from its memory: lit
    as it lights them, and with no ``ready_at``, as each note's time is known). ``start_on``:
    the bottle each bot's carriage is at now, by its note (default: home). Times count from
    bar 1 beat 1 at 0; see :meth:`Plan.at`."""
    start_on = start_on or {}
    tagged: list[_Tagged] = []
    planned: list[PlannedNote] = []
    timelines: dict[str, CarriageTimeline] = {}
    counted_in = not count_in
    line_up = performers(score, instruments)
    last_human = next((p for p in reversed(line_up) if not isinstance(p, Bot)), None)
    for p in line_up:
        if isinstance(p, Bot) and not p.moves:
            messages, notes = _midi_part(score, p)
            tagged += [_Tagged(p.part, m, message_time_us(m)) for m in messages]
        elif isinstance(p, Bot):
            timeline = carriage_timeline(score, p.profile, start_on.get(p.part), part=p.part)
            timelines[p.part] = timeline
            tagged += _bottle_messages(p.part, timeline, stored)
            notes = _bottle_notes(p.part, timeline)
        else:
            lights_for = _Lights(not counted_in, show_next, finish and p is last_human, stored)
            entries, notes = _light_part(score, p, lights_for)
            counted_in = True
            tagged += [_Tagged(p.part, m, message_time_us(m), since) for m, since in entries]
        planned += notes
    tagged.sort(key=lambda t: t.acts_us)
    messages = [replace(t.message, seq=i) for i, t in enumerate(tagged)]
    part_of = {i: t.part for i, t in enumerate(tagged)}
    lit_since = {i: t.lit_since for i, t in enumerate(tagged) if t.lit_since is not None}
    planned.sort(key=lambda n: (n.t_us, n.part))
    return Plan(messages, part_of, planned, timelines, lit_since, _keys_free(planned))


def _keys_free(planned: list[PlannedNote]) -> dict[int, int]:
    """For wait mode by microphone, each of the people's onsets (its time) with a note on
    a key the part played before -> when that note before ends as written (no later than
    the onset): the microphone may still hear it, as if pressed again."""
    free: dict[int, int] = {}
    ended: dict[tuple[str, int], int] = {}  # (part, key) -> when its last note ends
    for n in sorted((n for n in planned if n.performer == "human"), key=lambda n: n.t_us):
        if (n.part, n.pitch) in ended:
            end = min(n.t_us, ended[n.part, n.pitch])
            free[n.t_us] = max(free.get(n.t_us, end), end)
        ended[n.part, n.pitch] = n.t_us + n.dur_us
    return free


def _us(seconds: float) -> int:
    return round(seconds * 1_000_000)


def _midi_part(score: Song, p: Bot) -> tuple[list[Message], list[PlannedNote]]:
    """A bot on MIDI out: a note on and a note off for each of its notes."""
    return midi_bot.messages(score, p.part, p.instrument, _us), _planned(score, p.part, "bot")


def _bottle_messages(part: str, timeline: CarriageTimeline, stored: bool) -> list[_Tagged]:
    """Each note's bottle to sound, after, unless ``stored``, the word to go there for it
    (where the carriage is elsewhere). A note is acted on a little before it sounds, so
    that the word to leave for the next never comes first."""
    tagged = []
    for note in timeline.notes:
        sounds = _us(note.sound_s)
        if note.elsewhere and not stored:
            leaves = _us(note.sound_s - note.lead_s)
            tagged.append(_Tagged(part, ReadyAt(leaves, note.pitch), leaves))
        strikes = sounds if stored else _us(note.sound_s - timeline.latency_s)
        tagged.append(_Tagged(part, RingAt(sounds, note.pitch, note.vel), strikes))
    return tagged


def _bottle_notes(part: str, timeline: CarriageTimeline) -> list[PlannedNote]:
    return [
        PlannedNote(part, "bot", _us(n.sound_s), _us(n.dur_s), n.pitch, n.bar)
        for n in timeline.notes
    ]


@dataclass(frozen=True)
class _Lights:
    """Which of the light cues a person's part has besides its notes'."""

    count_in: bool  # the count-in
    show_next: bool  # the next keys
    finish: bool  # the glow once the song has ended
    stored: bool  # lit as the rig's own planner lights a stored plan


def _light_part(
    score: Song, p, lights_for: _Lights
) -> tuple[list[tuple[Message, int | None]], list[PlannedNote]]:
    """A person guided by lights: each note's lights on, then off, and the others
    ``lights_for`` asks for. With each message, for one sent as a note is played (a light
    coming on), that note's start (else None)."""
    bars = COUNT_IN_BARS if lights_for.count_in else 0
    cues = light_plan(
        score, count_in_bars=bars, part=p.part,
        show_next=lights_for.show_next, finish=lights_for.finish, stored=lights_for.stored,
    )  # fmt: skip
    lights: list[tuple[Message, int | None]] = []
    for cue in cues:
        on, off = _light_messages(cue)
        lights += [(on, _with(cue.on_with)), (off, None)]
    return lights, _planned(score, p.part, "human")


def _with(note_s: float | None) -> int | None:
    return None if note_s is None else _us(note_s)


def _planned(score: Song, part: str, performer: PerformerKind) -> list[PlannedNote]:
    """When each of the part's notes is due, as written."""
    return [
        PlannedNote(part, performer, _us(t.start_s), _us(t.duration_s), t.event.pitch, t.event.bar)
        for t in timed_events(score, part)
    ]


def _light_messages(cue: LightCue) -> list[Message]:
    return [
        LightAt(_us(cue.on_s), cue.light, True, cue.key),
        LightAt(_us(cue.off_s), cue.light, False, cue.key),
    ]
