"""Every song the Hub comes with, played by the virtual pianist on a clock that never
waits, in every mode and way: the page sounds a note when the Hub hears of it and for as
long as it says, so both are held against the song. The page itself is heard in
test_play_page.py, in real time, on a few bars."""

from dataclasses import dataclass, field

import pytest

from duet.conductor.perform import VirtualClock, one_rig, perform
from duet.conductor.practice_log import PracticeLog
from duet.instruments.profile import keyboard_profile, robot_profile
from duet.listener.listening import VirtualPianist
from duet.music.song import load_song
from duet.music.timing import timed_events
from duet.orchestrator.for_piano import song_for_piano
from duet.orchestrator.performers import in_use
from duet.record import MODES
from duet.rig_sim.rig import SimulatedRig
from duet.songwriter.midi_io import piano_midi_file
from helpers import ROOT

SONGS = sorted((ROOT / "examples").glob("*.json"))
BOTTLES = robot_profile()
INSTRUMENTS = in_use(BOTTLES, keyboard_profile())


@dataclass
class Overheard(VirtualPianist):
    """The virtual pianist, and how long after each key was played the Hub had it."""

    late_us: list[int] = field(default_factory=list)

    def poll(self, clock):
        new = super().poll(clock)
        self.late_us += [clock.now_us() - n.t_us for n in new]
        return new


def played_as(way: str, path):
    """The song at ``path`` as the Play page plays it: the duet, or on the piano alone,
    made from its original where it has one."""
    if way == "duet":
        return load_song(path)
    original = path.parent / "originals" / f"{path.stem}.mid"
    if original.exists():
        return piano_midi_file(original.read_bytes(), split=way)[0]
    return song_for_piano(load_song(path), way)


@pytest.mark.parametrize("mode", MODES)
@pytest.mark.parametrize("way", ["duet", "piano", "tune"])
@pytest.mark.parametrize("path", SONGS, ids=lambda p: p.stem)
def test_the_virtual_pianist_plays_every_note_of_a_song_once_on_time_and_as_long(path, way, mode):
    song = played_as(way, path)
    pianist = Overheard()
    routes = one_rig(song, [SimulatedRig(BOTTLES)])
    perf = perform(song, routes, VirtualClock(), instruments=INSTRUMENTS, keys=pianist, mode=mode)

    log = PracticeLog(started_us=perf.start_us)
    for note in pianist.played:
        log.heard(note)
    heard = sorted((e["heard"] for e in log), key=lambda n: (n["pitch"], n["at_ms"]))
    human = timed_events(song, song.part_played_by("human"))
    written = sorted(human, key=lambda t: (t.event.pitch, t.start_s))
    assert [n["pitch"] for n in heard] == [t.event.pitch for t in written]
    held = [n["dur_ms"] for n in heard]
    assert held == pytest.approx([(t.end_s - t.start_s) * 1000 for t in written], abs=2)
    # In wait mode a bottle due with a key is struck once the key is played: each such note
    # moves the rest later by the striker's lead.
    waits = len({t.start_s for t in human}) if mode == "wait" else 0
    late = [n["at_ms"] - t.start_s * 1000 for n, t in zip(heard, written, strict=True)]
    assert min(late) > -2 and max(late) < 2 + waits * BOTTLES.striker.latency_ms
    assert max(pianist.late_us, default=0) == 0  # heard of as it was played
