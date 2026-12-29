"""Song <-> MIDI (spec §5.2 FR-S6, FR-S7).

Export writes a Type 1 file: track 0 holds tempo, time signature and markers, then one
track per part, named after it, on its own channel, with its instrument's General MIDI
program.

Import makes a duet for a ``Duo`` (by default the rig's: a bot on the bottles, a human
at the piano), in one of four ways (``Split``). The bot's track is the one named after
its part; else, of several tracks, the one with the highest average pitch; a single
track is all of it. "top", as written (``read_midi``): the bot's track goes to the bot
and the rest to the human; a single track is split by taking the top note of each onset
for the bot (a "skyline" split). "line", arranged (``arrange_midi_file``):
duet.songwriter.arrange_midi makes the duet from every track's notes, the tune the
person's and a second voice the bot's.
"piano" and "tune" (``piano_midi_file``): no duet, the person's part alone, as
duet.orchestrator.for_piano adapts the file's notes.
"""

from __future__ import annotations

import io
import itertools
import re
from collections import Counter, defaultdict
from dataclasses import dataclass
from functools import partial
from pathlib import Path
from typing import Literal

import mido

from duet.instruments.instrument import instrument
from duet.instruments.profile import RobotProfile, robot_profile
from duet.music.song import COMMON_TIME, DUO, Duo, PartName, Song, clamp_tempo
from duet.music.timing import beat_index, position
from duet.music.track import Find, TrackNote, skyline
from duet.orchestrator.accompaniment import PIANIST_LEVEL
from duet.orchestrator.for_piano import PianoSplit, Read, for_piano, read, tune_of
from duet.orchestrator.performers import NO_OVERRIDES, Instruments
from duet.songwriter import arrange_midi
from duet.songwriter.melody import tune_notes

TICKS_PER_QUARTER = 480
# as written (read_midi), arranged (arrange_midi_file), or for the piano alone
# (piano_midi_file: both hands, or the tune alone)
Split = Literal["top", "line"] | PianoSplit
MOST_NOTES = 20_000  # a tune is looked for among no more: longer than any song
DRUMS = 9  # General MIDI's percussion channel: never a part's
# A track's name that says it has the tune, and what in a name says it does not: backing
# voices, a choir, a line beside the tune ("Counter Melody", "Bass Voice") and an
# instrument's name that has "voice" in it ("Synth Voice", "Lead 6 (voice)"). Backing
# voices and choirs are the rule melodyline's training files were labelled by; the Hub is
# stricter (``_named_lead``), and where it gives no hint the tune is found as before.
TUNE_NAME = re.compile(
    r"\b(melod(y|ie|ia)|vocals?|voice|vox|voc|sing(er|ing)|lead ?(voc|vox|sing)\w*"
    r"|canto|voz|gesang|chant|lyrics?|words)\b",
    re.IGNORECASE,
)
NOT_THE_TUNE = re.compile(
    r"back|bkg|harm|choir|chorus|2nd|second|voices|oohs?|aahs?|bg|b\.? ?v"
    r"|synth|pad|lead \d|counter|bass",
    re.IGNORECASE,
)
NAMED_NOTES = 60  # a named track with fewer notes is no hint
TITLE_TRACK = 0  # a file's first track is named after the song ("Unchained Melody"), not a part
LED_PLAYERS = 3  # a name is a hint from this many players


def _channels(parts: list[str]) -> dict[str, int]:
    usable = [ch for ch in range(16) if ch != DRUMS]
    if len(parts) > len(usable):
        raise ValueError(f"MIDI has {len(usable)} channels for parts; the score has {len(parts)}")
    return dict(zip(parts, usable, strict=False))


def _ticks_per_beat(score_unit: int) -> int:
    return TICKS_PER_QUARTER * 4 // score_unit


def us_per_quarter(tempo_bpm: float, unit: int) -> int:
    return round(60_000_000 / tempo_bpm * unit / 4)


def track_from_ticks(messages: list[tuple[int, int, mido.Message | mido.MetaMessage]]):
    """A track from (absolute tick, order, message), sorted by both; give note-offs a
    lower order than note-ons so a repeated note is released before it is struck again."""
    track = mido.MidiTrack()
    now = 0
    for tick, _, msg in sorted(messages, key=lambda m: (m[0], m[1])):
        track.append(msg.copy(time=tick - now))
        now = tick
    track.append(mido.MetaMessage("end_of_track", time=0))
    return track


def song_to_midi(score: Song, instruments: Instruments = NO_OVERRIDES) -> mido.MidiFile:
    """``score`` as a MIDI file; ``instruments``: those in use, before the built-in ones."""
    beats, unit = score.meta.time_signature
    tpb = _ticks_per_beat(unit)
    midi = mido.MidiFile(type=1, ticks_per_beat=TICKS_PER_QUARTER)

    meta: list = [
        (0, 0, mido.MetaMessage("track_name", name=score.meta.title)),
        (0, 0, mido.MetaMessage("time_signature", numerator=beats, denominator=unit)),
        (0, 0, mido.MetaMessage("set_tempo", tempo=us_per_quarter(score.meta.tempo_bpm, unit))),
    ]
    for section in score.sections:
        tick = round(beat_index(section.bars[0], 1, beats) * tpb)
        meta.append((tick, 1, mido.MetaMessage("marker", text=f"section:{section.name}")))
    for turn in score.turns:
        tick = round(beat_index(turn.bars[0], 1, beats) * tpb)
        meta.append((tick, 1, mido.MetaMessage("marker", text=f"lead:{turn.lead}")))
    midi.tracks.append(track_from_ticks(meta))

    for part, ch in _channels(list(score.parts)).items():
        played = score.parts[part].instrument
        program = (instruments.get(played) or instrument(played)).midi_program
        msgs: list = [
            (0, 0, mido.MetaMessage("track_name", name=part)),
            (0, 0, mido.Message("program_change", channel=ch, program=program)),
        ]
        for e in score.part_events(part):
            start = round(beat_index(e.bar, e.beat, beats) * tpb)
            end = max(start + 1, round(start + e.dur * tpb))
            msgs.append(
                (start, 2, mido.Message("note_on", channel=ch, note=e.pitch, velocity=e.vel))
            )
            msgs.append((end, 1, mido.Message("note_off", channel=ch, note=e.pitch, velocity=0)))
        midi.tracks.append(track_from_ticks(msgs))
    return midi


def midi_bytes(midi: mido.MidiFile) -> bytes:
    buffer = io.BytesIO()
    midi.save(file=buffer)
    return buffer.getvalue()


def song_to_midi_bytes(score: Song, instruments: Instruments = NO_OVERRIDES) -> bytes:
    return midi_bytes(song_to_midi(score, instruments))


def save_midi(score: Song, path: str | Path, instruments: Instruments = NO_OVERRIDES) -> None:
    song_to_midi(score, instruments).save(str(path))


@dataclass(frozen=True)
class _Note:
    track: int
    channel: int
    start: int  # ticks
    end: int
    pitch: int
    vel: int


Source = str | Path | bytes | mido.MidiFile
DEFAULT_TEMPO_US = 500_000  # MIDI's default: 120 bpm in quarter notes


def _open(source: Source) -> mido.MidiFile:
    if isinstance(source, mido.MidiFile):
        return source
    if isinstance(source, bytes):
        return mido.MidiFile(file=io.BytesIO(source))
    return mido.MidiFile(str(source))


def _bpm(tempo_us: int, unit: int) -> float:
    """MIDI tempo (microseconds per quarter) in beats of the time signature per minute."""
    return round(60_000_000 / tempo_us * unit / 4, 3)


def _read_notes(midi: mido.MidiFile, warnings: list[str] | None = None):
    """All notes plus the first tempo and time signature in the file. What a Song
    cannot hold (later tempo or metre changes, notes never released) is reported in
    ``warnings``."""
    warnings = [] if warnings is None else warnings
    notes: list[_Note] = []
    names: dict[int, str] = {}
    tempo, signature = DEFAULT_TEMPO_US, COMMON_TIME
    seen_tempo = seen_sig = False
    tempo_changes = signature_changes = unreleased = 0
    for t, track in enumerate(midi.tracks):
        now = 0
        open_notes: dict[tuple[int, int], list[tuple[int, int]]] = defaultdict(list)
        for msg in track:
            now += msg.time
            if msg.type == "track_name":
                names[t] = msg.name.strip().lower()
            elif msg.type == "set_tempo":
                if not seen_tempo:
                    tempo, seen_tempo = msg.tempo, True
                elif msg.tempo != tempo:
                    tempo_changes += 1
            elif msg.type == "time_signature":
                if not seen_sig:
                    signature, seen_sig = (msg.numerator, msg.denominator), True
                elif (msg.numerator, msg.denominator) != signature:
                    signature_changes += 1
            elif msg.type == "note_on" and msg.velocity > 0:
                open_notes[(msg.channel, msg.note)].append((now, msg.velocity))
            elif msg.type in ("note_off", "note_on") and open_notes[(msg.channel, msg.note)]:
                start, vel = open_notes[(msg.channel, msg.note)].pop(0)
                notes.append(_Note(t, msg.channel, start, now, msg.note, vel))
        unreleased += sum(len(v) for v in open_notes.values())
    if tempo_changes:
        warnings.append(f"{tempo_changes} later tempo change(s) ignored: one tempo per score")
    if signature_changes:
        warnings.append(f"{signature_changes} later time signature change(s) ignored")
    if unreleased:
        warnings.append(f"{unreleased} note(s) never released were left out")
    return notes, names, tempo, signature


def _assign_parts(notes: list[_Note], names: dict[int, str], duo: Duo) -> dict[int, PartName]:
    tracks = sorted({n.track for n in notes})
    named = {t: names[t] for t in tracks if names.get(t) in (duo.bot, duo.human)}
    if named:
        return {t: named.get(t, duo.human) for t in tracks}
    if len(tracks) == 1:
        return {}
    mean = {
        t: sum(n.pitch for n in notes if n.track == t) / sum(n.track == t for n in notes)
        for t in tracks
    }
    melody = max(tracks, key=lambda t: mean[t])
    return {t: duo.bot if t == melody else duo.human for t in tracks}


def _skyline(notes: list[_Note], duo: Duo) -> list[PartName]:
    """Each note's part, by position: the top note of each onset is the bot's. (By
    position, not by value: a doubled note must not take its twin's part.)"""
    parts = [duo.human] * len(notes)
    for i in skyline(notes, lambda n: n.start, lambda n: n.pitch):
        parts[i] = duo.bot
    return parts


@dataclass(frozen=True)
class _Read:
    """A MIDI file's notes, in beats, sorted by start then pitch, and its song meta."""

    notes: list[_Note]
    placed: list[TrackNote]  # each of ``notes`` in beats
    names: dict[int, str]
    meta: dict
    warnings: list[str]  # what a Song cannot hold, ignored or changed


def _read(source: Source, title: str | None, quantize_beats: float | None = None) -> _Read:
    warnings: list[str] = []
    midi = _open(source)
    notes, names, tempo_us, (beats, unit) = _read_notes(midi, warnings)
    if not notes:
        raise ValueError("the file has no notes")
    tpb = midi.ticks_per_beat * 4 / unit
    tempo_bpm = clamp_tempo(_bpm(tempo_us, unit))
    if tempo_bpm != _bpm(tempo_us, unit):
        warnings.append(
            f"tempo {_bpm(tempo_us, unit):g} bpm is outside what a score allows; "
            f"using {tempo_bpm:g}"
        )

    def to_beats(ticks: int) -> float:
        value = ticks / tpb
        if quantize_beats:
            value = round(value / quantize_beats) * quantize_beats
        return round(value, 6)

    notes.sort(key=lambda n: (n.start, n.pitch))
    placed = []
    for n in notes:
        start = to_beats(n.start)
        dur = max(to_beats(n.end) - start, quantize_beats or 1 / 64)
        placed.append(TrackNote(start, round(dur, 6), n.pitch, n.vel))
    meta: dict = {"tempo_bpm": tempo_bpm, "time_signature": (beats, unit)}
    if title:
        meta["title"] = title
    return _Read(notes, placed, names, meta, warnings)


def read_midi(
    source: Source,
    title: str | None = None,
    quantize_beats: float | None = None,
    duo: Duo = DUO,
) -> tuple[Song, list[str]]:
    """The duet as written: each note to the part its track (or, in a single track, its
    place in the chord) gives it; and what the import had to ignore or change."""
    read = _read(source, title, quantize_beats)
    by_track = _assign_parts(read.notes, read.names, duo)
    part_of = [by_track[n.track] for n in read.notes] if by_track else _skyline(read.notes, duo)
    beats = read.meta["time_signature"][0]
    events = [
        {"part": part, **position(p.beat, beats), "dur": p.dur, "pitch": p.pitch, "vel": p.vel}
        for part, p in zip(part_of, read.placed, strict=True)
    ]
    score = Song.model_validate({"meta": read.meta, "parts": duo.parts(), "events": events})
    return score, read.warnings


def read_with_tune(
    source: Source, title: str | None = None, duo: Duo = DUO, find: Find = tune_notes
) -> tuple[Song, list[str]]:
    """The piece as written, its tune (duet.songwriter.melody) the bot's part, whoever plays
    it, and every other note but the drums' the person's: what a composer is given to
    arrange; and what the import had to ignore or change."""
    read = _read(source, title)
    players = _players(read)
    tune = {
        players[player][i]
        for player, i in tune_of(_played(read), read.meta["time_signature"], _led(find, read))
    }
    beats = read.meta["time_signature"][0]
    events = [
        {"part": duo.bot if i in tune else duo.human, **position(p.beat, beats),
         "dur": p.dur, "pitch": p.pitch, "vel": p.vel}
        for i, p in ((i, read.placed[i]) for i in sorted(itertools.chain(*players)))
    ]  # fmt: skip
    return Song.model_validate(
        {"meta": read.meta, "parts": duo.parts(), "events": events}
    ), read.warnings


def arrange_midi_file(
    source: Source,
    title: str | None = None,
    duo: Duo = DUO,
    robot: RobotProfile | None = None,
    level: int = PIANIST_LEVEL,
    find: Find = tune_notes,
) -> tuple[arrange_midi.Arrangement, list[str]]:
    """The duet arranged by rules (duet.songwriter.arrange_midi) for ``duo``, whose bot is
    ``robot`` (by default its built-in profile), from the notes of every track but the
    drums': the person plays the tune over a left hand at ``level``, the bot a second
    voice; and what the import had to ignore or change."""
    read = _read(source, title)
    players = _played(read)
    arrangement = arrange_midi.arrange(
        players, read.meta, duo, robot or robot_profile(duo.bot_instrument), level, _led(find, read)
    )
    moved = [f"moved {arrangement.transpose:+d} semitones to fit the bottles"]
    return arrangement, read.warnings + (moved if arrangement.transpose else [])


def piano_midi_file(
    source: Source,
    title: str | None = None,
    duo: Duo = DUO,
    level: int = PIANIST_LEVEL,
    split: PianoSplit = "piano",
    find: Find = tune_notes,
) -> tuple[Song, list[str]]:
    """The file's song for the piano alone, as the orchestrator adapts it
    (duet.orchestrator.for_piano), from the notes of every track but the drums'; and what
    the import had to ignore or change."""
    read = _read(source, title)
    players = _played(read)
    return for_piano(players, read.meta, split, level, duo, find=_led(find, read)), read.warnings


def read_piece(midi: bytes, find: Find = tune_notes) -> Read:
    """The file's key, chords, tune and accompaniment, as written, for the duets arranged
    from it."""
    piece = _read(midi, title=None)
    return read(_played(piece), piece.meta, _led(find, piece))


def _played(read: _Read) -> list[list[TrackNote]]:
    return [[read.placed[i] for i in notes] for notes in _players(read)]


def _players(read: _Read) -> list[list[int]]:
    """Which notes each player has: a channel of a track. Drums have no tune."""
    return list(_by_player(read).values())


def _by_player(read: _Read) -> dict[tuple[int, int], list[int]]:
    """Each player's notes, by its (track, channel), in the order the players are given."""
    players = defaultdict(list)
    for i, n in enumerate(read.notes):
        if n.channel != DRUMS:
            players[n.track, n.channel].append(i)
    if not players:
        raise ValueError("the file has no notes but drums, so no tune")
    if len(read.notes) > MOST_NOTES:
        raise ValueError(f"the file has {len(read.notes)} notes: a tune is found in {MOST_NOTES}")
    return players


def _led(find: Find, read: _Read) -> Find:
    """``find``, told which player the file's track names say has the tune, if they do."""
    lead = _named_lead(read)
    return find if lead is None else partial(find, lead=lead)


def _named_lead(read: _Read) -> int | None:
    """The player whose track is named as the tune or the voice ("Melody", "Lead Vocal"),
    where exactly one is, it has ``NAMED_NOTES`` notes or more, and three players or more
    play: with two, the finder compares the two parts and a hint does not reach its
    answer. Among files whose words tell who sings, all of three players or more, such a
    name was the singer's in 98 of 100 (melodyline, training/tried/names)."""
    players = _by_player(read)
    alone = Counter(track for track, _ in players)  # a named track of one player is that player
    named = [
        at
        for at, ((track, _), notes) in enumerate(players.items())
        if track != TITLE_TRACK
        and alone[track] == 1
        and _says_tune(read.names.get(track, ""))
        and len(notes) >= NAMED_NOTES
    ]
    return named[0] if len(named) == 1 and len(players) >= LED_PLAYERS else None


def _says_tune(name: str) -> bool:
    return bool(TUNE_NAME.search(name)) and not NOT_THE_TUNE.search(name)


def midi_tracks(source: Source):
    """Every track with notes, by name: (tempo_bpm, time signature, {name: notes}).

    For ensembles (spec Phase 4), where each line goes to its own instrument.
    """
    midi = _open(source)
    notes, names, tempo_us, (beats, unit) = _read_notes(midi)
    tpb = midi.ticks_per_beat * 4 / unit
    tracks: dict[str, list[TrackNote]] = {}
    for n in sorted(notes, key=lambda n: (n.start, -n.pitch)):
        name = names.get(n.track) or f"track {n.track}"
        tracks.setdefault(name, []).append(
            TrackNote(
                round(n.start / tpb, 6), round(max(n.end - n.start, 1) / tpb, 6), n.pitch, n.vel
            )
        )
    return _bpm(tempo_us, unit), (beats, unit), tracks
