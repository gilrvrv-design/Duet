"""How long each test file takes, as the full check measured it: each of its runners keeps
its tests' times (pytest's JUnit XML, the run's artifacts ``test-times-*``); this adds
them up by file into tests/durations.json, by which tools/changed_tests.py shares the
files out among runners side by side.

    python tools/test_times.py test-times-0.xml test-times-1.xml test-times-2.xml
"""

from __future__ import annotations

import json
import sys
import xml.etree.ElementTree as ET
from collections import defaultdict
from pathlib import Path

DURATIONS = Path(__file__).resolve().parent.parent / "tests" / "durations.json"


def file_times(reports: list[str]) -> dict[str, float]:
    """Each test file and its tests' seconds (setup, call and teardown), added up, from
    JUnit XML reports of the xunit1 kind (each case names its file)."""
    times: dict[str, float] = defaultdict(float)
    for report in reports:
        for case in ET.parse(report).iter("testcase"):
            times[case.get("file")] += float(case.get("time"))
    return {f: round(t, 1) for f, t in sorted(times.items())}


if __name__ == "__main__":
    DURATIONS.write_text(json.dumps(file_times(sys.argv[1:]), indent=2) + "\n")
