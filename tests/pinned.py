"""Pinned outputs: what a function gave on real inputs, kept as JSON in tests/data/pinned/,
so that a change meant to keep its behaviour (a refactoring) is seen to keep it.
``DUET_REPIN=1`` writes them afresh, for a change meant to alter them."""

import json
import os

from helpers import ROOT

PINNED = ROOT / "tests" / "data" / "pinned"


def plain(value):
    """``value`` as JSON reads it back: tuples as lists, keys as strings."""
    return json.loads(json.dumps(value, default=str))


def pinned(name: str, value) -> tuple[object, object]:
    """``value`` as JSON, and the value pinned as ``name`` (written first, with
    ``DUET_REPIN=1``): the test asserts they are equal."""
    path = PINNED / f"{name}.json"
    now = plain(value)
    if os.environ.get("DUET_REPIN"):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(_written(now), encoding="utf-8")
    assert path.is_file(), f"nothing pinned as {name}: run once with DUET_REPIN=1"
    return now, json.loads(path.read_text(encoding="utf-8"))


def _written(value) -> str:
    """``value`` as JSON, a line for each of its keys (one compact line if it has none):
    small, and a diff names the case that changed."""
    if not isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False) + "\n"
    lines = [f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in value.items()]
    return "{\n" + ",\n".join(lines) + "\n}\n"
