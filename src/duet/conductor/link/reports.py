"""What a simulated rig's hardware did, as it reports it on its serial link (the QEMU build
and the PC rig, firmware/lib/duet_core/src/duet_report_hal.hpp): one line each, such as
``# strike t_us=5000 position=1200``. ``rig_report`` reads one into a dict."""

from __future__ import annotations

import re

KINDS = ("strike", "led", "midi", "move", "stop", "position")
_VALUE = r"-?\d+(?:\.\d+)?(?:,-?\d+)*"  # 12, -3, 4000.5 or 0,255,10
_LINE = re.compile(rf"^# (\w+)(?: (clear))? (\w+={_VALUE}(?: \w+={_VALUE})*)$")


def _value(text: str) -> int | float | list[int]:
    if "," in text:
        return [int(v) for v in text.split(",")]
    return float(text) if "." in text else int(text)


def rig_report(line: str) -> dict | None:
    """``{"kind": ..., field: value, ...}`` for a hardware report; None for any other line
    (the boot log, or a report with a value that is not a plain number such as ``inf``).
    ``# led clear`` is the kind ``clear``."""
    match = _LINE.match(line)
    if match is None or match[1] not in KINDS:
        return None
    kind = "clear" if match[2] else match[1]
    fields = dict(pair.split("=", 1) for pair in match[3].split())
    return {"kind": kind, **{k: _value(v) for k, v in fields.items()}}
