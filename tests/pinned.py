"""Pinned outputs: what a function gave on real inputs, kept as JSON in tests/data/pinned/,
so that a change meant to keep its behaviour (a refactoring) is seen to keep it.
``DUET_REPIN=<name>[,<name>]`` writes the named pins afresh, for a change meant to alter
them, and prints what changed in each."""

import difflib
import hashlib
import json
import os

from helpers import ROOT

PINNED = ROOT / "tests" / "data" / "pinned"


def plain(value):
    """``value`` as JSON reads it back: tuples as lists, keys as strings."""
    return json.loads(json.dumps(value, default=str))


def digest(value) -> str:
    """A fingerprint of ``value`` as JSON: for a part too large to pin whole, kept beside
    a readable summary of it, so a change is still caught and the summary says where."""
    return hashlib.sha256(json.dumps(plain(value), sort_keys=True).encode()).hexdigest()[:16]


def pinned(name: str, value) -> tuple[object, object]:
    """``value`` as JSON, and the value pinned as ``name`` (written first, when
    ``DUET_REPIN`` names it): the test asserts they are equal."""
    path = PINNED / f"{name}.json"
    now = plain(value)
    if name in _to_repin():
        _repin(path, _written(now))
    assert path.is_file(), f"nothing pinned as {name}: run once with DUET_REPIN={name}"
    return now, json.loads(path.read_text(encoding="utf-8"))


def _to_repin() -> set[str]:
    """The pins ``DUET_REPIN`` names. Never on CI, where a repin would pass any change."""
    names = {n.strip() for n in os.environ.get("DUET_REPIN", "").split(",") if n.strip()}
    assert not (names and os.environ.get("CI")), "DUET_REPIN is refused on CI"
    return names


def _repin(path, text: str) -> None:
    """Writes ``text`` to ``path``, and prints what it changed there, so a repin is read."""
    before = path.read_text(encoding="utf-8") if path.is_file() else ""
    diff = difflib.unified_diff(
        before.splitlines(keepends=True),
        text.splitlines(keepends=True),
        f"{path.name} (pinned)",
        f"{path.name} (now)",
        n=0,
    )
    print("".join(diff) or f"{path.name}: unchanged")
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


def _written(value) -> str:
    """``value`` as JSON, a line for each of its keys (one compact line if it has none):
    small, and a diff names the case that changed."""
    if not isinstance(value, dict):
        return json.dumps(value, ensure_ascii=False) + "\n"
    lines = [f"{json.dumps(k)}: {json.dumps(v, ensure_ascii=False)}" for k, v in value.items()]
    return "{\n" + ",\n".join(lines) + "\n}\n"
