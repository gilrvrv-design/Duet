import pytest

from duet.conductor.perform import Performance
from duet.orchestrator.plan import PlannedNote
from duet.record import Expected, PlayedNote, Record, RecordError
from duet.teacher.grading import summary

RECORD = Record(
    "Rain",
    "wait",
    [Expected(0, 60, 1), Expected(500_000, 62, 1)],
    [PlayedNote(10_000, 60, 90), PlayedNote(520_000, 62)],
    sent=12,
    waited_us=1_500_000,
)


def test_a_record_survives_a_file(tmp_path):
    path = tmp_path / "take.json"
    RECORD.save(path)
    assert Record.load(path) == RECORD
    assert RECORD.to_dict()["schema"] == "duet-record/2"


@pytest.mark.parametrize(
    "data, why",
    [
        ({"schema": "duet-song/3"}, "schema"),
        ({**RECORD.to_dict(), "mode": "jazz"}, "mode"),
        ({k: v for k, v in RECORD.to_dict().items() if k != "played"}, "played"),
    ],
)
def test_what_is_not_a_record_is_refused(data, why):
    with pytest.raises(RecordError, match=why):
        Record.from_dict(data)


def test_the_conductor_records_times_from_the_start():
    perf = Performance(start_us=1_000_000, waited_us=200, sent=3)
    perf.planned.append(PlannedNote("pianist", "human", 1_500_000, 500_000, 60, 1))
    perf.planned.append(PlannedNote("robot", "bot", 1_400_000, 500_000, 72, 1))
    perf.due_us[0] = 1_500_000  # the pianist's note is due as planned
    perf.played.append(PlayedNote(1_510_000, 60))
    record = perf.record("Rain", "wait")
    assert record.expected == [Expected(500_000, 60, 1, dur_us=500_000)]  # the pianist's notes only
    assert record.played == [PlayedNote(510_000, 60)]
    assert (record.sent, record.waited_us) == (3, 200)


def test_the_teacher_sums_a_record_up():
    assert summary(RECORD).splitlines()[0] == "waited 1.5 s for the pianist"
    assert summary(Record("Rain", "play", sent=40)) == "played 40 commands"
