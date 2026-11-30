"""A simulated rig's hardware reports, as the Hub reads them (duet.conductor.link.reports)."""

from duet.conductor.link.reports import rig_report


def test_each_report_reads_as_its_kind_and_fields():
    assert rig_report("# strike t_us=5000 position=1200") == {
        "kind": "strike", "t_us": 5000, "position": 1200,
    }  # fmt: skip
    assert rig_report("# led t_us=-3 first=4 count=2 rgb=0,255,10") == {
        "kind": "led", "t_us": -3, "first": 4, "count": 2, "rgb": [0, 255, 10],
    }  # fmt: skip
    assert rig_report("# led clear t_us=7") == {"kind": "clear", "t_us": 7}
    assert rig_report("# midi t_us=1 bytes=144,60,90")["bytes"] == [144, 60, 90]
    move = rig_report("# move t_us=1 from=4000 to=-96000 speed=4000 accel=16000")
    assert move["to"] == -96000 and move["accel"] == 16000
    assert rig_report("# stop t_us=9 position=0") == {"kind": "stop", "t_us": 9, "position": 0}
    assert rig_report("# position t_us=9 steps=0") == {"kind": "position", "t_us": 9, "steps": 0}


def test_other_lines_are_not_reports():
    garbled = ["# move t_us=1 from=0 to=10 speed=inf accel=0", "# stop t_us=1e5 position=0",
               "# led t_us=1 first=0 count=1 rgb=12,"]  # fmt: skip
    for line in ["# duet: ready", "boot: 1.0", "# unknown t_us=1", "", "# strike", *garbled]:
        assert rig_report(line) is None
