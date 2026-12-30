"""The scripted pianist: presses the keys through the page's input."""

from __future__ import annotations

from duet.conductor.stopping import Stopped
from duet.instruments.lights import COLORS
from duet.orchestrator.plan import human_onsets
from duet.protocol import (
    Light,
    LightAt,
)
from duet.studio.system_check.run import Run, until

WRONG_FIX_MS = 300  # after a wrong key, the right one this much later


def play_piano(run: Run) -> None:
    """Count in from the rig's lights, then press each key at its time, as the page's
    WebSocket hands a person's keys to the conductor (``Practice.browser``)."""
    practice, pianist, mode = run.practice, run.scenario.pianist, run.scenario.mode
    count_in = next(m.t_us for m in run.plan.messages if isinstance(m, LightAt))
    flash = None

    def counting() -> bool:
        nonlocal flash
        flash = next(
            (r for r in run.reports("led") if tuple(r["rgb"]) == COLORS[Light.COUNT_IN]), None
        )
        return flash is not None

    until(counting, practice)
    if flash is None:
        return
    bar_one = run.to_hub(flash["t_us"]) - count_in
    delay, previous = 0, None
    for i, (t, keys) in enumerate(human_onsets(run.plan.planned)):
        if mode == "follow":
            when = (
                bar_one + t
                if previous is None
                else previous[1]
                + round((t - previous[0]) * pianist.stretch[min(i - 1, len(pianist.stretch) - 1)])
            )
            previous, cue = (t, when), when
        else:
            cue = bar_one + t + delay
            when = cue + pianist.offset_ms * 1000
        try:
            if i == pianist.wrong_at:
                _press(run, [min(keys) + 1], cue, right=False)
                when = cue + WRONG_FIX_MS * 1000
            _press(run, keys, when, right=True)
        except Stopped:
            return
        if mode == "wait":
            delay += max(0, when - cue)


def _press(run: Run, keys: list[int], at_us: int, right: bool) -> None:
    run.practice.clock.sleep_until(at_us)
    if run.practice.over:
        raise Stopped
    for key in keys:
        run.practice.browser.press(key, 80)
        run.presses.append((run.practice.clock.now_us(), key, right))
