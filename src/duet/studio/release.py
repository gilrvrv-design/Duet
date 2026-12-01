"""Which release of Duet runs here: its git commit, and when its image was built.

The commit is ``DUET_COMMIT`` where it is set, else the one an image's build wrote down
(``_release.json``, by ``python -m duet.studio.release <checkout>``: the Dockerfile),
else the checkout's this module is in; None where none is known. Git itself is not needed: the
commit is read from the git metadata's own files (HEAD, the ref it names, packed-refs),
which is all an image's build is given of the checkout (.dockerignore)."""

from __future__ import annotations

import functools
import json
import os
import re
import sys
from datetime import UTC, datetime
from pathlib import Path

BUILT = Path(__file__).with_name("_release.json")  # written by an image's build
SHA = re.compile(r"[0-9a-f]{40}")


def head_commit(checkout: Path) -> str | None:
    """The commit HEAD names in the checkout at ``checkout`` (or in any folder below it),
    read from the git metadata's files: ``.git/HEAD``, then the ref it names, loose or
    packed. A worktree's ``.git`` file leads to its own HEAD, its refs in the main one."""
    for folder in (checkout, *checkout.parents):
        git = folder / ".git"
        if git.is_file():  # a worktree: "gitdir: <its folder in the main .git>"
            git = Path(git.read_text().removeprefix("gitdir:").strip())
        if (git / "HEAD").is_file():
            break
    else:
        return None
    common = git / "commondir"  # a worktree's refs are the main checkout's
    refs = (git / common.read_text().strip()).resolve() if common.is_file() else git
    head = (git / "HEAD").read_text().strip()
    if SHA.fullmatch(head):  # detached: the commit itself
        return head
    ref = head.removeprefix("ref:").strip()
    for where in (git, refs):
        loose = where / ref
        if loose.is_file() and SHA.fullmatch(sha := loose.read_text().strip()):
            return sha
    packed = refs / "packed-refs"
    if packed.is_file():
        for line in packed.read_text().splitlines():  # "<sha> <ref>", "# ..." and "^<sha>"
            sha, _, name = line.partition(" ")
            if name == ref and SHA.fullmatch(sha):
                return sha
    return None


def _built() -> dict:
    return json.loads(BUILT.read_text()) if BUILT.is_file() else {}


@functools.cache
def commit() -> str | None:
    """The commit that runs here (see the module)."""
    return (
        os.environ.get("DUET_COMMIT")
        or _built().get("commit")
        or head_commit(Path(__file__).resolve().parent)
    )


@functools.cache
def built_at() -> str | None:
    """When the image that runs here was built (ISO 8601, UTC): the release's time. None
    outside an image."""
    return _built().get("built")


def write(checkout: Path, to: Path = BUILT) -> dict:
    """Write down the checkout's commit and the time now, for the image being built."""
    release = {
        "commit": head_commit(checkout),
        "built": datetime.now(UTC).isoformat(timespec="seconds"),
    }
    to.write_text(json.dumps(release) + "\n")
    return release


if __name__ == "__main__":  # python -m duet.studio.release <checkout>: in the Dockerfile
    print(write(Path(sys.argv[1])))
