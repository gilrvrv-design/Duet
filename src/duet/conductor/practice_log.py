"""A practice's log, as a page follows it, and the views of a song and a key it is made of."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import asdict

from duet.clock import hub_now_us
from duet.conductor.microphone import Listening
from duet.conductor.perform import Performance, Timing
from duet.listener.keyboard import KeySound
from duet.music.pitch import midi_to_name
from duet.music.song import Song
from duet.music.timing import seconds_per_beat
from duet.orchestrator.performers import KeysFit
from duet.orchestrator.plan import PlannedNote
from duet.protocol import Message
from duet.record import PlayedNote


class PracticeLog(list[dict]):
    """A practice's conversation with the rig, in order, as a page follows it (the
    stream route sends each entry as it comes): one dict per entry, keyed by its kind,
    each with ``at_ms``: when, from the practice's start. One method logs each kind."""

    def __init__(self, started_us: int) -> None:
        super().__init__()
        self.started_us = started_us  # the practice's start, on the Hub's clock

    def since_start_ms(self, hub_us: int) -> int:
        """``hub_us`` on the Hub's clock, as ms from the practice's start."""
        return (hub_us - self.started_us) // 1000

    def hub_us(self, at_ms: float) -> int:
        """The Hub's clock at ``at_ms`` from the practice's start (as the log counts)."""
        return self.started_us + round(at_ms * 1000)

    def sent(self, msg: Message, hub_us: int) -> None:
        """``{"sent": {"message", "hub_us", "at_ms"}}``: a message the Hub wrote to the rig
        (its fields; ``hub_us``: when, on the Hub's clock, as its ``t_us``)."""
        entry = {"message": msg.to_dict(), "hub_us": hub_us, "at_ms": self.since_start_ms(hub_us)}
        self.append({"sent": entry})

    def reply(self, msg: Message, hub_us: int) -> None:
        """``{"reply": {"message", "at_ms"}}``: a message the rig wrote back."""
        self.append({"reply": {"message": msg.to_dict(), "at_ms": self.since_start_ms(hub_us)}})

    def rig(self, report: dict, done_us: int, now_us: int) -> None:
        """``{"rig": {...report, "at_ms", "done_ms"}}``: what the rig's hardware did, as a
        simulated rig reports it (rig_report; a real rig reports none); ``done_ms``: when
        it did it (``done_us``: its own clock read on the Hub's)."""
        done_ms = (done_us - self.started_us) / 1000
        self.append({"rig": {**report, "at_ms": self.since_start_ms(now_us), "done_ms": done_ms}})

    def heard(self, note: PlayedNote) -> None:
        """``{"heard": {"pitch", "at_ms", "dur_ms"}}``: a key the pianist played, as the Hub
        heard it (``at_ms``: when it was played; ``dur_ms``: how long it is held, known of
        the pianist the Hub plays, null of a person)."""
        self.append({"heard": {
            "pitch": note.pitch,
            "at_ms": self.since_start_ms(note.t_us),
            "dur_ms": None if note.dur_us is None else note.dur_us / 1000,
        }})  # fmt: skip

    def listening(self, mic: Listening) -> None:
        """``{"listening": {"board", "device_id", "link", "heard_on", "at_ms"}}``, once the
        microphone listens (``at_ms``): the board whose microphone it is (null, with the
        link ``page``: the page's own), and where its sound is heard (``Hearing``)."""
        board = mic.board
        self.append({"listening": {
            "board": None if board is None else board.hello.board,
            "device_id": None if board is None else board.hello.device_id,
            "link": mic.link,
            "heard_on": mic.heard_on,
            "at_ms": self.since_start_ms(hub_now_us()),
        }})  # fmt: skip

    def planned(self, perf: Performance, score: Song, fit: list[KeysFit]) -> None:
        """``{"planned": ...}``, once, before the count-in: the song as the rig plays it
        (repaired for it, fitted onto the keys, and in listen mode with the piano part on
        MIDI out), as ``planned_score`` gives it. ``start_ms``: when bar 1 beat 1 is due,
        from the practice's start."""
        self.append({"planned": {
            "start_ms": self.since_start_ms(perf.start_us),
            **planned_score(score, perf.planned, fit, perf.start_us),
        }})  # fmt: skip

    def timing(self, timing: Timing) -> None:
        """``{"timing": {"at_ms", "score_ms", "rate"}}`` at each change of where the
        practice is in the song, the first at the start: from ``at_ms`` (maybe still to
        come), it is at ``score_ms`` (from bar 1 beat 1, at its tempo) and moves ``rate``
        score time per clock time: 0 while the rig waits for the pianist."""
        self.append({"timing": {
            "at_ms": self.since_start_ms(timing.clock_us),
            "score_ms": timing.score_us / 1000,
            "rate": timing.rate,
        }})  # fmt: skip

    def learned(self, pitch: int, device_id: str, key: KeySound | None) -> None:
        """``{"learned": {"pitch", "device_id", "key"}}``: how the key ``pitch`` sounded
        through the microphone of the board ``device_id`` (``key_view``), learned for
        it; ``key`` null: no press of it was heard."""
        view = None if key is None else key_view(key)
        self.append({"learned": {"pitch": pitch, "device_id": device_id, "key": view}})

    def graded(self, note: int, result: str) -> None:
        """``{"graded": {"note", "result"}}``: one of the pianist's notes (its index in the
        planned notes) graded: hit, early, late, wrong or missed; again if a key that came
        late changes it."""
        self.append({"graded": {"note": note, "result": result}})


def key_view(key: KeySound) -> dict:
    """A key's learned sound, as a page shows it: its four measures (``measured``), the
    bar it must now clear (``bar``), and whether a typical piano's bar hears it too
    (``typical``: if not, only learned is it heard)."""
    return {"measured": asdict(key.measured), "bar": asdict(key.bar), "typical": key.typical}


def planned_score(
    score: Song, planned: Iterable[PlannedNote], fit: list[KeysFit], start_us: int = 0
) -> dict:
    """The song as a page draws its score: its parts, bars and sections, every note
    ``planned``, ``at_ms`` from bar 1 beat 1 (due at ``start_us``) at the song's tempo,
    and how each person's part was fitted onto the keys (``fit_view``; none: as written)."""
    bar_ms = score.meta.beats_per_bar * seconds_per_beat(score.meta.tempo_bpm) * 1000
    return {
        "bar_ms": bar_ms,
        "bars": score.bar_count,
        "beats_per_bar": score.meta.beats_per_bar,
        "parts": {name: {"instrument": p.instrument, "performer": p.performer}
                  for name, p in score.parts.items()},
        "sections": [{"name": s.name, "bars": list(s.bars)} for s in score.sections],
        "notes": [
            {"part": n.part, "pitch": n.pitch, "bar": n.bar,
             "at_ms": (n.t_us - start_us) / 1000, "dur_ms": n.dur_us / 1000}
            for n in planned
        ],
        "fit": [fit_view(f) for f in fit],
    }  # fmt: skip


def fit_view(fit: KeysFit) -> dict:
    """How a person's part was fitted onto the keys, as a page says it: ``octaves`` moved
    (up when positive), notes ``folded`` and ``dropped``, and the ``keys`` by name."""
    return {
        "part": fit.part,
        "octaves": fit.octaves,
        "folded": fit.folded,
        "dropped": fit.dropped,
        "keys": [midi_to_name(fit.low), midi_to_name(fit.high)],
    }
